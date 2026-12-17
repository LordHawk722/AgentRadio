# 零硬件业余无线电频段活跃度仪表盘——MVP 蓝图

> 调研日期：2026-12-16 · 方法：8 个并行研究智能体（5 个专项深挖 + 综合 + 对抗式复核 + 修订），
> 全部关键声明经独立复核在本机（上海）网络一手实测（telnet/MQTT/HTTP 实连验证）。
> 用户决策：**零硬件优先、仅本地使用不对外传播、数据必须真实**。
> 配套文档：[总体可行性报告](feasibility.md)。

---

# 零硬件业余无线电频段活跃度仪表盘——MVP 蓝图（修订版 v2）

> 全部结论来自 2026-12-16 上海本机一手实测；本版按同日复审修正 PSKReporter MQTT 使用条款、RBN 官方节点状态、HTTP 回填可行性三处事实，并补齐时间回卷、去重与部署配方。未实测事项标注"待验证"。

## 一、结论

零硬件可行，今天即可跑通。两条主链路上海直连实测成功：RBN telnet spot 流（CW/RTTY 约 258 条/分；官方节点 telnet.reversebeacon.net:7000 当日 09:26Z 复测正常、1145 用户在线，此前"连上无数据"系瞬时故障）与 PSKReporter MQTT 推送（实测约 101 条/秒，峰值约 350 条/秒，含双方呼号、网格、DXCC）。每条记录都是全球真实接收机的真实解码。舍弃的只有上海本地 VHF/UHF 与 SSB 话音（二期远程接收机补）。合规红线：PSKReporter MQTT 有明示条款（署名、具名 client id、只订所需）；RBN 官方意图端用户走零售节点，公开部署前需确认（待验证）。部署：本机原生进程（Python 3.14 已装），不用 Docker。

## 二、数据源

| 优先级 | 数据源 | 端点 | 速率/限额 | 许可要点 |
|---|---|---|---|---|
| 主 | RBN CW/RTTY | 主 telnet.reversebeacon.net:7000；备 arcluster.reversebeacon.net:7000、rbn.telegraphy.de:7000 | 实测约 258 条/分；比赛周末 50+/秒 | 无正式条款；官方意图端用户走零售节点，直连被广泛容忍，公开部署前 RBN-OPS 确认——待验证 |
| 辅 | RBN FT8/FT4（仅交叉验证） | telnet.reversebeacon.net:7001 | 自报 24 条/秒，实测 1460 条/分 | 同 RBN；数字模式主源改用 MQTT（字段更全），避免双份落库 |
| 主 | PSKReporter MQTT | mqtt.pskreporter.info:1883（另 1884/1885/1886） | 免认证；实测约 101 条/秒，峰值约 350 条/秒 | 有明示条款：前端署名、client id 具名、只订所需、分钟级退避、落后 1MB 静默丢 spot、官方可断连 |
| 辅 | PSKReporter HTTP/JSONP（仅人工抽查） | retrieve.pskreporter.info/query；pskreporter.info/cgi-bin/pskquery5.pl | HTTP 429 实测存在但阈值不稳定；JSONP 约 1500 条封顶 | 公平使用：≥5 分钟轮询+appcontact 邮箱（属 HTTP 接口）；两接口组合无法回填，不做自动回填 |
| 备 | RBN 历史日归档 | data.reversebeacon.net/rbn_history/YYYYMMDD.zip | 每日一 CSV（35.8 万行），仅 CW/RTTY | 无正式条款 |
| 备 | 国内零售节点 | www.bg4gov.cn:7373 | 待验证 | 待验证；公开部署合规主路径候选 |
| 备（二期） | KiwiSDR/WebSDR 音频 | cdn.aethersdr.com/kiwi.json；websdr.ewi.utwente.nl/~~websdrlist | 每机 4-8 通道、每 IP 24h；WebSDR 无强制限额靠礼仪 | Kiwi 礼仪规范；WebSDR 目录复用需 PA3FWM 书面许可 |

除 bg4gov.cn:7373 未实测外，上表全部上海实测可达。RBN 登录只需回任意呼号，服务端无过滤，全部客户端正则过滤；CW 行如 `DX de DE1LON-#: 14025.00 RT85ZK CW 11 dB 31 WPM CQ 0849Z`。MQTT 载荷为紧凑 JSON（f、md、rp、sc/sl、rc/rl、sa/ra、sq），同 broker 有 `wspr/filter` 主题。WSPRnet 机器 API 已失效勿依赖；FT8 长期历史归档待验证。

## 三、架构（采集→存储→富化/AI→服务→前端）

