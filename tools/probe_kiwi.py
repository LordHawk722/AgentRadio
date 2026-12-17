"""开发工具：批量探测 KiwiSDR 接收机，把能真实出音频的标记为已验证。

用法: .venv/Scripts/python.exe tools/probe_kiwi.py [数量] [每台秒数]
"""
import asyncio
import sys
import time

sys.path.insert(0, ".")
from agentradio import kiwi_dir
from agentradio.kiwi_snd import KiwiSndClient


async def try_rx(rx, freq=7100.0, mode="lsb", dur=8):
    chunks = []
    client = KiwiSndClient(rx["host"], rx["port"], secure=rx.get("secure", False),
                           on_pcm=chunks.append)
    try:
        await asyncio.wait_for(client.stream(freq, mode), timeout=dur)
    except asyncio.TimeoutError:
        pass
    except Exception as e:
        return False, type(e).__name__
    secs = sum(len(c) for c in chunks) / 2 / 12000
    if secs > 1.0:  # 至少收到 1 秒音频才算可用
        kiwi_dir.mark_verified(rx["host"])
        return True, f"{secs:.1f}s"
    return False, "no-audio"


async def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    dur = float(sys.argv[2]) if len(sys.argv) > 2 else 8
    good = 0
    # 跳过代理（大陆不可达），只看直连接收机
    candidates = [rx for rx in kiwi_dir.get_receivers() if not rx.get("proxy", False)][:n]
    print(f"候选 {len(candidates)} 台（已排除代理）", flush=True)
    for i, rx in enumerate(candidates):
        ok, info = await try_rx(rx, dur=dur)
        mark = "OK " if ok else "-- "
        print(f"{mark}{rx['host']:32s} {info}", flush=True)
        good += ok
        await asyncio.sleep(1.5)  # 礼貌间隔
    print(f"== 探测完成：{good}/{n} 台可用，已验证缓存已更新 ==", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
