import secrets
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Set
from fastapi import APIRouter, Depends, HTTPException, Header, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    AlertRule,
    Cabinet,
    CabinetGroupItem,
    Incident,
    AuditLog,
    VisibilitySensor,
    VisibilityReading,
    SystemSetting,
    User,
)
from app.security import get_current_user, require_permission, write_audit
from app.mssql_client import mssql_client
from app.sync_worker import sync_worker
from app.mcc_watchdog import mcc_watchdog
from app.telegram_bot import telegram_service
from app.report_builder import (
    build_consumption_excel,
    build_consumption_pdf,
    build_generic_excel,
    build_generic_pdf,
    build_readings_on_time_excel,
    build_readings_on_time_pdf,
)
from app.utils import now_city, parse_dt_strict

router = APIRouter(prefix="/api", tags=["reports, sensors & settings"])


class VisibilitySensorUpsert(BaseModel):
    code: str
    name: str
    location_desc: str = ""
    lat: float = 51.233175
    lon: float = 51.417403
    threshold_km: float = 5.0
    is_active: bool = True


class VisibilityPushPayload(BaseModel):
    sensor_code: str
    visibility_km: float
    temperature_c: Optional[float] = None
    humidity_pct: Optional[float] = None


class SettingsUpdateRequest(BaseModel):
    settings: Dict[str, str]


def _parse_dt(s: str, end_of_day: bool = False) -> datetime:
    return parse_dt_strict(s, end_of_day=end_of_day)


@router.get("/reports/readings-on-time")
def report_readings_on_time(
    at_time: str,
    cabinet_id: Optional[int] = None,
    group_id: Optional[int] = None,
    search: Optional[str] = None,
    export: Optional[str] = None,  # xlsx | pdf | None
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    target_dt = _parse_dt(at_time, end_of_day=False)

    all_cabs = db.query(Cabinet).all()
    cab_by_meter = {c.meter_sid: c for c in all_cabs if c.meter_sid}

    meter_filter = None
    if cabinet_id is not None:
        cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
        meter_filter = [cab.meter_sid] if (cab and cab.meter_sid) else [-1]
    elif group_id is not None:
        cids = [x.cabinet_id for x in db.query(CabinetGroupItem).filter(CabinetGroupItem.group_id == group_id).all()]
        meter_filter = [c.meter_sid for c in all_cabs if c.id in set(cids) and c.meter_sid] or [-1]

    raw = mssql_client.fetch_readings_on_time(target_dt, meter_filter)
    q_str = (search or "").strip().lower()

    enriched = []
    for r in raw:
        cab = cab_by_meter.get(r["meter_sid"])
        addr = r["address"] or (cab.address if cab else "")
        obj = r["object_name"] or (cab.object_name if cab else "")
        shuno_num = cab.shuno_number if cab else None

        if q_str:
            hay = f"{r['serial_number']} {r['device_name']} {addr} {obj} {shuno_num or ''}".lower()
            if q_str not in hay:
                continue

        enriched.append(
            {
                "meter_sid": r["meter_sid"],
                "cabinet_id": cab.id if cab else None,
                "shuno_number": shuno_num,
                "serial_number": r["serial_number"],
                "device_name": r["device_name"],
                "address": addr,
                "object_name": obj,
                "reading": r["reading"],
                "unit": r["unit"],
                "reading_at": r["reading_at"],
            }
        )

    title = f"Ведомость показаний приборов учёта на момент: {target_dt.strftime('%d.%m.%Y %H:%M:%S')}"
    if export == "xlsx":
        data = build_readings_on_time_excel(title, enriched)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="readings_on_time.xlsx"'},
        )
    if export == "pdf":
        data = build_readings_on_time_pdf(title, enriched)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="readings_on_time.pdf"'},
        )
    return {"at_time": target_dt.strftime("%Y-%m-%d %H:%M:%S"), "count": len(enriched), "rows": enriched}