1. 采集：`rbn_collector.py`（socket 约 30 行；节点与回退见上表）；**每行追加接收时刻 UTC 时间戳 received_at，聚合一律用它**——spot 内 HHMMZ 无日期，23:59Z→00:00Z 回卷必须靠 received_at，写回卷单元测试。`pskr_sub.py`（paho-mqtt）：client id `agentradio-呼号-随机串`；按波段订 10 个主题（如 `pskr/filter/v2/20m/#`）代替裸 `#`（流量约 1/3）；按 sq 去重；退避上限 2 分钟；批量写库防落后丢 spot。
2. 存储：SQLite（WAL）；只存聚合表（1 分钟×波段×模式，键=received_at UTC）：计数、活跃 DXCC、唯一呼号、SNR 分位；原始 spot 写每日滚动 CSV。全量落库一天数千万行，无必要。
3. 富化/AI：maidenhead 包转经纬度；CW 无网格→AD1C cty.dat（country-files.com/cty/cty.dat，每周刷新，头部实体坐标解析作质心，仓库打包初始副本；Club Log 前缀 XML 仅交叉校验，许可待验证）；每 5-10 分钟聚合交 LLM 生成中文"电波态势"。
4. 服务：FastAPI：REST /summary、/history + WebSocket 5-10 秒增量 + 托管静态页。
5. 前端：单页 Leaflet+ECharts（unpkg/jsdelivr CDN 实测可达）；**底部固定署名行**："Data from PSK Reporter by Philip Gladstone. Live spots from mqtt.pskreporter.info by Tom Fanning M0LTE."

## 四、技术栈

Python 3.14 全后端，前端静态 HTML+JS；依赖仅 paho-mqtt、fastapi+uvicorn、maidenhead（PyPI 国内直连）；Leaflet 1.9.4+leaflet-realtime+ECharts 5，底图 OSM/Carto（免 key）。部署：本机原生进程×3+SQLite。Windows 配方：三条 `schtasks /create /tn agentradio-{rbn,pskr,fastapi} /sc onstart /ru SYSTEM /tr "pythonw.exe 路径"` 开机自启+失败重启；日志 TimedRotatingFileHandler 按日轮转；`netsh advfirewall firewall add rule name=agentradio dir=in action=allow protocol=TCP localport=8000` 放行。WSL 需 wsl.conf `[boot] systemd=true` 或 schtasks 包装 wsl.exe（默认不开机跑服务）。上云阿里云轻量约 68 元/年需 ICP 备案——待验证。

## 五、AI 层

MVP：统计→LLM 叙事。聚合摘要调 DeepSeek/Qwen（国内直连；OpenAI 不支持大陆）或 Ollama，输出中文"此刻电波态势"+异常标注；检测靠统计、LLM 只表达。前置：注册 DeepSeek 拿 key（10 分钟一次简报月成本数元内）；只传增量上下文；Ollama 备选 qwen2.5:7b（GB 级权重、CPU 慢）；不可用降级纯统计文本。呼号定位：美国 callook.info；其余 cty.dat 国家级。二期语音：KiwiSDR/WebSDR 音频→FunASR/Paraformer 转写（MIT、CPU 实时、ModelScope 国内直连）；必须喂解调后原始音频（降噪/VAD 会把 WER 从 22.7% 恶化到 35.2%）；Whisper 需幻觉过滤。不做：自研信号识别；传播预报（IONIS 只能气候学统计）。

## 六、仪表盘

单页三栏：顶部 KPI（spot 速率 CW/FT8 分项、在线台数约 6300、24h 累计、SNR 中位数）；世界地图（FT8 按双方网格画发射圆点→接收方块连线，波段着色沿用 RBN 新版色表，CW 降级国家级，波段过滤，5 秒增量；**模式单源规则**：FT8/FT4/WSPR 只取 MQTT、CW/RTTY 只取 RBN，跨源不合并计数，RBN 按 dx/波段/模式/1 分钟窗聚合显示 spotter 台数）；ECharts 三图（频率×时间活跃度热力图 6-24h 滚动、各波段分模式占比、1 小时速率折线；**时间口径全 UTC**，轴标"(UTC)"可切北京时间，避免 8 小时错觉）；底部 AI 简报条+署名行。数据流：采集→SQLite→服务聚合→WS 增量推送前端。全程无硬件、无模拟。

## 七、路线图

- 第 1 周 MVP：rbn_collector（received_at+回卷测试）→pskr_sub（具名 client id、波段订阅、sq 去重）→SQLite 聚合→FastAPI /summary→静态页。验收："此刻 20m FT8 有 N 条通联"随真实数据跳动。
- 第 2 周 v1：地图+网格连线+波段过滤（模式单源）；AI 简报（带降级）；cty.dat 定位管线；历史回放（滚动 CSV+RBN 历史 ZIP）；合规三项小调研（指导老师确认校内边界、上云则查 ICP 备案、MVP 默认本机/局域网规避备案）；schtasks 部署定案。
- 第 3-4 周 v2 可选：KiwiSDR+FunASR 面板（先邮件 PA3FWM）；IONIS 气候学面板；比赛日模式（CW 暴增 50+/秒，告警+采样）。

## 八、风险

