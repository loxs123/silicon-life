# ble_hid_demo.py —— ESP32-S3 蓝牙(BLE)虚拟「鼠标+键盘」合体示例
# 作用：板子伪装成一个蓝牙键鼠，电脑配对后：先敲出一行字，再让鼠标画个方块。
# 前提：固件带 bluetooth 模块（你已验证 `import bluetooth` 可用）。
# 配对：Just Works（免输 PIN），开启绑定并把配对密钥存到板上 ble_secrets.json。
#
# 用法（mpremote，先 run 调试，别急着写 main.py）：
#   mpremote connect /dev/cu.usbmodem11301 run ble_hid_demo.py
# 然后在电脑蓝牙设置里搜索 "ESP32-KbdMouse" 并连接。
#
# ⚠️ 这是本项目最易踩坑的一段，常见三个失败点见文末《BLE_HID_说明.md》：
#    ① 固件没编绑定支持；② 报告引用描述符句柄偏移；③ 系统配对怪癖。
#    连不上时把 REPL 里的报错发我，对着调。

import bluetooth, struct, time, json
from micropython import const

# ---------- IRQ 事件号 ----------
_IRQ_CENTRAL_CONNECT    = const(1)
_IRQ_CENTRAL_DISCONNECT = const(2)
_IRQ_ENCRYPTION_UPDATE  = const(28)
_IRQ_GET_SECRET         = const(29)
_IRQ_SET_SECRET         = const(30)

# ---------- 特征 flag ----------
_F_READ            = const(0x0002)
_F_WRITE_NO_RESP   = const(0x0004)
_F_WRITE           = const(0x0008)
_F_NOTIFY          = const(0x0010)
_F_READ_WRITE      = const(0x000A)
_F_READ_NORESP_W   = const(0x0006)  # read + write-no-response

# io capability: NoInputNoOutput -> Just Works
_IO_NO_INPUT_OUTPUT = const(3)

_SECRETS_FILE = "ble_secrets.json"
_DEV_NAME = "ESP32-KbdMouse"

# ===== 复合 HID 报告描述符：键盘(Report ID 1) + 鼠标(Report ID 2) =====
_REPORT_MAP = bytes([
    # ---- Keyboard, Report ID 1 ----
    0x05, 0x01, 0x09, 0x06, 0xA1, 0x01,
    0x85, 0x01,
    0x05, 0x07, 0x19, 0xE0, 0x29, 0xE7,
    0x15, 0x00, 0x25, 0x01, 0x75, 0x01, 0x95, 0x08, 0x81, 0x02,  # 8 修饰键位
    0x95, 0x01, 0x75, 0x08, 0x81, 0x01,                          # 保留字节
    0x95, 0x06, 0x75, 0x08, 0x15, 0x00, 0x25, 0x65,
    0x05, 0x07, 0x19, 0x00, 0x29, 0x65, 0x81, 0x00,              # 6 键数组
    0xC0,
    # ---- Mouse, Report ID 2 ----
    0x05, 0x01, 0x09, 0x02, 0xA1, 0x01,
    0x85, 0x02,
    0x09, 0x01, 0xA1, 0x00,
    0x05, 0x09, 0x19, 0x01, 0x29, 0x03,
    0x15, 0x00, 0x25, 0x01, 0x95, 0x03, 0x75, 0x01, 0x81, 0x02,  # 3 按键
    0x95, 0x01, 0x75, 0x05, 0x81, 0x01,                          # padding
    0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x09, 0x38,
    0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x03, 0x81, 0x06,  # X,Y,滚轮(相对)
    0xC0, 0xC0,
])