@router.get("/reports/consumption")
def report_consumption(
    dt_from: str,
    dt_to: str,
    interval: str = "day",  # minute | day | month
    mode: str = "summary",  # summary | detailed
    cabinet_id: Optional[int] = None,
    group_id: Optional[int] = None,
    export: Optional[str] = None,  # xlsx | pdf | None (json)
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports_view")),
):
    d1 = _parse_dt(dt_from)
    d2 = _parse_dt(dt_to, end_of_day=True)
    if interval == "minute" and not cabinet_id and (d2 - d1) > timedelta(days=14):
        raise HTTPException(
            status_code=400,
            detail="Для 10-минутного интервала по всем ШУНО максимальный период составляет 14 суток (или выберите конкретный ШУНО).",
        )

    q = db.query(Cabinet)
    if cabinet_id:
        q = q.filter(Cabinet.id == cabinet_id)
    elif group_id:
        cids = [x.cabinet_id for x in db.query(CabinetGroupItem).filter(CabinetGroupItem.group_id == group_id).all()]
        q = q.filter(Cabinet.id.in_(cids))
    cabs = q.order_by(Cabinet.shuno_number).all()

    cab_by_meter = {c.meter_sid: c for c in cabs if c.meter_sid}
    raw_rows = mssql_client.fetch_power_consumption(list(cab_by_meter.keys()), d1, d2, interval)

    is_summary = (mode == "summary") and (cabinet_id is None)
    if is_summary:
        agg: dict[int, dict] = {}
        for r in raw_rows:
            c = cab_by_meter.get(r["meter_sid"])
            if not c:
                continue
            item = agg.setdefault(
                c.id,
                {
                    "cabinet_id": c.id,
                    "shuno_number": c.shuno_number,
                    "object_name": c.object_name,
                    "address": c.address,
                    "min_reading": r["reading"],
                    "max_reading": r["reading"],
                    "total_consumption": 0.0,
                },
            )
            if r["reading"] > 0:
                if item["min_reading"] == 0 or r["reading"] < item["min_reading"]:
                    item["min_reading"] = r["reading"]
                if r["reading"] > item["max_reading"]:
                    item["max_reading"] = r["reading"]
            item["total_consumption"] = round(item["total_consumption"] + r["consumption"], 3)
        result_rows = sorted(agg.values(), key=lambda x: x["shuno_number"])
    else:
        result_rows = []
        for r in raw_rows:
            c = cab_by_meter.get(r["meter_sid"])
            if not c:
                continue
            result_rows.append(
                {
                    "cabinet_id": c.id,
                    "shuno_number": c.shuno_number,
                    "object_name": c.object_name,
                    "address": c.address,
                    "time": r["time"],
                    "reading": r["reading"],
                    "consumption": r["consumption"],
                }
            )

    title = f"Отчёт по потреблению электроэнергии ({dt_from} — {dt_to})"
    if export == "xlsx":
        data = build_consumption_excel(title, result_rows, is_summary)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="consumption_report.xlsx"'},
        )
    if export == "pdf":
        data = build_consumption_pdf(title, result_rows, is_summary)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="consumption_report.pdf"'},
        )
    return {"is_summary": is_summary, "rows": result_rows}


