import asyncio
import html
from datetime import datetime, timedelta, date
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo
from astral import LocationInfo
from astral.sun import dawn, dusk
from sqlalchemy.orm import Session

from app.config import settings
from app.database import SessionLocal
from app.models import (
    Cabinet,
    CabinetGroup,
    AlertRule,
    Incident,
    CommandLog,
    Schedule,
    SystemSetting,
    AuditLog,
    User,
)
from app.mssql_client import mssql_client
from app.notifier import notify_telegram, send_email_alert
from app.control_service import control_service
from app.ws_manager import ws_manager
from app.mcc_watchdog import mcc_watchdog
from app.utils import logger, now_city


def _get_setting_map(db: Session) -> Dict[str, str]:
    return {s.key: s.value for s in db.query(SystemSetting).all()}


def _set_setting(db: Session, key: str, value: str):
    row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if row:
        row.value = value
        row.updated_at = now_city()
    else:
        db.add(SystemSetting(key=key, value=value, updated_at=now_city()))


def compute_twilight_times(target_date: Optional[date] = None) -> Tuple[str, str]:
    """Вычисляет гражданские сумерки (вкл вечером = dusk, откл утром = dawn) для Уральска."""
    d = target_date or now_city().date()
    tz = ZoneInfo(settings.CITY_TZ)
    loc = LocationInfo("Uralsk", "Kazakhstan", settings.CITY_TZ, settings.CITY_LAT, settings.CITY_LON)
    dawn_dt = dawn(loc.observer, date=d, depression=6, tzinfo=tz)
    dusk_dt = dusk(loc.observer, date=d, depression=6, tzinfo=tz)
    return dusk_dt.strftime("%H:%M"), dawn_dt.strftime("%H:%M")


OFF_LIGHTS_WINDOW_START_MIN = 40
OFF_LIGHTS_WINDOW_END_MIN = 180
OFF_LIGHTS_DROP_TOLERANCE = 0.10  # 10% допуск на нестабильность тока

LEAK_OFF_MORNING_GRACE_MIN = 60   # 60 мин после утреннего mcc_off_time на отключение фотореле
LEAK_OFF_EVENING_GRACE_MIN = 60   # 60 мин до вечернего mcc_on_time на включение фотореле
CURRENT_HIGH_REL_TOL = 0.15       # +15% относительный допуск сверх уставки тока фазы
CURRENT_HIGH_HYST_RATIO = 0.50    # гистерезис закрытия превышения тока (50% от допуска открытия)
VOLTAGE_REL_TOL = 0.015           # 1.5% относительный допуск для порогов напряжения
VOLTAGE_HYST_REL = 0.015          # 1.5% гистерезис возврата напряжения в норму


def compute_off_lights_estimate(
    cab: Cabinet,
    i1: float,
    i2: float,
    i3: float,
    u1: float,
    u2: float,
    u3: float,
    pwr_pp: float,
) -> Tuple[int, float, float, bool]:
    """
    Вычисляет оценку количества негорящих светильников по суммарному току активных фаз ШУНО
    с поправкой на повышенное напряжение сети (для LED-драйверов P=const) и допуском 10%.

    Возвращает: (est_off_lights, i_actual_sum, i_nominal_expected, is_normal).
    """
    i_set = (
        (cab.ph1_amp if cab.ph1_active else 0.0)
        + (cab.ph2_amp if cab.ph2_active else 0.0)
        + (cab.ph3_amp if cab.ph3_active else 0.0)
    )
    i_act = (
        (i1 if cab.ph1_active else 0.0)
        + (i2 if cab.ph2_active else 0.0)
        + (i3 if cab.ph3_active else 0.0)
    )
    u_vals = [
        u
        for act, u in [(cab.ph1_active, u1), (cab.ph2_active, u2), (cab.ph3_active, u3)]
        if act and u > 100.0
    ]
    u_avg = (sum(u_vals) / len(u_vals)) if u_vals else 225.0

    if i_set > 0.0:
        # Двусторонняя поправка на напряжение сети для импульсных LED-драйверов (P ≈ const):
        # при повышенном U (>225 В) ток снижается, при пониженном U (185..225 В) ток пропорционально растёт
        if 185.0 <= u_avg <= 265.0:
            u_factor = min(1.14, max(0.88, 225.0 / u_avg))
        else:
            u_factor = 1.0
        i_nom = i_set * u_factor
        i_floor = i_nom * (1.0 - OFF_LIGHTS_DROP_TOLERANCE)
        if i_act >= i_floor:
            return 0, i_act, i_nom, True

        if cab.light_count and cab.light_count > 0:
            lamp_i = max(0.08, i_nom / float(cab.light_count))
        else:
            lamp_i = (cab.rated_power / u_avg) if cab.rated_power >= 30 else 0.6
            lamp_i = max(0.15, min(1.5, lamp_i))

        est = max(0, min(cab.light_count or 999, round((i_nom - i_act) / lamp_i)))
        return est, i_act, i_nom, (est == 0)

    if cab.rated_power > 0 and cab.light_count > 0 and pwr_pp > 0:
        p_nom = (cab.light_count * cab.rated_power) / 1000.0
        if pwr_pp >= p_nom * (1.0 - OFF_LIGHTS_DROP_TOLERANCE):
            return 0, i_act, 0.0, True
        est = max(0, min(cab.light_count, round((p_nom - pwr_pp) * 1000.0 / cab.rated_power)))
        return est, i_act, 0.0, (est == 0)

    return 0, i_act, 0.0, True


def resolve_last_evening_on_dt(
    cab: Cabinet,
    now: datetime,
    schedules_by_id: Optional[Dict[int, Schedule]] = None,
) -> Optional[datetime]:
    """Определяет время последнего вечернего включения по расписанию (<= now)."""
    if cab.schedule_mode == "custom" and cab.custom_schedule_id and schedules_by_id:
        sch = schedules_by_id.get(cab.custom_schedule_id)
        if sch:
            if sch.mode == "twilight":
                dusk_hm, _ = compute_twilight_times(now.date())
                cand = datetime.strptime(f"{now.strftime('%Y-%m-%d')} {dusk_hm}", "%Y-%m-%d %H:%M") + timedelta(
                    minutes=sch.on_offset_min
                )
            else:
                cand = datetime.strptime(f"{now.strftime('%Y-%m-%d')} {sch.on_time_str}", "%Y-%m-%d %H:%M")
            return cand if cand <= now else (cand - timedelta(days=1))

    if cab.mcc_on_time:
        return cab.mcc_on_time if cab.mcc_on_time <= now else (cab.mcc_on_time - timedelta(days=1))

    dusk_hm, _ = compute_twilight_times(now.date())
    cand = datetime.strptime(f"{now.strftime('%Y-%m-%d')} {dusk_hm}", "%Y-%m-%d %H:%M")
    return cand if cand <= now else (cand - timedelta(days=1))


