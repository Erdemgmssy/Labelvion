from argparse import ArgumentParser
import asyncio
from contextlib import suppress
from pathlib import Path

import uvicorn


async def serve(stop_file: Path) -> None:
    config = uvicorn.Config(
        "labelvion.main:create_app", factory=True, host="127.0.0.1", port=8000,
        proxy_headers=False, timeout_graceful_shutdown=12,
    )
    server = uvicorn.Server(config)

    async def watch_stop_file() -> None:
        while not stop_file.exists():
            await asyncio.sleep(0.15)
        server.should_exit = True

    watcher = asyncio.create_task(watch_stop_file())
    try:
        await server.serve()
    finally:
        watcher.cancel()
        with suppress(asyncio.CancelledError):
            await watcher


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("stop_file", type=Path)
    asyncio.run(serve(parser.parse_args().stop_file))
