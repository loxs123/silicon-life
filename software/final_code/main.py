
import uasyncio as asyncio
from src import SpeakerActor
class SiliconLife:

    def __init__(self):
        self.speaker = SpeakerActor(
            speaker = 'zh_female_yingtaowanzi_uranus_bigtts'
        )
        self.actors = [self.speaker]

    async def run(self):
        for actor in self.actors:
            asyncio.create_task(actor.run())
        print("Silicon Life Started")
        await asyncio.Event().wait()


if __name__ == '__main__':
    async def test():
        life = SiliconLife()
        asyncio.create_task(life.run())
        await life.speaker.send({"cmd": "play", "text": "requests2 的功能：根据官方文档，requests2 主要提升了文件上传（Streaming Uploads） 的能力。关于你之前提到的“流式下载”（像 iter_content() 那样分块读取响应体），官方文档并未明确提及支持，它的 Response 对象提供的还是 content、text 这样的整体读取方法"})
        await asyncio.sleep(100)

    print('123')
    asyncio.run(test())