# ===== GATT 服务定义 =====
_DEV_INFO = (
    bluetooth.UUID(0x180A),
    ((bluetooth.UUID(0x2A50), _F_READ),),   # PnP ID
)
_BATTERY = (
    bluetooth.UUID(0x180F),
    ((bluetooth.UUID(0x2A19), _F_READ | _F_NOTIFY),),
)
_HID = (
    bluetooth.UUID(0x1812),
    (
        (bluetooth.UUID(0x2A4A), _F_READ),                       # HID info
        (bluetooth.UUID(0x2A4B), _F_READ),                       # Report Map
        (bluetooth.UUID(0x2A4C), _F_WRITE_NO_RESP),              # HID Control Point
        (bluetooth.UUID(0x2A4E), _F_READ_NORESP_W),              # Protocol Mode
        (bluetooth.UUID(0x2A4D), _F_READ | _F_NOTIFY,            # 键盘输入报告
            ((bluetooth.UUID(0x2908), _F_READ),)),               #  -> Report Reference
        (bluetooth.UUID(0x2A4D), _F_READ | _F_NOTIFY,            # 鼠标输入报告
            ((bluetooth.UUID(0x2908), _F_READ),)),
    ),
)

# 小写字母/数字/常用符号 -> HID keycode
_KEY = {}
for i, c in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _KEY[c] = 0x04 + i
for i, c in enumerate("1234567890"):
    _KEY[c] = 0x1E + i
_KEY[" "] = 0x2C
_KEY["\n"] = 0x28
_KEY["-"] = 0x2D
_KEY["."] = 0x37


def _adv_payload(name, services, appearance):
    p = bytearray()
    def add(t, v):
        p.extend(struct.pack("BB", len(v) + 1, t) + v)
    add(0x01, struct.pack("B", 0x06))            # Flags: LE General + 不支持 BR/EDR
    add(0x19, struct.pack("<H", appearance))     # Appearance
    for u in services:
        add(0x03, bytes(u))                      # 16-bit 服务 UUID
    add(0x09, name.encode())                     # Complete Local Name
    return p


