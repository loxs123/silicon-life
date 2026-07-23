# -*- coding: utf-8 -*-
import requests
import json
import base64
import os
import time
import re
from typing import List, Optional


class TTSEngine:
    """字节跳动 Seed-TTS API 封装类"""

    def __init__(
        self,
        api_key: str = "90256dce-2269-45ab-85f1-ae1184073433",
        resource_id: str = "seed-tts-2.0",
        speaker: str = "zh_female_vv_uranus_bigtts",
        output_dir: str = "tts",
        sample_rate: int = 24000,
        control_file: str = "tts_control.txt"
    ):
        self.api_key = api_key
        self.resource_id = resource_id
        self.speaker = speaker
        self.output_dir = output_dir
        self.sample_rate = sample_rate
        self.control_file = control_file  # 控制文件路径
        self.url = "https://openspeech.bytedance.com/api/v3/tts/unidirectional"

        # 确保输出目录存在
        if not os.path.exists(self.output_dir):
            os.makedirs(self.output_dir)

        # 确保控制文件目录存在
        control_dir = os.path.dirname(self.control_file)
        if control_dir and not os.path.exists(control_dir):
            os.makedirs(control_dir)

    def check_should_stop(self) -> bool:
        """
        检查控制文件内容
        如果文件不存在或内容不是 'stop'，返回 False（继续）
        如果文件存在且内容为 'stop'，返回 True（停止）
        """
        if not os.path.exists(self.control_file):
            return False
        
        try:
            with open(self.control_file, 'r', encoding='utf-8') as f:
                content = f.read().strip().lower()
                return content == 'stop'
        except Exception as e:
            print(f"[警告] 无法读取控制文件: {e}")
            return False

    def reset_control(self):
        """重置控制文件（删除文件）"""
        if os.path.exists(self.control_file):
            try:
                os.remove(self.control_file)
                print(f"[重置] 控制文件已清除")
            except Exception as e:
                print(f"[警告] 无法删除控制文件: {e}")

    def split_text_by_punctuation(self, text: str) -> List[str]:
        """
        按标点符号切分文本
        支持：中文标点（，。！？；：）和英文标点（,.!?;:）
        """
        # 按标点切分，保留标点符号
        # parts = re.split(r'([，。！？；：,.!?;:])', text)
        parts = re.split(r'([。！？；：.!?;:])', text)
        
        # 合并标点符号到前面的句子
        sentences = []
        for i in range(0, len(parts) - 1, 2):
            sentence = parts[i] + parts[i + 1]
            if sentence.strip():
                sentences.append(sentence.strip())
        
        # 处理最后一个可能没有标点的部分
        if len(parts) % 2 == 1 and parts[-1].strip():
            sentences.append(parts[-1].strip())
        
        return sentences

    def generate_single_wav(
        self,
        text: str,
        output_file: str,
        additions: Optional[dict] = None
    ) -> bool:
        """
        单段文本生成单个 WAV 文件
        
        Args:
            text: 要转换的文本
            output_file: 输出文件路径
            additions: 可选的附加参数
        
        Returns:
            bool: 是否成功生成
        """
        if self.check_should_stop():
            print(f"[停止] 检测到停止信号，跳过生成: {text[:20]}...")
            return False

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

        session = requests.Session()
        response = None
        audio_data = bytearray()
        start_time = time.time()

        try:
            response = session.post(self.url, headers=headers, json=payload, stream=True, timeout=60)

            for chunk in response.iter_lines(decode_unicode=True):
                # 检查控制文件
                if self.check_should_stop():
                    print(f"[停止] 检测到停止信号，中断生成: {text[:20]}...")
                    response.close()
                    session.close()
                    return False

                if not chunk:
                    continue

                data = json.loads(chunk)
                
                if data.get("code", 0) == 0 and "data" in data and data["data"]:
                    chunk_audio = base64.b64decode(data["data"])
                    audio_data.extend(chunk_audio)
                
                # 正常结束
                if data.get("code", 0) == 20000000:
                    break
                
                # 错误
                if data.get("code", 0) > 0:
                    print(f"[错误] API 返回错误: {data}")
                    return False

            # 保存文件
            if audio_data:
                with open(output_file, "wb") as f:
                    f.write(audio_data)
                
                latency = time.time() - start_time
                print(f"[完成] 文件: {output_file}, 大小: {len(audio_data) / 1024:.2f} KB, 耗时: {latency:.3f}s")
                return True
            else:
                print(f"[警告] 无音频数据: {text[:30]}...")
                return False

        except requests.exceptions.Timeout:
            print(f"[超时] 请求超时: {text[:30]}...")
            return False
        except Exception as e:
            print(f"[异常] {e}")
            return False
        finally:
            if response:
                response.close()
            session.close()

    def generate_text_segments(
        self,
        text: str,
        prefix: str = "segment"
    ) -> List[str]:
        """
        切分文本并依次生成 WAV 文件
        
        Args:
            text: 要转换的完整文本
            prefix: 输出文件名前缀
        
        Returns:
            List[str]: 成功生成的文件路径列表
        """
        self.reset_control()  # 开始前清除控制文件
        
        # 切分文本
        sentences = self.split_text_by_punctuation(text)
        print(f"[切分] 共 {len(sentences)} 个片段")
        
        generated_files = []
        
        for idx, sentence in enumerate(sentences):
            if self.check_should_stop():
                print(f"[停止] 检测到停止信号，终止于第 {idx + 1} 个片段")
                break
            
            output_file = os.path.join(self.output_dir, f"{prefix}_{idx + 1:03d}.wav")
            
            print(f"[生成] 第 {idx + 1}/{len(sentences)} 个片段: {sentence}")
            
            success = self.generate_single_wav(sentence, output_file)
            
            if success:
                generated_files.append(output_file)
            else:
                if self.check_should_stop():
                    break
                print(f"[跳过] 第 {idx + 1} 个片段生成失败，继续下一个...")
        
        print(f"[总结] 成功生成 {len(generated_files)} 个文件")
        return generated_files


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
    test_text = "你好，我是loxs。有什么我能帮助你的吗？今天天气不错，阳光明媚。"

    # 生成切分后的音频文件
    files = tts.generate_text_segments(test_text, prefix="demo")

    # 打印生成的文件
    print("\n生成的文件列表:")
    for f in files:
        print(f"  - {f}")
