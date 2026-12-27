"""应用日志。写入用户目录，不记录密钥。"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .storage import USER_ROOT

_LOGGER = None


def get_logger():
    global _LOGGER
    if _LOGGER:
        return _LOGGER
    log_dir = USER_ROOT / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("sound_speed")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = RotatingFileHandler(
            log_dir / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    _LOGGER = logger
    return logger


def log_event(message):
    text = str(message)
    lowered = text.lower()
    if "sk-" in lowered or "api_key" in lowered or "apikey" in lowered:
        text = "[已屏蔽可能含密钥的日志]"
    get_logger().info(text)