class HID:
    def __init__(self):
        self._ble = bluetooth.BLE()
        self._ble.active(True)
        self._conn = None
        self._encrypted = False
        self._secrets = {}
        self._load_secrets()

        # ---- Just Works 绑定配置（固件不支持就跳过，连接仍可能成功）----
        try:
            self._ble.config(bond=True, mitm=False, le_secure=True,
                             io=_IO_NO_INPUT_OUTPUT)
        except Exception as e:
            print("⚠️ 绑定相关 config 不被固件支持，继续尝试无绑定:", e)

        self._ble.irq(self._irq)

        handles = self._ble.gatts_register_services((_DEV_INFO, _BATTERY, _HID))
        self._h_pnp  = handles[0][0]
        self._h_batt = handles[1][0]
        h = handles[2]
        # 兼容两种固件：返回里带不带显式描述符句柄
        # 顺序: info, map, ctrl, proto, kbd[, kbd_ref], mouse[, mouse_ref]
        self._h_info, self._h_map, self._h_ctrl, self._h_proto = h[0], h[1], h[2], h[3]
        if len(h) >= 8:                       # 带描述符句柄（你这版固件）
            self._h_kbd, self._h_kbd_ref   = h[4], h[5]
            self._h_mouse, self._h_mouse_ref = h[6], h[7]
        else:                                 # 不带：退回「值句柄+1」
            self._h_kbd, self._h_mouse = h[4], h[5]
            self._h_kbd_ref, self._h_mouse_ref = self._h_kbd + 1, self._h_mouse + 1
        print("HID 句柄数 =", len(h), "kbd_ref =", self._h_kbd_ref,
              "mouse_ref =", self._h_mouse_ref)

        # 写入各只读特征的值
        self._ble.gatts_write(self._h_pnp,
                              struct.pack("<BHHH", 0x02, 0x1D6B, 0x0104, 0x0001))
        self._ble.gatts_write(self._h_batt, b"\x64")            # 100%
        self._ble.gatts_write(self._h_info,
                              struct.pack("<HBB", 0x0111, 0x00, 0x01))
        self._ble.gatts_write(self._h_map, _REPORT_MAP)
        self._ble.gatts_write(self._h_proto, b"\x01")           # Report Protocol

        # 报告引用描述符（用注册返回的真实句柄）
        self._ble.gatts_write(self._h_kbd_ref, struct.pack("<BB", 0x01, 0x01))   # ID1,输入
        self._ble.gatts_write(self._h_mouse_ref, struct.pack("<BB", 0x02, 0x01)) # ID2,输入

        self._advertise()

    # ---------- 配对密钥持久化 ----------
    def _load_secrets(self):
        try:
            with open(_SECRETS_FILE) as f:
                for k, v in json.load(f).items():
                    self._secrets[k] = bytes(v)
        except Exception:
            pass

    def _save_secrets(self):
        try:
            with open(_SECRETS_FILE, "w") as f:
                json.dump({k: list(v) for k, v in self._secrets.items()}, f)
        except Exception as e:
            print("保存密钥失败:", e)

    def _irq(self, event, data):
        if event == _IRQ_CENTRAL_CONNECT:
            conn, _, _ = data
            self._conn = conn
            self._encrypted = False
            print("已连接 conn =", conn)
            try:
                self._ble.gap_pair(conn)        # 外设主动发起配对，推动 host 加密
                print("已主动发起配对 gap_pair()")
            except Exception as e:
                print("gap_pair 不可用/失败（等 host 发起）:", e)
        elif event == _IRQ_CENTRAL_DISCONNECT:
            print("断开，重新广播")
            self._conn = None
            self._encrypted = False
            self._advertise()
        elif event == _IRQ_ENCRYPTION_UPDATE:
            conn, encrypted, auth, bond, key_size = data
            self._encrypted = bool(encrypted)
            print("加密更新 encrypted =", encrypted, "bonded =", bond)
        elif event == _IRQ_SET_SECRET:
            sec_type, key, value = data
            key = bytes(sec_type) + bytes(key)
            if value is None:
                self._secrets.pop(key, None)
            else:
                self._secrets[key] = bytes(value)
            self._save_secrets()
            return True
        elif event == _IRQ_GET_SECRET:
            sec_type, index, key = data
            if key is None:
                # 按 index 取（简化：不支持枚举，返回 None）
                return None
            v = self._secrets.get(bytes(sec_type) + bytes(key), None)
            return v
        return None

    def _advertise(self):
        payload = _adv_payload(_DEV_NAME, [bluetooth.UUID(0x1812)], 0x03C0)  # Generic HID
        self._ble.gap_advertise(100_000, adv_data=payload)
        print("广播中，设备名:", _DEV_NAME)

    # ---------- 发送报告 ----------
    def _notify(self, handle, report):
        if self._conn is None:
            return
        try:
            self._ble.gatts_notify(self._conn, handle, report)
        except Exception as e:
            print("notify 失败:", e)

    def tap_key(self, ch):
        kc = _KEY.get(ch.lower())
        if kc is None:
            return
        self._notify(self._h_kbd, struct.pack("8B", 0, 0, kc, 0, 0, 0, 0, 0))  # 按下
        time.sleep_ms(12)
        self._notify(self._h_kbd, b"\x00" * 8)                                 # 松开
        time.sleep_ms(12)

    def type_str(self, s):
        for ch in s:
            self.tap_key(ch)

    def mouse_move(self, dx, dy, wheel=0, buttons=0):
        self._notify(self._h_mouse,
                     struct.pack("Bbbb", buttons & 0xFF, dx, dy, wheel))

    @property
    def connected(self):
        return self._conn is not None

    @property
    def encrypted(self):
        return self._encrypted


def _square(hid, step=12, n=10):
    for dx, dy in ((step, 0), (0, step), (-step, 0), (0, -step)):
        for _ in range(n):
            hid.mouse_move(dx, dy)
            time.sleep_ms(15)


def main():
    print("=== BLE HID 鼠标+键盘示例 ===")
    hid = HID()
    print("请到电脑蓝牙设置里连接：", _DEV_NAME)
    typed = False
    loops = 0
    while True:
        if hid.connected:
            if not typed:
                time.sleep(2)                 # 等 host 完成配对/HID 建链
                if hid.connected:
                    print("开始演示  encrypted =", hid.encrypted)
                    hid.type_str("hello from esp32 ")
                    typed = True
            # 持续画方块，方便观察指针是否在动
            _square(hid)
            loops += 1
            print("方块圈数:", loops, " encrypted =", hid.encrypted)
        else:
            typed = False
            loops = 0
            time.sleep_ms(200)


main()
