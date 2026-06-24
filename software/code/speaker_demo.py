# speaker_demo.py —— MAX98357 + I2S 播放示例（从 SD 卡读 WAV，说「你好，loxs」）
# 作用：挂载板载 TF 卡，读取 /sd/hello.wav，通过 I2S 送给 MAX98357 功放发声。
# 链路：ESP32 --I2S--> MAX98357 --> 扬声器
#
# 引脚（详见 hardware/引脚分配与接线.md）：
#   MAX98357:  BCLK=GPIO42   LRC/WS=GPIO41   DIN=GPIO21   SD(模式)->3V3(左声道,常开)
#   TF 卡槽:    板内已连 GPIO38/39/40，SDIO 一线模式（machine.SDCard, width=1）
#
# 准备 WAV（在 Mac 上，用系统自带 say 生成，再拷到 TF 卡根目录，命名 hello.wav）：
#   say -v Tingting "你好，loxs" --data-format=LEI16@16000 --file-format=WAVE -o hello.wav
#   （Tingting=普通话女声；没有就先 `say -v '?' | grep zh` 看有哪些中文音色）
#
# 用法（OTG 口，端口名按 ls /dev/cu.* 替换）：
#   mpremote connect /dev/cu.usbmodemXXXX run speaker_demo.py

import os
import struct
import time
from machine import Pin, I2S, SDCard

# ========== 可调参数 ==========
USE_SD     = False     # False=从板子闪存读(默认，已验证 SD 在本固件挂不上)；True=从 SD 卡读
WAV_PATH   = "hello.wav" if not USE_SD else "/sd/hello.wav"  # 闪存就放根目录 hello.wav
BCLK_PIN   = 42        # MAX98357 BCLK
LRC_PIN    = 41        # MAX98357 LRC/WS
DIN_PIN    = 21        # MAX98357 DIN
SD_SLOT    = 1         # 板载 TF 槽走 SDMMC slot1
SD_WIDTH   = 1         # 一线模式
I2S_ID     = 0
I2S_IBUF   = 40000     # I2S 内部缓冲(字节)，越大越不易断音
CHUNK      = 4096      # 每次喂给 I2S 的字节数
# =============================

def mount_sd():
    # 本固件是按这块板定制的，SDMMC 默认脚通常已是 GPIO38/39/40。
    # 若挂载报错，多半要显式指定脚或换 slot，先把报错发出来再调。
    sd = SDCard(slot=SD_SLOT, width=SD_WIDTH)
    os.mount(sd, "/sd")
    return sd

def parse_wav(f):
    # 解析 WAV 头，返回 (采样率, 位深, 声道数, data块偏移, data块长度)
    if f.read(4) != b"RIFF":
        raise ValueError("不是 WAV（缺 RIFF）")
    f.read(4)                       # 跳过总长度
    if f.read(4) != b"WAVE":
        raise ValueError("不是 WAV（缺 WAVE）")
    rate = bits = channels = 0
    while True:
        hdr = f.read(8)
        if len(hdr) < 8:
            raise ValueError("没找到 data 块")
        cid = hdr[0:4]
        size = struct.unpack("<I", hdr[4:8])[0]
        if cid == b"fmt ":
            fmt = f.read(size)
            channels = struct.unpack("<H", fmt[2:4])[0]
            rate     = struct.unpack("<I", fmt[4:8])[0]
            bits     = struct.unpack("<H", fmt[14:16])[0]
        elif cid == b"data":
            return rate, bits, channels, f.tell(), size
        else:
            f.seek(size, 1)         # 跳过其它块（如 LIST/fact）

def main():
    print("=== MAX98357 I2S 播放示例 ===")

    if USE_SD:
        mount_sd()
        print("SD 挂载 ok，根目录：", os.listdir("/sd"))

    f = open(WAV_PATH, "rb")
    rate, bits, ch, data_off, data_len = parse_wav(f)
    print("WAV:", rate, "Hz /", bits, "bit /", ch, "声道 /", data_len, "字节")

    fmt = I2S.MONO if ch == 1 else I2S.STEREO
    audio = I2S(I2S_ID,
                sck=Pin(BCLK_PIN), ws=Pin(LRC_PIN), sd=Pin(DIN_PIN),
                mode=I2S.TX, bits=bits, format=fmt, rate=rate, ibuf=I2S_IBUF)
    print("I2S 就绪，开始播放…")

    try:
        f.seek(data_off)
        buf = bytearray(CHUNK)
        mv = memoryview(buf)
        remaining = data_len
        while remaining > 0:
            n = f.readinto(buf)
            if n == 0:
                break
            if n > remaining:
                n = remaining
            audio.write(mv[:n])
            remaining -= n
        time.sleep_ms(200)          # 让 DMA 把尾巴放完
    finally:
        audio.deinit()
        f.close()
        if USE_SD:
            try:
                os.umount("/sd")
            except Exception:
                pass
        print("播放完成。")

main()
