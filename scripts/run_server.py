import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn
from src.api.app import app
from src.core.config import get_settings


async def main():
    s = get_settings()
    config = uvicorn.Config(app, host=s.api_host, port=s.api_port, log_level=s.log_level.lower())
    server = uvicorn.Server(config)
    await server.serve()


if __name__ == "__main__":
    asyncio.run(main())
