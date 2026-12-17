import asyncio
import uuid
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Cabinet, CommandLog, User
from app.soap_client import soap_client
from app.ws_manager import ws_manager
from app.utils import logger, now_city


class ControlService:
    """Асинхронная очередь команд телеуправления ШУНО (Цепь 1 / Цепь 2 / Групповые операции)."""

    def __init__(self):
        self._queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue()
        self._worker_task: Optional[asyncio.Task] = None

    def start(self):
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._worker_loop())

    async def _recover_stale_pending(self):
        """Досылает недавние (<10 мин) команды pending после рестарта и отменяет просроченные."""
        db = SessionLocal()
        try:
            now_dt = now_city()
            cutoff = now_dt - timedelta(minutes=10)
            stale = db.query(CommandLog).filter(CommandLog.soap_status == "pending").order_by(CommandLog.id.asc()).all()
            recent_ids: List[int] = []
            for cmd in stale:
                if cmd.created_at and cmd.created_at >= cutoff:
                    recent_ids.append(cmd.id)
                else:
                    cmd.soap_status = "failed"
                    cmd.soap_response = "Прервано перезапуском сервера (таймаут > 10 мин)"
            if stale:
                db.commit()
            total = len(recent_ids)
            for idx, cid in enumerate(recent_ids, start=1):
                await self._queue.put({"cmd_id": cid, "batch_id": "recovered", "index": idx, "total": total})
            if recent_ids:
                logger.info("Восстановлено %d недавних команд телеуправления из очереди БД", total)
        except Exception as exc:
            logger.warning("Ошибка проверки pending-команд при старте: %s", exc)
        finally:
            db.close()

    async def stop(self):
        if self._worker_task and not self._worker_task.done():
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

    async def enqueue_commands(
        self,
        db: Session,
        cabinet_ids: List[int],
        circuits: List[int],
        action: str,
        user: Optional[User] = None,
        source: str = "web",
    ) -> Dict[str, Any]:
        act = "ON" if action.upper() == "ON" else "OFF"
        batch_id = uuid.uuid4().hex[:12]
        cabs = db.query(Cabinet).filter(Cabinet.id.in_(cabinet_ids)).all()
        cab_map = {c.id: c for c in cabs}

        created_ids: List[int] = []
        if user:
            user_label = f"{user.first_name} {user.last_name}".strip() or user.email
        elif source == "fallback_mcc":
            user_label = "Подстраховка MCC (УК +3 мин)"
        else:
            user_label = "Авто-расписание"

        for cid in cabinet_ids:
            cab = cab_map.get(cid)
            if not cab:
                continue
            resolved_circuits: List[int] = []
            for c_num in circuits:
                if c_num == 0:
                    ac = cab.active_circuit or 1
                    if ac == 2:
                        resolved_circuits.append(2)
                    elif ac == 3:
                        resolved_circuits.extend([1, 2])
                    else:
                        resolved_circuits.append(1)
                elif c_num in (1, 2):
                    resolved_circuits.append(c_num)
            # Убираем дубликаты с сохранением порядка
            unique_circuits = list(dict.fromkeys(resolved_circuits))

            for circuit in unique_circuits:
                param_id = cab.switch_one_param_id if circuit == 1 else cab.switch_two_param_id
                cmd = CommandLog(
                    batch_id=batch_id,
                    cabinet_id=cab.id,
                    user_id=user.id if user else None,
                    user_name=user_label,
                    source=source,
                    circuit=circuit,
                    action=act,
                    param_id=param_id,
                    soap_status="pending",
                )
                db.add(cmd)
                db.flush()
                created_ids.append(cmd.id)

        db.commit()

        total = len(created_ids)
        for idx, cmd_id in enumerate(created_ids, start=1):
            await self._queue.put(
                {
                    "cmd_id": cmd_id,
                    "batch_id": batch_id,
                    "index": idx,
                    "total": total,
                }
            )

        return {"batch_id": batch_id, "queued": total, "command_ids": created_ids}

    async def _worker_loop(self):
        await self._recover_stale_pending()
        while True:
            item = await self._queue.get()
            try:
                await self._execute_single(item)
            except Exception as exc:
                logger.error("Ошибка выполнения команды телеуправления: %s", exc)
            finally:
                self._queue.task_done()

    async def _execute_single(self, item: Dict[str, Any]):
        cmd_id: int = item["cmd_id"]
        batch_id: str = item["batch_id"]
        idx: int = item["index"]
        total: int = item["total"]

        db = SessionLocal()
        try:
            cmd = db.query(CommandLog).filter(CommandLog.id == cmd_id).first()
            if not cmd:
                return
            cab = db.query(Cabinet).filter(Cabinet.id == cmd.cabinet_id).first()
            if not cab:
                cmd.soap_status = "failed"
                cmd.soap_response = "ШУНО не найден"
                db.commit()
                return

            switch_sid = cab.switch_one_sid if cmd.circuit == 1 else cab.switch_two_sid
            param_id = cmd.param_id

            # Если ParamID не был закеширован, запрашиваем через SOAP ListParams(switch_sid)
            if not param_id and switch_sid:
                params = await soap_client.list_params(switch_sid)
                if params and params[0].get("id", "").isdigit():
                    param_id = int(params[0]["id"])
                    cmd.param_id = param_id
                    if cmd.circuit == 1:
                        cab.switch_one_param_id = param_id
                    else:
                        cab.switch_two_param_id = param_id
                    db.commit()

            if not param_id:
                cmd.soap_status = "failed"
                cmd.soap_response = f"Отсутствует ParamID для цепи {cmd.circuit} (SID={switch_sid})"
                db.commit()
            else:
                val_out = 1.0 if cmd.action == "ON" else 0.0
                try:
                    ok, ret_code, xml_res = await soap_client.set_value(param_id, val_out)
                    cmd.soap_status = "sent" if ok else "failed"
                    cmd.soap_response = xml_res or f"return={ret_code}"
                    if ok:
                        # Оптимистично отражаем переключение реле и переход VSW.RCU в ручной режим (CTLMODE=0)
                        if cmd.circuit == 1:
                            cab.power1 = 1 if cmd.action == "ON" else 0
                            cab.ctl_mode1 = 0
                        else:
                            cab.power2 = 1 if cmd.action == "ON" else 0
                            cab.ctl_mode2 = 0
                    db.commit()
                except Exception as exc:
                    cmd.soap_status = "failed"
                    cmd.soap_response = str(exc)
                    db.commit()

            await ws_manager.broadcast(
                "command_progress",
                {
                    "batch_id": batch_id,
                    "command_id": cmd.id,
                    "cabinet_id": cab.id,
                    "shuno_number": cab.shuno_number,
                    "circuit": cmd.circuit,
                    "action": cmd.action,
                    "soap_status": cmd.soap_status,
                    "soap_response": cmd.soap_response,
                    "index": idx,
                    "total": total,
                    "power1": cab.power1,
                    "power2": cab.power2,
                    "ctl_mode1": cab.ctl_mode1,
                    "ctl_mode2": cab.ctl_mode2,
                },
            )
        finally:
            db.close()


control_service = ControlService()
