# sd_demo.py —— 外接 SPI SD 卡模块测试（SoftSPI + sdcard.py）
# 作用：挂载 SD 卡 → 打印总容量/可用空间 → 写一个 hello.py(内容 print('hello world')) → 读回验证。
#
# ⚠️ 为什么用 SoftSPI 而不是硬件 SPI：
#   这版固件硬件 SPI 主机有坑（屏那边 SPI(2) 一建就复位），SoftSPI 位翻转独立一条总线，最稳，
#   也不跟屏的 SPI(1) 抢。慢一点但读写文件足够。
#
# 接线（外接 SD 模块，详见 hardware/引脚分配与接线.md）：
#   SCK=GPIO39  MOSI/DI=GPIO38  MISO/DO=GPIO40  CS=GPIO45  VCC=3V3或5V(看模块)  GND=GND
#   ⚠️ 板载 TF 槽里的卡要拔掉（别和外接模块抢 39/38/40）。
#
# 依赖：同目录的 sdcard.py 需先上传到板子。
#
# 用法：
#   mpremote connect /dev/cu.usbmodemXXXX cp sdcard.py :
#   mpremote connect /dev/cu.usbmodemXXXX run sd_demo.py

import os
import sdcard
from machine import SoftSPI, Pin

# ========== 可调参数 ==========
SCK, MOSI, MISO = 39, 38, 40
CS              = 45
SPI_HZ          = 1_000_000   # SoftSPI 速率，挂不上可降到 400_000
MOUNT           = "/sd"
# =============================

def main():
    print("=== 外接 SD 卡测试（SoftSPI）===")

    spi = SoftSPI(baudrate=SPI_HZ, polarity=0, phase=0,
                  sck=Pin(SCK), mosi=Pin(MOSI), miso=Pin(MISO))
    sd = sdcard.SDCard(spi, Pin(CS, Pin.OUT))
    os.mount(sd, MOUNT)
    print("挂载成功 ->", MOUNT)

    # 容量
    s = os.statvfs(MOUNT)
    total_mb = s[0] * s[2] / 1048576
    free_mb  = s[0] * s[3] / 1048576
    print("总容量: %.1f MB" % total_mb)
    print("可用:   %.1f MB" % free_mb)

    # 写 hello.py
    path = MOUNT + "/hello.py"
    with open(path, "w") as f:
        f.write("print('hello world')\n")
    print("已写入:", path)

    # 读回验证
    with open(path) as f:
        print("读回内容:", repr(f.read()))

    print("根目录:", os.listdir(MOUNT))
    os.umount(MOUNT)
    print("完成（已卸载）。")

main()
