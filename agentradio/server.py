"""Web 服务：REST + WebSocket + 静态仪表盘。

GET  /              → 仪表盘页面
GET  /api/summary   → KPI、分钟聚合、地图电台标注
GET  /api/history?hours=24 → 更长时间窗的分钟聚合
WS   /ws            → 每 5 秒推送 /api/summary 增量
WS   /ws/audio      → 手动调台音频代理（KiwiSDR → 解码 PCM → 浏览器）
"""
import asyncio
import sqlite3
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import assist, config, country, db, kiwi_dir, monitor, radio
from .bands import BAND_INFO, HEATMAP_RAMP, MODE_COLORS
from .geo import maidenhead_to_latlon
from .logutil import setup_logging

log = setup_logging("agentradio.server")

STATIC_DIR = config.ROOT / "static"


def open_conn():
    conn = db.connect()
    conn.row_factory = sqlite3.Row
    return conn


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.conn = open_conn()
    app.state.radio = radio.RadioService()
    app.state.radio.start(asyncio.get_running_loop())
    log.info("Web 服务启动: http://%s:%s", config.HOST, config.PORT)

    # 后台维护：每 30 分钟探测一批接收机，自动扩充可用池
    async def maintain():
        await asyncio.sleep(300)  # 启动 5 分钟后再开始
        while True:
            try:
                await kiwi_dir.refresh_pool(20)
            except Exception as e:
                log.warning("接收机维护探测异常：%s", e)
            await asyncio.sleep(1800)

    maintain_task = asyncio.get_running_loop().create_task(maintain())
    yield
    maintain_task.cancel()
    if app.state.radio.task:
        app.state.radio.task.cancel()
    app.state.conn.close()


app = FastAPI(title="AgentRadio", lifespan=lifespan)


def _geo_row(spot: dict) -> dict:
    sl = maidenhead_to_latlon(spot["sl"]) if spot.get("sl") else None
    rl = maidenhead_to_latlon(spot["rl"]) if spot.get("rl") else None
    return {
        "ts": spot["ts"],
        "band": spot["band"],
        "mode": spot["mode"],
        "sc": spot["sc"],
        "sl": spot["sl"],  # 原始网格串（聚合用）
        "sl_lat": sl[0] if sl else None,
        "sl_lon": sl[1] if sl else None,
        "rc": spot["rc"],
        "rl": spot["rl"],
        "rl_lat": rl[0] if rl else None,
        "rl_lon": rl[1] if rl else None,
        "snr": spot["snr"],
        "f": spot["f"],
    }


