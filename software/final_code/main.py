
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
        await life.speaker.send({"cmd": "play", "text": "要做一套可用的声控人工智能系统,核心在于以低延迟和高准确率为目标,建立“唤醒词/VAD→语音识别→自然语言理解→对话管理→语音合成”的流式架构,结合端云协同与合规数据治理。通过噪声抑制与回声消除"})
        await asyncio.sleep(100)

    print('123')
    asyncio.run(test())