1. 可达性：7000 节点异常系瞬时故障（当日复测正常），保留三节点回退（bg4gov.cn:7373 待验证）；kiwisdr.com 被墙→aethersdr 镜像；Docker Hub 不可达→不用 Docker。
2. 许可：PSKR MQTT 条款逐条落实（署名、具名 client id、只订所需、分钟级退避），切勿裸订 `#` 或匿名；RBN 公开部署前 RBN-OPS 确认或切零售节点（待验证）；WebSDR 未经 PA3FWM 许可不用于自动化。
3. 限流：MQTT 实测 101/秒、峰值 350/秒→波段订阅+批量写库；HTTP 429 阈值不稳定→保守 ≥5 分钟、仅人工抽查；**不做 HTTP 回填**（1500 条封顶+限流组合不可行），中断期缺口可接受；比赛周末→客户端过滤+聚合展示。
4. 数据质量：HHMMZ 回卷→received_at+单元测试；MQTT 重叠订阅副本→sq 去重；多 skimmer 重复→聚合+显示上报台数；跨源重复→模式单源；FT8 网格异常→跳过；CW 无网格→cty.dat 质心；服务端无过滤→全部客户端过滤。
5. 存储：只存聚合+滚动 CSV；WAL+批量事务。
6. 中断：采集崩溃→schtasks 自启+失败重启，采集与服务分离；MQTT 落后 1MB 丢 spot→批量写库跟住；Kiwi 离线限时只影响二期。
7. 合规（待验证）：公开看板资质未专门调研；MVP 默认本机/局域网展示规避 ICP；上云需备案；遵守 OSM 瓦片政策。

## 附：完整数据源速查表（含实测细节）

| 数据源 | 接入方式 | 数据格式要点 | 实测结论（2026-12-16 上海） |
|---|---|---|---|
| RBN CW/RTTY 实时流 | telnet，socket 直连，回呼号登录 | 文本行 `DX de DE1LON-#: 14025.00 RT85ZK CW 11 dB 31 WPM CQ 0849Z`；时间戳仅 HHMMZ 无日期 | 约 258 条/分；三节点可用 |
| RBN FT8/FT4 流 | telnet :7001 | 数字模式无 WPM，SNR 后为发射方网格（如 JN59）；个别异常 4 位数字需跳过 | 自报 24 条/秒，实测 1460 条/分 |
| PSKReporter MQTT | paho-mqtt，免认证，按波段订 `pskr/filter/v2/{波段}/#` | 紧凑 JSON `{sq,f,md,rp,t,sc,sl,rc,rl,sa,ra,b}`；实测中国 BG5EFA 被 VK7JJ 收听、20m FT8 +8dB | 平时约 101 条/秒；四端口全通 |
| PSKReporter HTTP 查询 | GET retrieve.pskreporter.info/query，参数 callsign+flowStartSeconds(-86400)+frange+mode+lastseqno+appcontact | XML receptionReport（呼号/网格/频率/SNR/模式/DXCC） | 可用；429 存在但阈值不稳定；仅人工抽查 |
| PSKReporter JSONP | pskquery5.pl，encap=1&statistics=1&flowStartSeconds=-900 | JSONP：activeReceiver[]（实测 6304 台在线）+receptionReport[]（约 1500 条封顶） | 可用；rptlimit 疑似被忽略 |
| RBN 历史归档 | data.reversebeacon.net/rbn_history/YYYYMMDD.zip（约 3.6MB/日） | CSV 表头 callsign,de_pfx,de_cont,freq,band,dx,dx_pfx,dx_cont,mode,db,date,speed,tx_mode；仅 CW/RTTY | 可下载（20261215.zip 35.8 万行） |
| 国内零售 cluster | www.bg4gov.cn:7373 telnet | 标准 DX cluster 行 | 社区文档记载，未实测——待验证 |
| KiwiSDR 音频/瀑布（二期） | cdn.aethersdr.com/kiwi.json 目录（824 台）→ 筛选 ext_api>0 有空位 → kiwiclient 库；WebSocket /{ts}/SND（音频 ADPCM）、/{ts}/W/F（瀑布） | 目录含 url/grid/gps/bands/users | 镜像可用；个别接收机直连可用（86.254.7.95:8073 等）；kiwisdr.com 被墙；每 IP 24h 限制 |
| WebSDR 音频（二期备选） | websdr.ewi.utwente.nl/~~websdrlist（133 台）→ ws://host:8901/~~stream | 目录纯文本；WS 需 Origin 匹配；仅允许 /~~param 调谐 | 目录与多数服务器可达（websdr.org 主页不可达）；**自动化复用需先邮件 pa3fwm@websdr.org 取书面许可** |

**PSKReporter MQTT 使用条款（必须逐条落实）**：前端署名行"Data from PSK Reporter by Philip Gladstone. Live spots from mqtt.pskreporter.info by Tom Fanning M0LTE."；client id 以程序名开头并附呼号/联系方式；只订阅所需主题；重连几秒起步指数退避至最多几分钟；落后 1MB 会被静默丢 spot；官方可断连/封禁。
