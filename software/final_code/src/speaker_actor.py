from machine import Pin, I2C, I2S, SPI
import uasyncio as asyncio
import array

from .api.tts_api import TTSEngine
from .base_actor import Actor

# 配置常量
SPK_BCLK, SPK_LRC, SPK_DIN = 42, 41, 21 # MAX98357
AUDIO_RATE = 24000                      # Audio sample rate 24kHz (匹配 TTS 输出)
AUDIO_GAIN = 3                          # Recording gain (lower if clipping, raise if too quiet)
PLAY_GAIN = 0.5                         # Playback gain multiplier (1.0 = no boost, <1 = quieter)
FADE_IN_MS = 10                         # Fade-in duration to prevent pop sound (ms)
PREWARM_MS = 200                        # Pre-warm silence before playback (ms)
POSTWARM_MS = 300                       # Post-warm silence after playback (ms)
I2S_BUF = 12000                         # I2S 内部缓冲区字节数（越小 deinit 前等待越短）
DRAIN_MS = 300                          # deinit 前等待缓冲区排空的时间 (ms)

class SpeakerActor(Actor):
    def __init__(self):
        super().__init__()
        self.play_task = None
        self._spk_i2s = None
        self._playing = False
        self.tts_engline = TTSEngine()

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

                # ---- 预缓冲：先读完所有 TTS 数据，避免网络延迟导致断续 ----
                all_audio = bytearray()
                for chunk_data in self.tts_engline.tts(text):
                    if chunk_data:
                        all_audio.extend(chunk_data)

                if not all_audio:
                    print("No audio data")
                    return

                # 去除 WAV 头（前 44 字节是 RIFF/WAVE/fmt/data 头，不是音频）
                if len(all_audio) >= 44 and all_audio[:4] == b'RIFF':
                    all_audio = all_audio[44:]
                    print("WAV header stripped, {} bytes audio".format(len(all_audio)))

                # ---- 播放 ----
                self._init_i2s()
                await self._write_silence(AUDIO_RATE * PREWARM_MS // 1000)
                await self._write_chunk(all_audio, fade_in=True)
                await self._write_silence(AUDIO_RATE * POSTWARM_MS // 1000)
                print("Playback complete")
                return

            if audio_data:
                self._init_i2s()
                await self._write_silence(AUDIO_RATE * PREWARM_MS // 1000)
                await self._write_chunk(audio_data, fade_in=True)
                await self._write_silence(AUDIO_RATE * POSTWARM_MS // 1000)
                print("Playback complete")
        except asyncio.CancelledError:
            print("cancel")
            raise
        finally:
            # 等待 I2S 缓冲区排空，否则 deinit 会丢弃未播放的音频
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

    async def _write_chunk(self, audio_data, fade_in=False):
        """写入一段音频数据到 I2S"""
        if not isinstance(audio_data, array.array):
            audio_data = array.array('h', audio_data)

        # 应用增益（PLAY_GAIN=1 时跳过以节省 CPU）
        if PLAY_GAIN != 1:
            self._apply_gain(audio_data)

        # 淡入：消除静音到音频的突变爆音
        if fade_in and FADE_IN_MS > 0:
            fade_samples = min(AUDIO_RATE * FADE_IN_MS // 1000, len(audio_data))
            if fade_samples > 0:
                for i in range(fade_samples):
                    audio_data[i] = int(audio_data[i] * i / fade_samples)

        chunk_samples = 1024  # 约42ms @ 24kHz，减少上下文切换次数
        for i in range(0, len(audio_data), chunk_samples):
            self._spk_i2s.write(audio_data[i:i + chunk_samples])
            await asyncio.sleep_ms(1)

    async def _write_silence(self, num_samples):
        """异步写入静音"""
        silence = array.array('h', [0] * num_samples)
        chunk = 1024
        for i in range(0, len(silence), chunk):
            self._spk_i2s.write(silence[i:i + chunk])
            await asyncio.sleep_ms(1)

    def _apply_gain(self, audio_data):
        """应用播放增益"""
        for i in range(len(audio_data)):
            v = int(audio_data[i] * PLAY_GAIN)
            audio_data[i] = max(-32768, min(32767, v))

    def _cleanup(self):
        """清理资源"""
        if self._spk_i2s:
            self._spk_i2s.deinit()
            self._spk_i2s = None
        self._playing = False
