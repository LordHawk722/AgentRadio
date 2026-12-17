"""SQLite 存储层：聚合统计表 + 最近 spot 明细表。

写入方：rbn_collector（CW/RTTY）与 pskr_sub（FT8/FT4/WSPR/JS8）。
模式按来源严格分离（模式单源规则），两个进程不会写同一 (ts,band,mode) 键，
跨源计数不合并——这是"绝不重复计数"的工程保证。
"""
import sqlite3
import threading
import time
from pathlib import Path

from . import config

_write_lock = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS activity (
  ts INTEGER NOT NULL,          -- UTC 分钟（unix 秒，向下取整），一律由采集器按接收时刻生成
  band TEXT NOT NULL,
  mode TEXT NOT NULL,
  n INTEGER NOT NULL DEFAULT 0,             -- spot 条数
  unique_calls INTEGER NOT NULL DEFAULT 0,  -- 去重呼号数（该分钟内）
  dxcc_json TEXT NOT NULL DEFAULT '[]',     -- 涉及的 DXCC 实体编号（JSON 数组）
  snr_sum REAL NOT NULL DEFAULT 0,
  snr_cnt INTEGER NOT NULL DEFAULT 0,
  snr_min REAL,
  snr_max REAL,
  PRIMARY KEY (ts, band, mode)
);
CREATE TABLE IF NOT EXISTS recent (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,          -- 接收时刻 UTC（秒）
  band TEXT NOT NULL,
  mode TEXT NOT NULL,
  sc TEXT,                      -- 发射方呼号
  sl TEXT,                      -- 发射方网格
  rc TEXT,                      -- 接收方呼号
  rl TEXT,                      -- 接收方网格
  snr REAL,
  f REAL                        -- 频率 Hz
);
CREATE INDEX IF NOT EXISTS idx_recent_ts ON recent(ts);
"""


def minute_bucket(ts: float) -> int:
    """UTC 分钟桶。聚合一律用接收时刻（received_at），
    spot 内的 HHMMZ 时间戳无日期，跨日回卷（2359Z→0000Z）会被它正确分桶。"""
    return int(ts) - int(ts) % 60


def connect(db_path=None) -> sqlite3.Connection:
    path = db_path or str(config.DB_PATH)
    path = str(path)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False：FastAPI 端点在线程池运行，连接在主线程创建。
    # 写入已由 _write_lock 串行化；读取在 WAL 模式下安全。
    conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=15000")
    conn.executescript(_SCHEMA)
    conn.commit()
    return conn


def upsert_activity(conn, rows: list[dict]) -> None:
    """rows: [{ts, band, mode, n, unique_calls, dxcc(list), snr_sum, snr_cnt, snr_min, snr_max}]"""
    if not rows:
        return
    import json
    data = [
        {
            "ts": r["ts"], "band": r["band"], "mode": r["mode"], "n": r["n"],
            "unique_calls": r["unique_calls"], "dxcc_json": json.dumps(r["dxcc"]),
            "snr_sum": r["snr_sum"], "snr_cnt": r["snr_cnt"],
            "snr_min": r["snr_min"], "snr_max": r["snr_max"],
        }
        for r in rows
    ]
    with _write_lock:
        conn.executemany(
            """INSERT INTO activity (ts, band, mode, n, unique_calls, dxcc_json,
                                     snr_sum, snr_cnt, snr_min, snr_max)
               VALUES (:ts, :band, :mode, :n, :unique_calls, :dxcc_json,
                       :snr_sum, :snr_cnt, :snr_min, :snr_max)
               ON CONFLICT(ts, band, mode) DO UPDATE SET
                 n = n + excluded.n,
                 unique_calls = unique_calls + excluded.unique_calls,
                 dxcc_json = excluded.dxcc_json,
                 snr_sum = snr_sum + excluded.snr_sum,
                 snr_cnt = snr_cnt + excluded.snr_cnt,
                 snr_min = MIN(COALESCE(snr_min, excluded.snr_min), excluded.snr_min),
                 snr_max = MAX(COALESCE(snr_max, excluded.snr_max), excluded.snr_max)""",
            data,
        )
        conn.commit()


def insert_recent(conn, rows: list[tuple]) -> None:
    """rows: [(ts, band, mode, sc, sl, rc, rl, snr, f)]"""
    if not rows:
        return
    with _write_lock:
        conn.executemany(
            "INSERT INTO recent (ts, band, mode, sc, sl, rc, rl, snr, f) VALUES (?,?,?,?,?,?,?,?,?)",
            rows,
        )
        conn.commit()


def prune(conn, now: float | None = None) -> None:
    now = int(now if now is not None else time.time())
    with _write_lock:
        conn.execute("DELETE FROM recent WHERE ts < ?", (now - config.RECENT_KEEP_SECONDS,))
        conn.execute("DELETE FROM activity WHERE ts < ?", (now - config.ACTIVITY_KEEP_SECONDS,))
        conn.commit()
