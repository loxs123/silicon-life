
import uasyncio as asyncio

class Actor:
    def __init__(self):
        self.mailbox_in = []
        self.mailbox_out = []
        self._in_flag = asyncio.ThreadSafeFlag()
        self._out_flag = asyncio.ThreadSafeFlag()

    async def _get(self, mailbox, flag):
        while True:
            if mailbox:
                return mailbox.pop(0)
            await flag.wait()
            flag.clear()

    async def _put(self, mailbox, flag, message):
        mailbox.append(message)
        flag.set()

    async def send(self, message):
        await self._put(self.mailbox_in, self._in_flag, message)

    async def recv(self):
        return await self._get(self.mailbox_in, self._in_flag)

    async def run(self):
        while True:
            msg = await self.recv()
            await self.receive(msg)

    async def receive(self, msg):
        raise NotImplementedError