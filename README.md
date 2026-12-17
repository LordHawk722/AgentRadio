# AgentRadio

零硬件 · 真实数据 · 本地使用的业余无线电 AI 监听仪表盘。

接入全球志愿接收机上报的**真实解码**（RBN 反向信标网络 + PSKReporter MQTT 实时流），
实时可视化"此刻哪些频率正在通联"；并由 **AI 助手**借公共 KiwiSDR 接收机自动守听
语音通联：智能规划守听目标、检出人声录音、转写、翻译、全程第一人称叙述。
**系统只转发、聚合真实数据，不生成、不模拟任何数据；AI 只决策与表达，绝不编造信号。**

> 路线与依据：[docs/feasibility.md](docs/feasibility.md)（可行性报告）、
> [docs/blueprint-zerohardware.md](docs/blueprint-zerohardware.md)（MVP 蓝图）。
> 所有关键数据源均于 2026-12-16 从本机网络实测验证。

## 功能

1. **全球频段活跃度仪表盘**（零硬件）：RBN telnet（CW/RTTY）+ PSKReporter MQTT
   （FT8/FT4/JS8/WSPR）实时 spot 流 → 聚合 → KPI + 电台标注地图（含呼号/地点/活跃度）
2. **手动调台（零硬件，真实音频）**：借公共 KiwiSDR 接收机实时收听短波——
   选台/调频/选模式 → 浏览器实时出声（RSSI 显示），并带 **KiwiSDR 风格实时频谱（FFT）
   + 滚动瀑布图**（自适应强度归一化，噪声保持暗色、真实信号亮色浮现）
3. **语音通联记录**：历史录音回放 + FunASR 中文转写（AI 搜台实验功能已下线，历史数据保留可回放）

## 快速开始

```powershell
# 1. 虚拟环境（一次性）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
#   （国内如遇网络慢，可加 -i https://pypi.tuna.tsinghua.edu.cn/simple）

# 2. （可选）语音转写引擎（需下载 torch + 模型，约 2GB，一次性）
.\.venv\Scripts\python.exe -m pip install -r requirements-asr.txt
#   首次转写时自动从 ModelScope 下载 paraformer-zh 等模型（国内直连）

# 3. 配置（复制 .env.example 为 .env 并填入你的 key 等；.env 已被 gitignore，不会提交）
copy .env.example .env
#   编辑 .env：AGENTRADIO_LLM_API_KEY=sk-你的key   ← AI 助手 LLM（默认 DeepSeek，不配也能用）
#              AGENTRADIO_CALLSIGN=BG4XXX           ← 可选，呼号
#   启动时自动加载 .env；也可用临时环境变量覆盖：$env:AGENTRADIO_LLM_API_KEY="sk-..."

# 4. 一键启动（RBN 采集 + PSKReporter 订阅 + Web 服务，Ctrl+C 停止）
.\.venv\Scripts\python.exe start.py
```

打开 http://127.0.0.1:8000 —— 几秒内即可看到真实 spot 数据跳动；
"AI 智能搜台"面板点"启动 AI 搜台"，助手自动开始守听并汇报。

也可分别运行：`python -m agentradio.rbn_collector` / `python -m agentradio.pskr_sub` / `python -m agentradio.server`

## AI 助手的诚实分工

| 谁 | 做什么 | 保证 |
|---|---|---|
| DSP（能量检测） | 判断频率上有没有人在说话 | 真实接收，绝不猜测 |
| FunASR（Paraformer） | 语音转文字 | 本地模型，转写仅参考、音频可回放 |
| LLM（DeepSeek 等） | ① 基于实时活跃度规划守听目标 ② 第一人称叙述工作过程 ③ 翻译转写 | 只决策与表达；未配 key 自动降级为规则策略，功能不中断 |

## 架构

```
rbn_collector.py ── telnet (reversebeacon.net:7000)  CW/RTTY 实时 spot ──┐
pskr_sub.py      ── MQTT (mqtt.pskreporter.info)     FT8/FT4/JS8/WSPR ───┤
                                                                         ├→ SQLite（聚合 1 分钟×波段×模式 + 近 30 分钟明细）
brief.py（统计→LLM 中文简报）←────────────────────────────────────────────┤
server.py（FastAPI: /api/summary /api/history /ws）←──────────────────────┘
static/index.html（Leaflet 地图 + ECharts 热力图/折线 + KPI + 最近通联表）
```