@router.get("/reports/consumption/anomalies")
def report_consumption_anomalies(
    target_date: Optional[str] = None,
    baseline_days: int = 7,
    threshold_pct: float = 25.0,
    group_id: Optional[int] = None,
    only_anomalies: bool = False,
    export: Optional[str] = None,  # xlsx | pdf | None
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("reports_view")),
):
    """Сравнение суточного потребления каждого ШУНО за выбранный день (по умолчанию вчера) со средним за N предыдущих дней."""
    base_days = max(3, min(30, int(baseline_days)))
    thr_pct = max(5.0, min(200.0, float(threshold_pct)))
    if target_date and target_date.strip():
        t_date = _parse_dt(target_date).date()
    else:
        t_date = (now_city() - timedelta(days=1)).date()

    q = db.query(Cabinet)
    if group_id:
        cids = [x.cabinet_id for x in db.query(CabinetGroupItem).filter(CabinetGroupItem.group_id == group_id).all()]
        q = q.filter(Cabinet.id.in_(cids))
    cabs = q.order_by(Cabinet.shuno_number).all()

    meter_sids = [c.meter_sid for c in cabs if c.meter_sid]
    matrix = mssql_client.fetch_daily_consumption_matrix(t_date, baseline_days=base_days, meter_sids=meter_sids)

    rows = []
    high_cnt = 0
    low_cnt = 0
    zero_cnt = 0
    normal_cnt = 0
    total_target_kwh = 0.0
    total_avg_kwh = 0.0

    for c in cabs:
        if not c.meter_sid:
            continue
        day_map = matrix.get(c.meter_sid, {})
        if not day_map:
            continue

        prev_vals = [v for d, v in day_map.items() if d < t_date and v > 0.05]
        if not prev_vals:
            continue
        avg_val = sum(prev_vals) / len(prev_vals)
        cur_val = day_map.get(t_date)

        # Игнорируем шумные нулевые шкафы с мизерным потреблением (< 1 кВт·ч/сут)
        if avg_val < 1.0 and (cur_val is None or cur_val < 1.0):
            continue

        cur_kwh = round(cur_val, 2) if cur_val is not None else 0.0
        avg_kwh = round(avg_val, 2)
        diff_kwh = round(cur_kwh - avg_kwh, 2)
        diff_pct = round(((cur_kwh - avg_kwh) / avg_kwh) * 100.0, 1) if avg_kwh > 0 else 0.0

        total_target_kwh += cur_kwh
        total_avg_kwh += avg_kwh

        if cur_val is None or (cur_kwh <= 0.2 and avg_kwh >= 2.0):
            status = "zero"
            zero_cnt += 1
        elif diff_pct >= thr_pct:
            status = "high"
            high_cnt += 1
        elif diff_pct <= -thr_pct:
            status = "low"
            low_cnt += 1
        else:
            status = "normal"
            normal_cnt += 1

        if only_anomalies and status == "normal":
            continue

        rows.append(
            {
                "cabinet_id": c.id,
                "shuno_number": c.shuno_number,
                "object_name": c.object_name or "",
                "address": c.address or "",
                "target_kwh": cur_kwh,
                "has_target_data": cur_val is not None,
                "avg_kwh": avg_kwh,
                "baseline_samples": len(prev_vals),
                "diff_kwh": diff_kwh,
                "diff_pct": diff_pct,
                "status": status,  # high | low | zero | normal
            }
        )

    # Сортируем: сначала самые сильные отклонения по модулю
    rows.sort(key=lambda r: (0 if r["status"] != "normal" else 1, -abs(r["diff_pct"]), -abs(r["diff_kwh"])))

    status_labels = {
        "high": f"Перерасход (>= +{thr_pct:.0f}%)",
        "low": f"Спад (<= -{thr_pct:.0f}%)",
        "zero": "Нет расхода / 0 кВт·ч",
        "normal": "Норма",
    }
    date_lbl = t_date.strftime("%d.%m.%Y")
    title = f"Контроль аномалий потребления за {date_lbl} (сравнение со средним за {base_days} дн., порог ±{thr_pct:.0f}%)"

    if export == "xlsx":
        mat = [
            [
                r["shuno_number"],
                r["object_name"],
                r["address"],
                r["target_kwh"],
                r["avg_kwh"],
                r["diff_kwh"],
                f"{r['diff_pct']:+.1f}%",
                status_labels.get(r["status"], r["status"]),
            ]
            for r in rows
        ]
        data = build_generic_excel(
            title,
            ["ШУНО №", "Объект", "Адрес", f"За {date_lbl} (кВт·ч)", f"Среднее за {base_days} дн.", "Разница (кВт·ч)", "Откл. (%)", "Статус"],
            [11, 18, 36, 18, 20, 16, 13, 24],
            mat,
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="consumption_anomalies_{t_date.strftime("%Y%m%d")}.xlsx"'},
        )
    if export == "pdf":
        mat = [
            [
                f"№{r['shuno_number']}",
                r["address"],
                f"{r['target_kwh']:.2f}",
                f"{r['avg_kwh']:.2f}",
                f"{r['diff_kwh']:+.2f}",
                f"{r['diff_pct']:+.1f}%",
                status_labels.get(r["status"], r["status"]),
            ]
            for r in rows
        ]
        data = build_generic_pdf(
            title,
            [
                ("ШУНО", 18),
                ("Адрес", 82),
                ("За день", 28),
                ("Средн. 7д", 28),
                ("Разница", 28),
                ("Откл. %", 24),
                ("Статус", 60),
            ],
            mat,
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="consumption_anomalies_{t_date.strftime("%Y%m%d")}.pdf"'},
        )

    return {
        "target_date": t_date.strftime("%Y-%m-%d"),
        "target_date_display": date_lbl,
        "baseline_days": base_days,
        "threshold_pct": thr_pct,
        "kpi": {
            "checked": high_cnt + low_cnt + zero_cnt + normal_cnt,
            "anomalies_total": high_cnt + low_cnt + zero_cnt,
            "high_count": high_cnt,
            "low_count": low_cnt,
            "zero_count": zero_cnt,
            "normal_count": normal_cnt,
            "total_target_kwh": round(total_target_kwh, 1),
            "total_avg_kwh": round(total_avg_kwh, 1),
        },
        "rows": rows,
    }


def _require_cabinets_or_reports_access(user: User = Depends(get_current_user)) -> User:
    perms = user.role.permissions if user.role and user.role.permissions else {}
    if user.role and user.role.code == "admin":
        return user
    if perms.get("cabinets_view") or perms.get("reports_view"):
        return user
    raise HTTPException(status_code=403, detail="Недостаточно прав для просмотра графиков ШУНО")


@router.get("/reports/charts/{cabinet_id}")
def report_cabinet_charts(
    cabinet_id: int,
    dt_from: str,
    dt_to: str,
    db: Session = Depends(get_db),
    _: User = Depends(_require_cabinets_or_reports_access),
):
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab or not cab.meter_sid:
        return {"points": []}
    d1 = _parse_dt(dt_from)
    d2 = _parse_dt(dt_to, end_of_day=True)
    pts = mssql_client.fetch_electrical_history(cab.meter_sid, d1, d2)
    return {"cabinet_id": cab.id, "shuno_number": cab.shuno_number, "points": pts}


def _require_incidents_or_reports_access(user: User = Depends(get_current_user)) -> User:
    perms = user.role.permissions if user.role and user.role.permissions else {}
    if user.role and user.role.code == "admin":
        return user
    if perms.get("incidents_view") or perms.get("reports_view"):
        return user
    raise HTTPException(status_code=403, detail="Недостаточно прав для просмотра отчёта по нештатным ситуациям")


