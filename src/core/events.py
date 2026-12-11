import asyncio
from collections import defaultdict
from typing import Any, Callable


class EventBus:
    def __init__(self) -> None:
        self._subs: dict[str, list[Callable[[Any], Any]]] = defaultdict(list)
        self._queues: dict[str, list[asyncio.Queue]] = defaultdict(list)
        self.history: list[dict[str, Any]] = []

    def subscribe(self, topic: str, fn: Callable[[Any], Any]) -> None:
        self._subs[topic].append(fn)

    async def publish(self, topic: str, payload: Any) -> None:
        event = {"topic": topic, "payload": payload}
        self.history.append(event)
        self.history = self.history[-500:]
        for fn in self._subs.get(topic, []) + self._subs.get("*", []):
            try:
                r = fn(payload)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:
                pass
        for q in self._queues.get(topic, []) + self._queues.get("*", []):
            await q.put(event)

    def queue(self, topic: str = "*") -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._queues[topic].append(q)
        return q
