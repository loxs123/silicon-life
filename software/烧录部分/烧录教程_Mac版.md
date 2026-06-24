# ESP32-S3 固件烧录教程（Mac 版 · 新手向）

本教程帮你把 `esp32s3_camera_st7789_n16r8_1.20.bin` 烧录到 ESP32-S3 开发板上。
跟着每一步做即可，看到 ✅ 表示这一步成功。

---

## 0. 先确认你的板子型号

这个固件是给 **ESP32-S3**（N16R8：16MB Flash + 8MB PSRAM，带 ST7789 屏 + 摄像头）的。

- ✅ 如果你的板子是 **ESP32-S3** → 继续往下做。
- ❌ 如果是老款 **ESP32-CAM**（ESP32 芯片、4MB Flash）→ **不要刷**，这个固件不兼容，刷了也用不了。

不确定的话，看板子上芯片丝印或购买页面，找 "ESP32-S3" 字样。

---

## 1. 安装 esptool（烧录工具）

打开 Mac 的「终端」(Terminal)，复制下面这行，回车：

```bash
pip3 install esptool
```

> 如果提示 `command not found: pip3`，先装 Python：
> ```bash
> brew install python
> ```
> 没有 `brew` 的话，去 https://www.python.org/downloads/ 下载安装 Python 即可。

安装完验证一下：

```bash
esptool.py version
```

能打印出版本号（比如 `v4.x.x`）就 ✅ 成功了。

> 如果提示 `command not found: esptool.py`，改用这种写法（后面命令也照此替换）：
> ```bash
> python3 -m esptool version
> ```

---

## 2. 连接开发板，找到串口号

1. 用 **USB 数据线**（必须是能传数据的线，不是只能充电的线）连接板子和 Mac。
2. 在终端输入：

```bash
ls /dev/cu.*
```

3. 你会看到一个列表，找形如下面的设备名：
   - `/dev/cu.usbmodemXXXX`（ESP32-S3 原生 USB 口，最常见）
   - `/dev/cu.usbserial-XXXX` 或 `/dev/cu.wchusbserialXXXX`（带 USB 转串口芯片的板子）

> **小技巧**：可以先不插板子运行一次 `ls /dev/cu.*`，插上后再运行一次，**多出来的那个**就是你的板子端口。

把这个端口名记下来，下面用 `<端口>` 代表它。
例如你的是 `/dev/cu.usbmodem1130`，那后面命令里就把 `<端口>` 换成它。

> 如果列表里什么都没多出来 → 多半是缺驱动或线的问题，见文末「常见问题」。

---

## 3.（可选但推荐）先擦除 Flash

第一次刷、或者之前刷过别的固件，建议先擦干净：

```bash
esptool.py --chip esp32s3 -p <端口> erase_flash
```

看到 `Chip erase completed successfully` 就 ✅。

---

## 4. 烧录固件（核心步骤）

**先用终端进入固件所在的文件夹**（直接复制这行即可，路径已填好）：

```bash
cd "/Users/lixin363/Desktop/other/esp32"
```

然后执行烧录（把 `<端口>` 换成第 2 步记下的端口）：

```bash
esptool.py --chip esp32s3 -p <端口> -b 460800 write_flash 0x0 esp32s3_camera_st7789_n16r8_1.20.bin
```

举个完整例子（假设端口是 `/dev/cu.usbmodem1101`）：

```bash
esptool.py --chip esp32s3 -p /dev/cu.usbmodem1101 -b 460800 write_flash 0x0 esp32s3_camera_st7789_n16r8_1.20.bin
```

> **说明**：这个 bin 是「完整合并固件」，里面已经包含 bootloader、分区表、app 三部分，所以**只需从 `0x0` 烧一个文件**，不用分段、不用填多个地址。

烧录过程中会显示进度百分比，全程约 30 秒~1 分钟。
看到下面字样就 ✅ **烧录成功**：

```
Writing at 0x... (100 %)
Wrote ... bytes
Hash of data verified.
...
Hard resetting via RTS pin...
```

**拔掉 USB 线（电池也断开）→ 等 2~3 秒 → 再插回**

做一次完整冷启动。**摄像头 + 八线 PSRAM 必须靠冷启动才能正确初始化**，烧完直接软复位，第一次常常摄像头起不来或卡住。这是正常操作，不是出问题。

---

## 5. 烧完要断电重启吗？

**通常不用。** 最后一行 `Hard resetting via RTS pin...` 表示芯片已自动重启、开始运行新固件。

如果屏幕/功能没反应，再按下面顺序处理：

1. 按一下板子上的 `RST`（或标 `EN`）键。
2. 还不行，拔掉 USB 再插上。

---

## 常见问题排查

**Q：连不上，提示 `Failed to connect` / `No serial data received`**

让板子手动进入「下载模式」再刷：

1. **按住** 板子上的 `BOOT` 键不放；
2. 按一下 `RST`（或 `EN`）键，松开；
3. 松开 `BOOT` 键；
4. 立刻重新运行第 4 步的烧录命令。

**Q：`ls /dev/cu.*` 找不到端口**

- 换一根**数据线**（很多线只能充电）。
- 缺 USB 转串口驱动：CH340 芯片装 [CH340 驱动](https://www.wch.cn/downloads/CH341SER_MAC_ZIP.html)，CP2102 芯片装 [CP210x 驱动](https://www.silabs.com/developer-tools/usb-to-uart-bridge-vcp-drivers)。装完重启 Mac。

**Q：烧录速度太快报错 / 不稳定**

把命令里的 `-b 460800` 改小，比如 `-b 115200`，更稳。

**Q：`Permission denied` 打不开端口**

端口被占用（比如串口监视器开着），关掉占用的程序再试。

---

## 速查（已经会了，只要命令的话）

```bash
# 1. 进固件目录
cd "/Users/lixin363/Desktop/other/esp32"

# 2. 擦除（可选）
esptool.py --chip esp32s3 -p <端口> erase_flash

# 3. 烧录
esptool.py --chip esp32s3 -p <端口> -b 460800 write_flash 0x0 esp32s3_camera_st7789_n16r8_1.20.bin
```
