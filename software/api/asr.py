# -*- coding: utf-8 -*-
import requests
import json
import uuid
import time
import os
from typing import Optional, Dict, Any
from storage import StorageEngine


class ASREngine:
    """字节跳动豆包录音文件识别 API 封装类"""

    def __init__(
        self,
        api_key: str = "90256dce-2269-45ab-85f1-ae1184073433",
        resource_id: str = "volc.seedasr.auc",
        storage: Optional[StorageEngine] = None
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        self.submit_url = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
        self.query_url = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"
        
        # 存储引擎（用于上传本地文件）
        if storage is None:
            self.storage = StorageEngine()
        else:
            self.storage = storage

    def submit_task(
        self,
        audio_url: str,
        audio_format: str = "wav",
        language: Optional[str] = None,
        enable_punc: bool = True,
        enable_itn: bool = True,
        enable_speaker_info: bool = False,
        task_id: Optional[str] = None
    ) -> Optional[str]:
        """
        提交 ASR 识别任务
        
        Args:
            audio_url: 音频文件 URL（必须是可公开访问的 URL）
            audio_format: 音频格式（wav/mp3/ogg/raw）
            language: 语言代码（zh-CN/en-US 等，None 为自动检测）
            enable_punc: 启用标点符号
            enable_itn: 启用文本规范化
            enable_speaker_info: 启用说话人分离
            task_id: 任务 ID（可选，默认自动生成 UUID）
        
        Returns:
            str: 任务 ID（提交成功时），None（提交失败时）
        """
        if task_id is None:
            task_id = str(uuid.uuid4())

        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": task_id,
            "X-Api-Sequence": "-1",
            "Content-Type": "application/json"
        }

        payload = {
            "user": {
                "uid": "user123"
            },
            "audio": {
                "url": audio_url,
                "format": audio_format,
                "rate": 16000,
                "bits": 16,
                "channel": 1
            },
            "request": {
                "model_name": "bigmodel",
                "enable_itn": enable_itn,
                "enable_punc": enable_punc,
                "enable_speaker_info": enable_speaker_info
            }
        }

        if language:
            payload["audio"]["language"] = language

        try:
            print(f"[提交] 任务 ID: {task_id}")
            print(f"[提交] 音频 URL: {audio_url}")
            
            response = requests.post(
                self.submit_url,
                headers=headers,
                json=payload,
                timeout=30
            )

            status_code = response.headers.get("X-Api-Status-Code", "")
            message = response.headers.get("X-Api-Message", "")

            print(f"[响应] Status: {status_code}, Message: {message}")

            if status_code == "20000000":
                print(f"[成功] 任务提交成功")
                return task_id
            else:
                print(f"[失败] 任务提交失败: {message}")
                return None

        except requests.exceptions.Timeout:
            print("[超时] 提交任务请求超时")
            return None
        except Exception as e:
            print(f"[异常] {e}")
            return None

    def query_result(
        self,
        task_id: str,
        timeout: int = 300,
        poll_interval: int = 3
    ) -> Optional[Dict[str, Any]]:
        """
        查询 ASR 识别结果（轮询直到完成）
        
        Args:
            task_id: 任务 ID
            timeout: 最大等待时间（秒）
            poll_interval: 轮询间隔（秒）
        
        Returns:
            dict: 识别结果（成功时），None（失败时）
        """
        start_time = time.time()

        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.resource_id,
            "X-Api-Request-Id": task_id,
            "Content-Type": "application/json"
        }

        print(f"[查询] 开始轮询结果，任务 ID: {task_id}")

        while True:
            elapsed = time.time() - start_time
            if elapsed > timeout:
                print(f"[超时] 查询超时（{timeout}秒）")
                return None

            try:
                response = requests.post(
                    self.query_url,
                    headers=headers,
                    json={},
                    timeout=30
                )

                status_code = response.headers.get("X-Api-Status-Code", "")
                message = response.headers.get("X-Api-Message", "")
                body = response.json()

                if status_code == "20000000":
                    print(f"[完成] 识别完成，耗时: {elapsed:.1f}s")
                    return body
                elif status_code == "20000001":
                    print(f"[处理中] 正在处理... ({elapsed:.1f}s)")
                elif status_code == "20000002":
                    print(f"[排队中] 任务在队列中... ({elapsed:.1f}s)")
                elif status_code == "20000003":
                    print("[警告] 静音音频，无语音内容")
                    return {"result": {"text": ""}}
                elif status_code.startswith("450"):
                    print(f"[错误] 参数错误: {message}")
                    return None
                elif status_code.startswith("550"):
                    print(f"[错误] 服务内部错误: {message}")
                    return None
                else:
                    print(f"[未知] Status: {status_code}, Message: {message}")
                    return None

            except requests.exceptions.Timeout:
                print("[超时] 查询请求超时，继续轮询...")
            except json.JSONDecodeError:
                print("[警告] 响应解析失败，继续轮询...")
            except Exception as e:
                print(f"[异常] {e}")

            time.sleep(poll_interval)

    def recognize(
        self,
        audio_source: str,
        audio_format: str = "wav",
        language: Optional[str] = None,
        enable_punc: bool = True,
        enable_itn: bool = True,
        timeout: int = 300,
        delete_after: bool = False
    ) -> Optional[str]:
        """
        识别音频（支持 URL 或本地文件）
        
        Args:
            audio_source: 音频来源（URL 或本地文件路径）
            audio_format: 音频格式
            language: 语言代码
            enable_punc: 启用标点
            enable_itn: 启用文本规范化
            timeout: 最大等待时间
            delete_after: 识别完成后删除上传的文件（仅对本地文件有效）
        
        Returns:
            str: 识别文本（成功时），None（失败时）
        """
        # 判断是 URL 还是本地文件
        object_key = None
        
        if audio_source.startswith("http://") or audio_source.startswith("https://"):
            audio_url = audio_source
            print(f"[识别] 使用 URL: {audio_url}")
        elif os.path.exists(audio_source):
            # 本地文件，需要上传
            print(f"[识别] 上传本地文件: {audio_source}")
            audio_url = self.storage.upload_and_get_url(audio_source)
            
            if not audio_url:
                print("[失败] 文件上传失败")
                return None
            
            # 提取 object_key 用于后续删除
            # URL 格式: https://bucket.tos-region.volces.com/object_key
            object_key = audio_url.split("/")[-1]
        else:
            print(f"[错误] 音频源无效: {audio_source}")
            return None

        # 提交任务
        task_id = self.submit_task(
            audio_url=audio_url,
            audio_format=audio_format,
            language=language,
            enable_punc=enable_punc,
            enable_itn=enable_itn
        )

        if not task_id:
            if object_key and delete_after:
                self.storage.delete_object(object_key)
            return None

        # 查询结果
        result = self.query_result(task_id, timeout=timeout)

        if not result:
            if object_key and delete_after:
                self.storage.delete_object(object_key)
            return None

        # 提取文本
        text = result.get("result", {}).get("text", "")
        print(f"[结果] 识别文本: {text}")

        # 识别完成后删除文件（如果指定）
        if object_key and delete_after:
            self.storage.delete_object(object_key)
            print(f"[清理] 已删除临时文件: {object_key}")

        return text