RULE_META: Dict[str, Dict[str, str]] = {
    "conn_lost": {"label": "Потеря связи", "color": "#f59e0b"},
    "current_high_on": {"label": "Превышение тока", "color": "#ef4444"},
    "current_low_on": {"label": "Отключён автомат", "color": "#dc2626"},
    "current_leak_off": {"label": "Нагрузка при ВЫКЛ", "color": "#9333ea"},
    "voltage_high": {"label": "Повышенное U", "color": "#f97316"},
    "voltage_low": {"label": "Пониженное U", "color": "#0284c7"},
    "off_lights": {"label": "Не горят свет.", "color": "#0ea5e9"},
    "door_open": {"label": "Открыта дверь", "color": "#64748b"},
}


@router.get("/reports/incidents/analytics")
def report_incidents_analytics(
    dt_from: str,
    dt_to: str,
    cabinet_id: Optional[int] = None,
    include_door: bool = False,
    min_duration_min: float = 5.0,
    db: Session = Depends(get_db),
    _: User = Depends(_require_incidents_or_reports_access),
):
    d1 = _parse_dt(dt_from)
    d2 = _parse_dt(dt_to, end_of_day=True)
    now = now_city()
    effective_end = min(d2, now)
    if effective_end < d1:
        effective_end = d1

    q = (
        db.query(Incident, Cabinet)
        .join(Cabinet, Cabinet.id == Incident.cabinet_id)
        .filter(Incident.opened_at.between(d1, d2))
    )
    if cabinet_id:
        q = q.filter(Incident.cabinet_id == cabinet_id)
    if not include_door:
        q = q.filter(Incident.rule_code != "door_open")

    raw_rows = q.order_by(Incident.opened_at.asc()).all()

    filtered_rows = []
    filtered_short_count = 0
    for inc, cab in raw_rows:
        if min_duration_min > 0 and inc.resolved_at is not None:
            dur_min = (inc.resolved_at - inc.opened_at).total_seconds() / 60.0
            if dur_min < min_duration_min:
                filtered_short_count += 1
                continue
        filtered_rows.append((inc, cab))

    rule_names_db = {r.code: r.name for r in db.query(AlertRule).all()}
    total_enabled_cabinets = db.query(Cabinet).filter(Cabinet.is_enabled == True).count()

    # Подготовка календаря дней периода
    end_day = min(d2.date(), now.date()) if d1.date() <= now.date() else d2.date()
    day_keys: List[str] = []
    cur_d = d1.date()
    while cur_d <= end_day:
        day_keys.append(cur_d.strftime("%Y-%m-%d"))
        cur_d += timedelta(days=1)
    if not day_keys:
        day_keys.append(d1.date().strftime("%Y-%m-%d"))

    daily_events: Dict[str, Dict[str, int]] = {dk: {} for dk in day_keys}
    daily_unique_all: Dict[str, Set[int]] = {dk: set() for dk in day_keys}
    daily_unique_rule: Dict[str, Dict[str, Set[int]]] = {dk: {} for dk in day_keys}
    daily_hours: Dict[str, Dict[str, float]] = {dk: {} for dk in day_keys}

    by_rule_acc: Dict[str, Dict[str, object]] = {}
    cab_acc: Dict[int, Dict[str, object]] = {}

    total_events = len(filtered_rows)
    resolved_count = 0
    active_count = 0
    auto_resolved_count = 0
    unique_cabs_all: Set[int] = set()
    total_downtime_sec = 0.0
    mttr_minutes_list: List[float] = []
    present_rules: Set[str] = set()

    for inc, cab in filtered_rows:
        rc = inc.rule_code or "custom"
        present_rules.add(rc)
        unique_cabs_all.add(cab.id)

        if inc.status == "resolved":
            resolved_count += 1
            if inc.auto_resolved:
                auto_resolved_count += 1
        else:
            active_count += 1

        if inc.resolved_at is not None:
            actual_min = max(0.0, (inc.resolved_at - inc.opened_at).total_seconds() / 60.0)
            mttr_minutes_list.append(actual_min)

        end_dt = inc.resolved_at if inc.resolved_at is not None else effective_end
        c_start = max(inc.opened_at, d1)
        c_end = min(end_dt, effective_end)
        dur_sec = max(0.0, (c_end - c_start).total_seconds())
        total_downtime_sec += dur_sec

        # День открытия — для счётчика событий и уникальных ШУНО
        open_dk = inc.opened_at.strftime("%Y-%m-%d")
        if open_dk in daily_events:
            daily_events[open_dk][rc] = daily_events[open_dk].get(rc, 0) + 1
            daily_unique_all[open_dk].add(cab.id)
            daily_unique_rule[open_dk].setdefault(rc, set()).add(cab.id)

        # Разнесение длительности простоя по календарным дням
        if dur_sec > 0:
            seg_start = c_start
            while seg_start < c_end:
                next_midnight = (seg_start + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                seg_end = min(c_end, next_midnight)
                dk = seg_start.strftime("%Y-%m-%d")
                if dk in daily_hours:
                    daily_hours[dk][rc] = daily_hours[dk].get(rc, 0.0) + (seg_end - seg_start).total_seconds() / 3600.0
                seg_start = seg_end

        # Агрегация по типу правила
        r_entry = by_rule_acc.setdefault(
            rc,
            {
                "count": 0,
                "active_count": 0,
                "cabs": set(),
                "downtime_sec": 0.0,
                "mttr_list": [],
            },
        )
        r_entry["count"] = int(r_entry["count"]) + 1
        if inc.status != "resolved":
            r_entry["active_count"] = int(r_entry["active_count"]) + 1
        r_entry["cabs"].add(cab.id)
        r_entry["downtime_sec"] = float(r_entry["downtime_sec"]) + dur_sec
        if inc.resolved_at is not None:
            r_entry["mttr_list"].append(max(0.0, (inc.resolved_at - inc.opened_at).total_seconds() / 60.0))

        # Агрегация по ШУНО (для ТОП-15)
        c_entry = cab_acc.setdefault(
            cab.id,
            {
                "cabinet_id": cab.id,
                "shuno_number": cab.shuno_number,
                "object_name": cab.object_name or "",
                "address": cab.address or "",
                "count": 0,
                "active_count": 0,
                "downtime_sec": 0.0,
                "rule_counts": {},
            },
        )
        c_entry["count"] = int(c_entry["count"]) + 1
        if inc.status != "resolved":
            c_entry["active_count"] = int(c_entry["active_count"]) + 1
        c_entry["downtime_sec"] = float(c_entry["downtime_sec"]) + dur_sec
        rc_map: Dict[str, int] = c_entry["rule_counts"]
        rc_map[rc] = rc_map.get(rc, 0) + 1

    # Формирование серий по дням
    ordered_rules = sorted(
        present_rules,
        key=lambda code: -int(by_rule_acc[code]["count"]),
    )

    daily_series = []
    for dk in day_keys:
        dt_obj = datetime.strptime(dk, "%Y-%m-%d")
        ev_map = daily_events[dk]
        hr_map = daily_hours[dk]
        uq_rule_map = daily_unique_rule[dk]

        row_events: Dict[str, object] = {
            "date": dk,
            "label": dt_obj.strftime("%d.%m"),
            "total": sum(ev_map.values()),
        }
        row_unique: Dict[str, object] = {
            "date": dk,
            "label": dt_obj.strftime("%d.%m"),
            "total": len(daily_unique_all[dk]),
        }
        row_hours: Dict[str, object] = {
            "date": dk,
            "label": dt_obj.strftime("%d.%m"),
            "total": round(sum(hr_map.values()), 1),
        }
        for rc in ordered_rules:
            row_events[rc] = ev_map.get(rc, 0)
            row_unique[rc] = len(uq_rule_map.get(rc, set()))
            row_hours[rc] = round(hr_map.get(rc, 0.0), 1)
        daily_series.append(
            {
                "date": dk,
                "label": dt_obj.strftime("%d.%m"),
                "events": row_events,
                "unique": row_unique,
                "hours": row_hours,
            }
        )

    # Структура по типам аварий
    by_rule_list = []
    for rc in ordered_rules:
        e = by_rule_acc[rc]
        cnt = int(e["count"])
        m_list: List[float] = e["mttr_list"]
        meta = RULE_META.get(rc, {"label": rule_names_db.get(rc, rc), "color": "#475569"})
        by_rule_list.append(
            {
                "rule_code": rc,
                "label": meta["label"],
                "full_name": rule_names_db.get(rc, meta["label"]),
                "color": meta["color"],
                "count": cnt,
                "share_pct": round((cnt / total_events) * 100.0, 1) if total_events > 0 else 0.0,
                "unique_cabinets": len(e["cabs"]),
                "active_count": int(e["active_count"]),
                "downtime_hours": round(float(e["downtime_sec"]) / 3600.0, 1),
                "mttr_minutes": round(sum(m_list) / len(m_list), 1) if m_list else None,
            }
        )

    # ТОП-15 проблемных ШУНО
    top_cabinets = []
    for item in sorted(
        cab_acc.values(),
        key=lambda x: (-int(x["count"]), -float(x["downtime_sec"])),
    )[:15]:
        rc_map = item["rule_counts"]
        top_rc = max(rc_map.items(), key=lambda kv: kv[1])[0] if rc_map else ""
        top_meta = RULE_META.get(top_rc, {"label": rule_names_db.get(top_rc, top_rc), "color": "#475569"})
        top_cabinets.append(
            {
                "cabinet_id": item["cabinet_id"],
                "shuno_number": item["shuno_number"],
                "label": f"№{item['shuno_number']}",
                "object_name": item["object_name"],
                "address": item["address"],
                "count": int(item["count"]),
                "active_count": int(item["active_count"]),
                "downtime_hours": round(float(item["downtime_sec"]) / 3600.0, 1),
                "top_rule_code": top_rc,
                "top_rule_label": top_meta["label"],
                "top_rule_color": top_meta["color"],
            }
        )

    return {
        "kpi": {
            "total_events": total_events,
            "resolved_count": resolved_count,
            "active_count": active_count,
            "auto_resolved_count": auto_resolved_count,
            "unique_cabinets": len(unique_cabs_all),
            "total_enabled_cabinets": total_enabled_cabinets,
            "total_downtime_hours": round(total_downtime_sec / 3600.0, 1),
            "avg_mttr_minutes": round(sum(mttr_minutes_list) / len(mttr_minutes_list), 1) if mttr_minutes_list else None,
            "filtered_short_count": filtered_short_count,
        },
        "rule_series_meta": [
            {
                "code": rc,
                "label": RULE_META.get(rc, {"label": rule_names_db.get(rc, rc)})["label"],
                "color": RULE_META.get(rc, {"color": "#475569"})["color"],
            }
            for rc in ordered_rules
        ],
        "daily_events": [d["events"] for d in daily_series],
        "daily_unique": [d["unique"] for d in daily_series],
        "daily_hours": [d["hours"] for d in daily_series],
        "by_rule": by_rule_list,
        "top_cabinets": top_cabinets,
    }


@router.get("/reports/incidents")
def report_incidents(
    dt_from: str,
    dt_to: str,
    cabinet_id: Optional[int] = None,
    include_door: Optional[bool] = None,
    min_duration_min: Optional[float] = None,
    export: Optional[str] = None,
    db: Session = Depends(get_db),
    _: User = Depends(_require_incidents_or_reports_access),
):
    d1 = _parse_dt(dt_from)
    d2 = _parse_dt(dt_to, end_of_day=True)
    q = (
        db.query(Incident, Cabinet)
        .join(Cabinet, Cabinet.id == Incident.cabinet_id)
        .filter(Incident.opened_at.between(d1, d2))
    )
    if cabinet_id:
        q = q.filter(Incident.cabinet_id == cabinet_id)
    if include_door is False:
        q = q.filter(Incident.rule_code != "door_open")
    rows = q.order_by(Incident.opened_at.desc()).limit(2500).all()

    if min_duration_min is not None and min_duration_min > 0:
        rows = [
            (inc, cab)
            for inc, cab in rows
            if inc.resolved_at is None
            or ((inc.resolved_at - inc.opened_at).total_seconds() / 60.0) >= min_duration_min
        ]
    rows = rows[:2000]

    items = [
        {
            "id": inc.id,
            "cabinet_id": cab.id,
            "shuno_number": cab.shuno_number,
            "address": cab.address,
            "title": inc.title,
            "details": inc.details,
            "status": inc.status,
            "opened_at": inc.opened_at.strftime("%Y-%m-%d %H:%M:%S"),
            "resolved_at": inc.resolved_at.strftime("%Y-%m-%d %H:%M:%S") if inc.resolved_at else "—",
        }
        for inc, cab in rows
    ]

    title = f"Отчёт по нештатным ситуациям ({dt_from} — {dt_to})"
    if export == "xlsx":
        matrix = [[x["shuno_number"], x["address"], x["title"], x["details"], x["status"], x["opened_at"], x["resolved_at"]] for x in items]
        data = build_generic_excel(
            title,
            ["ШУНО №", "Адрес", "Событие", "Детали", "Статус", "Начало", "Закрытие"],
            [12, 34, 34, 38, 16, 22, 22],
            matrix,
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="incidents_report.xlsx"'},
        )
    if export == "pdf":
        matrix = [[str(x["shuno_number"]), x["address"], x["title"], x["details"], x["opened_at"], x["resolved_at"]] for x in items]
        data = build_generic_pdf(
            title,
            [("ШУНО", 18), ("Адрес", 62), ("Событие", 62), ("Детали", 58), ("Начало", 36), ("Закрытие", 36)],
            matrix,
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="incidents_report.pdf"'},
        )
    return {"rows": items}


@router.get("/reports/audit")
def report_audit(
    dt_from: str,
    dt_to: str,
    export: Optional[str] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("audit_view")),
):
    d1 = _parse_dt(dt_from)
    d2 = _parse_dt(dt_to, end_of_day=True)
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.created_at.between(d1, d2))
        .order_by(AuditLog.created_at.desc())
        .limit(2000)
        .all()
    )
    items = [
        {
            "id": r.id,
            "time": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "user_email": r.user_email,
            "ip_address": r.ip_address,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
        }
        for r in rows
    ]

    title = f"Журнал действий пользователей ({dt_from} — {dt_to})"
    if export == "xlsx":
        matrix = [[x["time"], x["user_email"], x["ip_address"], x["action"], x["entity_type"], x["entity_id"]] for x in items]
        data = build_generic_excel(
            title,
            ["Время", "Пользователь", "IP-адрес", "Действие", "Объект", "ID"],
            [22, 28, 18, 52, 16, 14],
            matrix,
        )
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="audit_report.xlsx"'},
        )
    if export == "pdf":
        matrix = [[x["time"], x["user_email"], x["ip_address"], x["action"], f"{x['entity_type']}:{x['entity_id']}"] for x in items]
        data = build_generic_pdf(
            title,
            [("Время", 38), ("Пользователь", 52), ("IP", 32), ("Действие", 112), ("Объект", 36)],
            matrix,
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="audit_report.pdf"'},
        )
    return {"rows": items}


