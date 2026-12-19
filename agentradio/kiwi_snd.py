"""KiwiSDR 音频流客户端（SND）。

协议要点（依据 jks-prv/kiwiclient 参考实现，Apache-2.0/GPL 混合项目，
本实现为独立重写，仅复用其公开协议事实）：
- WS 端点: ws://host:8073/{unix_ts}/SND
- 连接后发送文本帧: "SET auth t=kiwi p="（公共免密接收机）、"SET ident_user=..."
- 服务器下发 "SET key=value ..." 文本帧（一帧可含多条）与二进制 SND 帧
- SND 帧: flags(1B) + seq(4B 大端) + smeter(2B 大端) + 音频数据
  flags & 0x10 表示 IMA ADPCM 压缩（每字节 2 个 4-bit 样本）
- 采样率由服务器 "SET audio_rate=12000" 告知（SND 为 12 kHz 单声道 16-bit）
- 保活：回应服务器的 "SET keepalive"，并每 4 秒主动发一次，否则会被踢
- 调谐: "SET mod=usb low_cut=300 high_cut=2700 freq=14250.000"
- 错误: 服务器文本帧含 too_busy / redirect / badp / tlimit 等键
"""
import asyncio
import json
import logging
import struct
import time
from array import array

import websockets

from .logutil import setup_logging

log = setup_logging("agentradio.kiwi")

SND_FLAG_COMPRESSED = 0x10      # IMA ADPCM 压缩（每字节 2 样本，低半字节在前）
SND_FLAG_RESTART = 0x20         # 解码器状态复位（index=0, prev=0）
SND_FLAG_SQUELCH_UI = 0x40
SND_FLAG_LITTLE_ENDIAN = 0x80   # 未压缩 PCM 为小端
SND_FLAG_NEW_FREQ = 0x04        # 刚切换频率后的首帧

# IMA ADPCM 步长表与索引调整表（标准 IMA ADPCM 变体，与 KiwiSDR 一致）
_STEP_TABLE = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34,
    37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143,
    157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494,
    544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552,
    1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026,
    4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442,
    11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
    27086, 29794, 32767,
)
_INDEX_ADJ = (-1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8)


class ImaAdpcm:
    def __init__(self):
        self.index = 0
        self.prev = 0

    def decode(self, data: bytes) -> bytes:
        """解码 IMA ADPCM（每字节 2 样本，先低 4 位）→ int16 LE PCM bytes。"""
        out = array("h")
        for b in data:
            for code in (b & 0x0F, b >> 4):
                step = _STEP_TABLE[self.index]
                self.index = max(0, min(self.index + _INDEX_ADJ[code], 88))
                diff = step >> 3
                if code & 1:
                    diff += step >> 2
                if code & 2:
                    diff += step >> 1
                if code & 4:
                    diff += step
                if code & 8:
                    diff = -diff
                self.prev = max(-32768, min(self.prev + diff, 32767))
                out.append(self.prev)
        return out.tobytes()


DEFAULT_PASSBAND = {
    "usb": (300, 2700), "lsb": (-2700, -300),
    "am": (-4900, 4900), "cw": (300, 700), "nbfm": (-3000, 3000),
}


class KiwiSndError(Exception):
    pass


class KiwiTooBusy(KiwiSndError):
    pass


class KiwiRedirect(KiwiSndError):
    def __init__(self, host):
        super().__init__(f"服务器重定向到 {host}")
        self.host = host


