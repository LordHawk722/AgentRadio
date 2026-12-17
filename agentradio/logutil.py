"""日志：控制台 + 按日轮转文件（logs/ 目录）。"""
import logging
from logging.handlers import TimedRotatingFileHandler

from . import config

_FMT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def setup_logging(name: str) -> logging.Logger:
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = logging.getLogger(name)
    if log.handlers:  # 幂等
        return log
    log.setLevel(logging.INFO)
    fh = TimedRotatingFileHandler(
        config.LOG_DIR / f"{name.split('.')[-1]}.log",
        when="midnight", backupCount=14, encoding="utf-8",
    )
    fh.setFormatter(logging.Formatter(_FMT))
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter(_FMT))
    log.addHandler(fh)
    log.addHandler(sh)
    return log
