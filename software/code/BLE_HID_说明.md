# BLE HID 鼠标+键盘示例说明

`ble_hid_demo.py`：让 ESP32-S3 用蓝牙(BLE)伪装成一个「键盘+鼠标」合体设备。电脑配对后，板子会先敲出一行 `hello from esp32 `，再让鼠标指针画两圈方块。

> 你这块板子只有 **BLE（蓝牙低功耗）**，没有经典蓝牙。Windows 10+/macOS/Linux 都能识别 BLE HID。已确认固件带 `bluetooth` 模块，所以走 MicroPython 这条路。

---

## 跑起来

1. 运行（先 `run` 调试，不写进 main.py）：

   ```bash
   cd "/Users/lixin363/Desktop/other/esp32/software/code"
   mpremote connect /dev/cu.usbmodem11301 run ble_hid_demo.py
   ```

   REPL 会打印：

   ```
   === BLE HID 鼠标+键盘示例 ===
   广播中，设备名: ESP32-KbdMouse
   请到电脑蓝牙设置里连接： ESP32-KbdMouse
   ```

2. **电脑端配对**：
   - **macOS**：系统设置 → 蓝牙 → 找到 `ESP32-KbdMouse` → 连接。
   - **Windows**：设置 → 蓝牙和其他设备 → 添加设备 → 蓝牙 → 选 `ESP32-KbdMouse`。
   - 用的是 Just Works，**不需要输 PIN**。

3. 连上后等约 3 秒（系统建 HID 链路），鼠标会自己画方块。
   想看键盘效果：连上前先把光标点进一个**文本输入框/记事本**，就能看到敲出的字。

REPL 会同步打印 `已连接`、`加密更新 ... bonded = True` 等状态。`Ctrl-C` 停止。

---

## 三个最容易卡住的点

1. **固件没编绑定支持**
   若启动时打印 `⚠️ 绑定相关 config 不被固件支持`，说明这版固件没开 pairing/bonding。
   - 现象：Windows 多半连不上；macOS/Linux 有时仍能连。
   - 对策：换一版编了 `MICROPY_PY_BLUETOOTH_ENABLE_PAIRING_BONDING` 的固件，或改走 Arduino 方案（`ESP32-BLE-Keyboard`/`ESP32-BLE-Mouse`，但会覆盖现固件）。

2. **报告引用描述符句柄偏移**
   代码里假设「报告引用描述符句柄 = 特征值句柄 + 1」。绝大多数 MicroPython 版本成立；个别版本属性表排布不同会导致**电脑识别成 HID 但收不到按键/移动**。
   - 排查：如果连上了、却完全没反应，多半是这里。把 REPL 输出发我，我帮你按你这版固件实际句柄修正。

3. **系统配对怪癖**
   - 之前配对过、改了代码再连可能冲突：在电脑蓝牙列表里**删除/忽略** `ESP32-KbdMouse` 再重连；必要时删掉板上 `ble_secrets.json`（`mpremote ... rm :ble_secrets.json`）重新配对。
   - macOS 偶尔要等十几秒或重连一次才生效。

---

## 跟小车项目的关系

HID 是纯无线、不占引脚，但实际更适合做成**单独一个用途**：BLE 当键鼠时，板子一般就专心干这件事，不和摄像头/WiFi 高负载混跑。当前这份 demo 跑完会保持连接、不再驱动电机舵机。

---

## 想改成你要的动作

- 改敲的字：`run_demo()` 里的 `hid.type_str("...")`（目前只映射了小写字母、数字、空格、`- . 回车`，要更多符号告诉我）。
- 改鼠标轨迹：`hid.mouse_move(dx, dy, wheel, buttons)`，dx/dy 范围 -127~127，正数右/下。
- 想做成「按板上按键发某个快捷键」之类的交互，告诉我键位，我接着加。
