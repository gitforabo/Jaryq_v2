import asyncio
import html
import uuid
from typing import Optional, Dict, List, Tuple
from aiogram import Bot, Dispatcher, Router, F
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy.orm import joinedload

from app.config import settings, UPLOADS_DIR
from app.database import SessionLocal
from app.models import User, Cabinet, Incident, WorkOrder, WorkOrderIncident, WorkOrderComment, WorkOrderPhoto, SystemSetting
from app.notifier import register_telegram_broadcaster
from app.utils import logger, now_city


class TelegramBotService:
    """
    Интерактивный Telegram-бот для диспетчеров и выездных бригад.
    В соответствии с архитектурой безопасности НЕ содержит кнопок ВКЛ/ВЫКЛ ШУНО
    (телеуправление разрешено строго только через веб-интерфейс).
    """

    def __init__(self):
        self.bot: Optional[Bot] = None
        self.dp: Optional[Dispatcher] = None
        self._task: Optional[asyncio.Task] = None
        self._pending_action: Dict[int, Dict[str, int]] = {}  # tg_user_id -> {"order_id": X}
        self.bot_username: str = ""
        self.last_error: str = ""

    @staticmethod
    def _resolve_token() -> str:
        db = SessionLocal()
        try:
            row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_bot_token").first()
            if row and (row.value or "").strip():
                return row.value.strip()
        except Exception:
            pass
        finally:
            db.close()
        return (settings.TELEGRAM_BOT_TOKEN or "").strip()

    @staticmethod
    def _parse_group_chat_ids(raw: str) -> List[int]:
        ids: List[int] = []
        for part in (raw or "").replace(";", ",").replace(" ", ",").split(","):
            p = part.strip()
            if not p:
                continue
            try:
                ids.append(int(p))
            except ValueError:
                continue
        return ids

    @staticmethod
    def _get_group_chat_ids() -> List[int]:
        db = SessionLocal()
        try:
            row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
            return TelegramBotService._parse_group_chat_ids(row.value if row else "")
        except Exception:
            return []
        finally:
            db.close()

    def get_status(self) -> Dict[str, object]:
        token = self._resolve_token()
        running = bool(self.bot and self._task and not self._task.done())
        return {
            "token_set": bool(token),
            "running": running,
            "bot_username": self.bot_username,
            "last_error": self.last_error,
        }

    def start(self):
        self.last_error = ""
        self.bot_username = ""
        token = self._resolve_token()
        if not token:
            logger.info("Токен Telegram-бота не задан — бот в режиме ожидания.")
            return
        try:
            self.bot = Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
        except Exception as exc:
            self.bot = None
            self.last_error = f"Неверный формат токена: {exc}"
            logger.error("Ошибка инициализации Telegram-бота: %s", self.last_error)
            return
        self.dp = Dispatcher()
        router = Router()
        self._register_handlers(router)
        self.dp.include_router(router)
        register_telegram_broadcaster(self.broadcast_message)
        self._task = asyncio.create_task(self._run_polling())
        logger.info("Telegram-бот Jaryq v2 запущен.")

    async def stop(self):
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        if self.bot:
            try:
                await self.bot.session.close()
            except Exception:
                pass
            self.bot = None
        self.dp = None
        self.bot_username = ""

    async def restart(self) -> Dict[str, object]:
        await self.stop()
        self.start()
        if self.bot:
            try:
                me = await self.bot.get_me()
                self.bot_username = f"@{me.username}" if me.username else (me.first_name or "")
                self.last_error = ""
            except Exception as exc:
                err_msg = f"Ошибка подключения к Telegram: {exc}"
                await self.stop()
                self.last_error = err_msg
        return self.get_status()

    async def _run_polling(self):
        try:
            if self.bot:
                me = await self.bot.get_me()
                self.bot_username = f"@{me.username}" if me.username else (me.first_name or "")
                self.last_error = ""
                logger.info("Подключён Telegram-бот %s", self.bot_username)
            await self.dp.start_polling(self.bot, handle_signals=False)
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.last_error = str(exc)[:250]
            logger.error("Остановка polling Telegram-бота: %s", exc)

    async def send_test_message(self, chat_ids: List[int]) -> Dict[str, object]:
        if not self.bot:
            return {"ok": False, "sent_to": [], "errors": ["Бот не запущен. Сначала укажите и сохраните токен бота."]}
        sent_to: List[int] = []
        errors: List[str] = []
        text = (
            "✅ <b>Jaryq v2 — Тестовое уведомление</b>\n"
            f"Связь с Telegram-ботом настроена ({now_city().strftime('%d.%m.%Y %H:%M:%S')})."
        )
        for cid in chat_ids:
            try:
                await self.bot.send_message(chat_id=cid, text=text)
                sent_to.append(cid)
            except Exception as exc:
                errors.append(f"chat {cid}: {exc}")
        return {"ok": len(sent_to) > 0 and len(errors) == 0, "sent_to": sent_to, "errors": errors}

    @staticmethod
    def _resolve_broadcast_targets_sync() -> List[int]:
        db = SessionLocal()
        try:
            users = (
                db.query(User)
                .filter(User.is_active == True, User.telegram_id.isnot(None))
                .all()
            )
            id_set = {int(u.telegram_id) for u in users if u.telegram_id}
            group_row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
            for gid in TelegramBotService._parse_group_chat_ids(group_row.value if group_row else ""):
                id_set.add(gid)
            return list(id_set)
        finally:
            db.close()

    async def broadcast_message(self, html_text: str, target_telegram_id: Optional[int] = None):
        if not self.bot:
            return
        if target_telegram_id:
            tg_ids = [int(target_telegram_id)]
        else:
            tg_ids = await asyncio.to_thread(self._resolve_broadcast_targets_sync)

        for tid in tg_ids:
            try:
                await self.bot.send_message(chat_id=tid, text=html_text)
            except Exception as exc:
                logger.warning("Ошибка отправки в Telegram chat=%s: %s", tid, exc)

    @staticmethod
    def _get_authorized_user_sync(tg_id: int) -> Optional[User]:
        db = SessionLocal()
        try:
            return (
                db.query(User)
                .options(joinedload(User.role))
                .filter(User.telegram_id == tg_id, User.is_active == True)
                .first()
            )
        finally:
            db.close()

    async def _get_authorized_user(self, tg_id: int) -> Optional[User]:
        return await asyncio.to_thread(self._get_authorized_user_sync, tg_id)

    @staticmethod
    def _fetch_active_alerts_sync() -> List[str]:
        db = SessionLocal()
        try:
            incs = (
                db.query(Incident, Cabinet)
                .join(Cabinet, Cabinet.id == Incident.cabinet_id)
                .filter(Incident.status == "active")
                .order_by(Incident.opened_at.desc())
                .limit(20)
                .all()
            )
            if not incs:
                return []
            lines = [f"🚨 <b>Активные аварии ({len(incs)} посл.):</b>"]
            for inc, cab in incs:
                addr = html.escape(cab.address or "—")
                title = html.escape(inc.title or "")
                det = f" — {html.escape(inc.details)}" if inc.details else ""
                lines.append(f"• <b>ШУНО №{cab.shuno_number}</b> ({addr}): {title}{det}")
            return lines
        finally:
            db.close()

    @staticmethod
    def _fetch_open_orders_sync(user_id: int, role_code: str) -> List[Tuple[int, str, str]]:
        db = SessionLocal()
        try:
            q = (
                db.query(WorkOrder, Cabinet)
                .join(Cabinet, Cabinet.id == WorkOrder.cabinet_id)
                .filter(WorkOrder.status.in_(["new", "in_progress"]))
            )
            if role_code == "brigade":
                q = q.filter((WorkOrder.assigned_to_id == user_id) | (WorkOrder.assigned_to_id.is_(None)))
            orders = q.order_by(WorkOrder.created_at.desc()).limit(10).all()
            out: List[Tuple[int, str, str]] = []
            for wo, cab in orders:
                st_label = "🆕 Новая" if wo.status == "new" else "🔧 В работе"
                loc = html.escape(f"{cab.object_name or '—'}, {cab.address}")
                txt = (
                    f"<b>Заявка #{wo.id}</b> [{st_label}]\n"
                    f"📍 <b>ШУНО №{cab.shuno_number}</b> ({loc})\n"
                    f"📝 {html.escape(wo.title)}\n"
                    f"{html.escape(wo.description or '')}"
                )
                out.append((wo.id, wo.status, txt))
            return out
        finally:
            db.close()

    @staticmethod
    def _start_work_order_sync(wo_id: int, user_id: int, author_name: str) -> bool:
        db = SessionLocal()
        try:
            wo = db.query(WorkOrder).filter(WorkOrder.id == wo_id).first()
            if not wo:
                return False
            wo.status = "in_progress"
            wo.started_at = now_city()
            if not wo.assigned_to_id:
                wo.assigned_to_id = user_id
            db.add(
                WorkOrderComment(
                    work_order_id=wo.id,
                    user_id=user_id,
                    author_name=author_name,
                    source="telegram",
                    body="Бригада приняла заявку в работу через Telegram",
                    created_at=now_city(),
                )
            )
            db.commit()
            return True
        finally:
            db.close()

    @staticmethod
    def _complete_work_order_sync(
        wo_id: int, user_id: int, author_name: str, note: str, saved_rel_path: Optional[str]
    ) -> bool:
        db = SessionLocal()
        try:
            wo = db.query(WorkOrder).filter(WorkOrder.id == wo_id).first()
            if not wo:
                return False
            now_dt = now_city()
            wo.status = "completed"
            wo.completed_at = now_dt
            wo.resolution_note = note
            links = db.query(WorkOrderIncident).filter(WorkOrderIncident.work_order_id == wo.id).all()
            for link in links:
                inc = db.query(Incident).filter(Incident.id == link.incident_id).first()
                if inc and inc.status != "resolved":
                    inc.status = "resolved"
                    inc.resolved_at = now_dt
                    inc.updated_at = now_dt
            db.add(
                WorkOrderComment(
                    work_order_id=wo.id,
                    user_id=user_id,
                    author_name=author_name,
                    source="telegram",
                    body=f"Заявка выполнена: {note}",
                    created_at=now_dt,
                )
            )
            if saved_rel_path:
                db.add(
                    WorkOrderPhoto(
                        work_order_id=wo.id,
                        user_id=user_id,
                        file_path=saved_rel_path,
                        caption=note[:250],
                        source="telegram",
                        created_at=now_dt,
                    )
                )
            db.commit()
            return True
        finally:
            db.close()

    @staticmethod
    def _format_shuno_info_sync(query_str: str) -> str:
        db = SessionLocal()
        try:
            if query_str.isdigit():
                cab = db.query(Cabinet).filter(Cabinet.shuno_number == int(query_str)).first()
            else:
                cab = (
                    db.query(Cabinet)
                    .filter(
                        (Cabinet.address.ilike(f"%{query_str}%"))
                        | (Cabinet.object_name.ilike(f"%{query_str}%"))
                    )
                    .first()
                )
            if not cab:
                return f"🔍 ШУНО по запросу «{html.escape(query_str)}» не найден."
            if cab.online_status == "lost":
                status_line = f"⚠️ <b>Нет связи</b> <i>(до потери связи: {'ВКЛ' if cab.state == 'on' else 'ВЫКЛ'})</i>"
            else:
                status_line = f"<b>{'🟢 ВКЛ' if cab.state == 'on' else '⚪️ ВЫКЛ'}</b> | 📡 На связи"
            door_icon = "🚪 Открыта!" if cab.door_open else "🔒 Закрыта"
            tm_str = cab.telemetry_at.strftime("%d.%m.%Y %H:%M") if cab.telemetry_at else "—"
            ac = cab.active_circuit or 1
            if cab.photorelay_mode:
                ac_label = "Фотореле"
                c1_head = "Цепь 1"
                c2_head = "Цепь 2"
            else:
                ac_label = "Цепь 1+2" if ac == 3 else f"Цепь {ac}"
                c1_mode = "УК" if cab.ctl_mode1 == 0 else "Авто"
                c2_mode = "УК" if cab.ctl_mode2 == 0 else "Авто"
                c1_head = f"Цепь 1 ({c1_mode})" if ac in (1, 3) else "Цепь 1"
                c2_head = f"Цепь 2 ({c2_mode})" if ac in (2, 3) else "Цепь 2"
            return (
                f"⚡️ <b>ШУНО №{cab.shuno_number}</b> ({html.escape(cab.object_name or '—')})\n"
                f"📍 Адрес: {html.escape(cab.address or '—')}\n"
                f"Статус: {status_line} | Режим: <b>{ac_label}</b>\n"
                f"{c1_head}: реле={cab.power1}, ток={cab.current1} | {c2_head}: реле={cab.power2}, ток={cab.current2}\n"
                f"Дверь: {door_icon}\n"
                f"Напряжение (В): Ф1=<b>{cab.u1}</b> | Ф2=<b>{cab.u2}</b> | Ф3=<b>{cab.u3}</b>\n"
                f"Ток (А): Ф1=<b>{cab.i1}</b> | Ф2=<b>{cab.i2}</b> | Ф3=<b>{cab.i3}</b>\n"
                f"Мощность: <b>{cab.pwr_pp}</b> кВт | Счётчик: <b>{cab.meter_read}</b> кВт·ч\n"
                f"Негорящих ламп (оценка): {cab.off_lights} из {cab.light_count}\n"
                f"🕒 Показания от: {tm_str}"
            )
        finally:
            db.close()

    def _register_handlers(self, router: Router):
        @router.message(Command("start", "id", "help"))
        async def cmd_start(message: Message):
            tg_id = message.from_user.id
            chat_id = message.chat.id
            is_group = message.chat.type in ("group", "supergroup")
            if is_group:
                await message.answer(
                    f"👥 <b>Jaryq v2 — Информация о чате</b>\n\n"
                    f"ID этой Telegram-группы: <code>{chat_id}</code>\n"
                    f"Ваш личный Telegram ID: <code>{tg_id}</code>\n\n"
                    f"Скопируйте ID группы в <b>Администрирование → Настройка Telegram-бота и группы</b>."
                )
                return
            user = await self._get_authorized_user(tg_id)
            if not user:
                await message.answer(
                    f"👋 <b>Jaryq v2 — АСУНО г. Уральск</b>\n\n"
                    f"Ваш Telegram ID: <code>{tg_id}</code>\n"
                    f"Передайте этот ID администратору для привязки к учётной записи."
                )
                return
            full_name = html.escape(f"{user.first_name} {user.last_name}".strip() or user.email)
            role_name = html.escape(user.role.name)
            await message.answer(
                f"✅ Вы авторизованы: <b>{full_name}</b> ({role_name})\n"
                f"Ваш Telegram ID: <code>{tg_id}</code>\n\n"
                f"Доступные команды:\n"
                f"• <code>/shuno 178</code> (или просто номер) — статус, напряжения и токи ШУНО\n"
                f"• <code>/orders</code> — активные заявки на ремонт\n"
                f"• <code>/alerts</code> — текущие активные аварии\n"
                f"<i>Примечание: переключение ВКЛ/ВЫКЛ выполняется только через веб-панель диспетчера.</i>"
            )

        @router.message(Command("alerts"))
        async def cmd_alerts(message: Message):
            user = await self._get_authorized_user(message.from_user.id)
            if not user:
                await message.answer("⛔ Нет доступа. Укажите ваш Telegram ID в профиле пользователя.")
                return
            lines = await asyncio.to_thread(self._fetch_active_alerts_sync)
            if not lines:
                await message.answer("✅ Активных аварий сейчас нет.")
                return
            await message.answer("\n".join(lines))

        @router.message(Command("orders"))
        async def cmd_orders(message: Message):
            user = await self._get_authorized_user(message.from_user.id)
            if not user:
                await message.answer("⛔ Нет доступа.")
                return
            orders = await asyncio.to_thread(self._fetch_open_orders_sync, user.id, user.role.code)
            if not orders:
                await message.answer("📋 Нет открытых заявок на ремонт.")
                return
            for wo_id, wo_status, txt in orders:
                buttons = []
                if wo_status == "new":
                    buttons.append(InlineKeyboardButton(text="▶️ Принять в работу", callback_data=f"wo_start:{wo_id}"))
                buttons.append(InlineKeyboardButton(text="✅ Завершить (отчёт/фото)", callback_data=f"wo_done:{wo_id}"))
                kb = InlineKeyboardMarkup(inline_keyboard=[buttons])
                await message.answer(txt, reply_markup=kb)

        @router.callback_query(F.data.startswith("wo_start:"))
        async def cb_wo_start(call: CallbackQuery):
            user = await self._get_authorized_user(call.from_user.id)
            if not user:
                await call.answer("Нет доступа", show_alert=True)
                return
            wo_id = int(call.data.split(":")[1])
            author = f"{user.first_name} {user.last_name}".strip() or user.email
            ok = await asyncio.to_thread(self._start_work_order_sync, wo_id, user.id, author)
            if not ok:
                await call.answer("Заявка не найдена", show_alert=True)
                return
            await call.message.answer(f"🔧 Заявка #{wo_id} переведена в статус <b>«В работе»</b>.")
            await call.answer()

        @router.callback_query(F.data.startswith("wo_done:"))
        async def cb_wo_done(call: CallbackQuery):
            user = await self._get_authorized_user(call.from_user.id)
            if not user:
                await call.answer("Нет доступа", show_alert=True)
                return
            wo_id = int(call.data.split(":")[1])
            self._pending_action[call.from_user.id] = {"order_id": wo_id}
            await call.message.answer(
                f"📷 Отправьте текстовый комментарий или фотографию с подписью для закрытия <b>Заявки #{wo_id}</b>:"
            )
            await call.answer()

        @router.message(Command("shuno"))
        async def cmd_shuno(message: Message):
            user = await self._get_authorized_user(message.from_user.id)
            if not user:
                await message.answer("⛔ Нет доступа.")
                return
            parts = (message.text or "").split(maxsplit=1)
            if len(parts) < 2:
                await message.answer("Укажите номер ШУНО, например: <code>/shuno 178</code>")
                return
            await self._reply_shuno_info(message, parts[1].strip())

        @router.message()
        async def fallback_msg(message: Message):
            tg_id = message.from_user.id
            user = await self._get_authorized_user(tg_id)
            if not user:
                return

            # Если пользователь закрывает заявку (фото или текст)
            if tg_id in self._pending_action:
                wo_id = self._pending_action.pop(tg_id)["order_id"]
                note = (message.caption or message.text or "Выполнено").strip()
                saved_rel_path = None
                if message.photo and self.bot:
                    largest = message.photo[-1]
                    max_bytes = max(1, int(settings.MAX_UPLOAD_MB or 10)) * 1024 * 1024
                    if largest.file_size and largest.file_size > max_bytes:
                        await message.answer(f"⚠️ Фото слишком большое (лимит {settings.MAX_UPLOAD_MB} МБ).")
                        return
                    fname = f"tg_wo{wo_id}_{uuid.uuid4().hex[:8]}.jpg"
                    dest = UPLOADS_DIR / fname
                    await self.bot.download(largest, destination=dest)
                    saved_rel_path = f"/uploads/{fname}"

                author = f"{user.first_name} {user.last_name}".strip() or user.email
                done = await asyncio.to_thread(
                    self._complete_work_order_sync, wo_id, user.id, author, note, saved_rel_path
                )
                if done:
                    await message.answer(f"✅ <b>Заявка #{wo_id} закрыта!</b> Отчёт сохранён в системе.")
                return

            # Быстрый поиск ШУНО просто отправкой номера в чат
            q = (message.text or "").strip()
            if q:
                await self._reply_shuno_info(message, q)

    async def _reply_shuno_info(self, message: Message, query_str: str):
        reply_text = await asyncio.to_thread(self._format_shuno_info_sync, query_str)
        await message.answer(reply_text)


telegram_service = TelegramBotService()
