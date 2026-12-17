"""实时音频总线：常驻收音会话 → WebSocket → 浏览器。"""
import asyncio


class MonitorBus:
    def __init__(self):
        self._subs: set = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=256)
        self._subs.add(q)
        return q

    def unsubscribe(self, q):
        self._subs.discard(q)

    def publish(self, kind: str, payload):
        """kind: 'pcm' (bytes) | 'meta' (dict)。"""
        for q in list(self._subs):
            try:
                q.put_nowait((kind, payload))
            except asyncio.QueueFull:
                try:
                    q.get_nowait()  # 丢最旧的，保持实时
                    q.put_nowait((kind, payload))
                except Exception:
                    pass


bus = MonitorBus()
