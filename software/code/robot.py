# robot.py —— Unified robot control class
# Integrates camera, microphone, speaker, motors, gimbal servos, provides high-level API
#
# Hardware configuration (see hardware/引脚分配与接线.md):
#   Camera OV3660:   D0-7=11/9/8/10/12/18/17/16  XCLK=15 PCLK=13 VSYNC=6 HREF=7
#                   SDA=4 SCL=5
#   Microphone INMP441:  SCK=14  WS=1  SD=2  (I2S RX)
#   Speaker MAX98357:    BCLK=42  LRC=41  DIN=21  (I2S TX)
#   PCA9685(I2C):        SDA=47  SCL=48  (PWM controller)
#   Left motor(DRV8833): PCA CH12=AIN1  CH13=AIN2
#   Right motor(DRV8833): PCA CH14=BIN1  CH15=BIN2
#   Gimbal horizontal servo:  PCA CH0
#   Gimbal tilt servo:        PCA CH1
#
# Notes:
#   - PCA9685 all 16 channels share one frequency. Servos must be 50Hz, motors will hum slightly at 50Hz but acceptable.
#   - I2S resource management: mic I2S for recording, speaker I2S for playback.
#   - Audio format: mic 24-bit (read as 32-bit), speaker needs 16-bit, conversion required.

from machine import Pin, I2C, I2S, SPI
from camera import Camera, PixelFormat, FrameSize
import jpeg
import array
import time
import os
import sdcard

# ========== 硬件引脚配置 ==========
CAM_PINS = dict(
    data_pins=[11, 9, 8, 10, 12, 18, 17, 16],
    vsync_pin=6, href_pin=7, sda_pin=4, scl_pin=5,
    pclk_pin=13, xclk_pin=15, xclk_freq=20_000_000,
    powerdown_pin=-1, reset_pin=-1,
)

MIC_SCK, MIC_WS, MIC_SD = 14, 1, 2      # INMP441
SPK_BCLK, SPK_LRC, SPK_DIN = 42, 41, 21 # MAX98357

PCA_SDA, PCA_SCL = 47, 48               # PCA9685 I2C
PCA_ADDR = 0x40

MOTOR_L_IN1, MOTOR_L_IN2 = 12, 13       # 左电机
MOTOR_R_IN1, MOTOR_R_IN2 = 14, 15       # 右电机

SERVO_PAN_CH = 0                        # 水平舵机通道
SERVO_TILT_CH = 1                       # 俯仰舵机通道

SD_SCK, SD_MOSI, SD_MISO = 39, 38, 40   # SD 卡 SPI 引脚
SD_CS = 45                              # SD 卡片选
SD_MOUNT = "/sd"                        # SD 卡挂载路径

# ========== 参数配置 ==========
CAM_W, CAM_H = 320, 240                 # QVGA
JPEG_QUALITY = 85

AUDIO_RATE = 16000                      # Audio sample rate 16kHz
AUDIO_GAIN = 3                          # Recording gain (lower if clipping, raise if too quiet)
PLAY_GAIN = 3                           # Playback gain multiplier (1.0 = no boost)
FADE_MS = 400                           # Fade in/out duration (ms) - 0 = no fade
PREWARM_MS = 600                         # Pre-warm silence before playback (ms)
POSTWARM_MS = 1000                        # Post-warm silence after playback (ms)

PWM_FREQ = 50                           # PCA9685 频率（舵机必须 50Hz）
MOTOR_SPEED = 30                        # 电机速度 0~100%
MOTOR_STEP_MS = 300                     # 前进/后退 5cm 对应的毫秒数（需标定）

SERVO_MIN_US = 500                      # SG90 脉宽范围
SERVO_MAX_US = 2500
TILT_UP_ANGLE = 100                     # 抬头角度（根据限位调整）
TILT_DOWN_ANGLE = 80                    # 低头角度
TILT_CENTER = 90                        # 云台居中角度

# 某个轮子转反了就改成 True
INVERT_LEFT = True
INVERT_RIGHT = False


# ========== PCA9685 驱动类 ==========
_MODE1 = 0x00
_PRESCALE = 0xFE
_LED0_ON_L = 0x06

