import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo
from fastapi import HTTPException
from app.config import LOGS_DIR, settings


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("jaryq")
    if logger.handlers:
        return logger

    level = getattr(logging, (settings.LOG_LEVEL or "INFO").upper(), logging.INFO)
    logger.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")

    file_handler = RotatingFileHandler(
        LOGS_DIR / "jaryq_v2.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(fmt)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(fmt)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.propagate = False
    return logger


logger = setup_logging()


def city_tz() -> ZoneInfo:
    return ZoneInfo(settings.CITY_TZ)


def now_city() -> datetime:
    """Текущее локальное время города (naive datetime в часовом поясе CITY_TZ для совместимости с БД)."""
    return datetime.now(city_tz()).replace(tzinfo=None)


def parse_dt_optional(raw: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not raw or not raw.strip():
        return None
    s = raw.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d" and end_of_day:
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except ValueError:
            continue
    return None


def parse_dt_strict(raw: str, end_of_day: bool = False) -> datetime:
    dt = parse_dt_optional(raw, end_of_day=end_of_day)
    if dt is None:
        raise HTTPException(status_code=400, detail=f"Некорректный формат даты: {raw}")
    return dt