# --- Датчики видимости (администрирование + открытый интеграционный API по ключу) ---


@router.get("/sensors/visibility")
def list_visibility_sensors(
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("cabinets_view")),
):
    rows = db.query(VisibilitySensor).order_by(VisibilitySensor.id).all()
    perms = actor.role.permissions or {}
    show_key = actor.role.code == "admin" or bool(perms.get("sensors_manage"))
    return [
        {
            "id": s.id,
            "code": s.code,
            "name": s.name,
            "location_desc": s.location_desc,
            "lat": s.lat,
            "lon": s.lon,
            "visibility_km": s.visibility_km,
            "threshold_km": s.threshold_km,
            "temperature_c": s.temperature_c,
            "humidity_pct": s.humidity_pct,
            "status": s.status,
            "api_key": s.api_key if show_key else None,
            "is_active": s.is_active,
            "updated_at": s.updated_at.strftime("%Y-%m-%d %H:%M:%S") if s.updated_at else None,
        }
        for s in rows
    ]


@router.post("/sensors/visibility")
def create_visibility_sensor(
    payload: VisibilitySensorUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("sensors_manage")),
):
    s = VisibilitySensor(**payload.model_dump(), api_key=secrets.token_hex(16), status="standby")
    db.add(s)
    db.commit()
    db.refresh(s)
    return {"id": s.id, "api_key": s.api_key}


