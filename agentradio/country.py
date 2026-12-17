"""呼号前缀 → 国家/地区名（离线查询，数据来自 AD1C cty.dat）。

- 首次运行从 country-files.com 下载 cty.dat（105KB，业余无线电界标准数据文件），
  解析成 {呼号前缀: 实体名} 缓存到 data/country.json
- 缓存有效期 7 天；下载失败时沿用旧缓存；无缓存时返回 None（弹窗显示"地点未知"）
- 常见实体配中文名（内置词典），其余用英文名
"""
import json
import logging
import re
import threading
import time
import urllib.request

from . import config
from .logutil import setup_logging

log = setup_logging("agentradio.country")

CTY_URL = "https://www.country-files.com/cty/cty.dat"
CACHE_DAYS = 7
_lock = threading.Lock()
_data: dict | None = None
_loaded = False

# 常见实体的中文名（cty.dat 里是英文名）
CN_NAMES = {
    "China": "中国", "Japan": "日本", "United States": "美国", "Germany": "德国",
    "Italy": "意大利", "France": "法国", "England": "英格兰", "Spain": "西班牙",
    "Australia": "澳大利亚", "Russia": "俄罗斯", "Brazil": "巴西", "Canada": "加拿大",
    "Netherlands": "荷兰", "Belgium": "比利时", "Switzerland": "瑞士",
    "Austria": "奥地利", "Poland": "波兰", "Czech Republic": "捷克",
    "Slovakia": "斯洛伐克", "Hungary": "匈牙利", "Romania": "罗马尼亚",
    "Bulgaria": "保加利亚", "Greece": "希腊", "Portugal": "葡萄牙",
    "Ireland": "爱尔兰", "Scotland": "苏格兰", "Wales": "威尔士",
    "Northern Ireland": "北爱尔兰", "Denmark": "丹麦", "Sweden": "瑞典",
    "Norway": "挪威", "Finland": "芬兰", "Iceland": "冰岛", "Ukraine": "乌克兰",
    "Belarus": "白俄罗斯", "Lithuania": "立陶宛", "Latvia": "拉脱维亚",
    "Estonia": "爱沙尼亚", "Croatia": "克罗地亚", "Serbia": "塞尔维亚",
    "Slovenia": "斯洛文尼亚", "Turkey": "土耳其", "Israel": "以色列",
    "India": "印度", "Indonesia": "印度尼西亚", "Thailand": "泰国",
    "Philippines": "菲律宾", "Malaysia": "马来西亚", "Singapore": "新加坡",
    "South Korea": "韩国", "New Zealand": "新西兰", "Argentina": "阿根廷",
    "Chile": "智利", "Mexico": "墨西哥", "South Africa": "南非", "Egypt": "埃及",
    "Morocco": "摩洛哥", "Kenya": "肯尼亚", "Taiwan": "中国台湾",
    "Hong Kong": "中国香港", "Macao": "中国澳门", "Alaska": "美国阿拉斯加",
    "Hawaii": "美国夏威夷", "Puerto Rico": "波多黎各", "Cuba": "古巴",
    "Vietnam": "越南", "Laos": "老挝", "Cambodia": "柬埔寨", "Myanmar": "缅甸",
    "Mongolia": "蒙古", "Kazakhstan": "哈萨克斯坦", "Uzbekistan": "乌兹别克斯坦",
    "Iran": "伊朗", "Iraq": "伊拉克", "Saudi Arabia": "沙特阿拉伯",
    "United Arab Emirates": "阿联酋", "Qatar": "卡塔尔", "Kuwait": "科威特",
    "Cyprus": "塞浦路斯", "Malta": "马耳他", "Luxembourg": "卢森堡",
    "Sardinia": "意大利撒丁", "Sicily": "意大利西西里", "Canary Islands": "加那利群岛",
    "Azores": "亚速尔群岛", "Madeira": "马德拉", "Greenland": "格陵兰",
    "Fiji": "斐济", "Papua New Guinea": "巴布亚新几内亚",
    "Sri Lanka": "斯里兰卡", "Nepal": "尼泊尔", "Pakistan": "巴基斯坦",
    "Bangladesh": "孟加拉国", "Venezuela": "委内瑞拉", "Colombia": "哥伦比亚",
    "Peru": "秘鲁", "Uruguay": "乌拉圭", "Paraguay": "巴拉圭", "Bolivia": "玻利维亚",
    "Ecuador": "厄瓜多尔", "Panama": "巴拿马", "Costa Rica": "哥斯达黎加",
    "Nigeria": "尼日利亚", "Tunisia": "突尼斯", "Algeria": "阿尔及利亚",
}


def _cache_path():
    return config.DATA_DIR / "country.json"


def _parse_cty(text: str) -> dict:
    prefix_map = {}
    current_name = None
    for line in text.splitlines():
        if not line.strip():
            continue
        if not line[0].isspace():
            # 实体头行：Name: DXCC: WAE: cont: lat: lon: tz: prefix:
            parts = line.split(":")
            current_name = parts[0].strip()
        else:
            # 前缀行：    pf1,pf2,...;
            if current_name is None:
                continue
            body = line.strip().rstrip(";")
            for tok in body.split(","):
                tok = tok.strip()
                if not tok or tok.startswith("*"):
                    continue
                tok = tok.split("=")[0]  # 去掉 = 区域别名（如 3D2=3D2R）
                prefix_map[tok.upper()] = current_name
    return prefix_map


def _download_parse() -> dict:
    req = urllib.request.Request(CTY_URL, headers={"User-Agent": "AgentRadio/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("utf-8", errors="replace")
    prefix_map = _parse_cty(text)
    if not prefix_map:
        raise ValueError("cty.dat 解析为空")
    _cache_path().parent.mkdir(parents=True, exist_ok=True)
    _cache_path().write_text(json.dumps(prefix_map, ensure_ascii=False), encoding="utf-8")
    log.info("国家前缀表已更新：%d 条前缀", len(prefix_map))
    return prefix_map


def _load():
    global _data, _loaded
    with _lock:
        if _loaded:
            return
        _loaded = True
        p = _cache_path()
        if p.exists():
            try:
                _data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                _data = None
            # 超过 7 天 → 后台刷新（不阻塞查询）
            if time.time() - p.stat().st_mtime > CACHE_DAYS * 86400:
                threading.Thread(target=_safe_refresh, daemon=True).start()
        if not _data:
            try:
                _data = _download_parse()
            except Exception as e:
                log.warning("国家前缀表下载失败：%s", e)
                _data = {}


def _safe_refresh():
    try:
        _download_parse()
        global _data
        _data = json.loads(_cache_path().read_text(encoding="utf-8"))
    except Exception as e:
        log.warning("国家前缀表后台刷新失败：%s", e)


def country_of(callsign: str | None) -> str | None:
    """呼号 → 国家名（中文优先，否则英文；未知返回 None）。"""
    if not callsign:
        return None
    _load()
    if not _data:
        return None
    call = callsign.upper()
    # 前缀最长优先匹配（最多查 6 位，业余呼号前缀不会更长）
    for ln in range(min(6, len(call)), 0, -1):
        name = _data.get(call[:ln])
        if name:
            return CN_NAMES.get(name, name)
    return None
