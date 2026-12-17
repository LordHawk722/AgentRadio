"""PSKReporter MQTT 实时订阅器（数字模式主源：FT8/FT4/JS8/WSPR）。

条款落实（mqtt.pskreporter.info "Terms of use"）：
- client id 具名：agentradio-<呼号>-<随机串>（config.MQTT_CLIENT_ID）
- 只订所需：按 10 个业余波段订阅 pskr/filter/v2/{波段}/#（约全量 1/3 流量）
- 重连指数退避：几秒起步、上限 2 分钟（reconnect_delay_set(5, 120)）
- 按 sq 字段去重（重叠订阅会收到副本）
- 批量写库，防止落后 1MB 被服务端静默丢 spot
"""
import json
import time
from collections import deque
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

from . import config, db
from .bands import MODE_COLORS
from .buckets import MinuteBuckets
from .geo import GRID_RE
from .logutil import setup_logging

log = setup_logging("agentradio.pskr")

MODES = set(MODE_COLORS)  # CW/RTTY 也会出现在通配订阅里，但 RBN 才是它们的源（模式单源）
DIGITAL_MODES = {"FT8", "FT4", "JS8", "WSPR"}

SQ_DEDUP_MAX = 200_000
RECENT_FLUSH_ROWS = 500
RECENT_FLUSH_SECS = 5.0
BUCKET_FLUSH_SECS = 15.0
PRUNE_EVERY_SECS = 600.0


def _clean_grid(g: str | None) -> str | None:
    if g and GRID_RE.match(g.strip().upper()):
        return g.strip().upper()
    return None


def make_client() -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID)
    client.reconnect_delay_set(min_delay=5, max_delay=120)  # 条款：几秒起步、最多几分钟

    state = {
        "conn": None,
        "buckets": None,
        "recent": [],
        "seen": deque(maxlen=SQ_DEDUP_MAX),
        "last_flush": 0.0,
        "last_bucket_flush": 0.0,
        "last_prune": 0.0,
        "count": 0,
    }

    def on_connect(client, userdata, flags, reason_code, properties):
        topics = [(f"pskr/filter/v2/{b}/#", 0) for b in config.BANDS]
        client.subscribe(topics)
        log.info("已连接 %s，订阅 %d 个波段主题", config.MQTT_HOST, len(topics))
        if state["conn"] is None:
            state["conn"] = db.connect()
            state["buckets"] = MinuteBuckets(state["conn"])

    def on_message(client, userdata, msg):
        try:
            payload = json.loads(msg.payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return
        md = payload.get("md")
        if md not in DIGITAL_MODES:
            return
        sq = payload.get("sq")
        if sq is None:
            return
        if sq in state["seen"]:
            return  # 重叠订阅副本
        state["seen"].append(sq)

        band = payload.get("b") or ""
        if band not in config.BANDS:
            return
        sc, rc = payload.get("sc"), payload.get("rc")
        sl, rl = _clean_grid(payload.get("sl")), _clean_grid(payload.get("rl"))
        snr = payload.get("rp")
        try:
            snr = float(snr) if snr is not None else None
        except (TypeError, ValueError):
            snr = None
        f = payload.get("f")
        try:
            f = float(f) if f is not None else None
        except (TypeError, ValueError):
            f = None

        dxcc = None
        sa, ra = payload.get("sa"), payload.get("ra")
        if isinstance(sa, int):
            dxcc = sa
        elif isinstance(ra, int):
            dxcc = ra

        now = time.time()
        state["buckets"].add(band, md, sc or "", snr, dxcc)
        state["recent"].append((int(now), band, md, sc, sl, rc, rl, snr, f))
        state["count"] += 1

        # 批量落库，跟住流量
        if len(state["recent"]) >= RECENT_FLUSH_ROWS or time.time() - state["last_flush"] >= RECENT_FLUSH_SECS:
            if state["conn"] is not None:
                db.insert_recent(state["conn"], state["recent"])
            state["recent"] = []
            state["last_flush"] = time.time()
        # 定期落聚合（写后重置：被强杀最多丢 15 秒聚合）
        if time.time() - state["last_bucket_flush"] >= BUCKET_FLUSH_SECS:
            if state["buckets"] is not None:
                state["buckets"].flush()
            state["last_bucket_flush"] = time.time()
        if time.time() - state["last_prune"] >= PRUNE_EVERY_SECS and state["conn"] is not None:
            db.prune(state["conn"])
            state["last_prune"] = time.time()

    client.on_connect = on_connect
    client.on_message = on_message
    client._agentradio_state = state
    return client


def main() -> None:
    log.info("PSKReporter MQTT 订阅器启动（client id=%s）", config.MQTT_CLIENT_ID)
    client = make_client()
    try:
        client.connect(config.MQTT_HOST, config.MQTT_PORT, keepalive=60)
        client.loop_forever()
    except KeyboardInterrupt:
        log.info("收到中断，退出")
    finally:
        state = client._agentradio_state
        if state["buckets"] is not None:
            state["buckets"].close()
        if state["recent"] and state["conn"] is not None:
            db.insert_recent(state["conn"], state["recent"])
        if state["conn"] is not None:
            state["conn"].close()
        client.disconnect()


if __name__ == "__main__":
    main()
