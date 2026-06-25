# SD 卡 注意事项（立创 ESP32S3R8N8 + MicroPython 1.27 cam 版固件）

把 SD 卡跑通踩了不少坑，这里记清楚。配套：驱动 `sdcard.py`、测试 `sd_demo.py`（同目录）。
实测一张 2GB 卡：总容量约 **1884.7 MB**，读写正常。

---

## 0. 结论先行

| 方案 | 能不能用 |
|---|---|
| 板载 TF 槽（SDIO 3 线 38/39/40） | ❌ 用不了 |
| 外接 SPI SD 卡模块（自带 CS） | ✅ 用 `SPI(1)` + 本目录 `sdcard.py` |

---

## 1. 为什么板载 TF 槽用不了

板载槽是 **3 线 SDIO**（CMD=GPIO38 / CLK=GPIO39 / DAT0=GPIO40），**没把 CS 引出来**。在这版固件上：

- `machine.SDCard(slot=1, width=1, clk=.., cmd=.., d0=..)` → **不接受 clk/cmd/d0 参数**（`extra keyword arguments`）；
- `machine.SDCard(slot=1, width=1)` 用默认脚 → **`OSError 16`(EBUSY)**，默认脚不是 39/38/40 又改不了；
- 想走 SPI 模式又**缺 CS**（板载槽没引出 DAT3/CS）。

三条都堵死，所以**必须外接带 CS 的 SPI SD 模块**。

---

## 2. 接线（外接 SPI SD 模块）

复用板载 SD 的三根线，再补一个 CS（详见 `hardware/引脚分配与接线.md`）：

| 模块 | ESP32 | 备注 |
|---|---|---|
| SCK | GPIO39 | — |
| MOSI / DI | GPIO38 | — |
| MISO / DO | GPIO40 | ⚠️ 这根最易错，`no SD card` 多半是它没接好 |
| CS | GPIO45 | ⚠️ 别用 GPIO0(BOOT 脚，会有进下载模式风险) |
| VCC | 3V3 或 5V | 看模块标注：裸卡转接小板接 3V3；带稳压(蓝板)接 5V |
| GND | GND | 共地 |

> 板载 TF 槽里**别插卡**（会和外接模块抢 39/38/40）。

---

## 3. 两条关键经验

### ① 用硬件 `SPI(1)`，别用 `SPI(2)`
和屏一样：这版固件 **`SPI(2)` 一创建就让板子复位**。SD 用 `SPI(1)`（时序干净、比 SoftSPI 稳）。
初始化用低速（400kHz），驱动里会自动提速。

```python
spi = SPI(1, baudrate=400000, sck=Pin(39), mosi=Pin(38), miso=Pin(40))
```

> 注意：屏也用 `SPI(1)`（在 43/44 脚上）。屏和 SD **不要同一时刻都在传**，分时使用即可（各自用前重新建 SPI/设好脚）。

### ② 必须用本目录的 `sdcard.py`，别用官方版
MicroPython 官方 `sdcard.py` 对这张卡有两个坑，会直接挂在 `CMD9: no response`：

1. 初始化最后一条 `CMD58` 用了 `final=-4`，**不读 OCR 的 4 个字节 → SPI 错位 → CMD9 失败**；
2. 对 v2 卡**硬编码块寻址系数=1**，而这张是 **SDSC 卡**（OCR 的 CCS 位=0，应为字节寻址、系数 512），就算挂上也会读错。

本目录 `sdcard.py` 已重写：每条命令前 CS 空跑一拍、**正确读 OCR 并按 CCS 位定寻址**、修正错位。SDSC/SDHC 都兼容。

---

## 4. 用法

```python
import sdcard, os
from machine import SPI, Pin

spi = SPI(1, baudrate=400000, sck=Pin(39), mosi=Pin(38), miso=Pin(40))
sd  = sdcard.SDCard(spi, Pin(45, Pin.OUT))
os.mount(sd, '/sd')

# 看容量
s = os.statvfs('/sd')
print('总 MB:', s[0]*s[2]//1048576, '可用 MB:', s[0]*s[3]//1048576)

# 读写文件，和普通文件一样
with open('/sd/hello.py', 'w') as f:
    f.write("print('hello world')\n")
print(open('/sd/hello.py').read())

os.umount('/sd')   # 用完卸载（可选）
```

跑现成的：先 `cp sdcard.py :` 把驱动传到板子，再 `run sd_demo.py`。

---

## 5. 故障速查

| 现象 | 原因 | 解决 |
|---|---|---|
| `OSError 16` / EBUSY | 在用板载槽（SDMMC 默认脚不对，改不了） | 改用外接 SPI 模块 |
| `extra keyword arguments` | 给 `machine.SDCard` 传了 clk/cmd/d0 | 它不支持；走 SPI 模式 + `sdcard.py` |
| 一碰 SD 就复位掉线 | 用了 `SPI(2)` | 改 `SPI(1)` |
| `no SD card`（CMD0 都过不了） | MISO/接线/卡没认到 | 重点查 MISO→40、CS→45、供电电压、卡插到底 |
| `no response`（CMD9） | 用了**官方** sdcard.py（错位 bug） | 换本目录修过的 `sdcard.py` |
| 挂上了但读出来是乱的 | SDSC 卡用了块寻址系数=1 | 本 `sdcard.py` 已按 CCS 自动定 512/1 |
| 读写偶发出错 | SPI 太快 / 线太长 | 初始化降到 400k；线短一点 |

---

## 6. 一句话总结

**外接带 CS 的 SPI SD 模块 + `SPI(1)`(400k 初始化) + 本目录修过的 `sdcard.py`(正确读 OCR、按 CCS 定寻址)**，照 `sd_demo.py` 来即可。板载 TF 槽这版固件用不了。