class KiwiSndClient:
    """单个 KiwiSDR 接收机的音频流客户端。回调收到解码后的 PCM（12 kHz int16 LE）。"""

    def __init__(self, host: str, port: int = 8073, *, secure: bool = False,
                 on_pcm=None, on_text=None, on_rssi=None):
        self.host = host
        self.port = port
        self.secure = secure
        self.on_pcm = on_pcm
        self.on_text = on_text
        self.on_rssi = on_rssi
        self.audio_rate = 12000
        self.current_rssi = None
        self._ws = None
        self._decoder = ImaAdpcm()
        self._keepalive_deadline = 0.0
        self._pending_mod: tuple | None = None
        self._mod_sent = False
        self._last_snd = 0.0      # 音频看门狗：收到 SND 帧的时间
        self._mod_sent_at = 0.0   # 发送 mod（调谐）的时刻——看门狗从此起算，
                                  # 不包含配置握手耗时（忙时通道授予可达 5-8 秒）

    async def _send(self, msg: str):
        ws = self._ws
        if ws is None:
            return  # 流已关闭，丢弃排队中的发送任务
        try:
            await ws.send(msg)
        except Exception:
            pass

    def _send_rx_setup(self):
        """配置握手完成后（sample_rate/wf_setup）再调谐，只发一次。"""
        if self._mod_sent:
            return
        self._mod_sent = True
        self._mod_sent_at = time.time()  # 看门狗起算点：从此后 10 秒内应出音频
        loop = asyncio.get_running_loop()
        loop.create_task(self._send("SET squelch=0 max=0"))
        loop.create_task(self._send("SET genattn=0"))
        loop.create_task(self._send("SET gen=0 mix=-1"))
        loop.create_task(self._send("SET keepalive"))
        if self._pending_mod:
            freq, mode, lc, hc = self._pending_mod
            loop.create_task(
                self._send(f"SET mod={mode} low_cut={lc} high_cut={hc} freq={freq:.3f}")
            )
            loop.create_task(
                self._send("SET agc=1 hang=0 thresh=-100 slope=6 decay=1000 manGain=50")
            )

    def _handle_text(self, text: str):
        """服务器文本帧：一条或多条 'SET key=value [key=value ...]'。"""
        for item in text.split(" SET "):
            item = item.strip()
            if not item.startswith("SET "):
                item = "SET " + item
            parts = item[4:].split(" ", 1)
            key, value = parts[0], (parts[1] if len(parts) > 1 else "")
            if "=" in key:
                key, value = key.split("=", 1)
            if key == "keepalive":
                asyncio.get_running_loop().create_task(self._send("SET keepalive"))
            elif key == "audio_rate":
                try:
                    self.audio_rate = int(float(value.split()[0]))
                except (ValueError, IndexError):
                    pass
                # 关键回执：部分固件必须收到 AR OK 才开始推音频
                asyncio.get_running_loop().create_task(
                    self._send(f"SET AR OK in={self.audio_rate} out=44100")
                )
            elif key in ("sample_rate", "wf_setup"):
                # 参考客户端（kiwirecorder）在此回复 squelch/gen 后才发 SET mod——
                # 早于配置握手发送的 mod 会被部分固件忽略，导致永不出音频
                self._send_rx_setup()
                try:
                    self.audio_rate = int(value.split()[0])
                except ValueError:
                    pass
            elif key == "too_busy":
                raise KiwiTooBusy(value or "接收机通道已满")
            elif key == "chan_no_pwd" and value == "0":
                # 注意：实测工作正常的接收机也会发 chan_no_pwd=0，此值不可靠，
                # 不在此处判错——由音频看门狗（mod 后 8 秒无 SND）兜底
                pass
            elif key == "redirect" and value and value != "0":
                raise KiwiRedirect(value)
            elif key == "badp" and value and value not in ("0", ""):
                # badp: 0=正常；1=密码错或全部通道忙；3=IP 不被允许
                raise KiwiSndError(f"接收机拒绝访问（badp={value}）")
            elif key == "tlimit":
                raise KiwiSndError(f"达到该接收机的时间限制: {value}")
            elif key == "down" and value and value != "0":
                raise KiwiSndError("接收机离线")
            elif key == "ident_no_api":
                raise KiwiSndError("该接收机未开放 API（ext_api=0）")
            if self.on_text:
                self.on_text(item)

    def _handle_binary(self, data: bytes):
        # 所有帧均带 3 字节 ASCII 标签：
        #   MSG ...     配置项（"MSG sample_rate=11998.97 audio_rate=12000"）
        #   SND ...     flags(1) seq(4) smeter(2) 音频数据
        if len(data) < 3:
            return
        tag = data[:3]
        if tag == b"MSG":
            try:
                text = data[4:].decode("ascii", "replace")  # 跳过 "MSG "
            except Exception:
                return
            self._handle_text(text)
            return
        if tag != b"SND":
            return
        data = data[3:]
        if len(data) < 8:
            return
        self._last_snd = time.time()
        flags = data[0]
        seq = struct.unpack("<I", data[1:5])[0]  # 小端滚动计数（服务器源码 rx_sound.h）
        smeter = struct.unpack(">H", data[5:7])[0]
        body = data[7:]
        rssi = 0.1 * smeter - 127.0
        self.current_rssi = rssi
        if self.on_rssi:
            self.on_rssi(rssi)
        if flags & SND_FLAG_RESTART:
            self._decoder = ImaAdpcm()  # 解码器状态复位
        if flags & SND_FLAG_COMPRESSED:
            pcm = self._decoder.decode(body)
        else:
            # 未压缩 PCM：默认大端，flags & 0x80 时小端
            n = len(body) // 2 * 2
            if flags & SND_FLAG_LITTLE_ENDIAN:
                pcm = array("h", array("h").frombytes(body[:n])).tobytes()
            else:
                pcm = array("h", struct.unpack(f">{n // 2}h", body[:n])).tobytes()
        # 只有"带真实音频数据"的帧才算有效音频——有些接收机会发
        # 仅含 S 表数据的空帧（哑巴接收机），不能让看门狗误以为它在出音频
        if pcm:
            self._got_snd = True
        if self.on_pcm:
            self.on_pcm(pcm)

    async def tune(self, freq_khz: float, mode: str = "usb"):
        """在线调谐：不重开连接，直接在当前流上发新 SET mod。"""
        mode = mode.lower()
        if mode not in DEFAULT_PASSBAND:
            raise KiwiSndError(f"未知模式 {mode}")
        lc, hc = DEFAULT_PASSBAND[mode]
        await self._send(f"SET mod={mode} low_cut={lc} high_cut={hc} freq={freq_khz:.3f}")
        self._decoder = ImaAdpcm()  # 调谐后解码器状态复位（服务器也会发 RESTART，双保险）
        self._freq = freq_khz

    async def stream(self, freq_khz: float, mode: str = "usb", cmds=None):
        """连接、认证、调谐并持续推流；yield 控制权直到连接关闭。"""
        mode = mode.lower()
        if mode not in DEFAULT_PASSBAND:
            raise KiwiSndError(f"未知模式 {mode}")
        lc, hc = DEFAULT_PASSBAND[mode]
        scheme = "wss" if self.secure else "ws"
        uri = f"{scheme}://{self.host}:{self.port}/{int(time.time())}/SND"
        log.info("连接 KiwiSDR %s", uri)
        self._pending_mod = (freq_khz, mode, lc, hc)
        self._mod_sent = False
        self._last_snd = time.time()
        self._got_snd = False
        self._conn_time = time.time()  # 第二看门狗：连接后 15 秒无任何真实音频 → 判死
        async with websockets.connect(uri, open_timeout=15, max_size=2**24) as ws:
            self._ws = ws
            await self._send("SET auth t=kiwi p=#")  # '#' = 免密公共接收机
            await self._send("SET ident_user=AgentRadio")
            # 要未压缩 PCM16（服务器仍可能发压缩帧，解码器作兜底）
            await self._send("SET compression=0")
            await self._send("SET keepalive")
            self._keepalive_deadline = time.time() + 4.0
            try:
                while True:
                    # 处理调谐命令（常驻收音模式：连接不重开，只换频率）
                    if cmds is not None:
                        while True:
                            try:
                                f, m = cmds.get_nowait()
                            except asyncio.QueueEmpty:
                                break
                            await self.tune(f, m)
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=0.2)
                    except asyncio.TimeoutError:
                        msg = None
                    if msg is None:
                        if time.time() >= self._keepalive_deadline:
                            await self._send("SET keepalive")
                            self._keepalive_deadline = time.time() + 4.0
                    # 音频看门狗：仅在"从未收到过音频"时生效——mod 发出 10 秒后
                    # 仍无 SND 帧 → 该通道不授音频。计时从 mod 发出起算（不含配置
                    # 握手）。收到过音频后关闭看门狗（调谐间隙/弱信号不误杀）。
                    if self._mod_sent and not self._got_snd and time.time() - self._mod_sent_at > 10.0:
                        raise KiwiSndError("未获得音频通道（可能需密码或满员）")
                    # 第二看门狗：无论调谐命令是否发出，连接 15 秒后仍无任何真实
                    # 音频帧 → 判死换台（防哑巴接收机连配置项都不发、永久挂住）
                    if not self._got_snd and time.time() - self._conn_time > 15.0:
                        raise KiwiSndError("连接后 15 秒未收到任何音频帧")
                    if msg is None:
                        continue
                    if isinstance(msg, str):
                        self._handle_text(msg)
                    else:
                        self._handle_binary(msg)
            except (KiwiTooBusy, KiwiRedirect, KiwiSndError):
                raise
            finally:
                self._ws = None
