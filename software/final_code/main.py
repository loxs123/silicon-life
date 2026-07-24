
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
        await life.speaker.send({"cmd": "play", "text": "实用的投资分析手机工具包括股票行情软件、财经新闻应用和投资计算器。股票行情软件提供实时股价、K线图和财务数据，帮助分析个股趋势；财经新闻应用聚合市场动态和行业资讯，辅助把握宏观环境；投资计算器可快速测算收益率、回本周期等关键指标。使用时应结合自身需求，选择数据准确、更新及时的工具，并注意交叉验证信息可靠性。"})
        await asyncio.sleep(100)

    print('123')
    asyncio.run(test())
