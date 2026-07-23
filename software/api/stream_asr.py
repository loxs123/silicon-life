# -*- coding: utf-8 -*-
import asyncio
import json
import uuid
import struct
import gzip
from typing import Optional, Callable, AsyncGenerator
import websockets


class StreamASREngine:
    """字节跳动豆包流式语音识别 API 封装类"""

    def __init__(
        self,
        api_key: str = "90256dce-2269-45ab-85f1-ae1184073433",
        resource_id: str = "volc.seedasr.sauc.duration",
        mode: str = "bigmodel"  # bigmodel / bigmodel_nostream / bigmodel_async
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        
        # 根据模式选择接口地址
        if mode == "bigmodel":
            self.ws_url = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"
        elif mode == "bigmodel_nostream":
            self.ws_url = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
        elif mode == "bigmodel_async":
            self.ws_url = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_async"
        else:
            raise ValueError(f"不支持的 mode: {mode}")

    def _build_header(
        self,
        message_type: int,
        message_type_specific_flags: int,
        serialization_method: int = 1,
        compression: int = 1
    ) -> bytes:
        """
        构建 4 字节 Header
        
        Args:
            message_type: 消息类型 (1=full client request, 2=audio only, 9=full server response, 15=error)
            message_type_specific_flags: 消息类型特定标志
            serialization_method: 序列化方法 (0=none, 1=json)
            compression: 压缩方法 (0=none, 1=gzip)
        
        Returns:
            bytes: 4 字节 header
        """
        # Protocol version (4 bits) + Header size (4 bits)
        byte0 = (0b0001 << 4) | 0b0001  # version 1, header size 4
        
        # Message type (4 bits) + Message type specific flags (4 bits)
        byte1 = (message_type << 4) | message_type_specific_flags
        
        # Message serialization method (4 bits) + Message compression (4 bits)
        byte2 = (serialization_method << 4) | compression
        
        # Reserved (8 bits)
        byte3 = 0
        
        return bytes([byte0, byte1, byte2, byte3])

    def _build_full_client_request(
        self,
        language: Optional[str] = None,
        enable_punc: bool = True,
        enable_itn: bool = True,
        enable_ddc: bool = False,
        show_utterances: bool = False,
        result_type: str = "full"
    ) -> bytes:
        """
        构建完整客户端请求（包含参数配置）
        
        Args:
            language: 语言代码
            enable_punc: 启用标点
            enable_itn: 启用文本规范化
            enable_ddc: 启用语义顺滑
            show_utterances: 输出分句信息
            result_type: 结果返回方式 (full=全量, single=增量)
        
        Returns:
            bytes: 完整请求消息（含 header）
        """
        # 构建 payload
        payload = {
            "user": {
                "uid": "user123"
            },
            "audio": {
                "format": "wav",
                "rate": 16000,
                "bits": 16,
                "channel": 1
            },
            "request": {
                "model_name": "bigmodel",
                "enable_itn": enable_itn,
                "enable_punc": enable_punc,
                "enable_ddc": enable_ddc,
                "show_utterances": show_utterances,
                "result_type": result_type
            }
        }
        
        if language:
            payload["audio"]["language"] = language
        
        # 序列化 JSON
        payload_bytes = json.dumps(payload).encode('utf-8')
        
        # Gzip 压缩
        compressed_payload = gzip.compress(payload_bytes)
        
        # 构建 header (message_type=1, flags=0, serialization=JSON, compression=Gzip)
        header = self._build_header(
            message_type=0b0001,
            message_type_specific_flags=0b0000,
            serialization_method=0b0001,
            compression=0b0001
        )
        
        # Payload size (4 bytes, big endian)
        payload_size = struct.pack('>I', len(compressed_payload))
        
        return header + payload_size + compressed_payload

    def _build_audio_request(
        self,
        audio_data: bytes,
        sequence: int = 0,
        is_last: bool = False
    ) -> bytes:
        """
        构建音频数据请求
        
        Args:
            audio_data: 音频数据（PCM/WAV）
            sequence: 序列号
            is_last: 是否最后一包
        
        Returns:
            bytes: 音频请求消息
        """
        # Gzip 压缩音频
        compressed_audio = gzip.compress(audio_data)
        
        # 构建 header (message_type=2)
        if is_last:
            # 最后一包：flags=2
            header = self._build_header(
                message_type=0b0010,
                message_type_specific_flags=0b0010,
                serialization_method=0b0000,
                compression=0b0001
            )
        else:
            # 普通包：flags=1 (带 sequence)
            header = self._build_header(
                message_type=0b0010,
                message_type_specific_flags=0b0001,
                serialization_method=0b0000,
                compression=0b0001
            )
        
        # Payload size (4 bytes, big endian)
        payload_size = struct.pack('>I', len(compressed_audio))
        
        # Sequence (4 bytes, big endian)
        sequence_bytes = struct.pack('>i', sequence)
        
        return header + sequence_bytes + payload_size + compressed_audio

    def _parse_response(self, data: bytes) -> dict:
        """
        解析服务端响应
        
        Args:
            data: WebSocket 接收的二进制数据
        
        Returns:
            dict: 解析后的响应数据
        """
        if len(data) < 4:
            return {"error": "数据长度不足"}
        
        # 解析 header
        byte0 = data[0]
        byte1 = data[1]
        byte2 = data[2]
        
        message_type = (byte1 >> 4) & 0x0F
        message_type_specific_flags = byte1 & 0x0F
        serialization_method = (byte2 >> 4) & 0x0F
        compression = byte2 & 0x0F
        
        result = {
            "message_type": message_type,
            "flags": message_type_specific_flags
        }
        
        # 错误消息 (message_type=15)
        if message_type == 0b1111:
            if len(data) >= 12:
                error_code = struct.unpack('>I', data[4:8])[0]
                error_msg_size = struct.unpack('>I', data[8:12])[0]
                if len(data) >= 12 + error_msg_size:
                    error_msg = data[12:12+error_msg_size].decode('utf-8')
                    result["error_code"] = error_code
                    result["error_msg"] = error_msg
            return result
        
        # 正常响应 (message_type=9)
        if message_type == 0b1001:
            offset = 4
            
            # 读取 sequence (4 bytes)
            if len(data) >= offset + 4:
                sequence = struct.unpack('>I', data[offset:offset+4])[0]
                result["sequence"] = sequence
                offset += 4
            
            # 读取 payload size (4 bytes)
            if len(data) >= offset + 4:
                payload_size = struct.unpack('>I', data[offset:offset+4])[0]
                offset += 4
                
                # 读取 payload
                if len(data) >= offset + payload_size:
                    payload_data = data[offset:offset+payload_size]
                    
                    # 解压
                    if compression == 0b0001:
                        try:
                            payload_data = gzip.decompress(payload_data)
                        except Exception as e:
                            result["decompress_error"] = str(e)
                    
                    # 解析 JSON
                    if serialization_method == 0b0001:
                        try:
                            payload_str = payload_data.decode('utf-8')
                            result["payload"] = json.loads(payload_str)
                        except Exception as e:
                            result["parse_error"] = str(e)
                            result["raw_payload"] = payload_data
                    else:
                        result["raw_payload"] = payload_data
        
        return result

    async def recognize_stream(
        self,
        audio_generator: AsyncGenerator[bytes, None],
        language: Optional[str] = None,
        enable_punc: bool = True,
        enable_itn: bool = True,
        on_result: Optional[Callable[[str, bool], None]] = None
    ) -> str:
        """
        流式识别音频
        
        Args:
            audio_generator: 异步音频数据生成器（每次返回 100-200ms 音频数据）
            language: 语言代码
            enable_punc: 启用标点
            enable_itn: 启用文本规范化
            on_result: 实时结果回调函数 on_result(text, is_final)
        
        Returns:
            str: 最终识别文本
        """
        # 生成请求 ID
        request_id = str(uuid.uuid4())
        
        # WebSocket headers
        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": request_id,
            "X-Api-Sequence": "-1"
        }
        
        full_text = ""
        
        try:
            # 建立 WebSocket 连接
            async with websockets.connect(
                self.ws_url,
                extra_headers=headers,
                ping_interval=None
            ) as ws:
                print(f"[连接] WebSocket 已建立，Request ID: {request_id}")
                
                # 发送 full client request
                full_request = self._build_full_client_request(
                    language=language,
                    enable_punc=enable_punc,
                    enable_itn=enable_itn
                )
                await ws.send(full_request)
                print(f"[发送] Full client request")
                
                # 接收初始响应
                response_data = await ws.recv()
                response = self._parse_response(response_data)
                print(f"[接收] 初始响应: sequence={response.get('sequence')}")
                
                # 发送音频数据
                sequence = 0
                async for audio_chunk in audio_generator:
                    # 发送音频包
                    audio_request = self._build_audio_request(
                        audio_data=audio_chunk,
                        sequence=sequence,
                        is_last=False
                    )
                    await ws.send(audio_request)
                    sequence += 1
                    
                    # 接收响应
                    try:
                        response_data = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        response = self._parse_response(response_data)
                        
                        # 提取识别文本
                        payload = response.get("payload", {})
                        if isinstance(payload, dict):
                            text = payload.get("result", {}).get("text", "")
                            if text:
                                full_text = text
                                # 回调
                                if on_result:
                                    is_final = response.get("flags") == 0b0011
                                    on_result(text, is_final)
                                print(f"[识别] {text}")
                    except asyncio.TimeoutError:
                        pass
                
                # 发送最后一包
                last_request = self._build_audio_request(
                    audio_data=b"",
                    sequence=-1,
                    is_last=True
                )
                await ws.send(last_request)
                print(f"[发送] 最后音频包")
                
                # 接收最终响应
                while True:
                    try:
                        response_data = await asyncio.wait_for(ws.recv(), timeout=5.0)
                        response = self._parse_response(response_data)
                        
                        payload = response.get("payload", {})
                        if isinstance(payload, dict):
                            text = payload.get("result", {}).get("text", "")
                            if text:
                                full_text = text
                                if on_result:
                                    on_result(text, True)
                                print(f"[最终] {text}")
                        
                        # 检查是否最后一包
                        if response.get("flags") == 0b0011:
                            break
                    except asyncio.TimeoutError:
                        break
        
        except Exception as e:
            print(f"[异常] {e}")
        
        return full_text


