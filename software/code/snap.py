# snap.py —— 拍一张高分辨率照片，存到板子内部(供 mpremote cp 拉到电脑)
# 不用 SD 卡：板子连在 OTG 上，拍完用 mpremote cp 把 photo.jpg 拉到电脑即可。
#
# 流程：
#   mpremote connect /dev/cu.usbmodemXXXX run snap.py
#   mpremote connect /dev/cu.usbmodemXXXX cp :photo.jpg photo.jpg
#   open photo.jpg            # Mac 上打开看
#
# 摄像头引脚见 hardware/ESP32-S3CAM原理图.pdf。

from camera import Camera, PixelFormat, FrameSize
import jpeg
import time

# 想更清晰可改 FrameSize.SXGA(1280x1024) 之类，但 RGB565 模式 SVGA 是上限附近，
# 再大可能 "no img"。要超高清就得另想办法。
W, H = 800, 600        # SVGA
QUALITY = 92

cam = Camera(
    data_pins=[11, 9, 8, 10, 12, 18, 17, 16],
    vsync_pin=6, href_pin=7, sda_pin=4, scl_pin=5,
    pclk_pin=13, xclk_pin=15, xclk_freq=20_000_000,
    powerdown_pin=-1, reset_pin=-1,
    pixel_format=PixelFormat.RGB565, frame_size=FrameSize.SVGA,
)
print("摄像头:", cam.get_sensor_name())

# 调高锐度（不同传感器范围不同，超范围就忽略）
for setter, val in (("set_sharpness", 3), ("set_saturation", 1)):
    try:
        getattr(cam, setter)(val)
    except Exception:
        pass

# 丢几帧让曝光/白平衡稳定
for _ in range(12):
    cam.capture()
    time.sleep_ms(60)

frame = cam.capture()
print("抓到 RGB565", len(frame), "字节，编码中…")
enc = jpeg.Encoder(width=W, height=H, pixel_format="RGB565_BE", quality=QUALITY)
jpg = enc.encode(frame)
cam.deinit()

with open("photo.jpg", "wb") as f:
    f.write(jpg)
print("已保存到板子 /photo.jpg ，", len(jpg), "字节")
print("现在在电脑上执行：mpremote connect <端口> cp :photo.jpg photo.jpg")