# ============ 录音工具函数 ============
def record_audio(
    output_file: str,
    duration: int = 5,
    sample_rate: int = 16000,
    channels: int = 1
) -> bool:
    """
    录音并保存为 WAV 文件（需要安装 sounddevice: pip install sounddevice）
    
    Args:
        output_file: 输出 WAV 文件路径
        duration: 录音时长（秒）
        sample_rate: 采样率
        channels: 声道数
    
    Returns:
        bool: 是否成功录制
    """
    try:
        import sounddevice as sd
        import wave
        import numpy as np
        
        print(f"[录音] 开始录制 {duration} 秒...")
        print(f"[录音] 采样率: {sample_rate}, 声道: {channels}")
        
        # 录音
        recording = sd.rec(
            int(duration * sample_rate),
            samplerate=sample_rate,
            channels=channels,
            dtype=np.int16
        )
        sd.wait()  # 等待录音完成
        
        print(f"[录音] 录制完成，保存到: {output_file}")
        
        # 保存为 WAV 文件
        with wave.open(output_file, 'wb') as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(2)  # 16-bit = 2 bytes
            wf.setframerate(sample_rate)
            wf.writeframes(recording.tobytes())
        
        print(f"[录音] 文件大小: {os.path.getsize(output_file) / 1024:.2f} KB")
        return True
        
    except ImportError:
        print("[错误] 需要安装 sounddevice: pip install sounddevice")
        return False
    except Exception as e:
        print(f"[异常] 录音失败: {e}")
        return False


# ============ 使用示例 ============
if __name__ == "__main__":
    asr = ASREngine()
    
    # ========== 示例 1：识别 URL ==========
    # audio_url = "https://robot-lixin.tos-cn-beijing.volces.com/asr/test.wav"
    # text = asr.recognize(audio_source=audio_url, language="zh-CN")
    # print(f"识别结果: {text}")
    
    # ========== 示例 2：识别本地文件（自动上传）==========
    # file_path = "test.wav"
    # text = asr.recognize(audio_source=file_path, language="zh-CN", delete_after=True)
    # print(f"识别结果: {text}")
    
    # ========== 示例 3：录音并识别 ==========
    wav_file = "recorded.wav"
    if record_audio(wav_file, duration=15):
        text = asr.recognize(audio_source=wav_file, language="zh-CN", delete_after=True)
        print(f"识别结果: {text}")
        # 清理本地临时文件
        if os.path.exists(wav_file):
            os.remove(wav_file)