def build_summary(conn, map_minutes: int = 10) -> dict:
    now = int(time.time())
    window = now - 7200  # 2 小时

    rows = conn.execute(
        "SELECT ts, band, mode, n, unique_calls, dxcc_json, snr_sum, snr_cnt, snr_min, snr_max "
        "FROM activity WHERE ts >= ? ORDER BY ts, band, mode",
        (window,),
    ).fetchall()
    minutes = [
        {
            "ts": r["ts"],
            "band": r["band"],
            "mode": r["mode"],
            "n": r["n"],
            "unique_calls": r["unique_calls"],
            "snr_mean": round(r["snr_sum"] / r["snr_cnt"], 1) if r["snr_cnt"] else None,
        }
        for r in rows
    ]

    # KPI
    kpi_window = now - 60
    last_hour = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(n),0), COALESCE(SUM(snr_sum),0), COALESCE(SUM(snr_cnt),0) "
        "FROM activity WHERE ts >= ?",
        (now - 3600,),
    ).fetchone()
    recent_min = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(n),0) FROM activity WHERE ts >= ?", (kpi_window,)
    ).fetchone()
    by_mode_1m = conn.execute(
        "SELECT mode, COALESCE(SUM(n),0) FROM activity WHERE ts >= ? GROUP BY mode",
        (kpi_window,),
    ).fetchall()
    busiest = conn.execute(
        "SELECT band, SUM(n) FROM activity WHERE ts >= ? GROUP BY band ORDER BY 2 DESC LIMIT 1",
        (now - 3600,),
    ).fetchone()
    active_calls = conn.execute(
        "SELECT COUNT(DISTINCT sc) + COUNT(DISTINCT rc) FROM recent WHERE ts >= ?",
        (now - 3600,),
    ).fetchone()[0] or 0

    rate_by_mode = {m: c for m, c in by_mode_1m}
    kpis = {
        "spots_1m": recent_min[1] or 0,
        "spots_1h": last_hour[1] or 0,
        "rate_cw_per_min": rate_by_mode.get("CW", 0),
        "rate_ft8_per_min": rate_by_mode.get("FT8", 0),
        "active_calls_1h": active_calls,
        "snr_mean_1h": round(last_hour[2] / last_hour[3], 1) if last_hour[3] else None,
        "busiest_band_1h": busiest[0] if busiest and busiest[1] else None,
    }

    recent = conn.execute(
        "SELECT ts, band, mode, sc, sl, rc, rl, snr, f FROM recent "
        "WHERE ts >= ? ORDER BY ts DESC LIMIT 6000",
        (now - map_minutes * 60,),
    ).fetchall()
    raw_spots = [_geo_row(dict(r)) for r in recent]

    # 电台标注：按 (呼号, 4位网格) 聚合出活跃电台（发射台 + 监测站）。
    # 位置用该台最常出现的 6 位网格中心（约 5km 精度）——4 位网格中心
    # 落在规则经纬度格线上，会造成"横平竖直棋盘状"的假象。
    stations: dict = {}
    for p in raw_spots:
        for role, call, grid in (("tx", p["sc"], p["sl"]), ("rx", p["rc"], p["rl"])):
            if not call or not grid:
                continue
            g4 = grid[:4]
            key = (role, call, g4)
            e = stations.get(key)
            if e is None:
                e = stations[key] = {
                    "callsign": call, "role": role, "lat": 0.0, "lon": 0.0,
                    "grid": g4, "n": 0, "bands": set(), "modes": set(),
                    "band_counts": {}, "grids": {}, "snr_best": None, "last": 0,
                }
            e["n"] += 1
            e["bands"].add(p["band"])
            e["modes"].add(p["mode"])
            e["band_counts"][p["band"]] = e["band_counts"].get(p["band"], 0) + 1
            g = grid[:6] if len(grid) >= 6 else g4
            e["grids"][g] = e["grids"].get(g, 0) + 1
            if p["snr"] is not None and (e["snr_best"] is None or p["snr"] > e["snr_best"]):
                e["snr_best"] = p["snr"]
            e["last"] = max(e["last"], p["ts"])
    map_stations = sorted(
        stations.values(), key=lambda e: -e["n"]
    )[:500]
    for e in map_stations:
        # 波段按该台的活跃度排序（主活跃波段在前，用于上色）
        e["bands"] = sorted(e["bands"], key=lambda b: -e["band_counts"].get(b, 0))
        e.pop("band_counts", None)
        # 位置 = 最常出现的 6 位网格中心（真实位置，约 5km 精度）
        best_grid = max(e["grids"].items(), key=lambda kv: kv[1])[0]
        ll = maidenhead_to_latlon(best_grid)
        if ll:
            e["lat"], e["lon"] = ll
            e["grid"] = best_grid
        e.pop("grids", None)
        e["modes"] = sorted(e["modes"])
        e["country"] = country.country_of(e["callsign"])
    return {
        "now": now,
        "kpis": kpis,
        "band_info": {k: {"freq_mhz": v["freq_mhz"], "color": v["color"], "lo": v["lo"], "hi": v["hi"]} for k, v in BAND_INFO.items()},
        "mode_colors": MODE_COLORS,
        "heatmap_ramp": HEATMAP_RAMP,
        "minutes": minutes,
        "map_stations": map_stations,
    }


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/summary")
def api_summary(map_minutes: int = 10):
    map_minutes = max(2, min(map_minutes, 60))
    return JSONResponse(build_summary(app.state.conn, map_minutes))


@app.get("/api/history")
def api_history(hours: int = 24):
    hours = max(1, min(hours, 168))
    window = int(time.time()) - hours * 3600
    rows = app.state.conn.execute(
        "SELECT ts, band, mode, n FROM activity WHERE ts >= ? ORDER BY ts", (window,)
    ).fetchall()
    return JSONResponse({"minutes": [dict(r) for r in rows]})


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            await ws.send_json(build_summary(app.state.conn))
            await asyncio.sleep(5)
    except (WebSocketDisconnect, RuntimeError):
        pass


# ---------- 常驻收音（KiwiSDR 风格：自动连接 + 在线调谐 + 实时音频总线） ----------

@app.post("/api/radio/tune")
async def api_radio_tune(payload: dict):
    freq = float(payload.get("freq", 14250.0))
    mode = payload.get("mode")
    await app.state.radio.tune(freq, mode)
    return JSONResponse({"ok": True, "status": app.state.radio.status})


@app.get("/api/radio/status")
async def api_radio_status():
    return JSONResponse(app.state.radio.status)


@app.post("/api/radio/ask")
async def api_radio_ask(payload: dict):
    """AI 对话（剧本模式）：识别呼号 → 生成台词。

    注意：不在后端调台——调台由前端在"揭晓答案"的同一刻执行，
    否则观众会看到电台在搜索结果出现之前就自己切走了。"""
    text = str(payload.get("text", ""))[:200]
    ans = await asyncio.get_running_loop().run_in_executor(
        None, assist.answer_ask, text
    )
    return JSONResponse(ans)


@app.websocket("/ws/radio")
async def ws_radio(ws: WebSocket):
    """常驻收音直播：二进制 = PCM(12kHz int16 LE)，文本 JSON = meta（频率/模式/波段/RSSI/接收机）。"""
    await ws.accept()
    q = monitor.bus.subscribe()
    try:
        while True:
            kind, payload = await q.get()
            if kind == "pcm":
                await ws.send_bytes(payload)
            else:
                await ws.send_json(payload)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        monitor.bus.unsubscribe(q)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def main() -> None:
    import uvicorn

    uvicorn.run("agentradio.server:app", host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
