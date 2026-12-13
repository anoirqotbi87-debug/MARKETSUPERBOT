import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import websockets
except ImportError:
    print("Module 'websockets' absent: pip install websockets")
    raise SystemExit(2)


def _describe(payload):
    if isinstance(payload, list):
        return f"list[{len(payload)}]"
    if isinstance(payload, dict):
        if "symbol" in payload:
            return str(payload.get("symbol"))
        if "account" in payload:
            return f"account={payload['account'].get('currency')}"
        return str(list(payload)[:4])
    return type(payload).__name__


async def test_ws():
    try:
        async with websockets.connect("ws://127.0.0.1:8000/ws/telemetry") as ws:
            for i in range(12):
                msg = await asyncio.wait_for(ws.recv(), timeout=30)
                data = json.loads(msg)
                print(f"WS {i + 1}: topic={data.get('topic')} {_describe(data.get('payload'))}")
    except asyncio.TimeoutError:
        print("Timeout waiting for message")
    except Exception as e:
        print("WS Error:", type(e).__name__, e)


if __name__ == "__main__":
    asyncio.run(test_ws())
