"""Maidenhead 网格定位（grid locator）→ 经纬度。"""
import re

GRID_RE = re.compile(r"^[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?$")


def maidenhead_to_latlon(grid: str) -> tuple[float, float] | None:
    """把 4/6 位 Maidenhead 网格（如 JO55、IO91ea32）换算为网格中心经纬度。

    非法或长度不为 4/6 时返回 None（调用方应把该字段视为缺失，而不是猜测）。
    """
    if not grid:
        return None
    g = grid.upper().strip()
    if not GRID_RE.match(g) or len(g) not in (4, 6):
        return None
    lon = -180.0 + (ord(g[0]) - 65) * 20.0 + int(g[2]) * 2.0
    lat = -90.0 + (ord(g[1]) - 65) * 10.0 + int(g[3]) * 1.0
    if len(g) == 6:
        lon += (ord(g[4]) - 65) * (5.0 / 60.0)
        lat += (ord(g[5]) - 65) * (2.5 / 60.0)
        lon += 2.5 / 60.0   # 移到子格中心
        lat += 1.25 / 60.0
    else:
        lon += 1.0          # 移到 4 位格中心
        lat += 0.5
    return (lat, lon)
