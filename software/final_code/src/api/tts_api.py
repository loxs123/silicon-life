# -*- coding: utf-8 -*-
import json
import binascii
import os
import time
import re

try:
    import uasyncio as asyncio
except ImportError:
    import asyncio

from .http_client import StreamingClient


class TTSEngine:
    """字节跳动 Seed-TTS API 封装类"""

    def __init__(
        self,
        api_key: str = "90256dce-2269-45ab-85f1-ae1184073433",
        resource_id: str = "seed-tts-2.0",
        speaker: str = "zh_female_vv_uranus_bigtts",
        output_dir: str = "tts",
        sample_rate: int = 16000,
        control_file: str = "tts_control.txt"
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        self.speaker = speaker
        self.output_dir = output_dir
        self.sample_rate = sample_rate
        self.control_file = control_file  # 控制文件路径
        self.url = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"

    def tts(
        self,
        text: str,
        additions: dict = None
    ):
        """
        单段文本生成单个 WAV 文件
        
        Args:
            text: 要转换的文本
            additions: 可选的附加参数
        
        Returns:
            audio_data: 音频文件
        """

        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.resource_id,
            "Content-Type": "application/json",
            "Connection": "keep-alive",
            "X-Control-Require-Usage-Tokens-Return": "*"
        }

        if additions is None:
            additions = {
                "disable_markdown_filter": False,
                "disable_emoji_filter": False,
                "enable_latex_tn": True,
                "context_texts": ["请说慢一些"]
            }

        additions_json = json.dumps(additions)

        payload = {
            "req_params": {
                "text": text,
                "speaker": self.speaker,
                "additions": additions_json,
                "audio_params": {
                    "format": "wav",
                    "sample_rate": self.sample_rate,
                    "enable_subtitle": False  # 关闭字幕以减少数据量
                }
            }
        }

        client = StreamingClient()
        audio_data = bytearray()
        start_time = time.time()

        try:
            remaining = client.post_stream(
                url=self.url,
                host="openspeech.bytedance.com",
                port=443,
                headers=headers,
                payload=payload
            )
            for chunk in client.iter_lines(remaining):
                if not chunk:
                    continue

                data = json.loads(chunk)

                if "data" in data and data["data"]:
                    chunk_audio = binascii.a2b_base64(data["data"])
                    yield chunk_audio

                # 正常结束
                if data.get("code", 0) == 20000000:
                    break

                # 错误
                if data.get("code", 0) > 0:
                    print(f"[错误] API 返回错误: {data}")
                    return None

        except Exception as e:
            print(f"[异常] {e}")
            return None
        finally:
            client.close()

    async def tts_async(self, text, on_audio, additions=None):
        """
        异步版 tts()，每收到一段音频调用 on_audio(bytes)。
        等待网络数据时让出事件循环，可与 I2S 播放并行。
        （MicroPython 不支持 async generator，故用回调代替 yield）
        """
        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.resource_id,
            "Content-Type": "application/json",
            "Connection": "keep-alive",
            "X-Control-Require-Usage-Tokens-Return": "*"
        }

        if additions is None:
            additions = {
                "disable_markdown_filter": False,
                "disable_emoji_filter": False,
                "enable_latex_tn": True,
                "context_texts": ["请说慢一些"]
            }

        additions_json = json.dumps(additions)

        payload = {
            "req_params": {
                "text": text,
                "speaker": self.speaker,
                "additions": additions_json,
                "audio_params": {
                    "format": "wav",
                    "sample_rate": self.sample_rate,
                    "enable_subtitle": False
                }
            }
        }

        client = StreamingClient()

        try:
            remaining = client.post_stream(
                url=self.url,
                host="openspeech.bytedance.com",
                port=443,
                headers=headers,
                payload=payload
            )
            await asyncio.sleep_ms(1)

            stopped = [False]

            def on_line(line):
                if not line or stopped[0]:
                    return
                data = json.loads(line)
                if "data" in data and data["data"]:
                    chunk_audio = binascii.a2b_base64(data["data"])
                    on_audio(chunk_audio)
                if data.get("code", 0) == 20000000:
                    stopped[0] = True
                elif data.get("code", 0) > 0:
                    print(f"[错误] API: {data}")
                    stopped[0] = True

            await client.for_each_line_async(remaining, on_line)

        except Exception as e:
            print(f"[异常] {e}")
        finally:
            client.close()

# ============ 使用示例 ============
if __name__ == "__main__":
    # 创建 TTS 引擎实例
    tts = TTSEngine(
        api_key="90256dce-2269-45ab-85f1-ae1184073433",
        resource_id="seed-tts-2.0",
        speaker="zh_female_vv_uranus_bigtts",
        output_dir="tts",
        control_file="tts_control.txt"  # 控制文件路径
    )

    # 示例文本
    test_text = "你好，我是loxs。"

    # 生成切分后的音频文件
    for _ in tts.tts(test_text):
        ...


