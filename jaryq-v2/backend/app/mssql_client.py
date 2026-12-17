from datetime import datetime, timedelta, timezone, date
from contextlib import contextmanager
from typing import Dict, List, Optional, Tuple, Any
import pyodbc
from app.config import settings
from app.utils import city_tz, now_city


class MssqlEnergyClient:
    """Чтение телеметрии, состояний RCU и архивов потребления из MS SQL [ENERGY]."""

    def __init__(self):
        self.conn_str = settings.MSSQL_ODBC_CONN

    def _connect(self):
        return pyodbc.connect(self.conn_str, timeout=8)

    @contextmanager
    def _use_conn(self, conn=None):
        if conn is not None:
            yield conn
        else:
            with self._connect() as new_conn:
                yield new_conn

    def ping(self) -> bool:
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            return cur.fetchone() is not None

    def fetch_sync_bundle(self):
        """Читает все пакеты телеметрии за один цикл синхронизации через единое ODBC-соединение."""
        with self._connect() as conn:
            meters = self.fetch_all_meters_current(conn=conn)
            rcus = self.fetch_all_rcu_states(conn=conn)
            vsw_modes = self.fetch_all_vsw_ctlmodes(conn=conn)
            links_events = self.fetch_all_links_and_events(conn=conn)
            sched = self.fetch_mcc_schedule_window(conn=conn)
            ykwh = self.fetch_yesterday_total_kwh(conn=conn)
            return meters, rcus, vsw_modes, links_events, sched, ykwh

    def fetch_switch_param_map(self) -> Dict[int, int]:
        out: Dict[int, int] = {}
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT c.[DeviceID], cp.[ID]
                FROM [ENERGY].[dbo].[Channels] c
                JOIN [ENERGY].[dbo].[ChannelsParams] cp ON cp.[ChannelID] = c.[ID]
                WHERE cp.[Enabled] = 1
                """
            )
            for dev_id, param_id in cur.fetchall():
                out[int(dev_id)] = int(param_id)
        return out

    def fetch_mcc_schedule_window(self, conn=None) -> Optional[Tuple[datetime, datetime]]:
        """Возвращает ближайшее окно расписания MCC Energy 6: (on_time, off_time), нормализованное на текущие сутки."""
        sched_id = int(settings.MCC_DEFAULT_SCHEDULE_ID)
        now_dt = now_city()
        today_start = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT TOP 1 [StartTime], [Duration]
                FROM [ENERGY].[dbo].[CtlScheduleItems]
                WHERE [ScheduleID] = ? AND [StartTime] >= ?
                ORDER BY [StartTime] ASC
                """,
                sched_id,
                today_start,
            )
            row = cur.fetchone()
            is_fallback_row = False
            if not row:
                cur.execute(
                    """
                    SELECT TOP 1 [StartTime], [Duration]
                    FROM [ENERGY].[dbo].[CtlScheduleItems]
                    WHERE [ScheduleID] = ?
                    ORDER BY [StartTime] DESC
                    """,
                    sched_id,
                )
                row = cur.fetchone()
                is_fallback_row = True
            if not row or not row[0]:
                return None
            off_dt: datetime = row[0]
            if is_fallback_row and off_dt.date() != today_start.date():
                # Если годовое расписание в MS SQL закончилось, переносим время утреннего ОТКЛ на текущую дату
                off_dt = off_dt.replace(year=today_start.year, month=today_start.month, day=today_start.day)
            dur_sec = int(row[1] or 0)
            on_dt = off_dt + timedelta(seconds=dur_sec)
            return on_dt, off_dt

    def fetch_mcc_on_time_for_date(self, target_date: date) -> Optional[datetime]:
        """Возвращает время вечернего включения по расписанию MCC Energy 6 для указанной календарной даты."""
        sched_id = int(settings.MCC_DEFAULT_SCHEDULE_ID)
        day_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)
        day_end = day_start + timedelta(days=1)
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP 1 [StartTime], [Duration]
                FROM [ENERGY].[dbo].[CtlScheduleItems]
                WHERE [ScheduleID] = ? AND [StartTime] >= ? AND [StartTime] < ?
                ORDER BY [StartTime] ASC
                """,
                sched_id,
                day_start,
                day_end,
            )
            row = cur.fetchone()
            if not row or not row[0]:
                return None
            off_dt: datetime = row[0]
            dur_sec = int(row[1] or 0)
            on_dt = off_dt + timedelta(seconds=dur_sec)
            return on_dt

    def fetch_mcc_schedule_items(
        self,
        schedule_id: Optional[int] = None,
        year: Optional[int] = None,
        month: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Читает текущее годовое расписание наружного освещения из [ENERGY].[dbo].[CtlScheduleItems]."""
        eff_schedule_id = int(schedule_id if schedule_id is not None else settings.MCC_DEFAULT_SCHEDULE_ID)
        weekdays_ru = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        today = now_city().date()
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                "SELECT [ID], [Caption] FROM [ENERGY].[dbo].[CtlSchedule] WHERE [ID] = ?",
                eff_schedule_id,
            )
            sch_row = cur.fetchone()
            caption = (sch_row[1] or f"Расписание #{eff_schedule_id}").strip() if sch_row else f"Расписание #{eff_schedule_id}"

            cur.execute(
                """
                SELECT [ID], [StartTime], [Duration]
                FROM [ENERGY].[dbo].[CtlScheduleItems]
                WHERE [ScheduleID] = ?
                ORDER BY [StartTime] ASC
                """,
                eff_schedule_id,
            )
            raw_rows = cur.fetchall()

        all_items: List[Dict[str, Any]] = []
        years_set = set()
        today_item: Optional[Dict[str, Any]] = None

        for idx, (row_id, off_dt, dur_sec) in enumerate(raw_rows):
            if not off_dt:
                continue
            dur_s = int(dur_sec or 0)
            on_dt = off_dt + timedelta(seconds=dur_s)
            d = off_dt.date()
            years_set.add(d.year)

            # Время горения: до утреннего отключения следующего дня (если есть), иначе 24ч - dur_s
            if idx + 1 < len(raw_rows) and raw_rows[idx + 1][1]:
                next_off_dt: datetime = raw_rows[idx + 1][1]
                burn_sec = max(0, int((next_off_dt - on_dt).total_seconds()))
            else:
                burn_sec = max(0, 86400 - dur_s)

            off_h, off_m = divmod(dur_s // 60, 60)
            burn_h, burn_m = divmod(burn_sec // 60, 60)
            item = {
                "id": int(row_id),
                "date": d.strftime("%d.%m.%Y"),
                "date_iso": d.strftime("%Y-%m-%d"),
                "year": d.year,
                "month": d.month,
                "weekday": weekdays_ru[d.weekday()],
                "off_time": off_dt.strftime("%H:%M"),
                "on_time": on_dt.strftime("%H:%M"),
                "off_duration": f"{off_h} ч {off_m:02d} мин",
                "burn_duration": f"{burn_h} ч {burn_m:02d} мин",
                "is_today": d == today,
            }
            if d == today:
                today_item = item
            all_items.append(item)

        filtered = all_items
        if year is not None:
            filtered = [x for x in filtered if x["year"] == year]
        if month is not None:
            filtered = [x for x in filtered if x["month"] == month]

        return {
            "schedule_id": eff_schedule_id,
            "caption": caption,
            "total_in_mssql": len(all_items),
            "years": sorted(years_set),
            "today": today_item,
            "items": filtered,
        }

    def fetch_evening_baseline_currents(
        self,
        window_start: datetime,
        window_end: datetime,
        meter_sids: Optional[List[int]] = None,
    ) -> Dict[int, Dict[str, Any]]:
        """
        Пакетно вычисляет средние фазные токи (I1..I3), напряжение (U1..U3) и мощность (PP)
        из архива MeasuresLog за окно 100% мощности (40..180 мин после вечернего включения),
        исключая интервалы, когда ШУНО был выключен (I1+I2+I3 < 0.8 А).
        """
        filter_clause = ""
        params: List[Any] = []
        if meter_sids is not None:
            clean_sids = [int(x) for x in meter_sids if x]
            if not clean_sids:
                return {}
            placeholders = ",".join("?" for _ in clean_sids)
            filter_clause = f" AND MI.[DeviceID] IN ({placeholders})"
            params.extend(clean_sids)

        sql = f"""
            SELECT MI.[DeviceID], ML.[Time], MPS.[Name], ML.[ValOut]
            FROM [ENERGY].[dbo].[MeasuresLog] ML
            JOIN [ENERGY].[dbo].[MeasureID] MI ON ML.[MeasureID] = MI.[ID]
            JOIN [ENERGY].[dbo].[ChannelsParams] CP ON MI.[ParamID] = CP.[ID]
            JOIN [ENERGY].[dbo].[MetaParamsSet] MPS ON CP.[MetaID] = MPS.[ID]
            WHERE MI.[Source] = 0 AND MI.[Kind] = 0 AND MI.[Range] = 0
              AND MPS.[Name] IN ('I1', 'I2', 'I3', 'U1', 'U2', 'U3', 'PP')
              AND ML.[ValOut] >= 0
              AND ML.[Time] BETWEEN ? AND ?{filter_clause}
            ORDER BY MI.[DeviceID], ML.[Time] ASC
        """
        full_params: List[Any] = [window_start, window_end, *params]

        by_dev_time: Dict[int, Dict[str, Dict[str, Any]]] = {}
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(sql, full_params)
            for dev_id, tm, name, val_out in cur.fetchall():
                if not tm:
                    continue
                did = int(dev_id)
                t_key = tm.strftime("%Y-%m-%d %H:%M")
                pt = by_dev_time.setdefault(did, {}).setdefault(t_key, {"dt": tm})
                val = float(val_out or 0.0)
                if name == "PP":
                    if "PP" not in pt or val > pt["PP"]:
                        pt["PP"] = val
                else:
                    pt[name] = val

        result: Dict[int, Dict[str, Any]] = {}
        for did, t_map in by_dev_time.items():
            valid_pts = []
            for t_key in sorted(t_map.keys()):
                pt = t_map[t_key]
                i1 = pt.get("I1", 0.0)
                i2 = pt.get("I2", 0.0)
                i3 = pt.get("I3", 0.0)
                # Учитываем только точки, когда нагрузка реально включена
                if (i1 + i2 + i3) >= 0.8:
                    valid_pts.append(pt)
            if not valid_pts:
                continue
            n = len(valid_pts)
            avg_i1 = sum(p.get("I1", 0.0) for p in valid_pts) / n
            avg_i2 = sum(p.get("I2", 0.0) for p in valid_pts) / n
            avg_i3 = sum(p.get("I3", 0.0) for p in valid_pts) / n
            avg_u1 = sum(p.get("U1", 0.0) for p in valid_pts) / n
            avg_u2 = sum(p.get("U2", 0.0) for p in valid_pts) / n
            avg_u3 = sum(p.get("U3", 0.0) for p in valid_pts) / n
            avg_pp = sum(p.get("PP", 0.0) for p in valid_pts) / n
            result[did] = {
                "i1": round(avg_i1, 1),
                "i2": round(avg_i2, 1),
                "i3": round(avg_i3, 1),
                "raw_i1": round(avg_i1, 2),
                "raw_i2": round(avg_i2, 2),
                "raw_i3": round(avg_i3, 2),
                "u1": round(avg_u1, 1),
                "u2": round(avg_u2, 1),
                "u3": round(avg_u3, 1),
                "pp": round(avg_pp, 2),
                "samples": n,
                "series": valid_pts,
            }
        return result

    def fetch_all_meters_current(self, conn=None) -> Dict[int, Dict[str, Any]]:
        """Пакетно читает текущие показания всех счётчиков (AP, PP, U1..3, I1..3) одним запросом."""
        data: Dict[int, Dict[str, Any]] = {}
        local_tz = city_tz()
        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT MI.[DeviceID], MPS.[Name], MC.[ValOut], MC.[Time], MC.[logTime]
                FROM [ENERGY].[dbo].[MeasuresCurrent] AS MC
                JOIN [ENERGY].[dbo].[MeasureID] AS MI ON MC.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] AS CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] AS MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[Source] = 0 AND MI.[Kind] = 0 AND MI.[Range] = 0
                  AND MC.[ValOut] >= 0
                  AND MPS.[Name] IN ('AP', 'PP', 'U1', 'U2', 'U3', 'I1', 'I2', 'I3')
                """
            )
            for dev_id, name, val_out, tm, log_tm in cur.fetchall():
                did = int(dev_id)
                rec = data.setdefault(did, {})
                val = float(val_out) if val_out is not None else 0.0
                if name == "PP":
                    # Берём суммарную мощность (первое ненулевое или максимум по каналу)
                    if "PP" not in rec or val > rec["PP"]:
                        rec["PP"] = val
                else:
                    rec[name] = val

                # logTime пишется сервером БД в UTC (единые часы с DevicesState.setTime),
                # тогда как MC.[Time] может спешить на +1 час из-за старого пояса на счётчиках.
                effective_dt: Optional[datetime] = None
                if log_tm:
                    effective_dt = log_tm.replace(tzinfo=timezone.utc).astimezone(local_tz).replace(tzinfo=None)
                elif tm:
                    effective_dt = tm

                if effective_dt and ("time" not in rec or effective_dt > rec["time"]):
                    rec["time"] = effective_dt
        return data

    def fetch_all_rcu_states(self, conn=None) -> Dict[int, Dict[str, Any]]:
        """Пакетно читает POWER1/2, CURRENT1/2, ONLINK, DEVLSTER и setTime для всех RCU-WM."""
        out: Dict[int, Dict[str, Any]] = {}
        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT ds.[DeviceID], ds.[Name], ds.[Val], ds.[setTime]
                FROM [ENERGY].[dbo].[DevicesState] ds
                JOIN [ENERGY].[dbo].[Devices] d ON ds.[DeviceID] = d.[ID]
                WHERE d.[TypeSSN] = 'RCU-WM'
                  AND ds.[Name] IN ('POWER1', 'POWER2', 'CURRENT1', 'CURRENT2', 'ONLINK', 'DEVLSTER')
                """
            )
            local_tz = city_tz()
            for dev_id, name, val, set_time in cur.fetchall():
                did = int(dev_id)
                rec = out.setdefault(did, {})
                rec[name] = int(val) if val is not None else 0
                if set_time and name in ("CURRENT1", "POWER1", "CURRENT2", "POWER2"):
                    # В DevicesState время хранится в UTC (GetUtcDate() в dbo.SetDeviceState)
                    utc_dt = set_time.replace(tzinfo=timezone.utc)
                    loc_dt = utc_dt.astimezone(local_tz).replace(tzinfo=None)
                    key_ts = "updated_at_1" if name in ("CURRENT1", "POWER1") else "updated_at_2"
                    if key_ts not in rec or loc_dt > rec[key_ts]:
                        rec[key_ts] = loc_dt
                    if "updated_at" not in rec or loc_dt > rec["updated_at"]:
                        rec["updated_at"] = loc_dt
        return out

    def fetch_all_vsw_ctlmodes(self, conn=None) -> Dict[int, int]:
        """Пакетно читает режим управления CTLMODE (0=Ручной, 1=Авто-сервер, 2=Авто-устройство) для всех VSW.RCU."""
        out: Dict[int, int] = {}
        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT ds.[DeviceID], ds.[Val]
                FROM [ENERGY].[dbo].[DevicesState] ds
                JOIN [ENERGY].[dbo].[Devices] d ON ds.[DeviceID] = d.[ID]
                WHERE d.[TypeSSN] = 'VSW.RCU' AND ds.[Name] = 'CTLMODE'
                """
            )
            for dev_id, val in cur.fetchall():
                if dev_id is not None and val is not None:
                    out[int(dev_id)] = int(val)
        return out

    def fetch_all_links_and_events(self, conn=None) -> Dict[str, Any]:
        """
        Пакетно читает из [ENERGY] без нагрузки на SOAP WAService:
        1) MasterID (для связи RCU/счётчика с головным EET2.04),
        2) Флаги ONLINK и DEVLSTER всех устройств (EET2.04, RCU-WM, VSW.RCU, MERC230AR),
        3) Активные события из vwEvents (Up=1, Block=0): двери (606/607), потеря связи (1, 3, 4), обрыв ВДШ (30).
        """
        masters: Dict[int, int] = {}
        onlink: Dict[int, int] = {}
        onlink_time: Dict[int, datetime] = {}
        devlster: Dict[int, int] = {}
        active_events: Dict[int, List[Tuple[int, int]]] = {}

        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT [ID], [MasterID]
                FROM [ENERGY].[dbo].[Devices]
                WHERE [TypeSSN] IN ('EET2.04', 'RCU-WM', 'VSW.RCU', 'MERC230AR')
                """
            )
            for did, mid in cur.fetchall():
                if did is not None and mid is not None:
                    masters[int(did)] = int(mid)

            cur.execute(
                """
                SELECT ds.[DeviceID], ds.[Name], ds.[Val], ds.[setTime]
                FROM [ENERGY].[dbo].[DevicesState] ds
                JOIN [ENERGY].[dbo].[Devices] d ON ds.[DeviceID] = d.[ID]
                WHERE d.[TypeSSN] IN ('EET2.04', 'RCU-WM', 'VSW.RCU', 'MERC230AR')
                  AND ds.[Name] IN ('ONLINK', 'DEVLSTER')
                """
            )
            local_tz = city_tz()
            for did, name, val, set_tm in cur.fetchall():
                if did is None or val is None:
                    continue
                if name == "ONLINK":
                    onlink[int(did)] = int(val)
                    if set_tm is not None:
                        # В DevicesState время хранится в UTC (GetUtcDate() в dbo.SetDeviceState)
                        onlink_time[int(did)] = (
                            set_tm.replace(tzinfo=timezone.utc).astimezone(local_tz).replace(tzinfo=None)
                        )
                elif name == "DEVLSTER":
                    devlster[int(did)] = int(val)

            cur.execute(
                """
                SELECT [DeviceID], [Code], [Cat]
                FROM [ENERGY].[dbo].[vwEvents]
                WHERE [Up] = 1 AND [Block] = 0
                  AND [Code] IN (1, 3, 4, 30, 31, 32, 33, 606, 607)
                """
            )
            for did, code, cat in cur.fetchall():
                if did is not None and code is not None:
                    active_events.setdefault(int(did), []).append((int(code), int(cat or 0)))

            sims: Dict[int, Dict[str, Any]] = {}
            cur.execute(
                """
                SELECT [DeviceID], [ICCID], [actTime]
                FROM [ENERGY].[dbo].[SimCards]
                WHERE [DeviceID] IS NOT NULL AND [ICCID] IS NOT NULL
                """
            )
            for did, iccid, act_time in cur.fetchall():
                if did is None or not iccid:
                    continue
                did_i = int(did)
                iccid_s = str(iccid).strip()
                if not iccid_s:
                    continue
                prev = sims.get(did_i)
                if prev is not None and prev.get("active_at") and act_time and act_time <= prev["active_at"]:
                    continue
                if iccid_s.startswith("8999701"):
                    op = "Beeline"
                elif iccid_s.startswith("8999702"):
                    op = "Kcell"
                else:
                    op = "Другой"
                sims[did_i] = {
                    "iccid": iccid_s,
                    "operator": op,
                    "active_at": act_time,
                }

        return {
            "masters": masters,
            "onlink": onlink,
            "onlink_time": onlink_time,
            "devlster": devlster,
            "events": active_events,
            "sims": sims,
        }

    def fetch_yesterday_total_kwh(self, conn=None) -> float:
        yesterday = (now_city() - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        with self._use_conn(conn) as c:
            cur = c.cursor()
            cur.execute(
                """
                SELECT COALESCE(SUM(MC.[ValOut]), 0)
                FROM [ENERGY].[dbo].[MeasuresDay] AS MC
                JOIN [ENERGY].[dbo].[MeasureID] AS MI ON MC.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] AS CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] AS MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[Source] = 0 AND MI.[Kind] = 1 AND MI.[Range] = 2
                  AND MC.[ValOut] >= 0 AND MPS.[Name] = 'AP'
                  AND MC.[Timemark] = ?
                """,
                yesterday,
            )
            row = cur.fetchone()
            return round(float(row[0] or 0.0), 2) if row else 0.0

    def fetch_daily_consumption_matrix(
        self,
        target_date: date,
        baseline_days: int = 7,
        meter_sids: Optional[List[int]] = None,
    ) -> Dict[int, Dict[date, float]]:
        """
        Возвращает суточное потребление AP (кВт·ч) из MeasuresDay по каждому счётчику
        за target_date и предыдущие baseline_days суток.
        """
        start_dt = datetime(target_date.year, target_date.month, target_date.day) - timedelta(days=max(1, baseline_days))
        end_dt = datetime(target_date.year, target_date.month, target_date.day)

        filter_clause = ""
        extra_params: List[Any] = []
        if meter_sids is not None:
            clean_sids = [int(x) for x in meter_sids if x]
            if not clean_sids:
                return {}
            placeholders = ",".join("?" for _ in clean_sids)
            filter_clause = f" AND MI.[DeviceID] IN ({placeholders})"
            extra_params.extend(clean_sids)

        sql = f"""
            SELECT MI.[DeviceID], MC.[Timemark], SUM(MC.[ValOut])
            FROM [ENERGY].[dbo].[MeasuresDay] AS MC
            JOIN [ENERGY].[dbo].[MeasureID] AS MI ON MC.[MeasureID] = MI.[ID]
            JOIN [ENERGY].[dbo].[ChannelsParams] AS CP ON MI.[ParamID] = CP.[ID]
            JOIN [ENERGY].[dbo].[MetaParamsSet] AS MPS ON CP.[MetaID] = MPS.[ID]
            WHERE MI.[Source] = 0 AND MI.[Kind] = 1 AND MI.[Range] = 2
              AND MC.[ValOut] >= 0 AND MPS.[Name] = 'AP'
              AND MC.[Timemark] BETWEEN ? AND ?{filter_clause}
            GROUP BY MI.[DeviceID], MC.[Timemark]
        """
        params: List[Any] = [start_dt, end_dt, *extra_params]
        out: Dict[int, Dict[date, float]] = {}
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            for dev_id, tm, val in cur.fetchall():
                if dev_id is None or tm is None:
                    continue
                d = tm.date() if isinstance(tm, datetime) else tm
                out.setdefault(int(dev_id), {})[d] = round(float(val or 0.0), 3)
        return out

    def fetch_power_consumption(
        self,
        meter_sids: List[int],
        dt_from: datetime,
        dt_to: datetime,
        interval: str,
    ) -> List[Dict[str, Any]]:
        """
        Выгрузка архивов потребления AP по одному или нескольким счётчикам.
        interval: 'minute' (MeasuresLog) | 'day' (MeasuresCut) | 'month' (MeasuresLong)
        """
        clean_sids = [int(x) for x in meter_sids if x]
        if not clean_sids:
            return []
        placeholders = ",".join("?" for _ in clean_sids)

        if interval == "minute":
            sql = f"""
                SELECT TOP 50000 MI.[DeviceID], ML.[Time] AS tm, ML.[ValOut],
                       ML.[ValOut] - COALESCE(LAG(ML.[ValOut]) OVER (PARTITION BY MI.[DeviceID] ORDER BY ML.[Time]), ML.[ValOut]) AS diff
                FROM [ENERGY].[dbo].[MeasuresLog] ML
                JOIN [ENERGY].[dbo].[MeasureID] MI ON ML.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[DeviceID] IN ({placeholders})
                  AND MI.[Source] = 0 AND MI.[Kind] = 0 AND MI.[Range] = 0
                  AND MPS.[Name] = 'AP'
                  AND ML.[Time] BETWEEN ? AND ?
                ORDER BY MI.[DeviceID], ML.[Time] DESC
            """
        elif interval == "month":
            sql = f"""
                SELECT MI.[DeviceID], ML.[Timemark] AS tm, 0 AS ValOut, ML.[ValOut] AS diff
                FROM [ENERGY].[dbo].[MeasuresLong] ML
                JOIN [ENERGY].[dbo].[MeasureID] MI ON ML.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[DeviceID] IN ({placeholders})
                  AND MI.[Source] = 0 AND MI.[Kind] = 1 AND MI.[Range] = 3
                  AND MPS.[Name] = 'AP'
                  AND ML.[Timemark] BETWEEN ? AND ?
                ORDER BY MI.[DeviceID], ML.[Timemark] DESC
            """
        else:  # day
            sql = f"""
                SELECT MI.[DeviceID], MC.[Time] AS tm, MC.[ValOut],
                       MC.[ValOut] - COALESCE(LAG(MC.[ValOut]) OVER (PARTITION BY MI.[DeviceID] ORDER BY MC.[Time]), MC.[ValOut]) AS diff
                FROM [ENERGY].[dbo].[MeasuresCut] MC
                JOIN [ENERGY].[dbo].[MeasureID] MI ON MC.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[DeviceID] IN ({placeholders})
                  AND MI.[Source] = 0 AND MI.[Kind] = 0 AND MI.[Range] = 2
                  AND MPS.[Name] = 'AP'
                  AND MC.[Time] BETWEEN ? AND ?
                ORDER BY MI.[DeviceID], MC.[Time] DESC
            """

        params = [*clean_sids, dt_from, dt_to]
        rows_out: List[Dict[str, Any]] = []
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(sql, params)
            for dev_id, tm, val_out, diff in cur.fetchall():
                d_val = float(diff or 0.0)
                rows_out.append(
                    {
                        "meter_sid": int(dev_id),
                        "time": tm.strftime("%Y-%m-%d %H:%M:%S") if tm else "",
                        "reading": round(float(val_out or 0.0), 3),
                        "consumption": round(max(0.0, d_val), 3),
                    }
                )
        return rows_out

    def fetch_electrical_history(
        self, meter_sid: int, dt_from: datetime, dt_to: datetime
    ) -> List[Dict[str, Any]]:
        """История U1..U3, I1..I3, PP из MeasuresLog для построения графиков по выбранному ШУНО."""
        if not meter_sid:
            return []
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(
                """
                SELECT TOP 6000 ML.[Time], MPS.[Name], ML.[ValOut]
                FROM [ENERGY].[dbo].[MeasuresLog] ML
                JOIN [ENERGY].[dbo].[MeasureID] MI ON ML.[MeasureID] = MI.[ID]
                JOIN [ENERGY].[dbo].[ChannelsParams] CP ON MI.[ParamID] = CP.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] MPS ON CP.[MetaID] = MPS.[ID]
                WHERE MI.[DeviceID] = ?
                  AND MI.[Source] = 0 AND MI.[Kind] = 0 AND MI.[Range] = 0
                  AND MPS.[Name] IN ('U1', 'U2', 'U3', 'I1', 'I2', 'I3', 'PP')
                  AND ML.[Time] BETWEEN ? AND ?
                ORDER BY ML.[Time] ASC
                """,
                int(meter_sid),
                dt_from,
                dt_to,
            )
            by_time: Dict[str, Dict[str, Any]] = {}
            for tm, name, val in cur.fetchall():
                if not tm:
                    continue
                t_key = tm.strftime("%Y-%m-%d %H:%M")
                pt = by_time.setdefault(t_key, {"time": t_key})
                pt[name] = round(float(val or 0.0), 2)
            return list(by_time.values())

    def fetch_readings_on_time(
        self,
        target_dt: datetime,
        meter_sids: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Возвращает показания счётчиков (AP, кВт·ч) на конкретный момент времени (<= target_dt)
        вместе с серийным номером (FACTORYNUM), типом прибора, адресом и объектом из [ENERGY].
        """
        filter_clause = ""
        params: List[Any] = []
        if meter_sids is not None:
            clean_sids = [int(x) for x in meter_sids if x]
            if not clean_sids:
                return []
            placeholders = ",".join("?" for _ in clean_sids)
            filter_clause = f" AND vd.[ID] IN ({placeholders})"
            params.extend(clean_sids)

        # target_dt передаётся трижды в подзапросы OUTER APPLY
        sql = f"""
            SELECT
                m.[MeterSID],
                COALESCE(dd.[Val], CAST(ds.[Val] AS nvarchar(64)), N'') AS SerialNum,
                COALESCE(m.[DisplayName], N'Меркурий 1') AS MeterName,
                COALESCE(m.[Location], N'') AS Addr,
                COALESCE(m.[ObjectName], N'') AS ObjName,
                rd.[ValOut],
                rd.[Time]
            FROM (
                SELECT
                    vd.[ID] AS MeterSID,
                    vd.[DisplayName],
                    vd.[Location],
                    vd.[ObjectName],
                    MAX(CASE WHEN mps.[Name] = 'AP' AND mi.[Range] = 0 THEN mi.[ID] END) AS MidLog,
                    MAX(CASE WHEN mps.[Name] = 'AP' AND mi.[Range] = 2 THEN mi.[ID] END) AS MidCut
                FROM [ENERGY].[dbo].[vwDevices] vd
                JOIN [ENERGY].[dbo].[MeasureID] mi
                    ON mi.[DeviceID] = vd.[ID]
                   AND mi.[Source] = 0 AND mi.[Kind] = 0 AND mi.[Tarif] = 0 AND mi.[Range] IN (0, 2)
                JOIN [ENERGY].[dbo].[ChannelsParams] cp ON mi.[ParamID] = cp.[ID]
                JOIN [ENERGY].[dbo].[MetaParamsSet] mps ON cp.[MetaID] = mps.[ID] AND mps.[Name] = 'AP'
                WHERE vd.[TypeSSN] = 'MERC230AR'{filter_clause}
                GROUP BY vd.[ID], vd.[DisplayName], vd.[Location], vd.[ObjectName]
            ) m
            LEFT JOIN [ENERGY].[dbo].[DevicesData] dd
                ON dd.[DeviceID] = m.[MeterSID] AND dd.[Name] = 'FACTORYNUM'
            LEFT JOIN [ENERGY].[dbo].[DevicesState] ds
                ON ds.[DeviceID] = m.[MeterSID] AND ds.[Name] = 'FNUM'
            OUTER APPLY (
                SELECT TOP 1 u.[ValOut], u.[Time]
                FROM (
                    SELECT TOP 1 ml.[ValOut], ml.[Time]
                    FROM [ENERGY].[dbo].[MeasuresLog] ml
                    WHERE ml.[MeasureID] = m.[MidLog] AND ml.[Time] <= ? AND ml.[ValOut] >= 0
                    ORDER BY ml.[Time] DESC
                    UNION ALL
                    SELECT TOP 1 mc.[ValOut], mc.[Time]
                    FROM [ENERGY].[dbo].[MeasuresCut] mc
                    WHERE mc.[MeasureID] = m.[MidCut] AND mc.[Time] <= ? AND mc.[ValOut] >= 0
                    ORDER BY mc.[Time] DESC
                    UNION ALL
                    SELECT mc2.[ValOut], mc2.[Time]
                    FROM [ENERGY].[dbo].[MeasuresCurrent] mc2
                    WHERE mc2.[MeasureID] = m.[MidLog] AND mc2.[Time] <= ? AND mc2.[ValOut] >= 0
                ) u
                ORDER BY u.[Time] DESC
            ) rd
            ORDER BY m.[ObjectName], m.[Location]
        """
        full_params = [*params, target_dt, target_dt, target_dt]
        out: List[Dict[str, Any]] = []
        with self._connect() as conn:
            cur = conn.cursor()
            cur.execute(sql, full_params)
            for meter_sid, serial_num, meter_name, addr, obj_name, val_out, tm in cur.fetchall():
                out.append(
                    {
                        "meter_sid": int(meter_sid),
                        "serial_number": (serial_num or "").strip(),
                        "device_name": (meter_name or "Меркурий 1").strip(),
                        "address": (addr or "").strip(),
                        "object_name": (obj_name or "").strip(),
                        "reading": round(float(val_out), 3) if val_out is not None else None,
                        "unit": "кВтч",
                        "reading_at": tm.strftime("%d.%m.%Y %H:%M:%S") if tm else "",
                        "reading_iso": tm.strftime("%Y-%m-%d %H:%M:%S") if tm else "",
                    }
                )
        return out


mssql_client = MssqlEnergyClient()
