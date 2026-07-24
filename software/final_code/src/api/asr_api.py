# -*- coding: utf-8 -*-
"""
字节跳动豆包流式语音识别 (ASR) WebSocket API 封装类
基于原生 socket + SSL 实现 WebSocket，不依赖外部库
专为 ESP32 MicroPython 设计

协议：WebSocket (wss://) + 自定义二进制帧
文档：火山引擎流式语音识别大模型

用法（低级 API，实时流式）:
    asr = ASREngine()
    asr.connect()
    asr.send_audio(chunk)          # 发送音频块
    result = asr.receive_result()  # 接收识别结果
    asr.send_last()                # 发送结束包
    asr.close()

用法（高级 API，同步）:
    for result in asr.recognize(audio_bytes):
        print(result["text"])

用法（高级 API，异步）:
    await asr.recognize_async(audio_iter, on_result)
"""

import socket
import ssl
import json
import binascii
import os
import time

try:
    import ustruct as struct
except ImportError:
    import struct

try:
    import uasyncio as asyncio
except ImportError:
    import asyncio


class ASREngine:
    """字节跳动豆包流式语音识别 WebSocket API 封装类"""

    # 消息类型
    MSG_FULL_CLIENT_REQUEST = 0x1   # 端上发送包含请求参数的 full client request
    MSG_AUDIO_ONLY_REQUEST   = 0x2   # 端上发送包含音频数据的 audio only request
    MSG_FULL_SERVER_RESPONSE = 0x9   # 服务端下发包含识别结果的 full server response
    MSG_SERVER_ERROR         = 0xF   # 服务端处理错误时下发的消息

    # 消息标志
    FLAG_NO_SEQUENCE   = 0x0   # header 后 4 字节不是 sequence
    FLAG_POS_SEQUENCE  = 0x1   # header 后 4 字节是正数 sequence
    FLAG_LAST_NO_SEQ   = 0x2   # 最后一包，不含 sequence
    FLAG_LAST_WITH_SEQ = 0x3   # 最后一包，含负数 sequence

    def __init__(
        self,
        api_key: str = "90256dce-2269-45ab-85f1-ae1184073433",
        resource_id: str = "volc.bigasr.sauc.duration",
        host: str = "openspeech.bytedance.com",
        path: str = "/api/v3/sauc/bigmodel_async",
        language: str = "zh-CN",
        sample_rate: int = 16000,
    ):
        """
        Args:
            api_key:      火山引擎控制台获取的 APP Key
            resource_id:  资源 ID（小时版/并发版，ASR 1.0/2.0）
            host:         服务地址
            path:         接口路径（bigmodel_async 为优化版，推荐）
            language:     默认语言
            sample_rate:  音频采样率（目前仅支持 16000）
        """
        self.api_key = api_key
        self.resource_id = resource_id
        self.host = host
        self.path = path
        self.language = language
        self.sample_rate = sample_rate

        self.sock = None          # 原始 socket（用于 settimeout）
        self.ssl_sock = None      # SSL 包装后的 socket
        self.connected = False
        self.sequence = 1         # 音频包序号，从 1 开始递增

    # ==================================================================
    # WebSocket 协议层
    # ==================================================================

    def _ws_connect(self):
        """建立 WebSocket 连接（TCP → SSL → HTTP 升级）"""
        # --- TCP 连接 ---
        addr = socket.getaddrinfo(self.host, 443)[0][-1]
        raw_sock = socket.socket()
        raw_sock.settimeout(10)
        raw_sock.connect(addr)

        # --- SSL 包装（复用 http_client.py 的兼容写法）---
        try:
            ctx = ssl.create_default_context()
            try:
                ctx.verify_mode = ssl.CERT_NONE
            except (AttributeError, ValueError):
                pass
            ssl_sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)
        except (AttributeError, NotImplementedError):
            ssl_sock = ssl.wrap_socket(raw_sock, server_hostname=self.host)

        self.sock = raw_sock
        self.ssl_sock = ssl_sock

        # --- HTTP Upgrade 请求 ---
        ws_key = self._generate_ws_key()
        request_id = self._generate_uuid()
        connect_id = self._generate_uuid()

        request = (
            "GET {} HTTP/1.1\r\n"
            "Host: {}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: {}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "X-Api-Key: {}\r\n"
            "X-Api-Resource-Id: {}\r\n"
            "X-Api-Request-Id: {}\r\n"
            "X-Api-Connect-Id: {}\r\n"
            "X-Api-Sequence: -1\r\n"
            "\r\n"
        ).format(
            self.path, self.host, ws_key,
            self.api_key, self.resource_id, request_id, connect_id
        )

        self.ssl_sock.write(request.encode("utf-8"))

        # --- 读取握手响应 ---
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self.ssl_sock.read(1024)
            if not chunk:
                break
            response += chunk

        status_line = response.split(b"\r\n")[0]
        if b"101" not in status_line:
            # 打印完整响应以便排查
            print("[ASR] 握手失败，完整响应:")
            print(response.decode("utf-8", "ignore"))
            raise OSError("WebSocket upgrade failed: " + status_line.decode("utf-8", "ignore"))

    def _ws_send(self, payload, opcode=0x02):
        """
        发送一个 WebSocket frame（客户端必须 mask）

        Args:
            payload: 帧负载 (bytes)
            opcode: 0x01=text, 0x02=binary, 0x08=close, 0x09=ping, 0x0A=pong
        """
        frame = bytearray()
        # FIN=1 + opcode
        frame.append(0x80 | opcode)

        length = len(payload)
        mask_bit = 0x80  # 客户端必须 mask

        if length < 126:
            frame.append(mask_bit | length)
        elif length < 65536:
            frame.append(mask_bit | 126)
            frame.extend(struct.pack(">H", length))
        else:
            frame.append(mask_bit | 127)
            frame.extend(struct.pack(">Q", length))

        # 4 字节 masking key
        mask_key = self._random_bytes(4)
        frame.extend(mask_key)

        # masked payload
        for i in range(length):
            frame.append(payload[i] ^ mask_key[i & 3])

        self.ssl_sock.write(frame)

    def _ws_recv(self):
        """
        接收一个 WebSocket frame

        Returns:
            (opcode, payload) 或 (None, None)
        """
        header = self._recv_exact(2)
        if not header or len(header) < 2:
            return None, None

        opcode = header[0] & 0x0F
        masked = header[1] & 0x80
        length = header[1] & 0x7F

        if length == 126:
            ext = self._recv_exact(2)
            if not ext or len(ext) < 2:
                return None, None
            length = struct.unpack(">H", ext)[0]
        elif length == 127:
            ext = self._recv_exact(8)
            if not ext or len(ext) < 8:
                return None, None
            length = struct.unpack(">Q", ext)[0]

        mask_key = None
        if masked:
            mask_key = self._recv_exact(4)
            if not mask_key:
                return None, None

        payload = self._recv_exact(length) if length > 0 else b""
        if payload is None:
            return None, None

        if masked and mask_key and payload:
            unmasked = bytearray(len(payload))
            for i in range(len(payload)):
                unmasked[i] = payload[i] ^ mask_key[i & 3]
            payload = bytes(unmasked)

        return opcode, payload

    def _recv_exact(self, n):
        """精确读取 n 个字节，超时或断开返回已读部分"""
        if n == 0:
            return b""
        buf = bytearray()
        while len(buf) < n:
            try:
                chunk = self.ssl_sock.read(n - len(buf))
            except OSError:
                # 超时
                return bytes(buf) if buf else None
            if chunk is None:
                # 非阻塞模式无数据
                continue
            if len(chunk) == 0:
                # 连接关闭
                return bytes(buf) if buf else None
            buf.extend(chunk)
        return bytes(buf)

    # ==================================================================
    # ASR 二进制协议层
    # ==================================================================

    def _build_header(self, msg_type, msg_flags, serialization=0x1, compression=0x0):
        """
        构建 4 字节协议 Header

        Args:
            msg_type:      消息类型 (MSG_*)
            msg_flags:     消息标志 (FLAG_*)
            serialization: 0x0=none, 0x1=json
            compression:   0x0=none, 0x1=gzip
        """
        b0 = 0x11  # protocol_version=1 | header_size=1 (1*4=4 bytes)
        b1 = (msg_type << 4) | msg_flags
        b2 = (serialization << 4) | compression
        b3 = 0x00
        return bytes([b0, b1, b2, b3])

    def _generate_ws_key(self):
        """生成 WebSocket Sec-WebSocket-Key（16 字节随机 base64）"""
        raw = self._random_bytes(16)
        return binascii.b2a_base64(raw).decode("ascii").strip()

    def _generate_uuid(self):
        """生成 UUID v4 格式字符串"""
        hex_chars = "0123456789abcdef"
        raw = ""
        for _ in range(32):
            raw += hex_chars[self._random_bytes(1)[0] % 16]
        return "{}-{}-4{}-8{}-{}".format(
            raw[:8], raw[8:12], raw[12:15],
            raw[15:18], raw[18:30]
        )

    @staticmethod
    def _random_bytes(n):
        """生成 n 个随机字节"""
        try:
            return os.urandom(n)
        except (AttributeError, NotImplementedError):
            import urandom
            return bytes([urandom.getrandbits(8) for _ in range(n)])

    # ==================================================================
    # 公共 API —— 低级接口（实时流式）
    # ==================================================================

    def connect(self, language=None):
        """
        建立 WebSocket 连接并发送初始配置（Full Client Request）

        Args:
            language: 语言代码 (zh-CN/en-US 等)，None 使用默认值

        Returns:
            bool: 是否成功
        """
        if language is None:
            language = self.language

        try:
            print("[ASR] 建立 WebSocket 连接...")
            self._ws_connect()
            print("[ASR] WebSocket 握手成功")
            self._send_full_request(language)

            # 读取服务端对 Full Client Request 的初始响应（确认连接成功）
            if self.ssl_sock:
                self.ssl_sock.settimeout(5)
            opcode, payload = self._ws_recv()
            if opcode is not None and payload and len(payload) >= 4:
                msg_type = (payload[1] >> 4) & 0x0F
                if msg_type == self.MSG_SERVER_ERROR:
                    # 解析错误信息
                    offset = 4
                    if len(payload) >= offset + 8:
                        error_code = struct.unpack(">I", payload[offset:offset + 4])[0]
                        offset += 4
                        error_msg_size = struct.unpack(">I", payload[offset:offset + 4])[0]
                        offset += 4
                        error_msg = payload[offset:offset + error_msg_size].decode("utf-8", "ignore")
                        raise OSError("ASR 服务端错误: code={} msg={}".format(error_code, error_msg))
                # msg_type == 0x9 表示正常确认，丢弃即可

            self.connected = True
            print("[ASR] 已发送初始配置，连接就绪")
            return True
        except Exception as e:
            print("[ASR] 连接异常: {}".format(e))
            self.close()
            return False

    def _send_full_request(self, language):
        """发送 Full Client Request（JSON 参数配置）"""
        payload = {
            "user": {"uid": "esp32"},
            "audio": {
                "format": "pcm",
                "rate": self.sample_rate,
                "bits": 16,
                "channel": 1,
            },
            "request": {
                "model_name": "bigmodel",
                "enable_itn": True,
                "enable_punc": True,
                "result_type": "single",  # 增量返回
            }
        }

        if language:
            payload["audio"]["language"] = language

        payload_bytes = json.dumps(payload).encode("utf-8")

        # Header: full client request, no flags, JSON, no compression
        header = self._build_header(
            self.MSG_FULL_CLIENT_REQUEST,
            self.FLAG_NO_SEQUENCE,
            serialization=0x1,
            compression=0x0
        )

        # Payload size (big-endian uint32)
        payload_size = struct.pack(">I", len(payload_bytes))

        # 组装二进制消息: header(4B) + payload_size(4B) + payload
        message = header + payload_size + payload_bytes

        # 通过 WebSocket binary frame 发送
        self._ws_send(message)

    def send_audio(self, audio_chunk):
        """
        发送一个音频数据包

        Args:
            audio_chunk: PCM 音频数据 (bytes)
                         建议每包 100~200ms（@16kHz/16bit/mono = 3200~6400 字节）

        Returns:
            bool: 是否发送成功
        """
        if not self.connected:
            return False

        try:
            # Header: audio only, flags=0 (不含 sequence，由服务端自动分配)
            # 参照协议文档示例: flags=0b0000
            header = self._build_header(
                self.MSG_AUDIO_ONLY_REQUEST,
                self.FLAG_NO_SEQUENCE,
                serialization=0x0,
                compression=0x0
            )

            # Payload size (4B, big-endian uint32)
            payload_size = struct.pack(">I", len(audio_chunk))

            # 组装: header(4B) + payload_size(4B) + payload
            message = header + payload_size + audio_chunk

            self._ws_send(message)

            return True

        except Exception as e:
            print("[ASR] 发送音频异常: {}".format(e))
            return False

    def send_last(self):
        """
        发送最后一包（负包），通知服务端音频结束。
        发送后仍需调用 receive_result() 获取最终识别结果。
        """
        if not self.connected:
            return

        try:
            # Header: audio only, flags=2 (最后一包, 不含 sequence)
            # 与协议示例一致: flags=0b0010 表示 header 后直接是 payload_size
            header = self._build_header(
                self.MSG_AUDIO_ONLY_REQUEST,
                self.FLAG_LAST_NO_SEQ,
                serialization=0x0,
                compression=0x0
            )

            # 空 payload
            payload_size = struct.pack(">I", 0)

            message = header + payload_size

            self._ws_send(message)

            print("[ASR] 已发送最后一包")

        except Exception as e:
            print("[ASR] 发送最后一包异常: {}".format(e))

    def receive_result(self, timeout_ms=200):
        """
        接收识别结果

        Args:
            timeout_ms: 超时时间（毫秒）
                        >0: 阻塞最多 timeout_ms
                        0:  非阻塞

        Returns:
            dict: 识别结果 {"text": str, "utterances": list, "is_last": bool, "raw": dict}
            None: 无数据或超时
        """
        if not self.connected:
            return None

        try:
            # 设置 socket 超时（SSL socket 上设置）
            timeout_s = timeout_ms / 1000.0 if timeout_ms > 0 else 0.001
            if self.ssl_sock:
                self.ssl_sock.settimeout(timeout_s)
            elif self.sock:
                self.sock.settimeout(timeout_s)

            opcode, payload = self._ws_recv()
            if opcode is None or payload is None:
                return None

            # WebSocket 关闭帧
            if opcode == 0x08:
                print("[ASR] 服务端关闭连接")
                self.connected = False
                return None

            # WebSocket Ping → 回 Pong
            if opcode == 0x09:
                try:
                    self._ws_send(payload, opcode=0x0A)
                except Exception:
                    pass
                return None

            if len(payload) < 4:
                return None

            # --- 解析 ASR 二进制协议 ---
            msg_type = (payload[1] >> 4) & 0x0F
            msg_flags = payload[1] & 0x0F
            serialization = (payload[2] >> 4) & 0x0F
            compression = payload[2] & 0x0F

            offset = 4  # 跳过 4 字节 header

            # 错误响应 (msg_type = 0xF)
            if msg_type == self.MSG_SERVER_ERROR:
                if len(payload) >= offset + 8:
                    error_code = struct.unpack(">I", payload[offset:offset + 4])[0]
                    offset += 4
                    error_msg_size = struct.unpack(">I", payload[offset:offset + 4])[0]
                    offset += 4
                    error_msg = payload[offset:offset + error_msg_size].decode("utf-8", "ignore")
                    print("[ASR] 错误 code={} msg={}".format(error_code, error_msg))
                return None

            # 正常响应 (msg_type = 0x9)
            if msg_type == self.MSG_FULL_SERVER_RESPONSE:
                # Sequence (4B) — flags bit 0 为 1 时存在
                sequence = 0
                if msg_flags & 0x01:
                    if len(payload) < offset + 4:
                        return None
                    sequence = struct.unpack(">i", payload[offset:offset + 4])[0]
                    offset += 4

                # Payload size (4B)
                if len(payload) < offset + 4:
                    return None
                psize = struct.unpack(">I", payload[offset:offset + 4])[0]
                offset += 4

                # Payload
                if psize > 0 and len(payload) >= offset + psize:
                    payload_data = payload[offset:offset + psize]
                else:
                    payload_data = b""

                # 解压（如果服务端压缩了）
                if compression == 0x1 and payload_data:
                    payload_data = self._decompress(payload_data)

                # 解析 JSON
                try:
                    result = json.loads(payload_data.decode("utf-8"))
                except Exception:
                    return None

                text = result.get("result", {}).get("text", "")
                utterances = result.get("result", {}).get("utterances", [])
                is_last = bool(msg_flags & 0x02) or sequence < 0

                return {
                    "text": text,
                    "utterances": utterances,
                    "is_last": is_last,
                    "sequence": sequence,
                    "raw": result,
                }

            return None

        except Exception:
            return None

    def close(self):
        """关闭连接，释放资源"""
        self.connected = False

        # 发送 WebSocket close frame
        if self.ssl_sock:
            try:
                self._ws_send(b"", opcode=0x08)
            except Exception:
                pass

        try:
            if self.ssl_sock:
                self.ssl_sock.close()
        except Exception:
            pass

        try:
            if self.sock:
                self.sock.close()
        except Exception:
            pass

        self.ssl_sock = None
        self.sock = None
        self.sequence = 1

        print("[ASR] 连接已关闭")

    # ==================================================================
    # 公共 API —— 高级接口
    # ==================================================================

    def recognize(self, audio_data, chunk_size=3200):
        """
        同步识别完整音频数据（非实时，适合离线识别）

        Args:
            audio_data: 完整 PCM 音频数据 (bytes)
            chunk_size: 每包字节数（默认 3200 = 200ms @16kHz/16bit/mono）

        Yields:
            dict: 识别结果
        """
        if not self.connect():
            return

        try:
            offset = 0
            total = len(audio_data)

            while offset < total:
                end = min(offset + chunk_size, total)
                chunk = audio_data[offset:end]
                self.send_audio(chunk)
                offset = end

                # 尝试接收实时结果
                result = self.receive_result(timeout_ms=50)
                if result:
                    yield result

                time.sleep(0.1)  # 100ms 发包间隔

            # 发送最后一包
            self.send_last()

            # 接收剩余结果
            while True:
                result = self.receive_result(timeout_ms=1000)
                if result:
                    yield result
                    if result.get("is_last"):
                        break
                else:
                    break

        except Exception as e:
            print("[ASR] 识别异常: {}".format(e))
        finally:
            self.close()

    async def recognize_async(self, audio_iterator, on_result):
        """
        异步流式识别：从 audio_iterator 获取音频块，每收到结果调用 on_result

        Args:
            audio_iterator: async generator，每次 yield 一个 bytes 音频块
            on_result:      回调函数，参数为识别结果 dict
        """
        if not self.connect():
            return

        try:
            async for chunk in audio_iterator:
                self.send_audio(chunk)
                await asyncio.sleep_ms(1)

                # 非阻塞检查结果
                result = self.receive_result(timeout_ms=10)
                if result:
                    on_result(result)

            # 发送最后一包
            self.send_last()

            # 接收剩余结果
            while True:
                result = self.receive_result(timeout_ms=1000)
                if result:
                    on_result(result)
                    if result.get("is_last"):
                        break
                else:
                    break

        except Exception as e:
            print("[ASR] 异步识别异常: {}".format(e))
        finally:
            self.close()

    # ==================================================================
    # 内部工具
    # ==================================================================

    @staticmethod
    def _decompress(data):
        """尝试 gzip 解压（如果 MicroPython 支持）"""
        try:
            import uzlib
            # -15 表示 raw deflate；gzip 格式需要跳过 10 字节头
            # 先尝试 gzip 格式
            if len(data) > 10 and data[0] == 0x1F and data[1] == 0x8B:
                return uzlib.decompress(data, 31)  # 31 = gzip (15 + 16)
            return uzlib.decompress(data, -15)
        except ImportError:
            try:
                import gzip
                return gzip.decompress(data)
            except ImportError:
                print("[ASR] 警告: 收到压缩数据但无法解压")
                return data
        except Exception:
            return data


