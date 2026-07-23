# stream_asr_esp32.py —— ESP32 MicroPython 流式语音识别客户端
# 使用原生 socket + ussl 实现 WebSocket，不依赖 websockets 库
#
# 功能：
#   - 连接火山引擎流式 ASR WebSocket 服务
#   - 实时发送音频数据（100-200ms/包）
#   - 实时接收识别结果
#   - 支持打断控制
#
# 使用：
#   from stream_asr_esp32 import StreamASR
#   asr = StreamASR()
#   asr.start(lambda text, is_final: print(text))
#   # 发送音频数据（从 I2S 麦克风）
#   asr.send_audio(chunk)
#   asr.stop()

import usocket
import ussl
import ustruct
import ujson
import uzlib
import ubinascii
import urandom
import time


class StreamASR:
    """ESP32 流式语音识别客户端"""

    def __init__(
        self,
        api_key="90256dce-2269-45ab-85f1-ae1184073433",
        resource_id="volc.seedasr.sauc.duration",
        host="openspeech.bytedance.com",
        path="/api/v3/sauc/bigmodel_async"
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        self.host = host
        self.path = path

        self.sock = None
        self.ssl_sock = None
        self.connected = False
        self.sequence = 0

    def _generate_uuid(self):
        """生成简单 UUID"""
        hex_chars = "0123456789abcdef"
        uuid_str = ""
        for i in range(32):
            uuid_str += hex_chars[urandom.getrandbits(4)]
        return uuid_str[:8] + "-" + uuid_str[:4] + "-4" + uuid_str[:3] + "-8" + uuid_str[:3] + "-" + uuid_str[:12]

    def _build_header(self, msg_type, msg_flags, serialization=1, compression=1):
        """
        构建 4 字节 Header
        msg_type: 1=full client request, 2=audio only, 9=server response
        msg_flags: 0=普通, 1=带sequence, 2=最后一包, 3=最后一包带sequence
        serialization: 0=none, 1=json
        compression: 0=none, 1=gzip
        """
        b0 = 0b00010001  # version=1, header_size=1(4字节)
        b1 = (msg_type << 4) | msg_flags
        b2 = (serialization << 4) | compression
        b3 = 0
        return bytes([b0, b1, b2, b3])

    def _gzip_compress(self, data):
        """Gzip 压缩（ESP32 简化版）"""
        try:
            return uzlib.compress(data, 9)
        except:
            # 如果压缩失败，返回原始数据
            return data

    def _gzip_decompress(self, data):
        """Gzip 解压"""
        try:
            return uzlib.decompress(data, -15)  # -15 = raw deflate
        except:
            return data

    def connect(self, language="zh-CN"):
        """
        建立 WebSocket 连接并发送初始请求
        
        Args:
            language: 语言代码 (zh-CN/en-US 等)
        
        Returns:
            bool: 是否成功建立连接
        """
        try:
            print("[ASR] 建立 WebSocket 连接...")

            # 生成请求 ID
            request_id = self._generate_uuid()

            # HTTP upgrade 请求
            http_request = (
                "GET {} HTTP/1.1\r\n"
                "Host: {}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                "Sec-WebSocket-Key: {}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "X-Api-Key: {}\r\n"
                "X-Api-Resource-Id: {}\r\n"
                "X-Api-Request-Id: {}\r\n"
                "X-Api-Sequence: -1\r\n"
                "\r\n"
            ).format(
                self.path,
                self.host,
                ubinascii.b2a_base64(request_id.encode()).decode().strip(),
                self.api_key,
                self.resource_id,
                request_id
            )

            # 建立 TCP 连接
            addr = usocket.getaddrinfo(self.host, 443)[0][-1]
            self.sock = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
            self.sock.connect(addr)

            # SSL 加密
            self.ssl_sock = ussl.wrap_socket(self.sock, server_hostname=self.host)

            # 发送 HTTP upgrade 请求
            self.ssl_sock.write(http_request.encode())

            # 读取响应（简化：只检查是否包含 "101"）
            response = b""
            while b"\r\n\r\n" not in response:
                chunk = self.ssl_sock.read(1024)
                if not chunk:
                    break
                response += chunk

            if b"101" not in response:
                print("[ASR] WebSocket upgrade 失败")
                return False

            print("[ASR] WebSocket 已建立")

            # 发送 full client request
            self._send_full_request(language)

            self.connected = True
            return True

        except Exception as e:
            print(f"[ASR] 连接异常: {e}")
            return False

    def _send_full_request(self, language):
        """发送完整客户端请求（参数配置）"""
        payload = {
            "user": {"uid": "esp32"},
            "audio": {
                "format": "wav",
                "rate": 16000,
                "bits": 16,
                "channel": 1
            },
            "request": {
                "model_name": "bigmodel",
                "enable_itn": True,
                "enable_punc": True,
                "result_type": "single"  # 增量返回
            }
        }

        if language:
            payload["audio"]["language"] = language

        # JSON 序列化 + Gzip 压缩
        payload_bytes = ujson.dumps(payload).encode()
        compressed = self._gzip_compress(payload_bytes)

        # 构建 header
        header = self._build_header(0b0001, 0b0000, 1, 1)

        # Payload size (big endian)
        payload_size = ustruct.pack(">I", len(compressed))

        # 组装消息
        message = header + payload_size + compressed

        # WebSocket frame 封装
        self._send_websocket_frame(message)

        print("[ASR] 已发送 Full Client Request")

    def _send_websocket_frame(self, payload):
        """
        发送 WebSocket frame（简化版，仅支持小数据包 < 126 字节）
        实际场景需要支持更长数据
        """
        # FIN=1, opcode=0x02 (binary)
        frame = bytearray()
        frame.append(0x82)  # FIN + binary frame

        # Payload length
        length = len(payload)
        if length < 126:
            frame.append(length)
        elif length < 65536:
            frame.append(126)
            frame.extend(ustruct.pack(">H", length))
        else:
            frame.append(127)
            frame.extend(ustruct.pack(">Q", length))

        # Payload
        frame.extend(payload)

        self.ssl_sock.write(frame)

    def send_audio(self, audio_chunk):
        """
        发送音频数据
        
        Args:
            audio_chunk: 音频数据（PCM/WAV，建议 100-200ms）
        """
        if not self.connected:
            return False

        try:
            # Gzip 压缩
            compressed = self._gzip_compress(audio_chunk)

            # 构建 header (audio only, flags=1 表示带 sequence)
            header = self._build_header(0b0010, 0b0001, 0, 1)

            # Sequence (big endian, signed)
            seq_bytes = ustruct.pack(">i", self.sequence)

            # Payload size
            payload_size = ustruct.pack(">I", len(compressed))

            # 组装消息
            message = header + seq_bytes + payload_size + compressed

            # WebSocket frame 发送
            self._send_websocket_frame(message)

            self.sequence += 1
            return True

        except Exception as e:
            print(f"[ASR] 发送音频异常: {e}")
            return False

    def send_last(self):
        """发送最后一包（空包，flags=2）"""
        if not self.connected:
            return

        try:
            header = self._build_header(0b0010, 0b0010, 0, 1)
            seq_bytes = ustruct.pack(">i", -1)
            payload_size = ustruct.pack(">I", 0)

            message = header + seq_bytes + payload_size
            self._send_websocket_frame(message)

            print("[ASR] 已发送最后一包")

        except Exception as e:
            print(f"[ASR] 发送最后一包异常: {e}")

    def receive_result(self, timeout_ms=100):
        """
        接收识别结果（非阻塞）
        
        Args:
            timeout_ms: 超时时间（毫秒）
        
        Returns:
            str: 识别文本，None 表示无数据
        """
        if not self.connected:
            return None

        try:
            # 设置超时
            self.sock.settimeout(timeout_ms / 1000.0)

            # 读取 WebSocket frame header
            header = self.ssl_sock.read(2)
            if not header or len(header) < 2:
                return None

            opcode = header[0] & 0x0F
            length = header[1] & 0x7F

            if length == 126:
                ext_len = self.ssl_sock.read(2)
                length = ustruct.unpack(">H", ext_len)[0]

            # 读取 payload
            payload = self.ssl_sock.read(length)
            if not payload:
                return None

            # 解析 ASR 协议
            if len(payload) < 4:
                return None

            # 解析 header
            msg_type = (payload[1] >> 4) & 0x0F

            # message_type = 9 (server response)
            if msg_type == 0b1001:
                offset = 4

                # Sequence (4 bytes)
                if len(payload) >= offset + 4:
                    offset += 4

                # Payload size (4 bytes)
                if len(payload) >= offset + 4:
                    psize = ustruct.unpack(">I", payload[offset:offset+4])[0]
                    offset += 4

                    # Payload
                    if len(payload) >= offset + psize:
                        payload_data = payload[offset:offset+psize]

                        # 解压
                        decompressed = self._gzip_decompress(payload_data)

                        # 解析 JSON
                        try:
                            result = ujson.loads(decompressed)
                            text = result.get("result", {}).get("text", "")
                            return text if text else None
                        except:
                            return None

            return None

        except Exception as e:
            # 超时或其他错误，返回 None
            return None

    def close(self):
        """关闭连接"""
        self.connected = False

        try:
            if self.ssl_sock:
                self.ssl_sock.close()
        except:
            pass

        try:
            if self.sock:
                self.sock.close()
        except:
            pass

        print("[ASR] 连接已关闭")


# ============ 使用示例 ============
if __name__ == "__main__":
    # 示例：流式识别流程
    # 实际使用时，从 I2S 麦克风读取音频数据
    
    asr = StreamASR()
    
    if asr.connect(language="zh-CN"):
        print("开始识别...")
        
        # 模拟发送音频数据（实际应从 I2S 读取）
        # for i in range(50):  # 5秒音频
        #     chunk = mic_i2s.read(3200)  # 200ms
        #     asr.send_audio(chunk)
        #     
        #     # 接收实时结果
        #     text = asr.receive_result()
        #     if text:
        #         print(f"实时: {text}")
        #     
        #     time.sleep(0.1)
        
        # 发送最后一包
        asr.send_last()
        
        # 接收最终结果
        for _ in range(10):
            text = asr.receive_result(timeout_ms=500)
            if text:
                print(f"最终: {text}")
        
        asr.close()