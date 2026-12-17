"""KiwiSDR 公共接收机目录（零硬件远程收听层）。

目录镜像 cdn.aethersdr.com/kiwi.json（AetherSDR 项目第三方维护，无 SLA，
kiwisdr.com 官方目录大陆被墙）。缓存 10 分钟，按"开放 API + 有空位"过滤。
礼貌使用：一次只连一台接收机、诚实 User-Agent、不长时间占用。
"""
import json
import time
import unicodedata
import urllib.request
from urllib.parse import urlparse

from . import config
from .logutil import setup_logging

log = setup_logging("agentradio.kidir")

DIRECTORY_URL = "https://cdn.aethersdr.com/kiwi.json"
CACHE_SECONDS = 600


def _clean_name(s: str) -> str:
    """去掉 emoji/符号类字符（避免 GBK 控制台崩溃），保留中英文字符。"""
    return "".join(ch for ch in s if unicodedata.category(ch) not in ("So", "Sk"))

_cache = {"ts": 0.0, "receivers": []}
_verified = {}  # host -> 最近验证通过时间戳（持久化到 data/verified_kiwi.json）
_verified_loaded = False


def _verified_path():
    return config.DATA_DIR / "verified_kiwi.json"


def _load_verified():
    global _verified, _verified_loaded
    if _verified_loaded:
        return
    _verified_loaded = True
    try:
        p = _verified_path()
        if p.exists():
            _verified = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        _verified = {}


def mark_verified(host: str):
    """某台接收机真实吐出了音频 → 记为已验证。"""
    global _verified
    _load_verified()
    _verified[host] = time.time()
    # 只保留最近 14 天
    cutoff = time.time() - 14 * 86400
    _verified = {h: t for h, t in _verified.items() if t > cutoff}
    try:
        _verified_path().parent.mkdir(parents=True, exist_ok=True)
        _verified_path().write_text(json.dumps(_verified), encoding="utf-8")
    except Exception:
        pass


def is_verified(host: str) -> bool:
    _load_verified()
    return _verified.get(host, 0) > time.time() - 14 * 86400


