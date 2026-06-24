# servo_demo.py —— PCA9685 + SG90 二自由度云台示例
# 作用：云台「居中 → 左右水平扫 → 上下俯仰扫 → 回中」，慢速平滑，跑完即停。
# 链路：ESP32 --I2C--> PCA9685(PWM 50Hz) --信号--> 两个 SG90 舵机
# 引脚（详见 hardware/引脚分配与接线.md）：
#   I2C: SDA=GPIO47, SCL=GPIO48
#   PCA9685 CH0 = 舵机①(水平/转头)   CH1 = 舵机②(俯仰/点头)
#
# ⚠️ 频率：舵机必须 50Hz。本文件用 50Hz；这和 motor_demo.py 的 1000Hz 不同，
#         因为 PCA9685 全 16 路共用一个频率。若以后舵机+电机一起跑，须统一用 50Hz。
#
# 安全：第一次跑把角度范围设窄(见 PAN/TILT 限位)，确认云台不会撞到支架/排线再放宽。
#       舵机电源走 PCA9685 的 V+(DCDC 5V)，别用 3V3 供舵机。
#
# 用法（mpremote，不写进 main.py，测试更安全）：
#   mpremote connect /dev/cu.usbserial-1130 run servo_demo.py

import time
from machine import Pin, I2C

# ========== 可调参数（标定就改这里） ==========
PAN_CH   = 0      # 水平舵机通道
TILT_CH  = 1      # 俯仰舵机通道

PAN_CENTER  = 90  # 水平回中角度
TILT_CENTER = 90  # 俯仰回中角度

# 安全限位（先窄后宽）：确认不撞结构再放大到 0~180
PAN_MIN,  PAN_MAX  = 80, 100
TILT_MIN, TILT_MAX = 80, 100

# SG90 脉宽(微秒)对应 0°~180°，转不到位/抖就微调这两个值（常见 500~2500）
SERVO_MIN_US = 500
SERVO_MAX_US = 2500

STEP_DEG = 2      # 平滑扫描每步角度，越小越柔和
STEP_DLY = 15     # 每步间隔(ms)，越大越慢
SERVO_FREQ = 50   # 舵机固定 50Hz，别改
# =============================================

# ---------- PCA9685 最简驱动（内置，无需额外上传文件） ----------
_MODE1     = 0x00
_PRESCALE  = 0xFE
_LED0_ON_L = 0x06

class PCA9685:
    def __init__(self, i2c, addr=0x40):
        self.i2c = i2c
        self.addr = addr
        self._w8(_MODE1, 0x00)
        time.sleep_ms(5)

    def _w8(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val & 0xFF]))

    def _r8(self, reg):
        return self.i2c.readfrom_mem(self.addr, reg, 1)[0]

    def set_freq(self, freq):
        prescale = int(25000000.0 / (4096 * freq) + 0.5) - 1
        old = self._r8(_MODE1)
        self._w8(_MODE1, (old & 0x7F) | 0x10)
        self._w8(_PRESCALE, prescale)
        self._w8(_MODE1, old)
        time.sleep_ms(5)
        self._w8(_MODE1, old | 0xA1)

    def set_pwm(self, ch, on, off):
        reg = _LED0_ON_L + 4 * ch
        self.i2c.writeto_mem(self.addr, reg,
                             bytes([on & 0xFF, (on >> 8) & 0xFF,
                                    off & 0xFF, (off >> 8) & 0xFF]))

    def duty(self, ch, value):
        value = 0 if value < 0 else (4095 if value > 4095 else int(value))
        if value == 0:
            self.set_pwm(ch, 0, 4096)
        elif value >= 4095:
            self.set_pwm(ch, 4096, 0)
        else:
            self.set_pwm(ch, 0, value)
# ----------------------------------------------------------------

def _angle_to_count(angle):
    # 角度(0~180) -> PCA9685 计数(0~4095)。50Hz 周期 20000us
    angle = 0 if angle < 0 else (180 if angle > 180 else angle)
    us = SERVO_MIN_US + (SERVO_MAX_US - SERVO_MIN_US) * angle / 180.0
    return int(us / 20000.0 * 4096)

def set_angle(pca, ch, angle):
    pca.duty(ch, _angle_to_count(angle))

# 记录当前角度，便于平滑扫描
_pos = {PAN_CH: PAN_CENTER, TILT_CH: TILT_CENTER}

def sweep_to(pca, ch, target):
    start = _pos.get(ch, target)
    step = STEP_DEG if target >= start else -STEP_DEG
    a = start
    while (step > 0 and a < target) or (step < 0 and a > target):
        a += step
        set_angle(pca, ch, a)
        time.sleep_ms(STEP_DLY)
    set_angle(pca, ch, target)   # 收尾对齐
    _pos[ch] = target

def relax(pca):
    # 停止给舵机脉冲（断开 PWM），舵机不再用力保持，省电、降噪
    pca.duty(PAN_CH, 0)
    pca.duty(TILT_CH, 0)

def main():
    print("=== PCA9685 + SG90 云台示例 ===")
    i2c = I2C(0, scl=Pin(48), sda=Pin(47), freq=400000)

    found = i2c.scan()
    print("I2C 扫描到地址:", [hex(a) for a in found])
    if 0x40 not in found:
        print("⚠️ 没扫到 PCA9685(0x40)。请检查：VCC->3V3、SDA->47、SCL->48、共地。")
        return

    pca = PCA9685(i2c)
    pca.set_freq(SERVO_FREQ)

    # 保险：把电机通道(CH12-15)全关，避免测云台时小车乱动
    for ch in (12, 13, 14, 15):
        pca.duty(ch, 0)

    print("回中：水平", PAN_CENTER, "俯仰", TILT_CENTER)
    set_angle(pca, PAN_CH, PAN_CENTER)
    set_angle(pca, TILT_CH, TILT_CENTER)
    _pos[PAN_CH] = PAN_CENTER
    _pos[TILT_CH] = TILT_CENTER
    time.sleep_ms(600)

    try:
        print("水平扫：右 ->", PAN_MAX)
        sweep_to(pca, PAN_CH, PAN_MAX)
        print("水平扫：左 ->", PAN_MIN)
        sweep_to(pca, PAN_CH, PAN_MIN)
        print("水平回中 ->", PAN_CENTER)
        sweep_to(pca, PAN_CH, PAN_CENTER)
        time.sleep_ms(300)

        print("俯仰扫：上 ->", TILT_MAX)
        sweep_to(pca, TILT_CH, TILT_MAX)
        print("俯仰扫：下 ->", TILT_MIN)
        sweep_to(pca, TILT_CH, TILT_MIN)
        print("俯仰回中 ->", TILT_CENTER)
        sweep_to(pca, TILT_CH, TILT_CENTER)
    finally:
        time.sleep_ms(300)
        relax(pca)
        print("完成，已松开舵机。")

main()
