"""全局配置。所有可调项均可通过环境变量或 .env 文件配置（.env 优先级低于已存在的环境变量）。"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv():
    """从项目根目录 .env 加载配置（KEY=VALUE 每行一条，# 为注释）。
    已存在的环境变量优先（不覆盖），所以 PowerShell 里临时设置仍可覆盖 .env。"""
    p = ROOT / ".env"
    if not p.exists():
        return
    try:
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception as e:
        print(f"[config] 读取 .env 失败（忽略）: {e}")


_load_dotenv()

DATA_DIR = Path(os.environ.get("AGENTRADIO_DATA_DIR", ROOT / "data"))
LOG_DIR = Path(os.environ.get("AGENTRADIO_LOG_DIR", ROOT / "logs"))
DB_PATH = DATA_DIR / "agentradio.db"
RAW_DIR = DATA_DIR / "raw"

# 呼号：RBN 登录与 MQTT client id 用。建议改成协会/个人呼号
# （Windows: $env:AGENTRADIO_CALLSIGN="BG4XXX"）
CALLSIGN = os.environ.get("AGENTRADIO_CALLSIGN", "SWL")
# PSKReporter MQTT 条款要求：client id 以程序名开头并附联系方式
MQTT_CLIENT_ID = f"agentradio-{CALLSIGN}-{os.urandom(3).hex()}"

# RBN telnet 节点（主 → 备 → 备）
RBN_HOSTS = [
    ("telnet.reversebeacon.net", 7000),
    ("arcluster.reversebeacon.net", 7000),
    ("rbn.telegraphy.de", 7000),
]

# PSKReporter MQTT（条款：只订所需主题、重连退避几秒→最多几分钟）
MQTT_HOST = "mqtt.pskreporter.info"
MQTT_PORT = 1883
BANDS = ["160m", "80m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m"]

# AI 助手（搜台规划 / 助手叙述 / 翻译，可选）：兼容 OpenAI 格式的 LLM API
#   $env:AGENTRADIO_LLM_API_KEY = "sk-..."       # 必填才启用 LLM 增强
#   $env:AGENTRADIO_LLM_BASE_URL = "https://api.deepseek.com"  # 默认 DeepSeek
#   $env:AGENTRADIO_LLM_MODEL = "deepseek-chat"
# 未配置时自动降级为规则策略（搜台照常工作，只是没有 AI 叙述/翻译）
LLM_API_KEY = os.environ.get("AGENTRADIO_LLM_API_KEY", "") or os.environ.get("DEEPSEEK_API_KEY", "")
LLM_BASE_URL = os.environ.get("AGENTRADIO_LLM_BASE_URL", "https://api.deepseek.com")
LLM_MODEL = os.environ.get("AGENTRADIO_LLM_MODEL", "deepseek-chat")

# Web 服务
HOST = os.environ.get("AGENTRADIO_HOST", "127.0.0.1")
PORT = int(os.environ.get("AGENTRADIO_PORT", "8000"))

# 数据保留
RECENT_KEEP_SECONDS = 1800      # 地图/最近通联明细保留 30 分钟
ACTIVITY_KEEP_SECONDS = 14 * 86400  # 聚合统计保留 14 天