@router.put("/sensors/visibility/{sensor_id}")
def update_visibility_sensor(
    sensor_id: int,
    payload: VisibilitySensorUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("sensors_manage")),
):
    s = db.query(VisibilitySensor).filter(VisibilitySensor.id == sensor_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Датчик не найден")
    for k, v in payload.model_dump().items():
        setattr(s, k, v)
    db.commit()
    return {"ok": True}


@router.post("/integrations/visibility")
def push_visibility_reading(
    payload: VisibilityPushPayload,
    x_api_key: str = Header(..., alias="X-API-Key"),
    db: Session = Depends(get_db),
):
    """Интеграционный эндпоинт приёма показаний от реальных датчиков видимости / метеостанций."""
    sensor = (
        db.query(VisibilitySensor)
        .filter(VisibilitySensor.code == payload.sensor_code, VisibilitySensor.is_active == True)
        .first()
    )
    if not sensor or not secrets.compare_digest(sensor.api_key or "", x_api_key or ""):
        raise HTTPException(status_code=401, detail="Неверный код датчика или X-API-Key")

    now = now_city()
    sensor.visibility_km = round(payload.visibility_km, 2)
    sensor.temperature_c = payload.temperature_c
    sensor.humidity_pct = payload.humidity_pct
    sensor.status = "online"
    sensor.updated_at = now

    db.add(
        VisibilityReading(
            sensor_id=sensor.id,
            visibility_km=sensor.visibility_km,
            temperature_c=payload.temperature_c,
            humidity_pct=payload.humidity_pct,
            recorded_at=now,
        )
    )
    db.commit()
    return {"ok": True, "sensor": sensor.code, "visibility_km": sensor.visibility_km}


# --- Системные настройки и ручной запуск синхронизации ---


@router.get("/settings")
def get_system_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    rows = (
        db.query(SystemSetting)
        .filter(SystemSetting.key != "telegram_bot_token")
        .order_by(SystemSetting.key)
        .all()
    )
    return [{"key": r.key, "value": r.value, "description": r.description} for r in rows]


class TelegramConfigUpdateRequest(BaseModel):
    bot_token: Optional[str] = None
    clear_token: bool = False
    group_chat_id: Optional[str] = None


@router.get("/settings/telegram")
def get_telegram_config(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings_manage")),
):
    st = telegram_service.get_status()
    grp = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
    st["group_chat_id"] = (grp.value if grp else "") or ""
    return st


@router.post("/settings/telegram")
async def update_telegram_config(
    payload: TelegramConfigUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings_manage")),
):
    token_changed = False
    if payload.clear_token:
        row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_bot_token").first()
        if row:
            row.value = ""
            row.updated_at = now_city()
        else:
            db.add(SystemSetting(key="telegram_bot_token", value="", updated_at=now_city()))
        token_changed = True
    elif payload.bot_token is not None and payload.bot_token.strip():
        clean_tok = payload.bot_token.strip()
        row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_bot_token").first()
        if row:
            row.value = clean_tok
            row.updated_at = now_city()
        else:
            db.add(SystemSetting(key="telegram_bot_token", value=clean_tok, updated_at=now_city()))
        token_changed = True

    if payload.group_chat_id is not None:
        clean_grp = payload.group_chat_id.strip()
        row = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
        if row:
            row.value = clean_grp
            row.updated_at = now_city()
        else:
            db.add(SystemSetting(key="telegram_group_chat_id", value=clean_grp, updated_at=now_city()))

    write_audit(
        db,
        "Обновлены настройки Telegram-бота и группы",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="settings",
        details={
            "token_updated": token_changed,
            "clear_token": payload.clear_token,
            "group_chat_id": payload.group_chat_id if payload.group_chat_id is not None else "(без изменений)",
        },
    )
    db.commit()

    if token_changed or not telegram_service.get_status()["running"]:
        st = await telegram_service.restart()
    else:
        st = telegram_service.get_status()
    grp = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
    st["group_chat_id"] = (grp.value if grp else "") or ""
    return st


@router.post("/settings/telegram/test")
async def test_telegram_delivery(
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings_manage")),
):
    grp = db.query(SystemSetting).filter(SystemSetting.key == "telegram_group_chat_id").first()
    chat_ids = telegram_service._parse_group_chat_ids(grp.value if grp else "")
    if not chat_ids and actor.telegram_id:
        chat_ids = [int(actor.telegram_id)]
    if not chat_ids:
        return {
            "ok": False,
            "sent_to": [],
            "errors": ["Не указан ID Telegram-группы (и не привязан ваш личный Telegram ID)."],
        }
    return await telegram_service.send_test_message(chat_ids)


@router.put("/settings")
def update_system_settings(
    payload: SettingsUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings_manage")),
):
    editable = {
        "email_enabled",
        "telegram_enabled",
        "custom_schedules_enabled",
        "manual_fallback_enabled",
        "mcc_watchdog_enabled",
        "mcc_preventive_restart_enabled",
    }
    for k, v in payload.settings.items():
        if k not in editable:
            continue
        row = db.query(SystemSetting).filter(SystemSetting.key == k).first()
        if row:
            row.value = str(v).lower()
            row.updated_at = now_city()
        else:
            db.add(SystemSetting(key=k, value=str(v).lower(), updated_at=now_city()))
    write_audit(
        db,
        "Изменены системные настройки и тумблеры режимов",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="settings",
        details=payload.settings,
    )
    db.commit()
    return {"ok": True}


@router.get("/settings/mcc-services")
async def get_mcc_services_info(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings_manage")),
):
    st = await mcc_watchdog.get_status()
    cfg = {r.key: r.value for r in db.query(SystemSetting).filter(
        SystemSetting.key.in_(["mcc_last_restart_at", "mcc_last_restart_reason"])
    ).all()}
    st["last_restart_at"] = cfg.get("mcc_last_restart_at", "")
    st["last_restart_reason"] = cfg.get("mcc_last_restart_reason", "")
    return st


@router.post("/settings/mcc-services/restart")
async def restart_mcc_services_manual(
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings_manage")),
):
    if mcc_watchdog.is_restarting:
        raise HTTPException(status_code=409, detail="Перезапуск служб MCC Energy 6 уже выполняется")

    res = await mcc_watchdog.restart_all(clean_old_logs=True)
    now_str = now_city().strftime("%Y-%m-%d %H:%M:%S")
    reason_str = f"Ручной перезапуск ({actor.email})"
    for k, val in [("mcc_last_restart_at", now_str), ("mcc_last_restart_reason", reason_str)]:
        row = db.query(SystemSetting).filter(SystemSetting.key == k).first()
        if row:
            row.value = val
            row.updated_at = now_city()
        else:
            db.add(SystemSetting(key=k, value=val, updated_at=now_city()))

    write_audit(
        db,
        "Выполнен каскадный перезапуск служб MCC Energy 6 (OlympSMService, OlympISService/iss.exe, OlympWAService)",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="mcc_services",
        details={
            "elapsed_sec": res.get("elapsed_sec"),
            "port_1280_ready": res.get("port_1280_ready"),
            "port_1081_ready": res.get("port_1081_ready"),
            "cleanup": res.get("cleanup"),
        },
    )
    db.commit()
    res["last_restart_at"] = now_str
    res["last_restart_reason"] = reason_str
    return res


@router.post("/settings/sync-now")
async def force_sync_now(
    _: User = Depends(require_permission("settings_manage")),
):
    await sync_worker.run_cycle()
    return {"ok": True}
