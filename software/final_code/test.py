

# async def test():
#     life = SiliconLife()
#     asyncio.create_task(life.run())
    
#     await asyncio.sleep(0.1)
#     print("\n--- 测试1: 发送 play 命令 ---")
#     await life.speaker.send({"cmd": "play", "text": "hello world"})
#     await asyncio.sleep(0.5)
    
#     print("\n--- 测试2: 发送 stop 命令 ---")
#     await life.speaker.send({"cmd": "stop"})
#     await asyncio.sleep(0.5)
    
#     print("\n--- 测试3: 再次发送 play 命令 ---")
#     await life.speaker.send({"cmd": "play", "text": "hello2 world"})
#     await asyncio.sleep(1.0)
    
#     print("\n--- 测试4: 打断当前播放 ---")
#     await life.speaker.send({"cmd": "play", "text": "inter"})
#     await asyncio.sleep(0.3)
#     await life.speaker.send({"cmd": "play", "text": "new content"})
#     await asyncio.sleep(1.0)
    
#     print("\n--- 测试5: 最终 stop ---")
#     await life.speaker.send({"cmd": "stop"})
#     await asyncio.sleep(0.5)
    
#     print("\n--- 测试完成 ---")

# asyncio.run(test())


# import requests

# response = requests.get('https://baidu.com')
# print(response.text)

# import gc
# gc.collect()
# print("Free:", gc.mem_free())  # 装之前


# from src.api.tts_api import TTSEngine
# if __name__ == "__main__":
#     # 创建 TTS 引擎实例
#     tts = TTSEngine(
#         api_key="90256dce-2269-45ab-85f1-ae1184073433",
#         resource_id="seed-tts-2.0",
#         speaker="zh_female_vv_uranus_bigtts",
#         output_dir="tts",
#         control_file="tts_control.txt"  # 控制文件路径
#     )

#     # 示例文本
#     test_text = "你好，我是loxs。"

#     # 生成切分后的音频文件
#     cnt = 0
#     for _ in tts.tts(test_text):
#         print(cnt)
#         cnt += 1
#         ...


# import gc
# gc.collect()                    # 先回收垃圾，数字才准
# print(gc.mem_free())            # 空闲堆内存（字节）
# print(gc.mem_alloc())           # 已用堆内存
# print(gc.mem_free() + gc.mem_alloc())  # 总堆大小

import os
print(os.uname())
