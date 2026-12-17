import asyncio
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Optional, Callable, Awaitable
from app.config import settings
from app.utils import logger

# Callback hook registered by Telegram bot when active
_telegram_broadcast_cb: Optional[Callable[[str, Optional[int]], Awaitable[None]]] = None


def register_telegram_broadcaster(cb: Callable[[str, Optional[int]], Awaitable[None]]):
    global _telegram_broadcast_cb
    _telegram_broadcast_cb = cb


async def notify_telegram(text_msg: str, target_telegram_id: Optional[int] = None):
    if _telegram_broadcast_cb is not None:
        try:
            await _telegram_broadcast_cb(text_msg, target_telegram_id)
        except Exception as exc:
            logger.warning("Ошибка отправки уведомления в Telegram: %s", exc)


def _send_smtp_sync(recipients: List[str], subject: str, html_body: str):
    if not recipients or not settings.SMTP_HOST or not settings.SMTP_PASSWORD:
        return
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
        if settings.SMTP_USER and settings.SMTP_PASSWORD:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        server.sendmail(settings.SMTP_FROM, recipients, msg.as_string())


async def send_email_alert(recipients: List[str], subject: str, html_body: str):
    clean = [r.strip() for r in recipients if r and "@" in r]
    if not clean:
        return
    await asyncio.to_thread(_send_smtp_sync, clean, subject, html_body)
