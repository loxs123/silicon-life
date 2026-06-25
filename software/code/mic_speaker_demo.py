# mic_speaker_demo.py —— 麦克风录 5 秒 → 喇叭回放（INMP441 + MAX98357，都走 I2S）
#
# 引脚（详见 hardware/引脚分配与接线.md）：
#   INMP441 麦克风(I2S RX):  SCK=14  WS=1  SD=2   (L/R 接 GND = 左声道)
#   MAX98357 喇叭(I2S TX):    BCLK=42 LRC=41 DIN=21 (SD 接 3V3 = 左声道,常开)
#
# 要点：
#   - INMP441 是 24-bit，按 32-bit 读；MAX98357 要 16-bit，中间取高16位转换。
#   - 去直流偏置 + 淡入淡出，减少"砰"。
#   - ⚠️ 开机爆破音：MAX98357 的 SD 脚硬接 3V3、一直开着，I2S 时钟一启动功放被唤醒就会"砰"
#     （模拟现象，与数据无关）。本程序把功放"提前叫醒并保持清醒"，让这声砰发生在录音前、
#     而不是回放时。要彻底消除，需把 SD 脚改接 GPIO 用软件控制开关（见文末）。
#
# 用法：mpremote connect <端口> run mic_speaker_demo.py

from machine import I2S, Pin
import array
import time

# ========== 可调参数 ==========
RATE    = 16000
SECONDS = 5
GAIN    = 4         # 太小听不清调大(8/16)，破音调小(2/1)
MIC_SCK, MIC_WS, MIC_SD = 14, 1, 2
SPK_BCLK, SPK_LRC, SPK_DIN = 42, 41, 21
# =============================

def to_pcm16(raw):
    n = len(raw) // 4
    src = array.array('i', raw)                  # 有符号 32-bit
    out = array.array('h', bytearray(n * 2))     # 有符号 16-bit
    # 直流偏置
    s = 0
    for i in range(n):
        s += src[i] >> 16
    dc = s // n
    # 去直流 + 增益 + 限幅
    for i in range(n):
        v = ((src[i] >> 16) - dc) * GAIN
        if v > 32767:
            v = 32767
        elif v < -32768:
            v = -32768
        out[i] = v
    # 淡入淡出（各 ~30ms）
    fade = min(RATE * 30 // 1000, n // 2)
    for i in range(fade):
        out[i] = out[i] * i // fade
        out[n - 1 - i] = out[n - 1 - i] * i // fade
    return out

def record(spk):
    mic = I2S(0, sck=Pin(MIC_SCK), ws=Pin(MIC_WS), sd=Pin(MIC_SD),
              mode=I2S.RX, bits=32, format=I2S.MONO, rate=RATE, ibuf=20000)
    raw = bytearray(RATE * 4 * SECONDS)
    mv = memoryview(raw)
    sil = bytes(256 * 2)
    idx = 0
    while idx < len(raw):
        idx += mic.readinto(mv[idx:idx + 4096])
        spk.write(sil)            # 录音同时喂喇叭静音，保持功放清醒（不再 pop）
    mic.deinit()
    return raw

def main():
    print("=== 麦克风录音 → 喇叭回放 ===")
    # 提前建好喇叭 I2S 并灌静音：让"开机砰"现在就发生（录音前），回放时就不砰了
    spk = I2S(1, sck=Pin(SPK_BCLK), ws=Pin(SPK_LRC), sd=Pin(SPK_DIN),
              mode=I2S.TX, bits=16, format=I2S.MONO, rate=RATE, ibuf=20000)
    spk.write(bytes(RATE // 4 * 2))     # 0.25s 静音，叫醒功放

    for n in (3, 2, 1):
        print("准备说话…", n)
        time.sleep(1)
    print(">>> 开始录音 %d 秒，请对着麦克风说话！" % SECONDS)
    raw = record(spk)
    print("录音完成，转换中…")
    pcm = to_pcm16(raw)
    print("回放中…")
    spk.write(pcm)
    spk.write(bytes(RATE // 10 * 2))    # 收尾静音
    time.sleep_ms(100)
    spk.deinit()
    for p in (SPK_BCLK, SPK_LRC, SPK_DIN):
        Pin(p, Pin.OUT).value(0)
    print("完成。")

main()