要点：
- **模式单源规则**：FT8/FT4/WSPR/JS8 只取 MQTT，CW/RTTY 只取 RBN——跨源绝不合并计数
- **时间口径**：聚合桶一律用采集器接收时刻（UTC），spot 内的 HHMMZ 无日期只入原始 CSV（`data/raw/`），跨日回卷有单元测试
- **写后重置**：聚合桶每 15 秒落库（ON CONFLICT 累加），进程被强杀最多丢 15 秒聚合
- 原始 spot 明细保留 30 分钟、聚合统计保留 14 天（自动清理）

## 数据源使用条款（已逐条落实）

- **PSKReporter MQTT**：client id 具名（`agentradio-呼号-随机`）、只订阅 10 个业余波段主题、
  重连指数退避 5s→120s、按 sq 去重、批量写库；前端署名行见页面底部
- **RBN**：单连接 + 指数退避，三节点回退；官方意图为端用户走零售 cluster
  （如 www.bg4gov.cn:7373，未实测）——本项目仅本地使用，规模为单客户端
- 比赛周末 spot 流量可达平时 3 倍以上，系统按波段过滤 + 聚合展示，可承受

## 仪表盘说明

- 顶部 KPI：近 1 分钟/1 小时 spot 数、活跃呼号、平均 SNR、最活跃波段
- 热力图：波段 × 时间 × spot 数（蓝色序贯色阶，幅度编码）
- 折线图：近 1 小时按模式的 spot 速率（图例 + 悬浮十字线）
- 地图：发射台→接收台连线，按波段着色（社区惯例波段色系），**波段筛选器**
  可只看单个波段；悬浮显示波段/模式/精确频率/SNR/呼号
- 右侧：最近通联表（表格视图）+ AI 电波态势简报
- 顶部 UTC/北京时间切换；页面明示"全球视图，非本地接收"

**色觉无障碍**：波段色系已按 OKLCH 校入深色明度带、对比度 ≥3:1（经校验脚本验证），
但蓝↔紫、品红↔粉等相邻色对在色弱模拟下仍会趋同（色轮物理极限，社区惯例色系
无法两全）——请用波段筛选器（单波段视图）或最近通联表查看细节。

## Windows 开机自启（可选）

```powershell
schtasks /create /tn agentradio-rbn   /sc onstart /ru SYSTEM /tr "D:\...\AgentRadio\.venv\Scripts\pythonw.exe -m agentradio.rbn_collector"
schtasks /create /tn agentradio-pskr  /sc onstart /ru SYSTEM /tr "D:\...\AgentRadio\.venv\Scripts\pythonw.exe -m agentradio.pskr_sub"
schtasks /create /tn agentradio-web   /sc onstart /ru SYSTEM /tr "D:\...\AgentRadio\.venv\Scripts\pythonw.exe -m agentradio.server"
netsh advfirewall firewall add rule name=agentradio dir=in action=allow protocol=TCP localport=8000
```

（注意把工作目录/环境变量写进任务；日志在 `logs/`，按日轮转保留 14 天。）

## 已知限制

- spot 数据几乎全部来自欧美日接收机，是**全球视图**；远程收听同样借用全球
  公共 KiwiSDR（部分接收机需密码或不授音频通道——"已验证 ✓"前缀为实测
  出过音频的机器；`tools/probe_kiwi.py` 可批量探测）
- KiwiSDR 只覆盖 HF 短波（10 kHz–30 MHz）；每台通道限 4–8 路，请勿长期占用；
  频道礼仪：单连接、听完即断
- WebSDR 网络目录明文禁止未经许可的自动化复用，本项目未接入（KiwiSDR 无此限制）
- SSB 短波语音信噪比低，转写质量波动大——结果仅作参考，原始音频保留可回放；
  转写内容仅本地使用，不得传播
- 15m 波段保持社区惯例灰色（视觉上作为 Other 处理）
- PSKReporter HTTP 查询接口仅用于人工抽查，不做历史回填（MQTT 中断期缺口可接受）

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
