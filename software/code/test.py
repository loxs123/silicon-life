import uasyncio as asyncio

async def server():
    while True:
        print("Server")
        await asyncio.sleep(1)

async def camera():
    while True:
        print("Camera")
        await asyncio.sleep(0.1)

async def speaker():
    while True:
        print("Speaker")
        await asyncio.sleep(2)

async def main():
    asyncio.create_task(server())
    asyncio.create_task(camera())
    asyncio.create_task(speaker())

    while True:
        await asyncio.sleep(10)

asyncio.run(main())