# ============ 使用示例 ============
if __name__ == "__main__":
    async def audio_generator_example():
        """示例：从文件读取音频并分块返回"""
        import wave
        
        wav_file = "test.wav"
        
        if not os.path.exists(wav_file):
            print(f"[错误] 文件不存在: {wav_file}")
            return
        
        with wave.open(wav_file, 'rb') as wf:
            # 每次读取 3200 字节（约 200ms @ 16kHz）
            chunk_size = 3200
            
            while True:
                chunk = wf.readframes(chunk_size // 2)
                if not chunk:
                    break
                yield chunk
                await asyncio.sleep(0.02)  # 20ms 间隔
    
    async def main():
        asr = StreamASREngine(
            api_key="90256dce-2269-45ab-85f1-ae1184073433",
            resource_id="volc.seedasr.sauc.duration",
            mode="bigmodel_async"  # 双向流式优化版
        )
        
        def on_result(text: str, is_final: bool):
            status = "[最终]" if is_final else "[实时]"
            print(f"{status} {text}")
        
        # 流式识别
        text = await asr.recognize_stream(
            audio_generator=audio_generator_example(),
            language="zh-CN",
            on_result=on_result
        )
        
        print(f"\n[完成] 识别结果: {text}")
    
    import os
    asyncio.run(main())