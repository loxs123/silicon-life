# motor_demo.py —— PCA9685 + DRV8833 电机示例
# 作用：让小车「前进约 5cm → 停 → 后退约 5cm → 停」，跑完即停，回到起点附近。
# 链路：ESP32 --I2C--> PCA9685(PWM) --信号--> DRV8833(功率) --> 两个直流电机
# 引脚（详见 hardware/引脚分配与接线.md）：
#   I2C: SDA=GPIO47, SCL=GPIO48
#   PCA9685 通道 -> DRV8833:  CH12=AIN1  CH13=AIN2 (左电机)   CH14=BIN1  CH15=BIN2 (右电机)
#
# 安全：第一次跑请把小车架空（轮子悬空）或放在桌面中央留出空间，避免冲下桌。
#       供电用电池/DCDC 5V；只插 USB 时电机电源(VM/V+)未必有 5V，电机可能不转。
#
# 用法（mpremote，不写进 main.py，测试更安全）：
#   mpremote connect /dev/cu.usbserial-1130 run motor_demo.py
# 详细见同目录《电机前进后退_示例说明.md》。

import time
from machine import Pin, I2C

# ========== 可调参数（标定就改这里） ==========
SPEED_PCT  = 30     # 电机速度 0~100（%）。太小可能转不动，先 70 起步
STEP_MS    = 300    # 前进/后退一“步”的驱动时间(ms)。这是约 5cm 的关键，按实测标定
PAUSE_MS   = 800    # 前进后、后退前的停顿(ms)
PWM_FREQ   = 1000   # 电机 PWM 频率(Hz)。⚠️ 若 CH0/CH1 同时插了舵机，必须改成 50！
                    #   PCA9685 全 16 路只能用同一个频率：50Hz 适合舵机，会让电机有轻微嗡声。

# 某个轮子转反了，就把对应这项改成 True（标定时调）
INVERT_LEFT  = True
INVERT_RIGHT = False
# =============================================

# DRV8833 接到 PCA9685 的通道
A_IN1, A_IN2 = 12, 13   # 左电机
B_IN1, B_IN2 = 14, 15   # 右电机

# ---------- PCA9685 最简驱动（内置，无需额外上传文件） ----------
_MODE1     = 0x00
_PRESCALE  = 0xFE
_LED0_ON_L = 0x06

class PCA9685:
    def __init__(self, i2c, addr=0x40):
        self.i2c = i2c
        self.addr = addr
        self._w8(_MODE1, 0x00)          # 复位
        time.sleep_ms(5)

    def _w8(self, reg, val):
        self.i2c.writeto_mem(self.addr, reg, bytes([val & 0xFF]))

    def _r8(self, reg):
        return self.i2c.readfrom_mem(self.addr, reg, 1)[0]

    def set_freq(self, freq):
        prescale = int(25000000.0 / (4096 * freq) + 0.5) - 1
        old = self._r8(_MODE1)
        self._w8(_MODE1, (old & 0x7F) | 0x10)   # 进入 sleep 才能改 prescale
        self._w8(_PRESCALE, prescale)
        self._w8(_MODE1, old)
        time.sleep_ms(5)
        self._w8(_MODE1, old | 0xA1)            # restart + 自动地址递增

    def set_pwm(self, ch, on, off):
        reg = _LED0_ON_L + 4 * ch
        self.i2c.writeto_mem(self.addr, reg,
                             bytes([on & 0xFF, (on >> 8) & 0xFF,
                                    off & 0xFF, (off >> 8) & 0xFF]))

    def duty(self, ch, value):
        # value: 0~4095
        value = 0 if value < 0 else (4095 if value > 4095 else int(value))
        if value == 0:
            self.set_pwm(ch, 0, 4096)       # 全关
        elif value >= 4095:
            self.set_pwm(ch, 4096, 0)       # 全开
        else:
            self.set_pwm(ch, 0, value)
# ----------------------------------------------------------------

def _pct_to_duty(pct):
    return int(max(0, min(100, pct)) / 100 * 4095)

def _motor(pca, in1, in2, speed):
    # speed: -100..100，正=正转 负=反转 0=滑行
    d = _pct_to_duty(abs(speed))
    if speed > 0:
        pca.duty(in1, d); pca.duty(in2, 0)
    elif speed < 0:
        pca.duty(in1, 0); pca.duty(in2, d)
    else:
        pca.duty(in1, 0); pca.duty(in2, 0)

def drive(pca, left, right):
    l = -left  if INVERT_LEFT  else left
    r = -right if INVERT_RIGHT else right
    _motor(pca, A_IN1, A_IN2, l)
    _motor(pca, B_IN1, B_IN2, r)

def brake(pca):
    # 两个输入同时拉高 = 刹车（比滑行停得更准）
    for ch in (A_IN1, A_IN2, B_IN1, B_IN2):
        pca.duty(ch, 4095)
    time.sleep_ms(120)
    for ch in (A_IN1, A_IN2, B_IN1, B_IN2):
        pca.duty(ch, 0)     # 松开，省电

def main():
    print("=== PCA9685 + DRV8833 电机示例 ===")
    i2c = I2C(0, scl=Pin(48), sda=Pin(47), freq=400000)

    found = i2c.scan()
    print("I2C 扫描到地址:", [hex(a) for a in found])
    if 0x40 not in found:
        print("⚠️ 没扫到 PCA9685(0x40)。请检查：VCC->3V3、SDA->47、SCL->48、共地。")
        return

    pca = PCA9685(i2c)
    pca.set_freq(PWM_FREQ)
    print("PCA9685 就绪，PWM 频率 =", PWM_FREQ, "Hz，速度 =", SPEED_PCT, "%")

    # 起步倒计时，给你时间把车摆正/准备接住
    for n in (3, 2, 1):
        print("即将运动…", n)
        time.sleep(1)

    try:
        print("→ 前进约 5cm")
        drive(pca, SPEED_PCT, SPEED_PCT)
        time.sleep_ms(STEP_MS)
        brake(pca)

        time.sleep_ms(PAUSE_MS)

        print("← 后退约 5cm")
        drive(pca, -SPEED_PCT, -SPEED_PCT)
        time.sleep_ms(STEP_MS)
        brake(pca)
    finally:
        # 无论是否被 Ctrl-C 打断，都确保停机
        drive(pca, 0, 0)
        print("完成，已停机。")

main()