class SyncWorker:
    """Фоновый синхронизатор телеметрии, состояний RCU, событий дверей, инцидентов и расписаний."""

    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self._cycle_lock = asyncio.Lock()
        # Серии последовательных замеров счётчика в вечернем окне 100% мощности:
        # cab_id -> {"win_date": date, "last_tm": datetime, "streak": int, "last_est": int}
        self._off_lights_streaks: Dict[int, dict] = {}
        # Фильтр дребезга кратковременных обрывов GSM-связи ИТ (EET2.04) и счётчика: cab_id -> момент начала обрыва
        self._eet_lost_since: Dict[int, datetime] = {}
        self._meter_lost_since: Dict[int, datetime] = {}
        # Момент последнего обнаруженного перехода состояния ВКЛ/ВЫКЛ (в т.ч. для автономных фотореле без RCU)
        self._last_state_change_at: Dict[int, datetime] = {}

    def reset_cabinet_streak(self, cabinet_id: int) -> None:
        """Сбрасывает накопленную серию замеров негорящих светильников по указанному ШУНО."""
        self._off_lights_streaks.pop(cabinet_id, None)

    def start(self):
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self):
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self):
        await asyncio.sleep(2)
        while True:
            try:
                await self.run_cycle()
            except Exception as exc:
                logger.exception("Ошибка в цикле SyncWorker: %s", exc)
                db = SessionLocal()
                try:
                    _set_setting(db, "last_sync_error", str(exc)[:250])
                    db.commit()
                finally:
                    db.close()
            await asyncio.sleep(max(15, settings.SYNC_INTERVAL_SECONDS))

    async def run_cycle(self):
        async with self._cycle_lock:
            await self._run_cycle_locked()

    async def _run_cycle_locked(self):
        # 1. Пакетное чтение из MS SQL в потоке через единое соединение
        meters_data, rcu_states, vsw_modes, links_events, sched_win, yesterday_kwh = await asyncio.to_thread(
            self._fetch_mssql_bundle
        )

        db = SessionLocal()
        new_telegram_alerts: Dict[int, List[str]] = {}
        new_email_batches: Dict[str, List[str]] = {}
        try:
            sys_cfg = _get_setting_map(db)
            email_enabled = sys_cfg.get("email_enabled", "false").lower() == "true"
            tg_enabled = sys_cfg.get("telegram_enabled", "true").lower() == "true"
            sched_enabled = sys_cfg.get("custom_schedules_enabled", "false").lower() == "true"
            manual_fallback_enabled = sys_cfg.get("manual_fallback_enabled", "false").lower() == "true"

            # Карты получателей Telegram (групповые чаты + личные ID пользователей)
            tg_group_ids: List[int] = []
            for part in (sys_cfg.get("telegram_group_chat_id", "") or "").replace(";", ",").replace(" ", ",").split(","):
                p = part.strip()
                if p:
                    try:
                        tg_group_ids.append(int(p))
                    except ValueError:
                        pass
            user_tg_map: Dict[int, int] = {
                u.id: int(u.telegram_id)
                for u in db.query(User).filter(User.is_active == True, User.telegram_id.isnot(None)).all()
                if u.telegram_id
            }

            if sched_win:
                on_dt, off_dt = sched_win
                _set_setting(db, "mcc_on_time", on_dt.strftime("%Y-%m-%d %H:%M:%S"))
                _set_setting(db, "mcc_off_time", off_dt.strftime("%Y-%m-%d %H:%M:%S"))
            _set_setting(db, "yesterday_kwh", str(yesterday_kwh))

            cabinets = db.query(Cabinet).order_by(Cabinet.id).all()

            masters_map: Dict[int, int] = links_events["masters"]
            onlink_map: Dict[int, int] = links_events["onlink"]
            onlink_time_map: Dict[int, datetime] = links_events.get("onlink_time", {})
            devlster_map: Dict[int, int] = links_events["devlster"]
            events_map: Dict[int, List[Tuple[int, int]]] = links_events["events"]
            sims_map: Dict[int, Dict[str, Any]] = links_events.get("sims", {})

            now = now_city()
            all_rules = db.query(AlertRule).all()
            rules = {r.code: r for r in all_rules if r.is_active}
            conn_rule_any = next((r for r in all_rules if r.code == "conn_lost"), None)
            conn_timeout_min = float(conn_rule_any.threshold) if (conn_rule_any and conn_rule_any.threshold) else 90.0
            schedules_by_id = {s.id: s for s in db.query(Schedule).all()}
            open_incidents = (
                db.query(Incident)
                .filter(Incident.status.in_(["active", "acknowledged"]))
                .all()
            )
            inc_index: Dict[Tuple[int, str], Incident] = {
                (inc.cabinet_id, inc.rule_code): inc for inc in open_incidents
            }

            changed_states: Dict[int, str] = {}

            for cab in cabinets:
                prev_state = cab.state
                if sched_win:
                    cab.mcc_on_time, cab.mcc_off_time = sched_win

                # Обновление показаний счётчика
                if cab.meter_sid and cab.meter_sid in meters_data:
                    m = meters_data[cab.meter_sid]
                    cab.pwr_ap = round(m.get("AP", cab.pwr_ap), 2)
                    cab.meter_read = round(m.get("AP", cab.meter_read), 1)
                    cab.pwr_pp = round(m.get("PP", cab.pwr_pp), 3)
                    cab.u1 = round(m.get("U1", cab.u1), 1)
                    cab.u2 = round(m.get("U2", cab.u2), 1)
                    cab.u3 = round(m.get("U3", cab.u3), 1)
                    cab.i1 = round(m.get("I1", cab.i1), 2)
                    cab.i2 = round(m.get("I2", cab.i2), 2)
                    cab.i3 = round(m.get("I3", cab.i3), 2)
                    if "time" in m and m["time"]:
                        cab.telemetry_at = m["time"]

                # Обновление режима управления VSW.RCU (CTLMODE: 0=Ручной, 1/2=Авто)
                if cab.switch_one_sid and cab.switch_one_sid in vsw_modes:
                    cab.ctl_mode1 = vsw_modes[cab.switch_one_sid]
                if cab.switch_two_sid and cab.switch_two_sid in vsw_modes:
                    cab.ctl_mode2 = vsw_modes[cab.switch_two_sid]

                ac = cab.active_circuit or 1
                if cab.rcu_sid and cab.rcu_sid in rcu_states:
                    rs = rcu_states[cab.rcu_sid]
                    cab.power1 = rs.get("POWER1", cab.power1)
                    cab.power2 = rs.get("POWER2", cab.power2)
                    cab.current1 = rs.get("CURRENT1", cab.current1)
                    cab.current2 = rs.get("CURRENT2", cab.current2)
                    if ac == 2 and "updated_at_2" in rs:
                        cab.state_updated_at = rs["updated_at_2"]
                    elif ac == 1 and "updated_at_1" in rs:
                        cab.state_updated_at = rs["updated_at_1"]
                    elif "updated_at" in rs:
                        cab.state_updated_at = rs["updated_at"]

                # События двери шкафа из vwEvents (606 cat=1, 607 cat=7)
                rcu_evs = events_map.get(cab.rcu_sid, []) if cab.rcu_sid else []
                cab.door_open = any(
                    (code == 606 and cat == 1) or (code == 607 and cat == 7)
                    for code, cat in rcu_evs
                )

                # Определение статуса «Нет связи» строго по ИТ (EET2.04) и счётчику (MERC230AR):
                # 1) Нет связи с ИТ (EET2.04: ONLINK <= 0 или активное событие потери связи 1/3/4);
                # 2) Нет связи со счётчиком или показания счётчика не обновлялись дольше порога conn_lost из правил.
                eet_sid = (
                    masters_map.get(cab.meter_sid)
                    if cab.meter_sid and cab.meter_sid in masters_map
                    else (masters_map.get(cab.rcu_sid) if cab.rcu_sid else None)
                )
                eet_lost = False
                eet_evs: List[Tuple[int, int]] = []
                if eet_sid:
                    eet_evs = events_map.get(eet_sid, [])
                    eet_raw_lost = onlink_map.get(eet_sid, 1) <= 0 or any(cd in (1, 3, 4) for cd, _ in eet_evs)
                    if eet_raw_lost:
                        # Игнорируем кратковременные обрывы GSM: считаем «Нет связи» только если обрыв длится >= conn_timeout_min
                        if onlink_map.get(eet_sid, 1) <= 0 and eet_sid in onlink_time_map:
                            lost_since = onlink_time_map[eet_sid]
                            self._eet_lost_since[cab.id] = lost_since
                        else:
                            lost_since = self._eet_lost_since.setdefault(cab.id, now)
                        if ((now - lost_since).total_seconds() / 60.0) >= conn_timeout_min:
                            eet_lost = True
                    else:
                        self._eet_lost_since.pop(cab.id, None)
                    sim_info = sims_map.get(eet_sid)
                    if sim_info:
                        cab.sim_iccid = sim_info["iccid"]
                        cab.sim_operator = sim_info["operator"]
                        cab.sim_active_at = sim_info["active_at"]

                # Обрыв связи с модулем управления RCU-WM (Code 30..33 по ВДШ или ошибка DEVLSTER / ONLINK <= 0)
                rcu_lost = bool(
                    (not cab.rcu_sid)
                    or any(cd in (30, 31, 32, 33) for cd, _ in eet_evs)
                    or onlink_map.get(cab.rcu_sid, 1) <= 0
                    or devlster_map.get(cab.rcu_sid, 0) != 0
                    or any(cd in (1, 3, 4) for cd, _ in rcu_evs)
                )

                meter_evs = events_map.get(cab.meter_sid, []) if cab.meter_sid else []
                meter_stale = (not cab.telemetry_at) or (
                    ((now - cab.telemetry_at).total_seconds() / 60.0) > conn_timeout_min
                )
                meter_link_lost = False
                meter_link_raw_lost = bool(
                    cab.meter_sid
                    and (
                        onlink_map.get(cab.meter_sid, 1) <= 0
                        or any(cd in (1, 3, 4) for cd, _ in meter_evs)
                    )
                )
                if meter_link_raw_lost:
                    if onlink_map.get(cab.meter_sid, 1) <= 0 and cab.meter_sid in onlink_time_map:
                        m_lost_since = onlink_time_map[cab.meter_sid]
                        self._meter_lost_since[cab.id] = m_lost_since
                    else:
                        m_lost_since = self._meter_lost_since.setdefault(cab.id, now)
                    if ((now - m_lost_since).total_seconds() / 60.0) >= conn_timeout_min:
                        meter_link_lost = True
                else:
                    self._meter_lost_since.pop(cab.id, None)

                meter_online = (not meter_stale) and (not meter_link_lost)
                is_lost = eet_lost or (not meter_online)

                cab.online_status = "lost" if is_lost else "online"

                # Определение режима «Фотореле» и состояния ВКЛ/ВЫКЛ:
                # 1) Если связь с модулем RCU-WM оборвана (ВДШ Code 30..33 / DEVLSTER!=0), но ИТ и счётчик на связи:
                #    определяем ВКЛ/ВЫКЛ по фактическому суммарному току счётчика (> 1.2 А) без необратимой перезаписи
                #    паспортного флага cab.photorelay_mode в БД.
                # 2) При рабочем RCU-WM: power=1 и current=0 означает работу через фотореле ТОЛЬКО если есть реальный ток
                #    нагрузки (total_i > 1.2 А) либо флаг фотореле уже задан в паспорте. Если total_i <= 1.2 А у обычного
                #    ШУНО — оставляем state="on", чтобы сработала диагностика «Отключён автомат» (current_low_on)!
                total_i = (cab.i1 or 0.0) + (cab.i2 or 0.0) + (cab.i3 or 0.0)
                if rcu_lost:
                    if cab.online_status == "online" and meter_online:
                        cab.state = "on" if total_i > 1.2 else "off"
                elif cab.rcu_sid:
                    if ac == 2:
                        cur_on, pwr_on = cab.current2 > 0, cab.power2 > 0
                    elif ac == 3:
                        cur_on = cab.current1 > 0 or cab.current2 > 0
                        pwr_on = cab.power1 > 0 or cab.power2 > 0
                    else:
                        cur_on, pwr_on = cab.current1 > 0, cab.power1 > 0

                    if cab.online_status == "online":
                        if pwr_on and not cur_on and total_i > 1.2:
                            cab.photorelay_mode = True
                        elif cur_on and cab.photorelay_mode:
                            cab.photorelay_mode = False

                    if cab.photorelay_mode and cab.online_status == "online" and meter_online:
                        # Для ШУНО с флагом «Фотореле» в ночном окне расписания (mcc_on − 60м .. mcc_off + 60м)
                        # определяем ВКЛ/ВЫКЛ по фактическому току счётчика (> 1.2 А) даже при POWER=0;
                        # днём вне этого окна при POWER=0 оставляем «off», чтобы залипшее фотореле ловилось тревогой утечки.
                        in_photo_night_win = False
                        if cab.mcc_on_time and cab.mcc_off_time:
                            now_min = now.hour * 60 + now.minute
                            on_start = (cab.mcc_on_time.hour * 60 + cab.mcc_on_time.minute - LEAK_OFF_EVENING_GRACE_MIN) % 1440
                            off_end = (cab.mcc_off_time.hour * 60 + cab.mcc_off_time.minute + LEAK_OFF_MORNING_GRACE_MIN) % 1440
                            if on_start <= off_end:
                                in_photo_night_win = on_start <= now_min <= off_end
                            else:
                                # Ночное окно переходит через полночь (например, 16:40 .. 10:30)
                                in_photo_night_win = now_min >= on_start or now_min <= off_end
                        cab.state = "on" if ((cur_on or pwr_on or in_photo_night_win) and total_i > 1.2) else "off"
                    else:
                        cab.state = "on" if (cur_on or pwr_on) else "off"

                if cab.state != prev_state:
                    changed_states[cab.id] = cab.state
                    self._last_state_change_at[cab.id] = now

                # Показания счётчика считаются достоверными для текущего состояния только если они
                # сняты минимум через 3 минуты ПОСЛЕ последнего переключения реле или смены state!
                eff_switch_at = cab.state_updated_at
                local_chg_at = self._last_state_change_at.get(cab.id)
                if local_chg_at and (eff_switch_at is None or local_chg_at > eff_switch_at):
                    eff_switch_at = local_chg_at

                meter_fresh_after_switch = bool(
                    meter_online
                    and cab.telemetry_at
                    and (
                        eff_switch_at is None
                        or cab.telemetry_at >= eff_switch_at + timedelta(minutes=3)
                    )
                )

                evening_on_dt = resolve_last_evening_on_dt(cab, now, schedules_by_id)

                # Диагностика правил инцидентов (включая расчёт off_lights строго в вечернем окне 40-180 мин)
                if cab.is_enabled:
                    self._evaluate_cabinet_rules(
                        db,
                        cab,
                        rules,
                        inc_index,
                        now,
                        meter_fresh_after_switch,
                        evening_on_dt,
                        new_telegram_alerts,
                        new_email_batches,
                        tg_group_ids,
                        user_tg_map,
                    )
                else:
                    # Если опрос/диагностика ШУНО отключены в паспорте — закрываем зависшие открытые инциденты
                    self.reset_cabinet_streak(cab.id)
                    if cab.off_lights > 0:
                        cab.off_lights = 0
                    for key in [k for k in inc_index.keys() if k[0] == cab.id]:
                        old_inc = inc_index.pop(key)
                        old_inc.status = "resolved"
                        old_inc.auto_resolved = True
                        old_inc.resolved_at = now
                        old_inc.updated_at = now

            # Подтверждение отправленных команд по обратной связи POWER1/2 и CURRENT1/2
            recent_cmds = (
                db.query(CommandLog)
                .filter(
                    CommandLog.soap_status == "sent",
                    CommandLog.current_confirmed == False,
                    CommandLog.created_at >= now - timedelta(hours=2),
                )
                .all()
            )
            cab_by_id = {c.id: c for c in cabinets}
            for cmd in recent_cmds:
                c = cab_by_id.get(cmd.cabinet_id)
                if not c:
                    continue
                target = 1 if cmd.action == "ON" else 0
                pwr = c.power1 if cmd.circuit == 1 else c.power2
                cur_val = c.current1 if cmd.circuit == 1 else c.current2
                if pwr == target:
                    cmd.relay_confirmed = True
                if cur_val == target:
                    cmd.current_confirmed = True
                    cmd.confirmed_at = now

            # Подстраховка городским расписанием MCC для ШУНО, оставшихся в ручном режиме (CTLMODE=0)
            if manual_fallback_enabled and sched_win:
                await self._run_manual_fallback_schedule(db, cabinets, sched_win, sys_cfg, now)

            # Проверка пользовательских расписаний (если включены расписания)
            if sched_enabled:
                await self._run_custom_schedules(db, cabinets, now)

            _set_setting(db, "last_sync_at", now.strftime("%Y-%m-%d %H:%M:%S"))
            _set_setting(db, "last_sync_error", "")
            db.commit()

            # Проверка здоровья служб верхнего уровня MCC Energy 6 (Watchdog + дневная профилактика)
            heal_reason = await mcc_watchdog.check_and_heal_if_needed(sys_cfg, now, sched_win)
            if heal_reason:
                heal_ts = now_city().strftime("%Y-%m-%d %H:%M:%S")
                _set_setting(db, "mcc_last_restart_at", heal_ts)
                _set_setting(db, "mcc_last_restart_reason", heal_reason)
                db.add(
                    AuditLog(
                        user_id=None,
                        user_email="watchdog",
                        ip_address="127.0.0.1",
                        action=f"MCC Energy 6: {heal_reason}",
                        entity_type="mcc_services",
                        entity_id="auto",
                        details={"reason": heal_reason, "time": heal_ts},
                    )
                )
                db.commit()
                if tg_enabled:
                    await notify_telegram(
                        f"🔄 <b>MCC Energy 6 — Автоматический перезапуск служб:</b>\n{html.escape(heal_reason)}\n"
                        f"Службы OlympSMService, OlympISService (iss.exe) и OlympWAService перезапущены штатно."
                    )

            # Отправка уведомлений по новым инцидентам (строго по выбранным каналам и получателям каждого правила)
            if tg_enabled and new_telegram_alerts:
                for chat_id, items in new_telegram_alerts.items():
                    if not items:
                        continue
                    chunk = "🚨 <b>Новые тревоги АСУНО:</b>\n" + "\n".join(items[:15])
                    if len(items) > 15:
                        chunk += f"\n<i>...и ещё {len(items) - 15} шт.</i>"
                    await notify_telegram(chunk, target_telegram_id=chat_id)

            if email_enabled and new_email_batches:
                for rec_str, items in new_email_batches.items():
                    recs = [x.strip() for x in rec_str.split(",") if "@" in x]
                    html = "<h3>Новые тревоги Jaryq v2</h3><ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"
                    await send_email_alert(recs, "АСУНО Jaryq v2 — Уведомления", html)

            on_cnt = sum(1 for c in cabinets if c.state == "on" and c.online_status == "online")
            off_cnt = sum(1 for c in cabinets if c.state == "off" and c.online_status == "online")
            lost_cnt = sum(1 for c in cabinets if c.online_status == "lost")
            active_inc_cnt = db.query(Incident).filter(Incident.status == "active").count()

            await ws_manager.broadcast(
                "sync_tick",
                {
                    "timestamp": now.strftime("%Y-%m-%d %H:%M:%S"),
                    "on_count": on_cnt,
                    "off_count": off_cnt,
                    "lost_count": lost_cnt,
                    "active_incidents": active_inc_cnt,
                    "yesterday_kwh": yesterday_kwh,
                },
            )
        finally:
            db.close()

    def _fetch_mssql_bundle(self):
        return mssql_client.fetch_sync_bundle()

    async def _run_manual_fallback_schedule(
        self,
        db: Session,
        cabinets: List[Cabinet],
        sched_win: Tuple[datetime, datetime],
        sys_cfg: Dict[str, str],
        now: datetime,
    ):
        """
        Подстраховка для ШУНО, у которых рабочая цепь (active_circuit) находится в режиме УК (CTLMODE=0):
        - НИКОГДА не отправляет команду сразу при переходе в CTLMODE=0;
        - отправляет ВЫКЛ строго после «Расписание MCC: ВЫКЛ + 3 мин» (1 раз в сутки);
        - отправляет ВКЛ строго после «Расписание MCC: ВКЛ + 3 мин» (1 раз в сутки).
        """
        raw_on_dt, raw_off_dt = sched_win
        # Нормализуем часы/минуты окна MCC на текущую календарную дату
        today_off_dt = now.replace(hour=raw_off_dt.hour, minute=raw_off_dt.minute, second=0, microsecond=0)
        today_on_dt = now.replace(hour=raw_on_dt.hour, minute=raw_on_dt.minute, second=0, microsecond=0)
        trigger_off_dt = today_off_dt + timedelta(minutes=3)
        trigger_on_dt = today_on_dt + timedelta(minutes=3)
        today_str = now.strftime("%Y-%m-%d")

        # 1. Утреннее отключение: строго в окне [MCC ВЫКЛ + 3 мин .. + 23 мин], 1 раз в сутки
        if trigger_off_dt <= now <= trigger_off_dt + timedelta(minutes=20):
            if sys_cfg.get("last_fallback_off_date", "") != today_str:
                c1_off = [
                    c.id
                    for c in cabinets
                    if c.is_enabled
                    and not c.photorelay_mode
                    and c.schedule_mode == "mcc_default"
                    and (c.active_circuit or 1) in (1, 3)
                    and c.switch_one_sid
                    and c.ctl_mode1 == 0
                    and (c.power1 > 0 or c.current1 > 0 or c.state == "on")
                ]
                c2_off = [
                    c.id
                    for c in cabinets
                    if c.is_enabled
                    and not c.photorelay_mode
                    and c.schedule_mode == "mcc_default"
                    and (c.active_circuit or 1) in (2, 3)
                    and c.switch_two_sid
                    and c.ctl_mode2 == 0
                    and (c.power2 > 0 or c.current2 > 0 or c.state == "on")
                ]
                if c1_off:
                    await control_service.enqueue_commands(db, c1_off, [1], "OFF", source="fallback_mcc")
                if c2_off:
                    await control_service.enqueue_commands(db, c2_off, [2], "OFF", source="fallback_mcc")
                _set_setting(db, "last_fallback_off_date", today_str)

        # 2. Вечернее включение: строго в окне [MCC ВКЛ + 3 мин .. + 23 мин], 1 раз в сутки
        if trigger_on_dt <= now <= trigger_on_dt + timedelta(minutes=20):
            if sys_cfg.get("last_fallback_on_date", "") != today_str:
                c1_on = [
                    c.id
                    for c in cabinets
                    if c.is_enabled
                    and not c.photorelay_mode
                    and c.schedule_mode == "mcc_default"
                    and (c.active_circuit or 1) in (1, 3)
                    and c.switch_one_sid
                    and c.ctl_mode1 == 0
                    and (c.power1 == 0 or (c.current1 == 0 and c.state == "off"))
                ]
                c2_on = [
                    c.id
                    for c in cabinets
                    if c.is_enabled
                    and not c.photorelay_mode
                    and c.schedule_mode == "mcc_default"
                    and (c.active_circuit or 1) in (2, 3)
                    and c.switch_two_sid
                    and c.ctl_mode2 == 0
                    and (c.power2 == 0 or (c.current2 == 0 and c.state == "off"))
                ]
                if c1_on:
                    await control_service.enqueue_commands(db, c1_on, [1], "ON", source="fallback_mcc")
                if c2_on:
                    await control_service.enqueue_commands(db, c2_on, [2], "ON", source="fallback_mcc")
                _set_setting(db, "last_fallback_on_date", today_str)

    def _evaluate_cabinet_rules(
        self,
        db: Session,
        cab: Cabinet,
        rules: Dict[str, AlertRule],
        inc_index: Dict[Tuple[int, str], Incident],
        now: datetime,
        meter_fresh_after_switch: bool,
        evening_on_dt: Optional[datetime],
        tg_out: Dict[int, List[str]],
        email_out: Dict[str, List[str]],
        tg_group_ids: List[int],
        user_tg_map: Dict[int, int],
    ):
        checks: List[Tuple[str, bool, str, Optional[str], Optional[float]]] = []

        if "door_open" in rules:
            checks.append(("door_open", cab.door_open, "Открыта дверь шкафа ШУНО", None, 1.0 if cab.door_open else 0.0))

        if "conn_lost" in rules:
            is_lost = cab.online_status == "lost"
            checks.append(("conn_lost", is_lost, "Нет актуальных данных телеметрии", None, None))

        if cab.online_status == "online":
            phases_u = [("Ф1", cab.ph1_active, cab.u1), ("Ф2", cab.ph2_active, cab.u2), ("Ф3", cab.ph3_active, cab.u3)]
            phases_i = [
                ("Ф1", cab.ph1_active, cab.i1, cab.ph1_amp),
                ("Ф2", cab.ph2_active, cab.i2, cab.ph2_amp),
                ("Ф3", cab.ph3_active, cab.i3, cab.ph3_amp),
            ]
            has_amp_settings = (cab.ph1_amp + cab.ph2_amp + cab.ph3_amp) > 0
            total_i = (cab.i1 or 0.0) + (cab.i2 or 0.0) + (cab.i3 or 0.0)

            if "voltage_high" in rules:
                thr = rules["voltage_high"].threshold
                v_high_open = round(thr * (1.0 + VOLTAGE_REL_TOL), 1)
                v_high_clear = round(thr * (1.0 - VOLTAGE_HYST_REL), 1)
                eff_v_high = v_high_clear if (cab.id, "voltage_high") in inc_index else v_high_open
                bad = [(p, u) for p, act, u in phases_u if act and u > eff_v_high]
                checks.append(
                    (
                        "voltage_high",
                        len(bad) > 0,
                        f"Повышенное напряжение: {', '.join(f'{p}={u}В' for p, u in bad)}" if bad else "",
                        bad[0][0] if bad else None,
                        bad[0][1] if bad else None,
                    )
                )

            if "voltage_low" in rules:
                if cab.state == "on" and meter_fresh_after_switch:
                    thr = rules["voltage_low"].threshold
                    v_low_open = round(thr * (1.0 - VOLTAGE_REL_TOL), 1)
                    v_low_clear = round(thr * (1.0 + VOLTAGE_HYST_REL), 1)
                    eff_v_low = v_low_clear if (cab.id, "voltage_low") in inc_index else v_low_open
                    bad = [(p, u) for p, act, u in phases_u if act and 0 < u < eff_v_low]
                    checks.append(
                        (
                            "voltage_low",
                            len(bad) > 0,
                            f"Пониженное напряжение: {', '.join(f'{p}={u}В' for p, u in bad)}" if bad else "",
                            bad[0][0] if bad else None,
                            bad[0][1] if bad else None,
                        )
                    )
                elif cab.state == "off":
                    checks.append(("voltage_low", False, "", None, None))

            if "current_high_on" in rules:
                if cab.state == "on" and meter_fresh_after_switch:
                    thr = rules["current_high_on"].threshold
                    is_cur_high_open = (cab.id, "current_high_on") in inc_index
                    bad = []
                    for p, act, i, p_amp in phases_i:
                        if not act or p_amp <= 0:
                            continue
                        open_margin = max(thr, p_amp * CURRENT_HIGH_REL_TOL)
                        eff_margin = (open_margin * CURRENT_HIGH_HYST_RATIO) if is_cur_high_open else open_margin
                        if i > round(p_amp + eff_margin, 2):
                            bad.append((p, i))
                    checks.append(
                        (
                            "current_high_on",
                            len(bad) > 0,
                            f"Превышение уставки тока: {', '.join(f'{p}={i}А' for p, i in bad)}" if bad else "",
                            bad[0][0] if bad else None,
                            bad[0][1] if bad else None,
                        )
                    )
                elif cab.state == "off":
                    checks.append(("current_high_on", False, "", None, None))

            tm_note = f" (замер {cab.telemetry_at.strftime('%d.%m %H:%M')})" if cab.telemetry_at else ""

            # Окно тишины при переключении освещения: 20 мин до утреннего ОТКЛ и 15 мин после вечернего ВКЛ
            in_switch_transition = False
            in_photorelay_leak_grace = False
            if cab.mcc_off_time:
                today_off_dt = now.replace(
                    hour=cab.mcc_off_time.hour,
                    minute=cab.mcc_off_time.minute,
                    second=0,
                    microsecond=0,
                )
                if (today_off_dt - timedelta(minutes=20)) <= now <= (today_off_dt + timedelta(minutes=5)):
                    in_switch_transition = True
                morning_grace_end = today_off_dt + timedelta(minutes=LEAK_OFF_MORNING_GRACE_MIN)
                if (today_off_dt - timedelta(minutes=2)) <= now < morning_grace_end:
                    in_photorelay_leak_grace = True
                elif (
                    cab.telemetry_at
                    and today_off_dt <= now < (morning_grace_end + timedelta(hours=2))
                    and cab.telemetry_at < morning_grace_end
                ):
                    in_photorelay_leak_grace = True
            if cab.mcc_on_time:
                today_on_dt = now.replace(
                    hour=cab.mcc_on_time.hour,
                    minute=cab.mcc_on_time.minute,
                    second=0,
                    microsecond=0,
                )
                if (today_on_dt - timedelta(minutes=LEAK_OFF_EVENING_GRACE_MIN)) <= now <= (today_on_dt + timedelta(minutes=15)):
                    in_photorelay_leak_grace = True
            if evening_on_dt and evening_on_dt <= now <= (evening_on_dt + timedelta(minutes=15)):
                in_switch_transition = True

            breaker_tripped = False
            if "current_low_on" in rules:
                if cab.state == "on" and meter_fresh_after_switch:
                    thr = rules["current_low_on"].threshold
                    bad = []
                    for p, act, i, p_amp in phases_i:
                        if not act:
                            continue
                        # Если заданы уставки фаз, проверяем только реально нагруженные фазы (p_amp >= 0.8 А).
                        # На Ф1 учитываем собственное потребление шкафа/обогрева (~0.5-0.8 А) при высокой уставке.
                        if has_amp_settings:
                            if p_amp < 0.8:
                                continue
                            eff_min = max(thr, 0.85) if (p == "Ф1" and p_amp >= 2.5) else thr
                            if i < eff_min:
                                bad.append((p, i))
                        else:
                            if i < thr and cab.light_count >= 3:
                                bad.append((p, i))
                    breaker_tripped = len(bad) > 0
                    # Не открываем новую аварию «Отключён автомат» в переходном окне утреннего ОТКЛ / вечернего ВКЛ
                    if breaker_tripped and in_switch_transition and (cab.id, "current_low_on") not in inc_index:
                        breaker_tripped = False
                    else:
                        checks.append(
                            (
                                "current_low_on",
                                breaker_tripped,
                                f"Отключён автомат / нет нагрузки при ВКЛ: {', '.join(f'{p}={i}А' for p, i in bad)}{tm_note}" if bad else "",
                                bad[0][0] if bad else None,
                                bad[0][1] if bad else None,
                            )
                        )
                # При state == "off" инцидент current_low_on НЕ закрываем — удерживаем днём для ремонтных бригад
                # до реальной проверки тока при следующем включении ШУНО!

            if "current_leak_off" in rules:
                ac = cab.active_circuit or 1
                relays_off = (cab.power2 == 0) if ac == 2 else ((cab.power1 == 0 and cab.power2 == 0) if ac == 3 else (cab.power1 == 0))
                if cab.state == "off" and relays_off and meter_fresh_after_switch:
                    thr = rules["current_leak_off"].threshold
                    # На Ф1 зимой работает обогрев шкафа и модем (~0.5–0.85 А), поэтому минимальный порог для Ф1 >= 1.1 А
                    bad = [
                        (p, i)
                        for p, act, i, _ in phases_i
                        if (act or i > thr) and i > (max(thr, 1.1) if p == "Ф1" else thr)
                    ]
                    if bad and in_photorelay_leak_grace and (cab.id, "current_leak_off") not in inc_index:
                        # Не открываем «Несанкционированную нагрузку» в 60-минутных окнах переключения фотореле
                        pass
                    else:
                        checks.append(
                            (
                                "current_leak_off",
                                len(bad) > 0,
                                f"Несанкционированная нагрузка при ВЫКЛ: {', '.join(f'{p}={i}А' for p, i in bad)}" if bad else "",
                                bad[0][0] if bad else None,
                                bad[0][1] if bad else None,
                            )
                        )
                elif cab.state == "on":
                    checks.append(("current_leak_off", False, "", None, None))

            if cab.state == "on" and meter_fresh_after_switch:
                thr_off = rules["off_lights"].threshold if "off_lights" in rules else 2.0
                in_evening_window = bool(
                    cab.telemetry_at
                    and evening_on_dt
                    and (
                        evening_on_dt + timedelta(minutes=OFF_LIGHTS_WINDOW_START_MIN)
                        <= cab.telemetry_at
                        <= evening_on_dt + timedelta(minutes=OFF_LIGHTS_WINDOW_END_MIN)
                    )
                )

                if breaker_tripped:
                    # Не дублируем «Не горят светильники», если уже диагностировано отключение автомата / фазы
                    self._off_lights_streaks.pop(cab.id, None)
                    cab.off_lights = 0
                    if "off_lights" in rules:
                        checks.append(("off_lights", False, "", None, 0.0))
                else:
                    est, i_act, i_nom, is_normal = compute_off_lights_estimate(
                        cab, cab.i1, cab.i2, cab.i3, cab.u1, cab.u2, cab.u3, cab.pwr_pp
                    )
                    amp_info = f" (ток {i_act:.1f}А при норме {i_nom:.1f}А)" if i_nom > 0 else ""

                    if in_evening_window:
                        # В вечернем окне 100% мощности (40–180 мин после ВКЛ) обновляем расчёт
                        if is_normal or est < thr_off:
                            self._off_lights_streaks.pop(cab.id, None)
                            cab.off_lights = 0
                            if "off_lights" in rules:
                                checks.append(("off_lights", False, "", None, 0.0))
                        else:
                            st = self._off_lights_streaks.get(cab.id)
                            win_date = evening_on_dt.date() if evening_on_dt else now.date()
                            if st is None or st.get("win_date") != win_date:
                                # 1-й замер с просадкой — запоминаем и ждём подтверждения следующим опросом счётчика
                                self._off_lights_streaks[cab.id] = {
                                    "win_date": win_date,
                                    "last_tm": cab.telemetry_at,
                                    "streak": 1,
                                    "last_est": est,
                                }
                            elif cab.telemetry_at and cab.telemetry_at > st["last_tm"]:
                                # 2-й и последующие независимые замеры счётчика подряд — подтверждаем!
                                st["streak"] += 1
                                avg_est = max(
                                    1,
                                    min(cab.light_count or 999, round((st["last_est"] + est) / 2.0)),
                                )
                                st["last_tm"] = cab.telemetry_at
                                st["last_est"] = est
                                if avg_est >= thr_off:
                                    cab.off_lights = avg_est
                                    if "off_lights" in rules:
                                        checks.append(
                                            (
                                                "off_lights",
                                                True,
                                                f"Не горит расчётно ~{cab.off_lights} из {cab.light_count} свет.{amp_info}{tm_note}",
                                                None,
                                                float(cab.off_lights),
                                            )
                                        )
                                else:
                                    cab.off_lights = 0
                                    if "off_lights" in rules:
                                        checks.append(("off_lights", False, "", None, 0.0))
                            elif st.get("streak", 0) >= 2 and cab.off_lights >= thr_off:
                                # Тот же штамп замера после подтверждения — удерживаем активный статус
                                if "off_lights" in rules:
                                    checks.append(
                                        (
                                            "off_lights",
                                            True,
                                            f"Не горит расчётно ~{cab.off_lights} из {cab.light_count} свет.{amp_info}{tm_note}",
                                            None,
                                            float(cab.off_lights),
                                        )
                                    )
                    else:
                        # Вне вечернего окна (ночное диммирование или дневное включение):
                        # значение заморожено, НО если была авария и днём после ремонта ток вышел в норму (>=90%) — сразу снимаем!
                        has_open_off_inc = (cab.id, "off_lights") in inc_index
                        if (cab.off_lights > 0 or has_open_off_inc) and is_normal:
                            self._off_lights_streaks.pop(cab.id, None)
                            cab.off_lights = 0
                            if "off_lights" in rules:
                                checks.append(("off_lights", False, "", None, 0.0))
        else:
            # При потере связи (online_status == "lost") показания счётчика устарели —
            # автоматически закрываем зависшие электрические/телеметрические аварии
            # (conn_lost и door_open при этом сохраняются).
            self._off_lights_streaks.pop(cab.id, None)
            if cab.off_lights > 0:
                cab.off_lights = 0
            for stale_rc in (
                "voltage_high",
                "voltage_low",
                "current_high_on",
                "current_low_on",
                "current_leak_off",
                "off_lights",
            ):
                if (cab.id, stale_rc) in inc_index:
                    stale_inc = inc_index.pop((cab.id, stale_rc))
                    stale_inc.status = "resolved"
                    stale_inc.auto_resolved = True
                    stale_inc.resolved_at = now
                    stale_inc.updated_at = now

        for rcode, triggered, detail_text, phase, val in checks:
            rule = rules[rcode]
            existing = inc_index.get((cab.id, rcode))
            if triggered:
                if existing:
                    existing.updated_at = now
                    if detail_text:
                        existing.details = detail_text
                    if val is not None:
                        existing.measured_value = val
                else:
                    inc = Incident(
                        rule_id=rule.id,
                        rule_code=rcode,
                        cabinet_id=cab.id,
                        severity=rule.severity,
                        title=rule.name,
                        details=detail_text,
                        phase=phase,
                        measured_value=val,
                        status="active",
                        opened_at=now,
                        updated_at=now,
                    )
                    db.add(inc)
                    db.flush()
                    inc_index[(cab.id, rcode)] = inc
                    safe_obj = html.escape(cab.object_name or cab.address or "—")
                    safe_rule = html.escape(rule.name)
                    label = f"<b>ШУНО №{cab.shuno_number}</b> ({safe_obj}): {safe_rule}"
                    if detail_text:
                        label += f" — {html.escape(detail_text)}"
                    target_chats: set = set()
                    if getattr(rule, "notify_telegram_group", True):
                        for gid in tg_group_ids:
                            target_chats.add(gid)
                    if rule.notify_telegram and getattr(rule, "telegram_user_ids", None):
                        for uid in (rule.telegram_user_ids or []):
                            tid = user_tg_map.get(int(uid))
                            if tid:
                                target_chats.add(tid)
                    if target_chats:
                        inc.notified_telegram = True
                        for cid in target_chats:
                            tg_out.setdefault(cid, []).append(f"• {label}")
                    if rule.notify_email and rule.email_recipients:
                        inc.notified_email = True
                        email_out.setdefault(rule.email_recipients, []).append(label)
            else:
                # Автоматическое закрытие инцидента при возврате параметров в норму!
                if existing:
                    existing.status = "resolved"
                    existing.auto_resolved = True
                    existing.resolved_at = now
                    existing.updated_at = now
                    inc_index.pop((cab.id, rcode), None)

    async def _run_custom_schedules(self, db: Session, cabinets: List[Cabinet], now: datetime):
        schedules = db.query(Schedule).filter(Schedule.is_active == True).all()
        if not schedules:
            return
        today_str = now.strftime("%Y-%m-%d")
        dusk_hm, dawn_hm = compute_twilight_times(now.date())

        groups = db.query(CabinetGroup).filter(CabinetGroup.schedule_id.isnot(None)).all()
        group_sched_cabs: Dict[int, set] = {}
        for g in groups:
            if g.schedule_id:
                s = group_sched_cabs.setdefault(g.schedule_id, set())
                for item in g.items:
                    s.add(item.cabinet_id)

        eligible_cab_ids = {c.id for c in cabinets if c.is_enabled and not c.photorelay_mode}

        for sch in schedules:
            try:
                if sch.mode == "twilight":
                    on_dt = datetime.strptime(f"{today_str} {dusk_hm}", "%Y-%m-%d %H:%M") + timedelta(minutes=sch.on_offset_min)
                    off_dt = datetime.strptime(f"{today_str} {dawn_hm}", "%Y-%m-%d %H:%M") + timedelta(minutes=sch.off_offset_min)
                else:
                    on_dt = datetime.strptime(f"{today_str} {sch.on_time_str.strip()}", "%Y-%m-%d %H:%M")
                    off_dt = datetime.strptime(f"{today_str} {sch.off_time_str.strip()}", "%Y-%m-%d %H:%M")
            except ValueError:
                logger.warning("Некорректный формат времени в расписании #%s (%s / %s)", sch.id, sch.on_time_str, sch.off_time_str)
                continue

            target_cabs = (
                {c.id for c in cabinets if c.schedule_mode == "custom" and c.custom_schedule_id == sch.id}
                | group_sched_cabs.get(sch.id, set())
            ) & eligible_cab_ids
            if not target_cabs:
                continue

            circuits = [0] if sch.circuit_mask == 0 else ([1, 2] if sch.circuit_mask == 3 else ([2] if sch.circuit_mask == 2 else [1]))

            # Окно 20 минут исключает пропуск включения/выключения, если цикл SyncWorker длился > 60 сек
            if on_dt <= now <= on_dt + timedelta(minutes=20) and sch.last_on_date != today_str:
                sch.last_on_date = today_str
                await control_service.enqueue_commands(db, sorted(target_cabs), circuits, "ON", source="schedule")
            elif off_dt <= now <= off_dt + timedelta(minutes=20) and sch.last_off_date != today_str:
                sch.last_off_date = today_str
                await control_service.enqueue_commands(db, sorted(target_cabs), circuits, "OFF", source="schedule")


sync_worker = SyncWorker()
