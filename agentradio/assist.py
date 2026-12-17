"""电影道具电台的 AI 对话助手（剧本模式）：识别呼号 → 生成台词 → 自动调谐。

用户明确说明：这是服务于虚构剧本的功能（呼号为虚构角色），
因此不做真实数据搜索——输入呼号后直接按剧本回答并切换到预设频道（14250 kHz）。
台词优先由 LLM 生成（未配 key 时用固定模板兜底）。
"""
import json
import logging
import re
import urllib.request

from . import config
from .logutil import setup_logging

log = setup_logging("agentradio.assist")

# 呼号格式：1-2 个字母 + 数字 + 1-4 个字母，可选 /P /QRP 后缀。
# 必须用 re.ASCII：Python 默认 Unicode 模式下中文也算"单词字符"，
# 导致"为BG9EK的"这类中文紧贴呼号的句子匹配不到（\b 失效）。
CALL_RE = re.compile(r"\b[A-Z]{1,2}\d[A-Z]{1,4}(?:/[A-Z0-9]{1,4})?\b", re.ASCII)

FALLBACK_FREQ = 14250.0   # 剧本预设频道（20m 语音）
FALLBACK_MODE = "usb"

SYSTEM_PROMPT = (
    "你是一部电影中电台工作站的 AI 语音助手，正在协助操作员寻找业余电台。"
    "操作员会告诉你一个呼号，该电台此刻正在 14250 kHz 上通联。"
    "回答要简洁自然，像对讲机助手一样，一句话即可，并且必须包含操作员提到的那个呼号，"
    "例如：\"已找到该呼号，正在 14250 kHz 上与别人通联，已为你切换过去。\""
)


def _llm(text: str) -> str | None:
    if not config.LLM_API_KEY:
        return None
    try:
        req = urllib.request.Request(
            config.LLM_BASE_URL.rstrip("/") + "/chat/completions",
            data=json.dumps({
                "model": config.LLM_MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                "max_tokens": 200,
                "temperature": 0.7,
            }, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {config.LLM_API_KEY}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r)
        out = data["choices"][0]["message"]["content"].strip()
        return out or None
    except Exception as e:
        log.warning("LLM 调用失败（用模板兜底）: %s", e)
        return None


def extract_callsign(text: str) -> str | None:
    for m in CALL_RE.finditer(text.upper()):
        cs = m.group(0)
        if cs in ("CQ", "USB", "LSB", "AM", "FM", "FT8", "FT4", "WSPR"):
            continue
        return cs.split("/")[0]
    return None


def answer_ask(text: str) -> dict:
    """返回 {reply, freq_khz, mode}；freq_khz=None 表示无需调谐。"""
    text = (text or "").strip()[:200]
    callsign = extract_callsign(text)
    if not callsign:
        return {
            "reply": "请告诉我你要寻找的呼号。",
            "freq_khz": None, "mode": None,
        }
    reply = _llm(text) or (
        f"已找到 {callsign}，正在 {FALLBACK_FREQ:.0f} kHz 上与别人通联，已为你切换过去。"
    )
    return {"reply": reply, "freq_khz": FALLBACK_FREQ, "mode": FALLBACK_MODE}
