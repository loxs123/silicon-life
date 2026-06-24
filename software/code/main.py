# main.py —— ESP32-S3-CAM 最简自检
# 作用：板载 RGB 灯(GPIO48 WS2812)循环变色 + 每 0.5 秒打印心跳
# 安全：只用板载 RGB，不驱动电机/舵机/屏，USB 供电下即可跑
# 注意：RGB 灯电源取自 USB_5V，所以只有插着 USB 时才会亮；
#       只用电池供电时灯不亮属正常，但心跳打印照常。

import time
from machine import Pin

# 板载 WS2812 RGB 灯在 GPIO48
HAS_RGB = False
try:
    import neopixel
    np = neopixel.NeoPixel(Pin(48), 1)
    HAS_RGB = True
except Exception as e:
    print("neopixel 不可用（不影响心跳）:", e)

# 低亮度配色，避免太刺眼/省电
colors = [
    (30, 0, 0),   # 红
    (0, 30, 0),   # 绿
    (0, 0, 30),   # 蓝
    (30, 30, 0),  # 黄
    (0, 30, 30),  # 青
    (30, 0, 30),  # 紫
]

print("=== ESP32-S3 自检启动 ===")
print("固件正常、代码在跑。按 Ctrl-C 可停。")

i = 0
while True:
    c = colors[i % len(colors)]
    if HAS_RGB:
        np[0] = c
        np.write()
    print("心跳", i, "  颜色:", c if HAS_RGB else "（无RGB）")
    i += 1
    time.sleep(0.5)
