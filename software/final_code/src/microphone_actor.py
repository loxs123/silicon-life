from machine import Pin, I2S
import uasyncio as asyncio
import array

from .api.asr_api import ASREngine
from .base_actor import Actor

# ========== 麦克风配置 (INMP441) ==========
MIC_SCK, MIC_WS, MIC_SD = 14, 1, 2   # I2S 引脚 (L/R 必须接 GND = 左声道)
MIC_RATE = 16000                       # 采样率 (ASR 仅支持 16kHz)
MIC_BITS = 32                          # INMP441 是 24-bit，按 32-bit 读再取高 16 位
MIC_BUF = 40000                        # DMA 缓冲区 (~625ms @32-bit/16kHz)

# ========== 音频处理 ==========
MIC_GAIN = 4                           # 增益 (声小调大 8/16，破音调小 2/1)
READ_CHUNK = 4096                      # 每次 I2S 读取字节数 (64ms @32-bit/16kHz)
SEND_THRESHOLD = 6400                  # 积累多少 16-bit PCM 字节后发送 (200ms)

# ========== ASR 超时 ==========
ASR_RECV_TIMEOUT = 10                  # 实时结果轮询超时 (ms)
ASR_FINAL_TIMEOUT = 1000               # 最终结果等待超时 (ms)


class MicrophoneActor(Actor):
    """
    麦克风录音 + ASR 语音识别 Actor

    接收消息 (mailbox_in):
        {"cmd": "start"}                         开始录音识别
        {"cmd": "start", "language": "en-US"}    指定语言开始
        {"cmd": "stop"}                          停止录音，获取最终结果

    输出结果 (mailbox_out):
        {"text": "...", "is_last": False}        实时识别结果
        {"text": "...", "is_last": True}         最终识别结果
        {"text": "", "error": "...", "is_last": True}  错误信息
    """

    def __init__(self, language='zh-CN'):
        super().__init__()
        self.asr = ASREngine(language=language)
        self._mic_i2s = None
        self._recording = False
        self._record_task = None

    async def receive(self, msg):
        cmd = msg.get("cmd")
        if cmd == "start":
            # 已在录音则先停止
            if self._record_task:
                self._recording = False
                try:
                    await self._record_task
                except asyncio.CancelledError:
                    pass

            language = msg.get("language")
            self._record_task = asyncio.create_task(self._record(language))

        elif cmd == "stop":
            self._recording = False

    async def _record(self, language=None):
        """录音 + ASR 识别主循环"""
        try:
            # 1. 初始化麦克风
            self._init_mic()

            # 2. 连接 ASR
            if not self.asr.connect(language=language):
                await self._put(self.mailbox_out, self._out_flag,
                    {"text": "", "error": "ASR 连接失败", "is_last": True})
                return

            self._recording = True
            print("[MIC] 开始录音，请说话...")

            # 3. 录音 + 实时识别循环
            read_buf = bytearray(READ_CHUNK)
            accumulated = bytearray()

            while self._recording:
                n = self._mic_i2s.readinto(read_buf)
                if n > 0:
                    pcm16 = self._convert_to_pcm16(read_buf[:n])
                    if pcm16:
                        accumulated.extend(pcm16)

                    # 积累到 200ms 发送一次（ASR 推荐 100~200ms/包）
                    if len(accumulated) >= SEND_THRESHOLD:
                        if not self.asr.send_audio(bytes(accumulated)):
                            print("[MIC] ASR 发送失败，停止录音")
                            break
                        accumulated = bytearray()

                        # 非阻塞检查识别结果
                        result = self.asr.receive_result(timeout_ms=ASR_RECV_TIMEOUT)
                        if result and result.get("text"):
                            await self._put(self.mailbox_out, self._out_flag,
                                {"text": result["text"], "is_last": False})

                await asyncio.sleep_ms(1)  # 让出 CPU 给其他协程

            # 4. 发送剩余音频
            if accumulated and self.asr.connected:
                self.asr.send_audio(bytes(accumulated))

            # 5. 发送结束包，获取最终结果
            if self.asr.connected:
                print("[MIC] 停止录音，获取最终结果...")
                self.asr.send_last()

                while True:
                    result = self.asr.receive_result(timeout_ms=ASR_FINAL_TIMEOUT)
                    if result:
                        if result.get("text"):
                            await self._put(self.mailbox_out, self._out_flag,
                                {"text": result["text"],
                                 "is_last": result.get("is_last", False)})
                        if result.get("is_last"):
                            break
                    else:
                        break

            print("[MIC] 识别完成")

        except asyncio.CancelledError:
            print("[MIC] 录音被取消")
            raise
        except Exception as e:
            print("[MIC] 异常: {}".format(e))
            await self._put(self.mailbox_out, self._out_flag,
                {"text": "", "error": str(e), "is_last": True})
        finally:
            self._recording = False
            self.asr.close()
            self._cleanup_mic()

    # ==================================================================
    # 麦克风 I2S 管理
    # ==================================================================

    def _init_mic(self):
        """初始化 I2S 麦克风 (INMP441)"""
        self._mic_i2s = I2S(
            0,
            sck=Pin(MIC_SCK), ws=Pin(MIC_WS), sd=Pin(MIC_SD),
            mode=I2S.RX,
            bits=MIC_BITS,
            format=I2S.MONO,
            rate=MIC_RATE,
            ibuf=MIC_BUF,
        )

    def _cleanup_mic(self):
        """释放麦克风 I2S 资源"""
        if self._mic_i2s:
            self._mic_i2s.deinit()
            self._mic_i2s = None

    # ==================================================================
    # 音频处理
    # ==================================================================

    @staticmethod
    def _convert_to_pcm16(raw):
        """
        32-bit I2S 数据 → 16-bit PCM

        INMP441 输出 24-bit 左对齐在 32-bit 帧中：
          1. 取高 16 位 (sample32 >> 16) 得到有符号 16-bit
          2. 去直流偏置（减去均值）
          3. 增益 + 限幅到 ±32767
        """
        n = len(raw) // 4  # 只处理完整的 32-bit 样本
        if n == 0:
            return b""

        src = array.array('i', raw[:n * 4])        # 32-bit 有符号
        out = array.array('h', bytearray(n * 2))   # 16-bit 有符号

        # 计算直流偏置
        dc = 0
        for i in range(n):
            dc += src[i] >> 16
        dc = dc // n

        # 去直流 + 增益 + 限幅
        for i in range(n):
            v = ((src[i] >> 16) - dc) * MIC_GAIN
            if v > 32767:
                v = 32767
            elif v < -32768:
                v = -32768
            out[i] = v

        return bytes(out)
