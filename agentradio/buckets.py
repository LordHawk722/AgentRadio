"""分钟级聚合桶：两个采集器共用。

聚合键 = (received_at 的 UTC 分钟, 波段, 模式)。
关键设计：received_at 是采集器收到该条 spot 的时刻（单调 UTC），
spot 文本内的 HHMMZ 时间戳无日期、不可靠，只入原始 CSV 备查，绝不参与分桶——
23:59Z→00:00Z 跨日回卷因此天然正确（见 tests/test_rollover.py）。
"""
import time

from . import db


class _Bucket:
    __slots__ = ("n", "calls", "dxcc", "snr_sum", "snr_cnt", "snr_min", "snr_max")

    def __init__(self):
        self.n = 0
        self.calls = set()
        self.dxcc = set()
        self.snr_sum = 0.0
        self.snr_cnt = 0
        self.snr_min = None
        self.snr_max = None

    def add(self, call: str, snr: float | None, dxcc: int | None = None):
        self.n += 1
        self.calls.add(call)
        if dxcc is not None:
            self.dxcc.add(dxcc)
        if snr is not None:
            self.snr_sum += snr
            self.snr_cnt += 1
            if self.snr_min is None or snr < self.snr_min:
                self.snr_min = snr
            if self.snr_max is None or snr > self.snr_max:
                self.snr_max = snr

    def row(self) -> dict:
        return {
            "n": self.n,
            "unique_calls": len(self.calls),
            "dxcc": sorted(self.dxcc),
            "snr_sum": self.snr_sum,
            "snr_cnt": self.snr_cnt,
            "snr_min": self.snr_min,
            "snr_max": self.snr_max,
        }

    def reset(self):
        self.n = 0
        self.calls.clear()
        self.dxcc.clear()
        self.snr_sum = 0.0
        self.snr_cnt = 0
        self.snr_min = None
        self.snr_max = None


class MinuteBuckets:
    """按分钟聚合桶，写后重置语义（write-and-reset）：

    flush() 把当前累计写入 DB（ON CONFLICT 累加）并清零计数器——
    进程可每 15s 定期 flush，被强杀最多丢 15 秒聚合而非整分钟；
    同一分钟多次 flush 的总和精确等于真实值（呼号集合每次 flush 后清空，
    不会重复计数）。分钟切换只是触发 flush 的时机之一。
    """

    def __init__(self, conn):
        self.conn = conn
        self.minute: int | None = None
        self.data: dict[tuple, _Bucket] = {}

    def add(self, band, mode, call, snr=None, dxcc=None):
        m = db.minute_bucket(time.time())
        if self.minute is None:
            self.minute = m
        elif m != self.minute:
            self.flush()
            self.minute = m
        b = self.data.get((band, mode))
        if b is None:
            b = self.data[(band, mode)] = _Bucket()
        b.add(call, snr, dxcc)

    def flush(self):
        if self.minute is None or not self.data:
            return
        rows = []
        for (band, mode), b in self.data.items():
            if b.n == 0:
                continue
            rows.append({"ts": self.minute, "band": band, "mode": mode, **b.row()})
            b.reset()
        db.upsert_activity(self.conn, rows)

    def close(self):
        self.flush()
