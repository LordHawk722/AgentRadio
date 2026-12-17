"""常驻收音服务：像真收音机一样保持一条与最优 KiwiSDR 接收机的长连接。

- 启动后自动挑选最优接收机（已验证 > 有空位 > 占用少）并保持连接
- 调谐（tune）不重开连接：直接在当前流上发 SET mod——频率轴上滑到哪就听哪
- 接收机掉线/通道被收 → 自动换下一台并重连，重调到最后频率——用户无感
- 音频经 monitor.bus 广播给浏览器（PCM + meta），不管有没有信号噪声总在流
"""
import asyncio
import logging
import time

from . import kiwi_dir, monitor
from .bands import freq_mhz_to_band
from .kiwi_snd import KiwiSndClient
from .logutil import setup_logging

log = setup_logging("agentradio.radio")


class RadioService:
    def __init__(self):
        self.cmds: asyncio.Queue = asyncio.Queue()
        self.task: asyncio.Task | None = None
        self.freq = 14290.0  # 默认落在安静语音频道（拍片场景：平时没人说话）
        self.mode = "usb"
        self.status = {"connected": False, "host": None, "name": None,
                       "freq": self.freq, "mode": self.mode, "rssi": None,
                       "band": freq_mhz_to_band(self.freq / 1000.0), "msg": "启动中…"}
        self._cooldown: dict = {}

    def _set(self, **kw):
        self.status.update(kw)

    def start(self, loop):
        if self.task and not self.task.done():
            return
        self.task = loop.create_task(self._run())

    async def tune(self, freq: float, mode: str | None = None):
        """调谐：更新状态 + 入队命令（常驻连接上在线执行）。"""
        mode = (mode or self.mode).lower()
        if mode not in ("usb", "lsb", "am"):
            mode = "usb"
        self.freq = float(freq)
        self.mode = mode
        self._set(freq=self.freq, mode=self.mode,
                  band=freq_mhz_to_band(self.freq / 1000.0))
        await self.cmds.put((self.freq, self.mode))
        monitor.bus.publish("meta", {"freq": self.freq, "mode": self.mode,
                                     "band": self.status["band"]})

    async def _pick(self):
        now = time.time()
        rxs = [rx for rx in await kiwi_dir.get_receivers_async()
               if not rx.get("proxy", False) and self._cooldown.get(rx["host"], 0) < now]
        if not rxs:
            rxs = [rx for rx in await kiwi_dir.get_receivers_async()
                   if self._cooldown.get(rx["host"], 0) < now]
        if not rxs:
            return None
        rxs.sort(key=lambda rx: (not rx.get("verified", False),
                                 not rx.get("free", False), rx["users"], rx["name"]))
        return rxs[0]

    async def _run(self):
        log.info("常驻收音服务启动（初始 %s kHz %s）", self.freq, self.mode.upper())
        self._set(msg="正在连接接收机…")
        fail_streak = 0
        got_pcm = {"v": False}

        def on_pcm(pcm: bytes):
            if len(pcm) == 0:
                return  # 哑巴接收机的空帧，不广播
            if not got_pcm["v"]:
                got_pcm["v"] = True
                kiwi_dir.mark_verified(self.status["host"])  # 能出音频 → 晋升已验证
            monitor.bus.publish("pcm", pcm)

        while True:
            rx = await self._pick()
            log.info("_pick 选中: %s (verified=%s, cooldown=%s)", rx["host"] if rx else None,
                     rx.get("verified") if rx else None,
                     self._cooldown.get(rx["host"]) if rx else None)
            if rx is None:
                self._set(connected=False, msg="无可用接收机，30 秒后重试…")
                await asyncio.sleep(30)
                fail_streak = 0
                continue
            self._set(connected=True, host=rx["host"], name=rx["name"][:28],
                      msg=f"已连接 {rx['name'][:28]} · 在线调谐中")
            got_pcm["v"] = False
            monitor.bus.publish("meta", {"freq": self.freq, "mode": self.mode,
                                         "band": self.status["band"],
                                         "receiver": rx["name"][:28]})
            client = KiwiSndClient(
                rx["host"], rx["port"], secure=rx.get("secure", False),
                on_pcm=on_pcm,
                on_rssi=lambda v: (self._set(rssi=v),
                                   monitor.bus.publish("meta", {"rssi": round(v, 1)})),
            )
            session_start = time.time()
            try:
                await client.stream(self.freq, self.mode, cmds=self.cmds)
                # 正常关闭（极少见）→ 直接重连
                self._set(connected=False, msg="连接关闭，自动重连…")
                fail_streak = 0
            except Exception as e:
                fail_streak += 1
                session_len = time.time() - session_start
                # 短命会话惩罚：2 分钟内被踢 → 该机大概率有访客时限/不稳定，
                # 冷却 10 分钟，让服务去用能长驻的接收机
                if session_len < 120:
                    cooldown = 600
                else:
                    cooldown = 45 if rx.get("verified", False) else 180
                self._cooldown[rx["host"]] = time.time() + cooldown
                self._set(connected=False,
                          msg=f"接收机 {rx['name'][:20]} 不可用（{type(e).__name__}），自动换台…")
                log.info("收音会话 %s 中断（%s，会话 %.0fs），%d 秒后换台",
                         rx["host"], type(e).__name__, session_len, cooldown)
                # 连续失败过多 → 歇 15 秒，并解除已验证接收机的冷却（下一轮优先重试好机器）
                if fail_streak >= 8:
                    fail_streak = 0
                    self._set(msg="已尝试多台接收机均不可用，15 秒后重试最优接收机…")
                    verified_hosts = [r["host"] for r in kiwi_dir.get_receivers()
                                      if r.get("verified", False)]
                    for h in verified_hosts:
                        self._cooldown.pop(h, None)
                    await asyncio.sleep(15)
                else:
                    await asyncio.sleep(2)