class PCA9685:
    """PCA9685 16通道 PWM 控制器"""
    def __init__(self, i2c, addr=PCA_ADDR):
        self.i2c = i2c
        self.addr = addr
        self._w8(_MODE1, 0x00)  # 复位
        time.sleep_ms(5)

    def _w8(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val & 0xFF]))

    def _r8(self, reg):
        return self.i2c.readfrom_mem(self.addr, reg, 1)[0]

    def set_freq(self, freq):
        prescale = int(25000000.0 / (4096 * freq) + 0.5) - 1
        old = self._r8(_MODE1)
        self._w8(_MODE1, (old & 0x7F) | 0x10)  # sleep 模式
        self._w8(_PRESCALE, prescale)
        self._w8(_MODE1, old)
        time.sleep_ms(5)
        self._w8(_MODE1, old | 0xA1)  # restart + 自动地址递增

    def set_pwm(self, ch, on, off):
        reg = _LED0_ON_L + 4 * ch
        self.i2c.writeto_mem(self.addr, reg,
                             bytes([on & 0xFF, (on >> 8) & 0xFF,
                                    off & 0xFF, (off >> 8) & 0xFF]))

    def duty(self, ch, value):
        """设置通道占空比 (0~4095)"""
        value = 0 if value < 0 else (4095 if value > 4095 else int(value))
        if value == 0:
            self.set_pwm(ch, 0, 4096)  # 全关
        elif value >= 4095:
            self.set_pwm(ch, 4096, 0)  # 全开
        else:
            self.set_pwm(ch, 0, value)


