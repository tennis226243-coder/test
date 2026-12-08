"""API のレート制限（接続元ごと・1分間のスライディングウィンドウ）。1台のサーバー内でのみ有効。"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from starlette.requests import Request


def client_key(request: Request) -> str:
    # プロキシの後ろでは X-Forwarded-For の先頭（ホスティング側で付け直される前提）
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(self, per_minute: int, clock=time.monotonic):
        self.per_minute = per_minute
        self._hits: dict[str, deque[tuple[float, int]]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._clock = clock

    def allow(self, key: str, weight: int = 1) -> bool:
        if self.per_minute <= 0:
            return True
        now = self._clock()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0][0] >= 60:
                q.popleft()
            used = sum(w for _, w in q)
            if used + weight > self.per_minute:
                return False
            q.append((now, weight))
            if len(self._hits) > 10000:  # 古い接続元を掃除
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return True
