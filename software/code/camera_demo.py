# camera_demo.py —— OV3660 拍照存到 SD 卡（摄像头 + 软件JPEG + SD）
# 作用：拍一张 RGB565 → 用内置 jpeg 模块软件编码成 JPEG → 存 /sd/photo.jpg。
#
# 为什么不用硬件 JPEG：本固件提示「JPEG format is not supported on this sensor」，
#   OV3660 的硬件 JPEG 引擎在这驱动里用不了。所以抓 RGB565 再软件编码成 JPEG。
#
# 引脚（本板，详见 hardware/ESP32-S3CAM原理图.pdf）：
#   摄像头: D0=11 D1=9 D2=8 D3=10 D4=12 D5=18 D6=17 D7=16
#           XCLK=15 PCLK=13 VSYNC=6 HREF=7 SIOD=4 SIOC=5  PWDN/RESET=硬件固定
#   SD(外接SPI模块): SCK=39 MOSI=38 MISO=40 CS=45
#
# 依赖：板子上要有 sdcard.py（先 cp 上去）。camera / jpeg 模块固件内置。
#
# 用法：
#   mpremote connect /dev/cu.usbmodemXXXX cp sdcard.py :
#   mpremote connect /dev/cu.usbmodemXXXX run camera_demo.py

from camera import Camera, PixelFormat, FrameSize
import jpeg
import sdcard
import os
import time
from machine import SPI, Pin

# ========== 参数 ==========
W, H = 320, 240          # QVGA
JPEG_QUALITY = 85
PHOTO = "/sd/photo.jpg"

CAM_PINS = dict(
    data_pins=[11, 9, 8, 10, 12, 18, 17, 16],
    vsync_pin=6, href_pin=7, sda_pin=4, scl_pin=5,
    pclk_pin=13, xclk_pin=15, xclk_freq=20_000_000,
    powerdown_pin=-1, reset_pin=-1,
)
SD_SCK, SD_MOSI, SD_MISO, SD_CS = 39, 38, 40, 45
# ==========================

def mount_sd():
    spi = SPI(1, baudrate=400_000, sck=Pin(SD_SCK), mosi=Pin(SD_MOSI), miso=Pin(SD_MISO))
    os.mount(sdcard.SDCard(spi, Pin(SD_CS, Pin.OUT)), "/sd")

def main():
    print("=== 摄像头拍照(软件JPEG)存 SD ===")

    mount_sd()
    print("SD 挂载 ok")

    cam = Camera(pixel_format=PixelFormat.RGB565, frame_size=FrameSize.QVGA, **CAM_PINS)
    print("摄像头:", cam.get_sensor_name())

    # 丢几帧让自动曝光/白平衡稳定
    for _ in range(8):
        cam.capture()
        time.sleep_ms(80)
    frame = cam.capture()          # RGB565，memoryview，W*H*2 字节
    print("抓到 RGB565", len(frame), "字节，编码中…")

    # 摄像头 RGB565 字节序通常是大端(BE)；照片颜色不对就改成 "RGB565_LE"
    enc = jpeg.Encoder(width=W, height=H, pixel_format="RGB565_BE", quality=JPEG_QUALITY)
    jpg = enc.encode(frame)        # → JPEG bytes
    cam.deinit()
    print("JPEG", len(jpg), "字节")

    with open(PHOTO, "wb") as f:
        f.write(jpg)
    print("已保存:", PHOTO)
    print("SD 根目录:", os.listdir("/sd"))

    os.umount("/sd")
    print("完成。把卡取出插电脑即可查看 photo.jpg。")
    print("（若照片颜色偏色，把 pixel_format 改成别的 RGB565 变体即可，告诉我我来调）")

main()
