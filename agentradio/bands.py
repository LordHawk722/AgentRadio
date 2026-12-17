"""波段元数据：频率范围、展示颜色、中心频率。

波段色板：业余无线电社区惯例色系（RBN/ARRL 波段色），按 dataviz 规范在 OKLCH
空间校入浅色明度带（L 0.43-0.78）、色度 ≥0.1、浅色表面 #ffffff 上对比度达标
（经 validate_palette.js 验证，tools/oklch_adjust.mjs 生成）。
已知限制：色觉缺陷（protan/deutan）下蓝↔紫、橙↔绿、品红↔粉相邻对仍会趋同
（色轮物理极限）——缓解：图例文字、波段筛选器（地图连线视图一次只看一个波段）、
最近通联表格视图。黄色/橙色/青色/品红在浅色表面上对比度低于 3:1（relief rule）：
图例恒带文字标签 + 表格视图兜底。
15m 保持社区惯例灰色（视觉上作为 Other 处理，不参与系列色验证）。
"""

BAND_INFO = {
    "160m": {"freq_mhz": 1.85, "color": "#f2a600", "lo": 1.8, "hi": 2.0},
    "80m": {"freq_mhz": 3.6, "color": "#008a17", "lo": 3.5, "hi": 4.0},
    "40m": {"freq_mhz": 7.1, "color": "#f47230", "lo": 7.0, "hi": 7.3},
    "30m": {"freq_mhz": 10.13, "color": "#d83838", "lo": 10.1, "hi": 10.15},
    "20m": {"freq_mhz": 14.15, "color": "#6a4ce2", "lo": 14.0, "hi": 14.35},
    "17m": {"freq_mhz": 18.1, "color": "#257de0", "lo": 18.068, "hi": 18.168},
    "15m": {"freq_mhz": 21.2, "color": "#666666", "lo": 21.0, "hi": 21.45},
    "12m": {"freq_mhz": 24.9, "color": "#00b894", "lo": 24.89, "hi": 24.99},
    "10m": {"freq_mhz": 28.5, "color": "#ee7fac", "lo": 28.0, "hi": 29.7},
    "6m": {"freq_mhz": 50.2, "color": "#db4f8f", "lo": 50.0, "hi": 54.0},
}

# 模式色：浅色分类槽（固定顺序固定映射，过滤不重涂）
MODE_COLORS = {
    "FT8": "#257de0",
    "FT4": "#00b894",
    "CW": "#f47230",
    "RTTY": "#f2a600",
    "WSPR": "#ee7fac",
    "JS8": "#6a4ce2",
}

# 热力图（幅度编码）：蓝色序贯色阶（浅色模式，低→高）
HEATMAP_RAMP = [
    "#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1",
    "#519ced", "#338ced", "#257de0", "#2370cd", "#1b64be",
]


def freq_mhz_to_band(freq_mhz: float) -> str | None:
    """按业余频段频率范围映射波段名；不在业余频段内返回 None。"""
    for name, info in BAND_INFO.items():
        if info["lo"] <= freq_mhz <= info["hi"]:
            return name
    return None
