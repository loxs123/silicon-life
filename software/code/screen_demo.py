# screen_demo.py —— 1.54寸 ST7789 屏「开心表情」（适配新固件 MicroPython 1.27 cam 版）
# 作用：画一张黄色笑脸（描边 + 亮眼睛 + 腮红 + 上扬的嘴）。画好即留在屏上。
# 链路：ESP32 --SPI--> ST7789(240x240)
#
# 引脚（详见 hardware/引脚分配与接线.md）：
#   SCL/SCK=GPIO43   SDA/MOSI=GPIO44   DC=GPIO46   CS=GPIO3   RST/BLK->3V3
#
# ⚠️ 关键经验（血泪换来的，务必照做）：
#   1) 必须用 SPI(1)！SPI(2) 在这版固件上「一创建就让板子复位」。
#   2) 用 OTG USB-C 口连电脑跑（GPIO43/44 占 TTL 口；跑屏时别插 TTL 那根线）。
#   3) 本固件不含 C 版 st7789，用下面自带的最小驱动 + framebuf 画图。
#   4) 推屏分块写（别一次性 115KB）。
#
# 用法（端口名按 ls /dev/cu.* 替换）：
#   mpremote connect /dev/cu.usbmodemXXXX run screen_demo.py

from machine import Pin, SPI
import framebuf, time

# ========== 可调参数 ==========
W, H      = 240, 240
SPI_ID    = 1            # ⚠️ 必须 1，别用 2
SPI_HZ    = 20_000_000
SCK, MOSI = 43, 44
DC, CS    = 46, 3
MADCTL    = 0x60         # 方向：0x00=0° 0x60=90° 0xC0=180° 0xA0=270°；镜像了再加/减 0x40
CHUNK     = 4096         # 推屏分块字节数
# 颜色（R,G,B）
COL_BG, COL_RING, COL_FACE = (120,190,245), (240,170,40), (255,205,70)
COL_EYE, COL_HI, COL_CHEEK = (60,50,45), (255,255,255), (255,145,140)
# =============================

def rgb(c):
    # RGB888 -> RGB565，并交换字节（framebuf 小端 + 面板大端）
    v = ((c[0] & 0xF8) << 8) | ((c[1] & 0xFC) << 3) | (c[2] >> 3)
    return ((v & 0xFF) << 8) | (v >> 8)

class ST7789:
    def __init__(self, spi, dc, cs, w, h, madctl=0x00):
        self.spi, self.dc, self.cs, self.w, self.h = spi, dc, cs, w, h
        self._init(madctl)

    def _cmd(self, c):
        self.cs(0); self.dc(0); self.spi.write(bytes([c])); self.cs(1)

    def _data(self, d):
        self.cs(0); self.dc(1); self.spi.write(d); self.cs(1)

    def _init(self, madctl):
        seq = [(0x01,None,150),(0x11,None,150),(0x3A,b'\x55',10),
               (0x36,bytes([madctl]),10),(0x21,None,10),(0x13,None,10),(0x29,None,50)]
        for c, d, ms in seq:
            self._cmd(c)
            if d: self._data(d)
            time.sleep_ms(ms)

    def blit(self, buf):
        # 整屏推送：先设窗口，再分块写（避免一次性大传输）
        self._cmd(0x2A); self._data(bytes([0,0,(self.w-1)>>8,(self.w-1)&0xFF]))
        self._cmd(0x2B); self._data(bytes([0,0,(self.h-1)>>8,(self.h-1)&0xFF]))
        self._cmd(0x2C)
        self.cs(0); self.dc(1)
        mv = memoryview(buf)
        for i in range(0, len(buf), CHUNK):
            self.spi.write(mv[i:i+CHUNK])
        self.cs(1)

def draw_face(fb):
    bg, ring, face = rgb(COL_BG), rgb(COL_RING), rgb(COL_FACE)
    eye, hi, cheek = rgb(COL_EYE), rgb(COL_HI), rgb(COL_CHEEK)
    cx, cy = W // 2, H // 2
    fb.fill(bg)
    fb.ellipse(cx, cy, 106, 106, ring, True)        # 脸描边（橙）
    fb.ellipse(cx, cy, 102, 102, face, True)        # 脸（黄）
    fb.ellipse(cx, cy+16, 52, 52, eye, True)        # 嘴：深色大圆
    fb.ellipse(cx, cy-7,  52, 52, face, True)       # 脸色盖上半 → 留底部一弯笑
    fb.ellipse(cx-60, cy+20, 15, 15, cheek, True)   # 腮红 左
    fb.ellipse(cx+60, cy+20, 15, 15, cheek, True)   # 腮红 右
    fb.ellipse(cx-40, cy-22, 17, 17, eye, True)     # 左眼
    fb.ellipse(cx+40, cy-22, 17, 17, eye, True)     # 右眼
    fb.ellipse(cx-45, cy-28, 6, 6, hi, True)        # 左眼高光
    fb.ellipse(cx+35, cy-28, 6, 6, hi, True)        # 右眼高光

def main():
    print("=== ST7789 开心表情（SPI1 + framebuf 版）===")
    spi = SPI(SPI_ID, baudrate=SPI_HZ, sck=Pin(SCK), mosi=Pin(MOSI))
    tft = ST7789(spi, Pin(DC, Pin.OUT), Pin(CS, Pin.OUT), W, H, MADCTL)
    print("屏初始化 ok")

    buf = bytearray(W * H * 2)                      # 画布（走 PSRAM，8MB 富裕）
    fb = framebuf.FrameBuffer(buf, W, H, framebuf.RGB565)
    draw_face(fb)
    tft.blit(buf)
    print("画好啦：一张开心的笑脸 😊（内容会一直留在屏上）")

main()
