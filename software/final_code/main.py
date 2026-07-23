
import uasyncio as asyncio
from src import SpeakerActor
class SiliconLife:

    def __init__(self):
        self.speaker = SpeakerActor()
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
        await life.speaker.send({"cmd": "play", "text": "你好，我是 劳克斯 你是谁啊？"})
        await asyncio.sleep(13)

    print('123')
    asyncio.run(test())