def _fetch():
    req = urllib.request.Request(
        DIRECTORY_URL,
        headers={"User-Agent": "AgentRadio/0.1 (amateur radio education, Shanghai)"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    out = []
    for rx in data.get("receivers", []):
        if not rx.get("ext_api"):
            continue  # 未开放 API
        url = rx.get("url", "")
        if not url:
            continue
        u = urlparse(url)
        host = u.hostname
        port = u.port or 8073
        if not host:
            continue
        # 部分接收机用状态码标记：online/active 或缺失
        status = str(rx.get("status", "online")).lower()
        if status in ("offline", "down", "inactive"):
            continue
        out.append(
            {
                "name": _clean_name(rx.get("name") or host),
                "host": host,
                "port": port,
                "secure": u.scheme == "https",  # kiwisdr.com 代理等走 TLS
                "proxy": "proxy.kiwisdr.com" in host,  # 大陆实测不可达
                "url": url,
                "grid": rx.get("grid", ""),
                "gps": rx.get("gps"),
                "bands": rx.get("bands", ""),
                "users": rx.get("users", 0),
                "users_max": rx.get("users_max", 0),
                "free": rx.get("users_max", 0) > rx.get("users", 0),
            }
        )
    return out


def _decorate() -> list[dict]:
    """给缓存条目加 verified 标记并排序（缓存命中与刷新后都必须走这里——
    曾经的 bug：缓存命中直接返回原始条目，既无 verified 也不排序，
    导致已验证接收机优先级形同虚设）。"""
    out = []
    for rx in _cache["receivers"]:
        rx = dict(rx)
        rx["verified"] = is_verified(rx["host"])
        out.append(rx)
    # 排序：已验证 → 非代理有空位 → 非代理 → 代理（大陆不可达，垫底）
    out.sort(key=lambda rx: (not rx["verified"], rx.get("proxy", False),
                             not rx.get("free", False), rx["users"], rx["name"]))
    return out


def get_receivers(force: bool = False) -> list[dict]:
    """返回接收机列表：已验证的排前面（并带 verified 标记）。

    警告：网络抓取是阻塞调用，异步代码（收音服务/维护任务）必须用
    get_receivers_async，否则会卡死事件循环（曾导致所有接口 35 秒超时）。"""
    now = time.time()
    if not force and _cache["receivers"] and now - _cache["ts"] < CACHE_SECONDS:
        return _decorate()
    try:
        fresh = _fetch()
        if fresh:
            _cache["receivers"] = fresh
            _cache["ts"] = now
            log.info("KiwiSDR 目录刷新：%d 台可用（API 开放）", len(fresh))
        else:
            # 社区镜像无 SLA，偶发返回空：沿用旧缓存，不覆盖
            log.warning("KiwiSDR 目录返回空，沿用缓存（%d 台）", len(_cache["receivers"]))
    except Exception as e:
        log.warning("KiwiSDR 目录拉取失败（沿用缓存）: %s", e)
    return _decorate()


async def get_receivers_async(force: bool = False) -> list[dict]:
    """异步版：网络抓取放进线程池，绝不阻塞事件循环。"""
    import asyncio

    now = time.time()
    if not force and _cache["receivers"] and now - _cache["ts"] < CACHE_SECONDS:
        return _decorate()
    loop = asyncio.get_running_loop()
    try:
        fresh = await loop.run_in_executor(None, _fetch)
        if fresh:
            _cache["receivers"] = fresh
            _cache["ts"] = now
            log.info("KiwiSDR 目录刷新：%d 台可用（API 开放）", len(fresh))
        else:
            log.warning("KiwiSDR 目录返回空，沿用缓存（%d 台）", len(_cache["receivers"]))
    except Exception as e:
        log.warning("KiwiSDR 目录拉取失败（沿用缓存）: %s", e)
    return _decorate()


async def refresh_pool(n: int = 20, dwell: float = 8.0) -> int:
    """后台维护：探测 n 台未验证的直连接收机，把此刻能出音频的标记为已验证。

    返回新增可用台数。礼貌间隔 1.5 秒；与收音服务并发运行无冲突（各自独立连接）。"""
    import asyncio

    from .kiwi_snd import KiwiSndClient

    candidates = [rx for rx in await get_receivers_async()
                  if not rx.get("verified", False) and not rx.get("proxy", False)][:n]
    found = 0
    for rx in candidates:
        chunks = []
        client = KiwiSndClient(rx["host"], rx["port"], secure=rx.get("secure", False),
                               on_pcm=chunks.append)
        try:
            try:
                await asyncio.wait_for(client.stream(7100.0, "lsb"), timeout=dwell)
            except asyncio.TimeoutError:
                pass
        except Exception:
            await asyncio.sleep(1.5)
            continue
        secs = sum(len(c) for c in chunks) / 2 / 12000
        if secs > 1.0:
            mark_verified(rx["host"])
            found += 1
            log.info("维护探测：%s 可用（%.1fs 音频），已加入可用池", rx["host"], secs)
        await asyncio.sleep(1.5)
    if found:
        log.info("维护探测完成：新增 %d 台可用接收机", found)
    return found


def pick_receiver(prefer_host: str | None = None) -> dict | None:
    """选一台接收机：优先指定主机，否则按（已验证 > 有空位 > 占用少）排序。
    默认排除代理（大陆不可达）。"""
    rxs = get_receivers()
    if prefer_host:
        for rx in rxs:
            if rx["host"] == prefer_host:
                return rx
    cands = [rx for rx in rxs if not rx.get("proxy", False)]
    if not cands:
        cands = rxs
    if not cands:
        return None
    cands.sort(key=lambda rx: (not rx.get("verified", False),
                               not rx.get("free", False), rx["users"]))
    return cands[0]