# ============ 使用示例 ============
if __name__ == "__main__":
    import wave

    # 创建 ASR 引擎
    asr = ASREngine()

    # --- 示例：识别本地 WAV 文件 ---
    wav_file = r"C:\Users\asndj\Desktop\silicon-life\software\api\tts\demo_001.wav"

    try:
        with wave.open(wav_file, "rb") as wf:
            sample_rate = wf.getframerate()
            audio_data = wf.readframes(wf.getnframes())

        print("[ASR] 原始音频: {}Hz, {:.1f}s".format(
            sample_rate, len(audio_data) / sample_rate / 2
        ))

        # ASR 只支持 16kHz，如果源音频不是 16kHz 需要重采样
        if sample_rate != 16000:
            print("[ASR] 重采样 {}Hz -> 16000Hz".format(sample_rate))
            n = len(audio_data) // 2
            samples = struct.unpack("<{}h".format(n), audio_data[:n * 2])
            ratio = 16000.0 / sample_rate
            out_len = int(n * ratio)
            resampled = []
            for i in range(out_len):
                pos = i / ratio
                idx = int(pos)
                frac = pos - idx
                if idx + 1 < n:
                    val = int(samples[idx] * (1 - frac) + samples[idx + 1] * frac)
                else:
                    val = samples[idx]
                resampled.append(max(-32768, min(32767, val)))
            audio_data = struct.pack("<{}h".format(len(resampled)), *resampled)

        print("[ASR] 音频时长: {:.1f}s".format(len(audio_data) / 16000 / 2))

        for result in asr.recognize(audio_data):
            text = result.get("text", "")
            is_last = result.get("is_last", False)
            if text:
                print("[ASR] {}{}".format(
                    "[最终] " if is_last else "[实时] ",
                    text
                ))

    except FileNotFoundError:
        print("[ASR] 请准备 test.wav 文件")
    except Exception as e:
        print("[ASR] 异常: {}".format(e))
