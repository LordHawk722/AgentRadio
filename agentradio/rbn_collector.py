"""RBN（Reverse Beacon Network）实时 spot 采集器。

telnet 连接官方节点（telnet.reversebeacon.net:7000），收到
"Please enter your call:" 后回呼号，随后持续收到 DX cluster 格式 spot 行：
    DX de DE1LON-#: 14025.00 RT85ZK CW 11 dB 31 WPM CQ 0849Z
只保留业余频段内的 CW/RTTY（模式单源规则：FT8/FT4 由 pskr_sub 负责）。

零依赖（标准库 socket + re）。断线按指数退避（5s→120s）依次回退备用节点。
"""
import csv
import re
import socket
import time
from datetime import datetime, timezone

from . import config, db
from .bands import freq_mhz_to_band
from .buckets import MinuteBuckets
from .logutil import setup_logging

log = setup_logging("agentradio.rbn")

LINE_RE = re.compile(
    r"^DX de (\S+)-#:\s+([0-9.]+)\s+(\S+)\s+(CW|RTTY)\s+([-0-9]+)\s*dB"
    r"(?:\s+(\d+)\s*WPM)?\s+(\S+)\s+(\d{4})Z"
)

RECENT_FLUSH_ROWS = 200
RECENT_FLUSH_SECS = 10.0
BUCKET_FLUSH_SECS = 15.0
PRUNE_EVERY_SECS = 600.0


def parse_spot(line: str) -> dict | None:
    m = LINE_RE.match(line.strip())
    if not m:
        return None
    freq_mhz = float(m.group(2)) / 1000.0
    band = freq_mhz_to_band(freq_mhz)
    if band is None:  # 不在业余频段内，丢弃
        return None
    snr = float(m.group(5))
    return {
        "spotter": m.group(1),
        "freq_khz": float(m.group(2)),
        "dx": m.group(3),
        "mode": m.group(4),
        "snr": snr,
        "wpm": m.group(6),
        "kind": m.group(7),
        "hhmmz": m.group(8),
        "band": band,
    }


class RawCSV:
    """原始 spot 每日滚动 CSV（data/raw/rbn-YYYYMMDD.csv），带 received_at 前缀。"""

    HEADER = ["received_at", "hhmmz", "spotter", "freq_khz", "dx", "mode", "snr", "wpm", "kind"]

    def __init__(self):
        config.RAW_DIR.mkdir(parents=True, exist_ok=True)
        self._fh = None
        self._day = None

    def _open(self):
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        path = config.RAW_DIR / f"rbn-{day}.csv"
        new = not path.exists()
        self._fh = open(path, "a", newline="", encoding="utf-8")
        self._day = day
        if new:
            csv.writer(self._fh).writerow(self.HEADER)
        return csv.writer(self._fh)

    def write(self, received_at: float, s: dict):
        day = datetime.fromtimestamp(received_at, timezone.utc).strftime("%Y%m%d")
        if self._fh is None or day != self._day:
            if self._fh:
                self._fh.close()
            self._open()
        self._fh.write(
            f"{datetime.fromtimestamp(received_at, timezone.utc).isoformat()},{s['hhmmz']},"
            f"{s['spotter']},{s['freq_khz']},{s['dx']},{s['mode']},{s['snr']},"
            f"{s['wpm'] or ''},{s['kind']}\n"
        )
        self._fh.flush()

    def close(self):
        if self._fh:
            self._fh.close()


def collect(conn, host: str, port: int) -> None:
    log.info("连接 %s:%s ...", host, port)
    with socket.create_connection((host, port), timeout=20) as sock:
        sock.settimeout(60)  # 60s 无数据视为死连接
        buckets = MinuteBuckets(conn)
        raw = RawCSV()
        recent_batch: list[tuple] = []
        buf = b""
        greeted = False
        last_recent_flush = time.time()
        last_bucket_flush = time.time()
        last_prune = time.time()
        try:
            while True:
                data = sock.recv(4096)
                if not data:
                    raise ConnectionError("远端关闭连接")
                buf += data
                if not greeted and b"call:" in buf.lower():
                    sock.sendall((config.CALLSIGN + "\r\n").encode())
                    greeted = True
                    log.info("已回呼号 %s，等待 spot 流 ...", config.CALLSIGN)
                while b"\n" in buf:
                    line_bytes, buf = buf.split(b"\n", 1)
                    line = line_bytes.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    s = parse_spot(line)
                    if s is None:
                        continue
                    now = time.time()
                    buckets.add(s["band"], s["mode"], s["dx"], s["snr"])
                    recent_batch.append(
                        (int(now), s["band"], s["mode"], s["dx"], None, s["spotter"], None, s["snr"], s["freq_khz"] * 1000.0)
                    )
                    raw.write(now, s)
                # 批量落明细 + 周期清理 + 定期落聚合
                if len(recent_batch) >= RECENT_FLUSH_ROWS or time.time() - last_recent_flush >= RECENT_FLUSH_SECS:
                    if recent_batch:
                        db.insert_recent(conn, recent_batch)
                        recent_batch = []
                    last_recent_flush = time.time()
                if time.time() - last_bucket_flush >= BUCKET_FLUSH_SECS:
                    buckets.flush()
                    last_bucket_flush = time.time()
                if time.time() - last_prune >= PRUNE_EVERY_SECS:
                    db.prune(conn)
                    last_prune = time.time()
        finally:
            buckets.close()
            if recent_batch:
                db.insert_recent(conn, recent_batch)
            raw.close()


def main() -> None:
    log.info("RBN 采集器启动（呼号=%s，节点=%s）", config.CALLSIGN, config.RBN_HOSTS)
    conn = db.connect()
    backoff = 5.0
    i = 0
    while True:
        host, port = config.RBN_HOSTS[i % len(config.RBN_HOSTS)]
        try:
            collect(conn, host, port)
            backoff = 5.0  # 成功连接后再断开 → 快速重连
        except KeyboardInterrupt:
            log.info("收到中断，退出")
            break
        except Exception as e:
            log.warning("连接 %s:%s 异常（%.1fs 后重试）: %s", host, port, backoff, e)
            time.sleep(backoff)
            backoff = min(backoff * 2, 120.0)
            i += 1
    conn.close()


if __name__ == "__main__":
    main()
