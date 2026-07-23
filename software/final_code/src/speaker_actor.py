from machine import Pin, I2S
import uasyncio as asyncio
import array

from .api.tts_api import TTSEngine
from .base_actor import Actor

# 配置常量
SPK_BCLK, SPK_LRC, SPK_DIN = 42, 41, 21 # MAX98357
AUDIO_RATE = 8000                      # Audio sample rate 16kHz (降低数据量，缓冲区撑更久)
PLAY_GAIN = 0.125                        # Playback gain (0.25 = 四分之一音量，用位移实现)
FADE_IN_MS = 30                         # 开头淡入，消除爆音 (ms)
FADE_OUT_MS = 30                        # 结尾淡出，消除爆音 (ms)
PREWARM_MS = 300                        # Pre-warm silence，等 I2S 稳定 (ms)
POSTWARM_MS = 300                       # Post-warm silence (ms)
I2S_BUF = 30000                         # DMA 缓冲区字节数
DRAIN_MS = I2S_BUF * 1000 // (AUDIO_RATE * 2) + 200  # 自动适配：缓冲区播完 + 200ms 余量
WRITE_BYTES = 2048                      # 每次 I2S.write 的字节数 (1024 samples)

class SpeakerActor(Actor):
    def __init__(self, speaker = 'zh_female_sophie_uranus_bigtts'):
        super().__init__()
        self.play_task = None
        self._spk_i2s = None
        self._playing = False
        self._last_sample = 0            # 跟踪最后一个采样值，用于结尾淡出
        self.tts_engline = TTSEngine(
            sample_rate = AUDIO_RATE,
            speaker = speaker
        )

    async def receive(self, msg):
        cmd = msg["cmd"]
        if cmd == "play":
            if self.play_task:
                self.play_task.cancel()
                try:
                    await self.play_task
                except asyncio.CancelledError:
                    pass
            self.play_task = asyncio.create_task(
                self.play(msg.get("text"), msg.get("audio"))
            )
        elif cmd == "stop":
            if self.play_task:
                self.play_task.cancel()

    async def play(self, text=None, audio_data=None):
        """异步播放，支持文本TTS或音频数据"""
        try:
            if text:
                print(f"TTS: {text}")

                segments = [text]
                print(f"Split into {len(segments)} segments")

                self._last_sample = 0
                self._init_i2s()
                await self._write_silence(AUDIO_RATE * PREWARM_MS // 1000)

                for idx, seg in enumerate(segments):
                    # ---- 流式播放：TTS chunk 到达即刻写 I2S ----
                    # recv() 阻塞时 I2S DMA 硬件自动播放缓冲区音频
                    # 数据一到立刻补充，缓冲区不会空 → 不断音
                    wav_stripped = False
                    buf = bytearray()
                    need_fade = (idx == 0)

                    for chunk_data in self.tts_engline.tts(seg):
                        if not chunk_data:
                            continue
                        buf.extend(chunk_data)

                        # 剥离 WAV 头（每段 TTS 响应都有 44 字节头）
                        if not wav_stripped and len(buf) >= 44:
                            if buf[:4] == b'RIFF':
                                buf = buf[44:]
                            wav_stripped = True

                        # 数据到达即刻写入 I2S，不等整段收集完
                        while len(buf) >= WRITE_BYTES:
                            await self._write_audio(buf[:WRITE_BYTES], fade_in=need_fade)
                            need_fade = False
                            buf = buf[WRITE_BYTES:]

                    # 段末尾残留 WAV 头检查
                    if not wav_stripped and len(buf) >= 44 and buf[:4] == b'RIFF':
                        buf = buf[44:]

                    # 写入段末尾剩余数据
                    if buf:
                        await self._write_audio(buf, fade_in=need_fade)

                    print(f"Segment {idx+1}/{len(segments)} done")

                # 结尾淡出：从最后一个采样值平滑降到零，消除结尾爆音
                await self._write_fade_out()
                await self._write_silence(AUDIO_RATE * POSTWARM_MS // 1000)
                print("Playback complete")
                return

            if audio_data:
                self._last_sample = 0
                self._init_i2s()
                await self._write_silence(AUDIO_RATE * PREWARM_MS // 1000)
                await self._write_audio(audio_data, fade_in=True)
                await self._write_fade_out()
                await self._write_silence(AUDIO_RATE * POSTWARM_MS // 1000)
                print("Playback complete")
        except asyncio.CancelledError:
            print("cancel")
            raise
        finally:
            if self._spk_i2s:
                await asyncio.sleep_ms(DRAIN_MS)
            self._cleanup()

    def _init_i2s(self):
        """初始化 I2S 设备（整个播放期间只调用一次）"""
        self._spk_i2s = I2S(
            1,
            sck=Pin(SPK_BCLK), ws=Pin(SPK_LRC), sd=Pin(SPK_DIN),
            mode=I2S.TX,
            bits=16, format=I2S.MONO,
            rate=AUDIO_RATE,
            ibuf=I2S_BUF
        )
        self._playing = True

    async def _write_audio(self, data, fade_in=False):
        """写入一段音频到 I2S（含增益和淡入处理）"""
        if len(data) < 2:
            return
        if len(data) % 2:
            data = data[:-1]

        if PLAY_GAIN == 1.0 and not fade_in:
            # 快速路径：无增益无淡入，直接写原始字节
            self._spk_i2s.write(data)
            # 跟踪最后一个采样值
            if len(data) >= 2:
                self._last_sample = data[-2] | (data[-1] << 8)
                if self._last_sample >= 32768:
                    self._last_sample -= 65536
        else:
            arr = array.array('h', data)
            # 增益处理（位运算极快）
            if PLAY_GAIN == 0.125:
                for i in range(len(arr)):
                    arr[i] >>= 3
            elif PLAY_GAIN == 0.25:
                for i in range(len(arr)):
                    arr[i] >>= 2
            elif PLAY_GAIN == 0.5:
                for i in range(len(arr)):
                    arr[i] >>= 1
            elif PLAY_GAIN != 1.0:
                for i in range(len(arr)):
                    v = int(arr[i] * PLAY_GAIN)
                    arr[i] = max(-32768, min(32767, v))
            # 淡入：消除静音到音频的突变爆音
            if fade_in and FADE_IN_MS > 0:
                n = min(AUDIO_RATE * FADE_IN_MS // 1000, len(arr))
                if n > 0:
                    for i in range(n):
                        arr[i] = (arr[i] * i) // n
            self._spk_i2s.write(arr)
            # 跟踪最后一个采样值
            if len(arr) > 0:
                self._last_sample = arr[-1]

        await asyncio.sleep_ms(1)

    async def _write_fade_out(self):
        """从最后一个采样值渐变到零，消除结尾爆音"""
        if self._last_sample == 0:
            return
        n = AUDIO_RATE * FADE_OUT_MS // 1000  # 30ms = 720 samples
        arr = array.array('h', [0] * n)
        for i in range(n):
            arr[i] = (self._last_sample * (n - 1 - i)) // n
        self._spk_i2s.write(arr)
        self._last_sample = 0
        await asyncio.sleep_ms(1)

    async def _write_silence(self, num_samples):
        """写入静音（预分配零缓冲区，避免重复分配）"""
        chunk_samples = 1024
        silence = bytes(chunk_samples * 2)  # 1024 样本的零字节
        written = 0
        while written < num_samples:
            n = min(chunk_samples, num_samples - written)
            self._spk_i2s.write(silence[:n * 2])
            await asyncio.sleep_ms(1)
            written += n

    def _cleanup(self):
        """清理资源"""
        if self._spk_i2s:
            self._spk_i2s.deinit()
            self._spk_i2s = None
        self._playing = False
