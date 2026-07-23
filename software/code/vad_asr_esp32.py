# vad_asr_esp32.py —— ESP32 语音活动检测 (VAD) + 流式 ASR
# 只在检测到有人说话时才启动 ASR 识别
#
# 功能：
#   - 实时监测音频能量（VAD）
#   - 检测到语音时自动启动 ASR
#   - 静音超时后自动停止 ASR
#   - 支持打断控制
#
# 使用：
#   from vad_asr_esp32 import VoiceAssistant
#   va = VoiceAssistant()
#   va.start()  # 开始监听
#   # 检测到语音 → 自动启动 ASR → 返回识别结果

import math
from stream_asr_esp32 import StreamASR


class VoiceAssistant:
    """语音助手：VAD + 流式 ASR"""

    def __init__(
        self,
        api_key="90256dce-2269-45ab-85f1-ae1184073433",
        resource_id="volc.seedasr.sauc.duration",
        # VAD 参数
        vad_energy_threshold=500,     # 音量阈值（RMS）
        vad_speech_frames=3,          # 连续 N 帧高于阈值才算说话
        vad_silence_frames=15,        # 连续 N 帧低于阈值才算静音（约 3 秒）
        vad_frame_duration=200,       # 每帧时长（毫秒）
        # ASR 参数
        language="zh-CN"
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        self.language = language

        # VAD 参数
        self.energy_threshold = vad_energy_threshold
        self.speech_frames_threshold = vad_speech_frames
        self.silence_frames_threshold = vad_silence_frames
        self.frame_duration_ms = vad_frame_duration

        # 状态变量
        self.is_listening = False
        self.is_speaking = False
        self.speech_frames = 0
        self.silence_frames = 0

        # ASR 客户端
        self.asr = None
        self.asr_connected = False

        # 回调函数
        self.on_speech_start = None
        self.on_speech_end = None
        self.on_result = None

    def calculate_energy(self, audio_chunk):
        """
        计算音频能量（RMS）
        
        Args:
            audio_chunk: 16-bit PCM 音频数据（bytes）
        
        Returns:
            float: RMS 能量值
        """
        # 将 bytes 转为 16-bit samples
        samples = []
        for i in range(0, len(audio_chunk) - 1, 2):
            sample = int.from_bytes(audio_chunk[i:i+2], 'little', signed=True)
            samples.append(sample)

        if not samples:
            return 0

        # 计算 RMS
        sum_squares = sum(s * s for s in samples)
        rms = math.sqrt(sum_squares / len(samples))

        return rms

    def is_speech(self, audio_chunk):
        """
        检测当前帧是否包含语音
        
        Args:
            audio_chunk: 音频数据
        
        Returns:
            bool: 是否检测到语音
        """
        energy = self.calculate_energy(audio_chunk)
        return energy > self.energy_threshold

    def process_audio(self, audio_chunk):
        """
        处理一帧音频（VAD + ASR）
        
        Args:
            audio_chunk: 音频数据（PCM）
        
        Returns:
            str: 识别文本（如果有），否则 None
        """
        if not self.is_listening:
            return None

        # VAD 检测
        has_speech = self.is_speech(audio_chunk)

        # 状态机
        if has_speech:
            self.speech_frames += 1
            self.silence_frames = 0

            # 检测到说话开始
            if not self.is_speaking and self.speech_frames >= self.speech_frames_threshold:
                self.is_speaking = True
                self._start_asr()

                if self.on_speech_start:
                    self.on_speech_start()
        else:
            self.silence_frames += 1

            # 检测到静音
            if self.is_speaking and self.silence_frames >= self.silence_frames_threshold:
                self.is_speaking = False
                self._stop_asr()

                if self.on_speech_end:
                    self.on_speech_end()

        # 如果正在说话，发送音频到 ASR
        if self.is_speaking and self.asr_connected:
            self.asr.send_audio(audio_chunk)

            # 尝试接收结果
            text = self.asr.receive_result()
            if text and self.on_result:
                self.on_result(text, False)

            return text

        return None

    def _start_asr(self):
        """启动 ASR 连接"""
        if self.asr_connected:
            return

        try:
            print("[VAD] 检测到语音，启动 ASR...")

            if not self.asr:
                self.asr = StreamASR(
                    api_key=self.api_key,
                    resource_id=self.resource_id
                )

            if self.asr.connect(language=self.language):
                self.asr_connected = True
                print("[VAD] ASR 已启动")
            else:
                print("[VAD] ASR 启动失败")

        except Exception as e:
            print(f"[VAD] ASR 启动异常: {e}")

    def _stop_asr(self):
        """停止 ASR 连接"""
        if not self.asr_connected:
            return

        try:
            print("[VAD] 检测到静音，停止 ASR...")

            # 发送最后一包
            self.asr.send_last()

            # 接收最终结果
            for _ in range(5):
                text = self.asr.receive_result(timeout_ms=500)
                if text and self.on_result:
                    self.on_result(text, True)

            # 关闭连接
            self.asr.close()
            self.asr_connected = False

            print("[VAD] ASR 已停止")

        except Exception as e:
            print(f"[VAD] ASR 停止异常: {e}")
            self.asr_connected = False

    def start(self, on_speech_start=None, on_speech_end=None, on_result=None):
        """
        开始监听
        
        Args:
            on_speech_start: 检测到语音开始回调
            on_speech_end: 检测到语音结束回调
            on_result: 识别结果回调 on_result(text, is_final)
        """
        self.on_speech_start = on_speech_start
        self.on_speech_end = on_speech_end
        self.on_result = on_result

        self.is_listening = True
        self.is_speaking = False
        self.speech_frames = 0
        self.silence_frames = 0

        print("[VAD] 开始监听...")

    def stop(self):
        """停止监听"""
        self.is_listening = False

        # 停止 ASR
        if self.asr_connected:
            self._stop_asr()

        print("[VAD] 已停止监听")


# ============ 使用示例 ============
if __name__ == "__main__":
    from robot import Robot
    import time

    # 创建语音助手
    va = VoiceAssistant(
        vad_energy_threshold=500,    # 根据实际环境噪音调整
        vad_speech_frames=3,
        vad_silence_frames=15,
        language="zh-CN"
    )

    # 创建机器人（集成麦克风）
    robot = Robot()

    # 设置回调
    def on_speech_start():
        print(">>> 检测到说话开始")

    def on_speech_end():
        print(">>> 检测到说话结束")

    def on_result(text, is_final):
        status = "[最终]" if is_final else "[实时]"
        print(f"{status} {text}")

    # 开始监听
    va.start(
        on_speech_start=on_speech_start,
        on_speech_end=on_speech_end,
        on_result=on_result
    )

    # 主循环：从麦克风读取音频并处理
    print("开始监听，请说话...")
    try:
        while True:
            # 从麦克风读取 200ms 音频
            audio_chunk = robot.get_audio(0.2)

            # 处理音频（VAD + ASR）
            va.process_audio(audio_chunk)

            # 小延时
            time.sleep(0.01)

    except KeyboardInterrupt:
        print("\n停止监听")
        va.stop()
        robot.deinit()