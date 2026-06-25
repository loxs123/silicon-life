# sdcard.py —— SD 卡 SPI 最小驱动（针对本板 + 实测 2GB SDSC 卡重写，稳定可用）
#
# 为什么不用 MicroPython 官方 sdcard.py：官方版对本卡有两个坑——
#   ① 初始化最后一条 CMD58 不读 OCR 的 4 字节 → SPI 错位 → CMD9 必失败；
#   ② 对 v2 卡硬编码块寻址系数=1，而本卡是 SDSC（字节寻址，系数应为 512）。
# 本驱动按「完整正确序列」实现：每条命令前 CS 空跑一拍、正确读 OCR、按 CCS 位定寻址。
#
# 用法：
#   import sdcard, os
#   from machine import SPI, Pin
#   spi = SPI(1, baudrate=400000, sck=Pin(39), mosi=Pin(38), miso=Pin(40))
#   sd = sdcard.SDCard(spi, Pin(45, Pin.OUT))
#   os.mount(sd, '/sd')

import time
from micropython import const

_TOKEN_DATA = const(0xFE)


class SDCard:
    def __init__(self, spi, cs):
        self.spi = spi
        self.cs = cs
        self.cdv = 512          # 块寻址系数：SDSC=512(字节地址) / SDHC=1(块地址)
        self.sectors = 0
        self.init_card()

    # ---- 底层：发一条命令，返回 (R1, 额外字节) ----
    def _cmd(self, cmd, arg, crc=0, read=0, keep=False):
        self.cs(1); self.spi.write(b"\xff"); self.cs(0)   # deselect+空跑一拍+select
        self.spi.write(bytes([0x40 | cmd,
                              (arg >> 24) & 0xFF, (arg >> 16) & 0xFF,
                              (arg >> 8) & 0xFF, arg & 0xFF, crc]))
        r = 0xFF
        for _ in range(100):
            r = self.spi.read(1, 0xFF)[0]
            if not (r & 0x80):
                break
        ext = self.spi.read(read, 0xFF) if read else b""
        if not keep:
            self.cs(1); self.spi.write(b"\xff")
        return r, ext

    def _read_into(self, buf):
        # 调用时 CS 已为低：等数据令牌 0xFE，读 len(buf) 字节 + 2 字节 CRC
        for _ in range(2000):
            if self.spi.read(1, 0xFF)[0] == _TOKEN_DATA:
                break
        else:
            raise OSError("SD 读超时")
        self.spi.readinto(buf, 0xFF)
        self.spi.read(2, 0xFF)

    def init_card(self):
        self.cs(1)
        for _ in range(16):
            self.spi.write(b"\xff")

        # CMD0 进入 idle
        for _ in range(5):
            if self._cmd(0, 0, 0x95)[0] == 0x01:
                break
        else:
            raise OSError("没检测到 SD 卡")

        # CMD8 判断版本
        r, _ = self._cmd(8, 0x1AA, 0x87, read=4)
        v2 = (r == 0x01)

        # ACMD41 初始化
        for _ in range(100):
            self._cmd(55, 0, 0)
            if self._cmd(41, 0x40000000 if v2 else 0, 0)[0] == 0:
                break
            time.sleep_ms(20)
        else:
            raise OSError("SD 初始化超时")

        # CMD58 读 OCR，看 CCS 位决定寻址方式
        self.cdv = 512
        if v2:
            r, ocr = self._cmd(58, 0, 0, read=4)
            if ocr and (ocr[0] & 0x40):     # CCS=1 → SDHC/SDXC，块寻址
                self.cdv = 1

        # CMD16 设块长 512
        self._cmd(16, 512, 0)

        # CMD9 读 CSD，算容量
        r, _ = self._cmd(9, 0, 0, keep=True)
        if r != 0:
            self.cs(1)
            raise OSError("CMD9 无响应")
        csd = bytearray(16)
        self._read_into(csd)
        self.cs(1); self.spi.write(b"\xff")

        if csd[0] & 0xC0 == 0x40:            # CSD v2（SDHC）
            self.sectors = (((csd[7] & 0x3F) << 16) | (csd[8] << 8) | csd[9]) + 1
            self.sectors *= 1024
        else:                                # CSD v1（SDSC）
            c_size = ((csd[6] & 0x03) << 10) | (csd[7] << 2) | (csd[8] >> 6)
            c_mult = ((csd[9] & 0x03) << 1) | (csd[10] >> 7)
            read_bl = csd[5] & 0x0F
            self.sectors = ((c_size + 1) * (1 << (c_mult + 2)) * (1 << read_bl)) >> 9

    # ---- 块设备接口（os.mount 需要）----
    def readblocks(self, block, buf):
        nb = len(buf) // 512
        mv = memoryview(buf)
        for i in range(nb):
            r, _ = self._cmd(17, (block + i) * self.cdv, 0, keep=True)
            if r != 0:
                self.cs(1)
                raise OSError(5)
            self._read_into(mv[i * 512:(i + 1) * 512])
            self.cs(1); self.spi.write(b"\xff")

    def writeblocks(self, block, buf):
        nb = len(buf) // 512
        mv = memoryview(buf)
        for i in range(nb):
            r, _ = self._cmd(24, (block + i) * self.cdv, 0, keep=True)
            if r != 0:
                self.cs(1)
                raise OSError(5)
            self.spi.write(b"\xff")
            self.spi.write(b"\xfe")                 # 单块写数据令牌
            self.spi.write(mv[i * 512:(i + 1) * 512])
            self.spi.write(b"\xff\xff")             # 假 CRC
            resp = self.spi.read(1, 0xFF)[0]
            if (resp & 0x1F) != 0x05:               # 0x05 = 数据已接收
                self.cs(1)
                raise OSError(5)
            while self.spi.read(1, 0xFF)[0] == 0x00:  # 等卡写完（忙时拉低）
                pass
            self.cs(1); self.spi.write(b"\xff")

    def ioctl(self, op, arg):
        if op == 4:        # 块数量
            return self.sectors
        if op == 5:        # 块大小
            return 512
        return 0
