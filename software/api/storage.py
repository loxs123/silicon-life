# -*- coding: utf-8 -*-
import os
import random
import string
import time
import tos
from tos import to_bytes
from typing import Optional


class StorageEngine:
    """火山引擎 TOS 对象存储封装类"""

    def __init__(
        self,
        ak: str = "AKLTMzA1NGJjMmFkN2JmNGJhYTk2OTM4ZjY5Yjg1MTYxMTE",
        sk: str = "WTJRME5HRTNObUZqT1RReU5ETTVaR0ptTkRSaVpHUXpZVFppTVRaak5EVQ==",
        endpoint: str = "http://tos-cn-beijing.volces.com",
        region: str = "cn-beijing",
        bucket_name: str = "robot-lixin"
    ):
        self.ak = ak
        self.sk = sk
        self.endpoint = endpoint
        self.region = region
        self.bucket_name = bucket_name
        
        # 创建 TosClientV2 对象
        self.client = tos.TosClientV2(ak, sk, endpoint, region)

    def generate_object_key(self, prefix: str = "asr") -> str:
        """
        生成唯一的对象键
        
        Args:
            prefix: 对象键前缀
        
        Returns:
            str: 格式为 prefix/随机字符串
        """
        random_str = ''.join(random.choices(string.ascii_lowercase + string.digits, k=12))
        timestamp = int(time.time())
        return f"{prefix}/{timestamp}_{random_str}"

    def upload_file(
        self,
        file_path: str,
        object_key: Optional[str] = None,
        task_num: int = 3,
        part_size: int = 5 * 1024 * 1024
    ) -> Optional[str]:
        """
        上传本地文件到 TOS
        
        Args:
            file_path: 本地文件路径
            object_key: 对象键（可选，默认自动生成）
            task_num: 并发任务数
            part_size: 分片大小（最小 5MB）
        
        Returns:
            str: 上传成功后的对象键，None（失败时）
        """
        if not os.path.exists(file_path):
            print(f"[错误] 文件不存在: {file_path}")
            return None

        # 获取文件扩展名
        file_ext = os.path.splitext(file_path)[1]
        
        # 生成对象键
        if object_key is None:
            prefix = "asr"
            object_key = self.generate_object_key(prefix) + file_ext

        try:
            print(f"[上传] 文件: {file_path}")
            print(f"[上传] 对象键: {object_key}")
            
            # 断点续传上传
            self.client.upload_file(
                self.bucket_name,
                object_key,
                file_path,
                task_num=task_num,
                part_size=part_size
            )
            
            print(f"[成功] 上传完成，对象键: {object_key}")
            return object_key

        except Exception as e:
            print(f"[异常] 上传失败: {e}")
            return None

    def get_url(self, object_key: str) -> str:
        """
        生成对象的公开访问 URL
        
        Args:
            object_key: 对象键
        
        Returns:
            str: 公开访问 URL
        """
        # https://console.volcengine.com/tos/bucket/setting?id=robot-lixin&region=cn-beijing&type=objects&dirPrefix=asr%2F
        # TOS URL 格式: https://bucket-name.tos-region.volces.com/object_key
        domain = self.endpoint.replace("http://", "").replace("https://", "")
        return f"https://{self.bucket_name}.{domain}/{object_key}"

    def delete_object(self, object_key: str) -> bool:
        """
        删除对象
        
        Args:
            object_key: 对象键
        
        Returns:
            bool: 是否成功删除
        """
        try:
            self.client.delete_object(self.bucket_name, object_key)
            print(f"[删除] 对象键: {object_key}")
            return True
        except Exception as e:
            print(f"[异常] 删除失败: {e}")
            return False

    def upload_and_get_url(self, file_path: str) -> Optional[str]:
        """
        上传文件并返回公开访问 URL（一步完成）
        
        Args:
            file_path: 本地文件路径
        
        Returns:
            str: 公开访问 URL，None（失败时）
        """
        object_key = self.upload_file(file_path)
        if not object_key:
            return None
        
        url = self.get_url(object_key)
        print(f"[URL] {url}")
        return url


# ============ 使用示例 ============
if __name__ == "__main__":
    storage = StorageEngine()
    
    # 示例：上传文件并获取 URL
    file_path = r"C:\Users\asndj\Desktop\silicon-life\software\api\ve-tos-python-sdk-main.zip"
    url = storage.upload_and_get_url(file_path)
    print(f"访问 URL: {url}")