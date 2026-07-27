
import uasyncio as asyncio
from src import SpeakerActor, MicrophoneActor
class SiliconLife:

    def __init__(self):
        self.speaker = SpeakerActor(
            speaker = 'zh_female_yingtaowanzi_uranus_bigtts'
        )
        self.microphone = MicrophoneActor()
        self.actors = [self.speaker, self.microphone]

    async def run(self):
        for actor in self.actors:
            asyncio.create_task(actor.run())
        print("Silicon Life Started")
        await asyncio.Event().wait()


if __name__ == '__main__':
    async def test():
        life = SiliconLife()
        asyncio.create_task(life.run())
        await life.microphone.send({"cmd": "start"})
        await asyncio.sleep(10)
        print(life.microphone.mailbox_out)

    print('123')
    asyncio.run(test())
