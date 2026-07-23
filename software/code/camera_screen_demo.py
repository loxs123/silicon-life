# camera_screen_demo.py —— 摄像头实时取景显示到 ST7789 屏（摄像头 + 屏）
# 作用：循环抓 240x240 RGB565 帧，直接 blit 到屏上，实时取景。Ctrl-C 停。
#
# 妙处：摄像头出 240x240 RGB565，屏也是 240x240 RGB565，尺寸/格式都对得上，帧直接推屏。
#
# 引脚（详见 hardware/）：
#   屏(SPI1): SCK=43 MOSI=44 DC=46 CS=3   ⚠️ 必须 SPI(1)，别用 SPI(2)
#   摄像头: D0=11 D1=9 D2=8 D3=10 D4=12 D5=18 D6=17 D7=16
#           XCLK=15 PCLK=13 VSYNC=6 HREF=7 SIOD=4 SIOC=5
#   （不用 SD；屏和摄像头引脚不冲突，可同时跑。用 OTG 口连，别插 TTL 线。）
#
# 用法：
#   mpremote connect /dev/cu.usbmodemXXXX run camera_screen_demo.py

from machine import Pin, SPI
from camera import Camera, PixelFormat, FrameSize
import time

# ========== 屏参数 ==========
SCK, MOSI, DC, CS = 43, 44, 46, 3
W = H = 240
SPI_HZ = 40_000_000     # 屏花了就降到 20_000_000
MADCTL = 0x60           # 画面方向：0x00 0x60 0xC0 0xA0；镜像再 ±0x40
CHUNK = 4096
# ========== 摄像头参数 ==========
CAM_PINS = dict(
    data_pins=[11, 9, 8, 10, 12, 18, 17, 16],
    vsync_pin=6, href_pin=7, sda_pin=4, scl_pin=5,
    pclk_pin=13, xclk_pin=15, xclk_freq=20_000_000,
    powerdown_pin=-1, reset_pin=-1,
)
# ===============================

class ST7789:
    def __init__(self, spi, dc, cs):
        self.spi, self.dc, self.cs = spi, dc, cs
        seq = [(0x01,None,150),(0x11,None,150),(0x3A,b'\x55',10),
               (0x36,bytes([MADCTL]),10),(0x21,None,10),(0x13,None,10),(0x29,None,50)]
        for c, d, ms in seq:
            self._c(c)
            if d: self._d(d)
            time.sleep_ms(ms)
        # 窗口设一次（全屏），之后每帧只发 RAMWR + 数据，更快
        self._c(0x2A); self._d(bytes([0, 0, (W - 1) >> 8, (W - 1) & 0xFF]))
        self._c(0x2B); self._d(bytes([0, 0, (H - 1) >> 8, (H - 1) & 0xFF]))

    def _c(self, c): self.cs(0); self.dc(0); self.spi.write(bytes([c])); self.cs(1)
    def _d(self, d): self.cs(0); self.dc(1); self.spi.write(d); self.cs(1)

    def blit(self, buf):
        self._c(0x2C)
        self.cs(0); self.dc(1)
        mv = memoryview(buf)
        for i in range(0, len(buf), CHUNK):
            self.spi.write(mv[i:i + CHUNK])
        self.cs(1)

def quiet_amp():
    # 把 MAX98357 的 I2S 三根脚(BCLK=42 LRC=41 DIN=21)拉低，
    # 不播音频时防止功放拾取高速数字噪声而"咔咔"响。
    for p in (42, 41, 21):
        Pin(p, Pin.OUT).value(0)

def main():
    print("=== 摄像头实时取景 ===")
    quiet_amp()
    spi = SPI(1, baudrate=SPI_HZ, sck=Pin(SCK), mosi=Pin(MOSI))
    tft = ST7789(spi, Pin(DC, Pin.OUT), Pin(CS, Pin.OUT))
    print("屏 ok")

    cam = Camera(pixel_format=PixelFormat.RGB565, frame_size=FrameSize.R240X240, **CAM_PINS)
    print("摄像头:", cam.get_sensor_name(), "— 取景中，按 Ctrl-C 停")
    # 画面上下颠倒/镜像可打开这两个（或改 MADCTL）
    # cam.set_vflip(True); cam.set_hmirror(True)
    cam.set_vflip(True)

    n = 0
    t = time.ticks_ms()
    try:
        while True:
            tft.blit(cam.capture())
            n += 1
            if n % 30 == 0:
                fps = 30000 / time.ticks_diff(time.ticks_ms(), t)
                print("FPS≈ %.1f" % fps)
                t = time.ticks_ms()
    except KeyboardInterrupt:
        pass
    finally:
        cam.deinit()
        print("已停止。")

main()