# ========== Robot 主类 ==========
class Robot:
    """
    统一机器人控制类，整合所有硬件功能：
    - 摄像头：拍照、获取图像
    - 麦克风：录音
    - 喇叭：播放音频
    - 电机：前进、后退、转向
    - 云台：抬头、低头
    - SD卡：文件存储和读取
    """

    def __init__(self):
        """初始化所有硬件"""
        self._camera = None
        self._pca = None
        self._mic_i2s = None
        self._spk_i2s = None
        self._audio_buffer = None
        self._playing = False
        self._current_tilt = TILT_CENTER
        self._sd_mounted = False
        self._sd_spi = None
        self._sd_card = None

        # 初始化 PCA9685
        self._init_pca()

    def _init_pca(self):
        """初始化 PCA9685 PWM 控制器"""
        i2c = I2C(0, scl=Pin(PCA_SCL), sda=Pin(PCA_SDA), freq=400000)
        found = i2c.scan()
        if PCA_ADDR not in found:
            raise RuntimeError("PCA9685 未找到 (地址 0x40)")

        self._pca = PCA9685(i2c)
        self._pca.set_freq(PWM_FREQ)

        # 初始状态：电机停止，云台居中
        self._stop_motors()
        self._set_servo_angle(SERVO_TILT_CH, TILT_CENTER)

    # ---------- 摄像头功能 ----------
    def _init_camera(self):
        """初始化摄像头（延迟加载）"""
        if self._camera is None:
            self._camera = Camera(
                pixel_format=PixelFormat.RGB565,
                frame_size=FrameSize.QVGA,
                **CAM_PINS
            )
            # 让自动曝光稳定
            for _ in range(5):
                self._camera.capture()
                time.sleep_ms(50)

    def get_image(self):
        """
        获取当前摄像头图像
        返回：RGB565 格式的图像数据 (bytes/memoryview)

        用法：
            img = robot.get_image()
            # 若需要 JPEG，调用 robot.encode_jpeg(img)
        """
        self._init_camera()
        return self._camera.capture()

    def encode_jpeg(self, rgb565_data):
        """
        将 RGB565 图像编码为 JPEG
        参数：rgb565_data - 摄像头返回的图像数据
        返回：JPEG 格式的 bytes
        """
        enc = jpeg.Encoder(
            width=CAM_W, height=CAM_H,
            pixel_format="RGB565_BE",
            quality=JPEG_QUALITY
        )
        return enc.encode(rgb565_data)

    def capture_photo(self, filepath="/sd/photo.jpg"):
        """
        拍照并保存到文件（需要先挂载 SD 卡）
        参数：filepath - 保存路径
        """
        img = self.get_image()
        jpg = self.encode_jpeg(img)
        with open(filepath, "wb") as f:
            f.write(jpg)
        print("Photo saved:", filepath)

    def deinit_camera(self):
        """释放摄像头资源"""
        if self._camera is not None:
            self._camera.deinit()
            self._camera = None

    # ---------- Audio functions ----------
    def _to_pcm16(self, raw):
        """Convert 32-bit recording to 16-bit PCM"""
        n = len(raw) // 4
        src = array.array('i', raw)
        out = array.array('h', bytearray(n * 2))

        # Calculate DC offset
        s = 0
        for i in range(n):
            s += src[i] >> 16
        dc = s // n

        # Remove DC + apply gain + soft limit
        for i in range(n):
            v = ((src[i] >> 16) - dc) * AUDIO_GAIN
            v = max(-32768, min(32767, v))
            out[i] = v

        # Apply fade in/out
        fade = min(AUDIO_RATE * FADE_MS // 1000, n // 2)
        for i in range(fade):
            out[i] = out[i] * i // fade
            out[n - 1 - i] = out[n - 1 - i] * i // fade

        return out
    
    def _apply_fade(self, data):
        """Apply fade in/out to audio data for playback"""
        n = len(data)
        fade_samples = min(AUDIO_RATE * FADE_MS // 1000, n // 2)
        
        # Fade in
        for i in range(fade_samples):
            data[i] = int(data[i] * i / fade_samples)
        
        # Fade out
        for i in range(fade_samples):
            data[n - 1 - i] = int(data[n - 1 - i] * i / fade_samples)
        
        return data

    def get_audio(self, seconds=10):
        """
        Record audio from microphone
        Args: seconds - Recording duration (default 10)
        Returns: 16-bit PCM audio data (array.array)
        
        Usage:
            audio = robot.get_audio(10)  # Record 10 seconds
            robot.play_audio(audio)      # Playback
        """
        print(f"Recording for {seconds} seconds...")

        # Initialize microphone I2S
        self._mic_i2s = I2S(
            0,
            sck=Pin(MIC_SCK), ws=Pin(MIC_WS), sd=Pin(MIC_SD),
            mode=I2S.RX,
            bits=32, format=I2S.MONO,
            rate=AUDIO_RATE,
            ibuf=20000
        )

        # 录音缓冲区（32-bit * 采样率 * 秒数）
        raw_size = AUDIO_RATE * 4 * seconds
        raw = bytearray(raw_size)
        mv = memoryview(raw)
        idx = 0

        while idx < len(raw):
            idx += self._mic_i2s.readinto(mv[idx:idx + 4096])

        self._mic_i2s.deinit()
        self._mic_i2s = None

        print("Recording done, converting...")
        pcm = self._to_pcm16(raw)
        print(f"Audio data: {len(pcm)} samples ({len(pcm) * 2} bytes)")

        return pcm

    def play_audio(self, audio_data):
        """
        Play audio with fade and pre-warm to avoid pop sound
        Args: audio_data - 16-bit PCM data (array.array or bytes)
        
        Usage:
            audio = robot.get_audio(5)
            robot.play_audio(audio)
        """
        self._playing = True
        print("Starting audio playback...")
        
        # Initialize speaker I2S
        self._spk_i2s = I2S(
            1,
            sck=Pin(SPK_BCLK), ws=Pin(SPK_LRC), sd=Pin(SPK_DIN),
            mode=I2S.TX,
            bits=16, format=I2S.MONO,
            rate=AUDIO_RATE,
            ibuf=40000
        )
        
        # Pre-warm: send silence to let DAC stabilize
        silence = array.array('h', [0] * (AUDIO_RATE * PREWARM_MS // 1000))
        self._spk_i2s.write(silence)
        
        # Convert to array and apply playback gain + fade in/out
        if not isinstance(audio_data, array.array):
            audio_data = array.array('h', audio_data)
        
        # Apply playback gain (soft limit to prevent clipping)
        n = len(audio_data)
        for i in range(n):
            v = int(audio_data[i] * PLAY_GAIN)
            audio_data[i] = max(-32768, min(32767, v))
        
        # Apply fade in/out
        audio_data = self._apply_fade(audio_data)
        
        # Play audio
        self._spk_i2s.write(audio_data)
        
        # Post-warm: send silence to avoid sudden cutoff
        post_silence = array.array('h', [0] * (AUDIO_RATE * POSTWARM_MS // 1000))
        self._spk_i2s.write(post_silence)
        
        self._spk_i2s.deinit()
        self._spk_i2s = None
        self._playing = False
        print("Playback complete")

    def stop_audio(self):
        """Stop audio playback"""
        if self._playing and self._spk_i2s is not None:
            self._spk_i2s.deinit()
            self._spk_i2s = None
            self._playing = False
            print("Audio stopped")

    # ---------- 电机功能 ----------
    def _motor(self, in1, in2, speed):
        """控制单个电机"""
        d = int(abs(speed) / 100.0 * 4095)
        if speed > 0:
            self._pca.duty(in1, d)
            self._pca.duty(in2, 0)
        elif speed < 0:
            self._pca.duty(in1, 0)
            self._pca.duty(in2, d)
        else:
            self._pca.duty(in1, 0)
            self._pca.duty(in2, 0)

    def _drive(self, left_speed, right_speed):
        """驱动两个电机"""
        l = -left_speed if INVERT_LEFT else left_speed
        r = -right_speed if INVERT_RIGHT else right_speed
        self._motor(MOTOR_L_IN1, MOTOR_L_IN2, l)
        self._motor(MOTOR_R_IN1, MOTOR_R_IN2, r)

    def _brake(self):
        """刹车"""
        for ch in (MOTOR_L_IN1, MOTOR_L_IN2, MOTOR_R_IN1, MOTOR_R_IN2):
            self._pca.duty(ch, 4095)
        time.sleep_ms(120)
        self._stop_motors()

    def _stop_motors(self):
        """停止电机"""
        for ch in (MOTOR_L_IN1, MOTOR_L_IN2, MOTOR_R_IN1, MOTOR_R_IN2):
            self._pca.duty(ch, 0)

    def move_forward(self, distance_cm=5):
        """
        向前走指定距离
        参数：distance_cm - 距离（厘米），默认 5cm

        注意：实际距离需要通过 MOTOR_STEP_MS 标定
        """
        print(f"Moving forward {distance_cm} cm")
        ms = int(MOTOR_STEP_MS * distance_cm / 5.0)
        self._drive(MOTOR_SPEED, MOTOR_SPEED)
        time.sleep_ms(ms)
        self._brake()
        print("Forward complete")

    def move_backward(self, distance_cm=5):
        """
        向后走指定距离
        参数：distance_cm - 距离（厘米），默认 5cm
        """
        print(f"Moving backward {distance_cm} cm")
        ms = int(MOTOR_STEP_MS * distance_cm / 5.0)
        self._drive(-MOTOR_SPEED, -MOTOR_SPEED)
        time.sleep_ms(ms)
        self._brake()
        print("Backward complete")

    def turn_left(self, duration_ms=500):
        """
        向左转（原地旋转）
        参数：duration_ms - 转向持续时间（毫秒）

        注意：转的角度与持续时间成正比，需要标定
        """
        print("Turning left")
        self._drive(-MOTOR_SPEED, MOTOR_SPEED)  # 左轮后退，右轮前进
        time.sleep_ms(duration_ms)
        self._brake()
        print("Left turn complete")

    def turn_right(self, duration_ms=500):
        """
        向右转（原地旋转）
        参数：duration_ms - 转向持续时间（毫秒）
        """
        print("Turning right")
        self._drive(MOTOR_SPEED, -MOTOR_SPEED)  # 左轮前进，右轮后退
        time.sleep_ms(duration_ms)
        self._brake()
        print("Right turn complete")

    # ---------- 云台功能 ----------
    def _angle_to_count(self, angle):
        """角度转 PCA9685 计数"""
        angle = max(0, min(180, angle))
        us = SERVO_MIN_US + (SERVO_MAX_US - SERVO_MIN_US) * angle / 180.0
        return int(us / 20000.0 * 4096)  # 50Hz 周期 20000us

    def _set_servo_angle(self, ch, angle):
        """设置舵机角度"""
        self._pca.duty(ch, self._angle_to_count(angle))

    def tilt_up(self):
        """抬头（云台向上）"""
        print("Tilting up")
        self._set_servo_angle(SERVO_TILT_CH, TILT_UP_ANGLE)
        self._current_tilt = TILT_UP_ANGLE
        time.sleep_ms(300)

    def tilt_down(self):
        """低头（云台向下）"""
        print("Tilting down")
        self._set_servo_angle(SERVO_TILT_CH, TILT_DOWN_ANGLE)
        self._current_tilt = TILT_DOWN_ANGLE
        time.sleep_ms(300)

    def tilt_center(self):
        """云台居中"""
        self._set_servo_angle(SERVO_TILT_CH, TILT_CENTER)
        self._current_tilt = TILT_CENTER
        time.sleep_ms(300)

    # ---------- SD 卡功能 ----------
    def mount_sd(self):
        """
        挂载 SD 卡
        返回：True 表示成功，False 表示失败

        用法：
            robot.mount_sd()
            robot.save_file("test.txt", "Hello World")
        """
        if self._sd_mounted:
            print("SD card already mounted")
            return True

        print("Mounting SD card...")

        try:
            # 使用硬件 SPI(1)
            self._sd_spi = SPI(1, baudrate=400000, polarity=0, phase=0,
                              sck=Pin(SD_SCK), mosi=Pin(SD_MOSI), miso=Pin(SD_MISO))
            self._sd_card = sdcard.SDCard(self._sd_spi, Pin(SD_CS, Pin.OUT))
            os.mount(self._sd_card, SD_MOUNT)
            self._sd_mounted = True

            # 显示容量信息
            s = os.statvfs(SD_MOUNT)
            total_mb = s[0] * s[2] / 1048576
            free_mb = s[0] * s[3] / 1048576
            print(f"SD card mounted -> {SD_MOUNT}")
            print(f"Total: {total_mb:.1f} MB")
            print(f"Free: {free_mb:.1f} MB")

            return True

        except Exception as e:
            print(f"SD card mount failed: {e}")
            self._sd_mounted = False
            return False

    def unmount_sd(self):
        """卸载 SD 卡"""
        if not self._sd_mounted:
            return

        try:
            os.umount(SD_MOUNT)
            self._sd_mounted = False
            self._sd_card = None
            self._sd_spi.deinit()
            self._sd_spi = None
            print("SD card unmounted")
        except Exception as e:
            print(f"Unmount failed: {e}")

    def is_sd_mounted(self):
        """检查 SD 卡是否已挂载"""
        return self._sd_mounted

    def save_file(self, filepath, data):
        """
        保存文件到 SD 卡
        参数：
            filepath - 文件路径（相对路径或绝对路径）
            data - 要保存的数据（字符串或 bytes）

        返回：True 表示成功，False 表示失败

        用法：
            robot.save_file("test.txt", "Hello World")
            robot.save_file("photo.jpg", jpeg_data)  # 保存二进制数据
            robot.save_file("/sd/data/audio.pcm", audio_data)
        """
        # 确保路径是绝对路径
        if not filepath.startswith("/"):
            filepath = SD_MOUNT + "/" + filepath
        elif not filepath.startswith(SD_MOUNT):
            print(f"Warning: File path not on SD card ({SD_MOUNT})")

        try:
            mode = "wb" if isinstance(data, (bytes, bytearray, array.array)) else "w"
            with open(filepath, mode) as f:
                f.write(data)
            print(f"File saved: {filepath} ({len(data)} bytes)")
            return True
        except Exception as e:
            print(f"Save failed: {e}")
            return False

    def load_file(self, filepath):
        """
        从 SD 卡读取文件
        参数：filepath - 文件路径（相对路径或绝对路径）

        返回：文件内容 (bytes 或 str)，失败返回 None

        用法：
            data = robot.load_file("test.txt")  # 返回字符串
            audio = robot.load_file("/sd/audio.pcm")  # 返回 bytes
        """
        # 确保路径是绝对路径
        if not filepath.startswith("/"):
            filepath = SD_MOUNT + "/" + filepath

        try:
            with open(filepath, "rb") as f:
                data = f.read()
            print(f"File loaded: {filepath} ({len(data)} bytes)")
            return data
        except Exception as e:
            print(f"Load failed: {e}")
            return None

    def list_files(self, directory=None):
        """
        列出 SD 卡目录下的文件
        参数：directory - 目录路径（默认为 SD 卡根目录）

        返回：文件列表 (list)

        用法：
            files = robot.list_files()  # 列出根目录
            files = robot.list_files("photos")  # 列出 photos 目录
        """
        if directory is None:
            directory = SD_MOUNT
        elif not directory.startswith("/"):
            directory = SD_MOUNT + "/" + directory

        try:
            files = os.listdir(directory)
            print(f"Directory {directory} contents:")
            for f in files:
                print(f"  {f}")
            return files
        except Exception as e:
            print(f"List directory failed: {e}")
            return []

    def delete_file(self, filepath):
        """
        删除 SD 卡上的文件
        参数：filepath - 文件路径（相对路径或绝对路径）

        返回：True 表示成功，False 表示失败
        """
        # 确保路径是绝对路径
        if not filepath.startswith("/"):
            filepath = SD_MOUNT + "/" + filepath

        try:
            os.remove(filepath)
            print(f"File deleted: {filepath}")
            return True
        except Exception as e:
            print(f"Delete failed: {e}")
            return False

    def get_sd_info(self):
        """
        获取 SD 卡容量信息
        返回：字典 {'total_mb': xxx, 'free_mb': xxx, 'used_mb': xxx}
        """
        if not self._sd_mounted:
            print("SD card not mounted")
            return None

        try:
            s = os.statvfs(SD_MOUNT)
            total_mb = s[0] * s[2] / 1048576
            free_mb = s[0] * s[3] / 1048576
            used_mb = total_mb - free_mb
            return {
                'total_mb': total_mb,
                'free_mb': free_mb,
                'used_mb': used_mb
            }
        except Exception as e:
            print(f"Get capacity failed: {e}")
            return None

    # ---------- 完整功能：拍照保存 / 音频保存 ----------
    def capture_and_save(self, filename="photo.jpg"):
        """
        拍照并保存到 SD 卡（一步完成）
        参数：filename - 文件名（默认 photo.jpg）

        用法：
            robot.mount_sd()
            robot.capture_and_save("my_photo.jpg")
        """
        if not self._sd_mounted:
            print("Mount SD card first: robot.mount_sd()")
            return False

        filepath = SD_MOUNT + "/" + filename
        img = self.get_image()
        jpg = self.encode_jpeg(img)
        return self.save_file(filepath, jpg)

    def record_and_save(self, seconds=5, filename="audio.pcm"):
        """
        录音并保存到 SD 卡（一步完成）
        参数：
            seconds - 录音时长（秒）
            filename - 文件名（默认 audio.pcm）

        用法：
            robot.mount_sd()
            robot.record_and_save(10, "my_audio.pcm")
        """
        if not self._sd_mounted:
            print("Mount SD card first: robot.mount_sd()")
            return False

        audio = self.get_audio(seconds)
        filepath = SD_MOUNT + "/" + filename
        return self.save_file(filepath, audio)

    def load_and_play(self, filename="audio.pcm"):
        """
        从 SD 卡加载音频并播放（一步完成）
        参数：filename - 文件名

        用法：
            robot.load_and_play("audio.pcm")
        """
        filepath = SD_MOUNT + "/" + filename
        audio = self.load_file(filepath)

        if audio is not None:
            self.play_audio(audio)
            return True
        return False

    # ---------- 资源管理 ----------
    def deinit(self):
        """释放所有硬件资源"""
        self.deinit_camera()
        self.stop_audio()
        self._stop_motors()
        self._pca.duty(SERVO_TILT_CH, 0)  # 松开舵机
        self.unmount_sd()
        print("Robot resources released")


# ========== 使用示例 ==========
if __name__ == "__main__":
    print("=== Robot class test ===")

    robot = Robot()

    try:
        # 测试 SD 卡
        print("\n--- SD card test ---")
        if robot.mount_sd():
            robot.list_files()

            # 测试文件保存和读取
            robot.save_file("test.txt", "Hello from Robot!")
            content = robot.load_file("test.txt")
            print("Content:", content)

            # 测试容量信息
            info = robot.get_sd_info()
            if info:
                print(f"Capacity: Total {info['total_mb']:.1f}MB / Used {info['used_mb']:.1f}MB / Free {info['free_mb']:.1f}MB")

            # 删除测试文件
            robot.delete_file("test.txt")

        # 测试电机
        print("\n--- Motor test ---")
        robot.move_forward(5)
        time.sleep(1)
        robot.move_backward(5)
        time.sleep(1)
        robot.turn_left(500)
        time.sleep(1)
        robot.turn_right(500)

        # 测试云台
        print("\n--- Gimbal test ---")
        robot.tilt_up()
        time.sleep(1)
        robot.tilt_down()
        time.sleep(1)
        robot.tilt_center()

        # 测试摄像头和拍照保存（需要 SD 卡）
        print("\n--- Camera test ---")
        if robot.is_sd_mounted():
            robot.capture_and_save("test_photo.jpg")

        # 测试音频录音保存（需要 SD 卡）
        print("\n--- Audio test ---")
        if robot.is_sd_mounted():
            robot.record_and_save(3, "test_audio.pcm")
            time.sleep(1)
            robot.load_and_play("test_audio.pcm")

    finally:
        robot.deinit()
        print("Test complete")