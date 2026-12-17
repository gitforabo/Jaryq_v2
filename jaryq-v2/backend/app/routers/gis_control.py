import json
import re
from datetime import datetime, timedelta, date
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import (
    AlertRule,
    Cabinet,
    CabinetMaintenanceLog,
    CabinetGroup,
    CabinetGroupItem,
    FeederLine,
    Schedule,
    CommandLog,
    Incident,
    VisibilitySensor,
    SystemSetting,
    User,
)
from app.security import get_current_user, require_permission, write_audit
from app.control_service import control_service
from app.sync_worker import (
    OFF_LIGHTS_WINDOW_END_MIN,
    OFF_LIGHTS_WINDOW_START_MIN,
    compute_off_lights_estimate,
    compute_twilight_times,
    sync_worker,
)
from app.mssql_client import mssql_client
from app.report_builder import build_generic_excel, build_generic_pdf
from app.utils import now_city, parse_dt_optional

router = APIRouter(prefix="/api", tags=["gis & control"])


class CabinetUpsert(BaseModel):
    shuno_number: int
    object_name: str = ""
    address: str = ""
    lat: float
    lon: float
    light_count: int = 0
    rated_power: float = 0.0
    is_enabled: bool = True
    meter_sid: Optional[int] = None
    rcu_sid: Optional[int] = None
    switch_one_sid: Optional[int] = None
    switch_two_sid: Optional[int] = None
    active_circuit: int = 1  # 1=Цепь 1, 2=Цепь 2, 3=Обе цепи (1 и 2)
    photorelay_mode: bool = False
    ph1_active: bool = True
    ph2_active: bool = True
    ph3_active: bool = True
    ph1_amp: float = 0.0
    ph2_amp: float = 0.0
    ph3_amp: float = 0.0
    dimm_active: bool = False
    schedule_mode: str = "mcc_default"
    custom_schedule_id: Optional[int] = None


class FeederUpsert(BaseModel):
    cabinet_id: int
    name: str = "Фидер 1"
    circuit: int = 1
    color: str = "#f59e0b"
    coordinates: List[List[float]]


class GroupUpsert(BaseModel):
    name: str
    description: str = ""
    color: str = "#0ea5e9"
    schedule_id: Optional[int] = None
    cabinet_ids: List[int] = []


class ScheduleUpsert(BaseModel):
    name: str
    mode: str = "twilight"
    on_time_str: str = "18:30"
    off_time_str: str = "07:30"
    on_offset_min: int = 0
    off_offset_min: int = 0
    circuit_mask: int = 1
    is_active: bool = True


class SwitchCommandRequest(BaseModel):
    cabinet_ids: List[int]
    circuits: List[int] = [0]  # 0=Активная цепь по паспорту, 1=Цепь 1, 2=Цепь 2
    action: str  # ON | OFF


class CabinetNotesRequest(BaseModel):
    notes: str = ""


class MaintenanceLogCreateRequest(BaseModel):
    parts: List[str]
    comment: str = ""
    performed_at: Optional[str] = None
    cabinet_id: Optional[int] = None


class MaintenancePartCreateRequest(BaseModel):
    label: str


MAINTENANCE_PARTS = {
    "rsu": "RSU",
    "terminal": "Инженерный терминал",
    "contactor": "Пускатель",
    "photorelay": "Фотореле",
    "meter": "Счётчик",
    "breaker": "Автомат",
    "psu": "Блок питания",
    "antenna": "Антенна",
    "sim": "Сим-карта",
}


def _get_maintenance_parts_map(db: Session) -> dict[str, str]:
    merged = dict(MAINTENANCE_PARTS)
    setting = db.query(SystemSetting).filter(SystemSetting.key == "maintenance_parts_catalog").first()
    if setting and setting.value:
        try:
            items = json.loads(setting.value)
            if isinstance(items, list):
                for it in items:
                    if isinstance(it, dict) and it.get("code") and it.get("label"):
                        merged[str(it["code"])] = str(it["label"]).strip()
        except Exception:
            pass
    return merged


def _save_custom_maintenance_parts(db: Session, custom_items: list[dict[str, str]]):
    val = json.dumps(custom_items, ensure_ascii=False)
    row = db.query(SystemSetting).filter(SystemSetting.key == "maintenance_parts_catalog").first()
    if row:
        row.value = val
        row.updated_at = now_city()
    else:
        db.add(
            SystemSetting(
                key="maintenance_parts_catalog",
                value=val,
                description="Дополнительные позиции деталей для журнала обслуживания ШУНО",
                updated_at=now_city(),
            )
        )


def _parse_maint_dt(raw: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    return parse_dt_optional(raw, end_of_day=end_of_day)


TOOLBAR_DEDICATED_RULE_CODES = {"conn_lost", "door_open", "current_low_on", "off_lights"}


def is_cabinet_manual(c: Cabinet) -> bool:
    if c.photorelay_mode:
        return False
    ac = c.active_circuit or 1
    if ac == 2:
        return bool(c.switch_two_sid) and c.ctl_mode2 == 0
    if ac == 3:
        return (bool(c.switch_one_sid) and c.ctl_mode1 == 0) or (bool(c.switch_two_sid) and c.ctl_mode2 == 0)
    return bool(c.switch_one_sid) and c.ctl_mode1 == 0


def _serialize_cabinet(
    c: Cabinet,
    incident_codes: Optional[List[str]] = None,
    group_ids: Optional[List[int]] = None,
    incident_codes_24h: Optional[List[str]] = None,
) -> dict:
    codes = incident_codes or []
    codes_24h = incident_codes_24h or []
    other_codes = [rc for rc in codes if rc not in TOOLBAR_DEDICATED_RULE_CODES]
    return {
        "id": c.id,
        "shuno_number": c.shuno_number,
        "object_name": c.object_name,
        "address": c.address,
        "lat": c.lat,
        "lon": c.lon,
        "light_count": c.light_count,
        "rated_power": c.rated_power,
        "is_enabled": c.is_enabled,
        "meter_sid": c.meter_sid,
        "rcu_sid": c.rcu_sid,
        "switch_one_sid": c.switch_one_sid,
        "switch_two_sid": c.switch_two_sid,
        "switch_one_param_id": c.switch_one_param_id,
        "switch_two_param_id": c.switch_two_param_id,
        "active_circuit": c.active_circuit or 1,
        "photorelay_mode": bool(c.photorelay_mode),
        "is_photorelay": bool(c.photorelay_mode),
        "is_manual": is_cabinet_manual(c),
        "ph1_active": c.ph1_active,
        "ph2_active": c.ph2_active,
        "ph3_active": c.ph3_active,
        "ph1_amp": c.ph1_amp,
        "ph2_amp": c.ph2_amp,
        "ph3_amp": c.ph3_amp,
        "dimm_active": c.dimm_active,
        "schedule_mode": c.schedule_mode,
        "custom_schedule_id": c.custom_schedule_id,
        "power1": c.power1,
        "power2": c.power2,
        "current1": c.current1,
        "current2": c.current2,
        "ctl_mode1": c.ctl_mode1 if c.ctl_mode1 is not None else 2,
        "ctl_mode2": c.ctl_mode2 if c.ctl_mode2 is not None else 0,
        "state": c.state,
        "online_status": c.online_status,
        "door_open": c.door_open,
        "meter_read": c.meter_read,
        "pwr_ap": c.pwr_ap,
        "pwr_pp": c.pwr_pp,
        "u1": c.u1,
        "u2": c.u2,
        "u3": c.u3,
        "i1": c.i1,
        "i2": c.i2,
        "i3": c.i3,
        "off_lights": c.off_lights,
        "mcc_on_time": c.mcc_on_time.strftime("%Y-%m-%d %H:%M:%S") if c.mcc_on_time else None,
        "mcc_off_time": c.mcc_off_time.strftime("%Y-%m-%d %H:%M:%S") if c.mcc_off_time else None,
        "telemetry_at": c.telemetry_at.strftime("%Y-%m-%d %H:%M:%S") if c.telemetry_at else None,
        "state_updated_at": c.state_updated_at.strftime("%Y-%m-%d %H:%M:%S") if c.state_updated_at else None,
        "notes": c.notes or "",
        "sim_iccid": c.sim_iccid or "",
        "sim_operator": c.sim_operator or "",
        "sim_active_at": c.sim_active_at.strftime("%d.%m.%Y %H:%M") if c.sim_active_at else None,
        "sim_phone": c.sim_phone or "",
        "active_incidents": len(codes),
        "incident_codes": codes,
        "active_incidents_24h": len(codes_24h),
        "incident_codes_24h": codes_24h,
        "other_alarm_count": len(other_codes),
        "group_ids": group_ids or [],
    }


@router.get("/dashboard/summary")
def dashboard_summary(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    cabs = db.query(Cabinet).all()
    on_cnt = sum(1 for c in cabs if c.state == "on" and c.online_status == "online")
    off_cnt = sum(1 for c in cabs if c.state == "off" and c.online_status == "online")
    lost_cnt = sum(1 for c in cabs if c.online_status == "lost")
    manual_cnt = sum(1 for c in cabs if is_cabinet_manual(c))
    photorelay_cnt = sum(1 for c in cabs if c.photorelay_mode)
    door_cnt = sum(1 for c in cabs if c.door_open)
    off_lights_sum = sum(c.off_lights for c in cabs)
    total_lights = sum(c.light_count or 0 for c in cabs)

    cutoff_24h = now_city() - timedelta(hours=24)
    open_inc_rows = (
        db.query(Incident.cabinet_id, Incident.rule_code, Incident.opened_at)
        .filter(Incident.status.in_(["active", "acknowledged"]))
        .all()
    )
    inc_by_rule: dict[str, int] = {}
    breaker_cabs: set[int] = set()
    off_lights_cabs: set[int] = set()
    other_alarm_cabs: set[int] = set()
    active_incidents_24h = 0
    for cab_id, rcode, opened_at in open_inc_rows:
        inc_by_rule[rcode] = inc_by_rule.get(rcode, 0) + 1
        if opened_at and opened_at >= cutoff_24h:
            active_incidents_24h += 1
        if rcode == "current_low_on":
            breaker_cabs.add(cab_id)
        elif rcode == "off_lights":
            off_lights_cabs.add(cab_id)
        elif rcode not in TOOLBAR_DEDICATED_RULE_CODES:
            other_alarm_cabs.add(cab_id)

    active_incidents_total = sum(inc_by_rule.values())

    cfg = {s.key: s.value for s in db.query(SystemSetting).all()}
    sensors = db.query(VisibilitySensor).filter(VisibilitySensor.is_active == True).order_by(VisibilitySensor.id).all()
    dusk_hm, dawn_hm = compute_twilight_times()

    return {
        "total_cabinets": len(cabs),
        "on_count": on_cnt,
        "off_count": off_cnt,
        "lost_count": lost_cnt,
        "manual_count": manual_cnt,
        "photorelay_count": photorelay_cnt,
        "door_open_count": door_cnt,
        "breaker_off_count": len(breaker_cabs),
        "off_lights_cab_count": len(off_lights_cabs),
        "other_alarm_count": len(other_alarm_cabs),
        "total_lights": total_lights,
        "estimated_off_lights": off_lights_sum,
        "active_incidents_total": active_incidents_total,
        "active_incidents_24h": active_incidents_24h,
        "incidents_by_type": inc_by_rule,
        "yesterday_kwh": float(cfg.get("yesterday_kwh", "0") or 0),
        "mcc_on_time": cfg.get("mcc_on_time", ""),
        "mcc_off_time": cfg.get("mcc_off_time", ""),
        "twilight_on": dusk_hm,
        "twilight_off": dawn_hm,
        "manual_fallback_enabled": cfg.get("manual_fallback_enabled", "false").lower() == "true",
        "last_sync_at": cfg.get("last_sync_at", ""),
        "last_sync_error": cfg.get("last_sync_error", ""),
        "visibility_sensors": [
            {
                "id": s.id,
                "code": s.code,
                "name": s.name,
                "location_desc": s.location_desc,
                "visibility_km": s.visibility_km,
                "threshold_km": s.threshold_km,
                "temperature_c": s.temperature_c,
                "humidity_pct": s.humidity_pct,
                "status": s.status,
                "updated_at": s.updated_at.strftime("%Y-%m-%d %H:%M:%S") if s.updated_at else None,
            }
            for s in sensors
        ],
    }


@router.get("/cabinets")
def list_cabinets(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    cabs = db.query(Cabinet).order_by(Cabinet.shuno_number).all()
    cutoff_24h = now_city() - timedelta(hours=24)
    open_inc_rows = (
        db.query(Incident.cabinet_id, Incident.rule_code, Incident.opened_at)
        .filter(Incident.status.in_(["active", "acknowledged"]))
        .all()
    )
    inc_codes_map: dict[int, list[str]] = {}
    inc_codes_24h_map: dict[int, list[str]] = {}
    for cab_id, rcode, opened_at in open_inc_rows:
        lst = inc_codes_map.setdefault(cab_id, [])
        if rcode not in lst:
            lst.append(rcode)
        if opened_at and opened_at >= cutoff_24h:
            lst24 = inc_codes_24h_map.setdefault(cab_id, [])
            if rcode not in lst24:
                lst24.append(rcode)

    grp_items = db.query(CabinetGroupItem).all()
    grp_map: dict[int, list[int]] = {}
    for gi in grp_items:
        grp_map.setdefault(gi.cabinet_id, []).append(gi.group_id)

    return [
        _serialize_cabinet(
            c,
            inc_codes_map.get(c.id, []),
            grp_map.get(c.id, []),
            inc_codes_24h_map.get(c.id, []),
        )
        for c in cabs
    ]


class CalibrateAmpItem(BaseModel):
    cabinet_id: int
    ph1_amp: float
    ph2_amp: float
    ph3_amp: float


class CalibrateAmpApplyRequest(BaseModel):
    items: List[CalibrateAmpItem]
    target_date: Optional[str] = None


def _resolve_calibration_window(target_date_str: Optional[str] = None) -> tuple[date, datetime, datetime, datetime]:
    now = now_city()
    if target_date_str:
        try:
            d = datetime.strptime(target_date_str.strip()[:10], "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Неверный формат даты (ожидается YYYY-MM-DD)")
    else:
        today = now.date()
        on_today = None
        try:
            on_today = mssql_client.fetch_mcc_on_time_for_date(today)
        except Exception:
            on_today = None
        if not on_today:
            dusk_hm, _ = compute_twilight_times(today)
            on_today = datetime.strptime(f"{today.strftime('%Y-%m-%d')} {dusk_hm}", "%Y-%m-%d %H:%M")
        # Если сегодняшнее вечернее окно 100% мощности ещё не наступило — берём вчерашний вечер
        d = today if now >= (on_today + timedelta(minutes=60)) else (today - timedelta(days=1))

    on_dt = None
    try:
        on_dt = mssql_client.fetch_mcc_on_time_for_date(d)
    except Exception:
        on_dt = None
    if not on_dt:
        dusk_hm, _ = compute_twilight_times(d)
        on_dt = datetime.strptime(f"{d.strftime('%Y-%m-%d')} {dusk_hm}", "%Y-%m-%d %H:%M")

    win_start = on_dt + timedelta(minutes=OFF_LIGHTS_WINDOW_START_MIN)
    win_end = on_dt + timedelta(minutes=OFF_LIGHTS_WINDOW_END_MIN)
    return d, on_dt, win_start, win_end


@router.get("/cabinets/calibrate-amps/preview")
def preview_calibrate_amps(
    target_date: Optional[str] = None,
    cabinet_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_edit")),
):
    d, on_dt, win_start, win_end = _resolve_calibration_window(target_date)
    q = db.query(Cabinet).order_by(Cabinet.shuno_number)
    if cabinet_id is not None:
        q = q.filter(Cabinet.id == cabinet_id)
    cabs = q.all()

    meter_sids = [c.meter_sid for c in cabs if c.meter_sid]
    try:
        baselines = mssql_client.fetch_evening_baseline_currents(win_start, win_end, meter_sids=meter_sids)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ошибка чтения архива MS SQL ENERGY: {exc}")

    breaker_cab_ids = {
        r[0]
        for r in db.query(Incident.cabinet_id)
        .filter(
            Incident.rule_code == "current_low_on",
            Incident.status.in_(["active", "acknowledged"]),
        )
        .all()
    }

    rows = []
    for c in cabs:
        if not c.meter_sid or c.meter_sid not in baselines:
            continue
        b = baselines[c.meter_sid]
        old_sum = round((c.ph1_amp or 0.0) + (c.ph2_amp or 0.0) + (c.ph3_amp or 0.0), 1)
        new_sum = round(b["i1"] + b["i2"] + b["i3"], 1)
        has_breaker = c.id in breaker_cab_ids

        ph_diff_max = max(
            abs((c.ph1_amp or 0.0) - b["i1"]),
            abs((c.ph2_amp or 0.0) - b["i2"]),
            abs((c.ph3_amp or 0.0) - b["i3"]),
        )
        diff_pct = round(((new_sum - old_sum) / old_sum) * 100.0, 1) if old_sum > 0.1 else 100.0

        if old_sum <= 0.1:
            category = "zero"
        elif abs(diff_pct) <= 12.0 and ph_diff_max >= 2.0:
            category = "swapped"
        elif abs(diff_pct) > 15.0 or ph_diff_max >= 2.5:
            category = "outdated"
        else:
            category = "ok"

        rows.append(
            {
                "cabinet_id": c.id,
                "shuno_number": c.shuno_number,
                "object_name": c.object_name,
                "address": c.address,
                "light_count": c.light_count,
                "rated_power": c.rated_power,
                "old_ph1_amp": round(c.ph1_amp or 0.0, 1),
                "old_ph2_amp": round(c.ph2_amp or 0.0, 1),
                "old_ph3_amp": round(c.ph3_amp or 0.0, 1),
                "old_sum": old_sum,
                "new_ph1_amp": b["i1"],
                "new_ph2_amp": b["i2"],
                "new_ph3_amp": b["i3"],
                "new_sum": new_sum,
                "diff_pct": diff_pct,
                "samples": b["samples"],
                "has_breaker_alarm": has_breaker,
                "category": category,
            }
        )

    return {
        "target_date": d.strftime("%Y-%m-%d"),
        "on_time": on_dt.strftime("%Y-%m-%d %H:%M"),
        "window_start": win_start.strftime("%Y-%m-%d %H:%M"),
        "window_end": win_end.strftime("%Y-%m-%d %H:%M"),
        "count": len(rows),
        "rows": rows,
    }


@router.post("/cabinets/calibrate-amps/apply")
def apply_calibrate_amps(
    payload: CalibrateAmpApplyRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("cabinets_edit")),
):
    if not payload.items:
        raise HTTPException(status_code=400, detail="Не выбрано ни одного ШУНО для калибровки")

    cab_map = {
        c.id: c
        for c in db.query(Cabinet).filter(Cabinet.id.in_([it.cabinet_id for it in payload.items])).all()
    }
    now = now_city()
    updated_nums: List[int] = []
    resolved_inc = 0

    for it in payload.items:
        c = cab_map.get(it.cabinet_id)
        if not c:
            continue
        c.ph1_amp = round(max(0.0, float(it.ph1_amp)), 1)
        c.ph2_amp = round(max(0.0, float(it.ph2_amp)), 1)
        c.ph3_amp = round(max(0.0, float(it.ph3_amp)), 1)
        if c.ph1_amp >= 0.8:
            c.ph1_active = True
        if c.ph2_amp >= 0.8:
            c.ph2_active = True
        if c.ph3_amp >= 0.8:
            c.ph3_active = True

        # Сбрасываем старую оценку негорящих ламп и закрываем устаревший инцидент off_lights для откалиброванного ШУНО
        c.off_lights = 0
        sync_worker.reset_cabinet_streak(c.id)
        open_off = (
            db.query(Incident)
            .filter(
                Incident.cabinet_id == c.id,
                Incident.rule_code == "off_lights",
                Incident.status.in_(["active", "acknowledged"]),
            )
            .all()
        )
        for inc in open_off:
            inc.status = "resolved"
            inc.auto_resolved = True
            inc.resolved_at = now
            inc.updated_at = now
            resolved_inc += 1

        updated_nums.append(c.shuno_number)

    write_audit(
        db,
        f"Автокалибровка уставок токов ({len(updated_nums)} ШУНО, дата {payload.target_date or 'авто'})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet_calibration",
        entity_id=str(len(updated_nums)),
        details={"shuno_numbers": updated_nums[:50], "count": len(updated_nums)},
    )
    db.commit()
    return {"updated": len(updated_nums), "resolved_incidents": resolved_inc}


@router.get("/cabinets/{cabinet_id}")
def get_cabinet_detail(
    cabinet_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")
    incs = (
        db.query(Incident)
        .filter(Incident.cabinet_id == cabinet_id, Incident.status.in_(["active", "acknowledged"]))
        .order_by(Incident.opened_at.desc())
        .all()
    )
    cmds = (
        db.query(CommandLog)
        .filter(CommandLog.cabinet_id == cabinet_id)
        .order_by(CommandLog.created_at.desc())
        .limit(12)
        .all()
    )
    grp_ids = [
        g.group_id for g in db.query(CabinetGroupItem).filter(CabinetGroupItem.cabinet_id == cabinet_id).all()
    ]
    mlogs = (
        db.query(CabinetMaintenanceLog)
        .filter(CabinetMaintenanceLog.cabinet_id == cabinet_id)
        .order_by(CabinetMaintenanceLog.performed_at.desc(), CabinetMaintenanceLog.id.desc())
        .limit(50)
        .all()
    )
    cutoff_24h = now_city() - timedelta(hours=24)
    cab_codes = list(dict.fromkeys(i.rule_code for i in incs))
    cab_codes_24h = list(dict.fromkeys(i.rule_code for i in incs if i.opened_at and i.opened_at >= cutoff_24h))
    data = _serialize_cabinet(cab, cab_codes, grp_ids, cab_codes_24h)

    alarm_u_phases: list[str] = []
    alarm_i_phases: list[str] = []
    if cab.online_status == "online":
        u_by_phase = {"Ф1": cab.u1, "Ф2": cab.u2, "Ф3": cab.u3}
        for i in incs:
            matched_phases = [p for p in ("Ф1", "Ф2", "Ф3") if p in (i.details or "") or i.phase == p]
            if i.rule_code in ("voltage_high", "voltage_low"):
                for p in matched_phases:
                    if p not in alarm_u_phases:
                        alarm_u_phases.append(p)
            elif i.rule_code in ("current_high_on", "current_low_on", "current_leak_off"):
                for p in matched_phases:
                    if p not in alarm_i_phases:
                        alarm_i_phases.append(p)
                    if (
                        i.rule_code == "current_low_on"
                        and cab.state == "on"
                        and u_by_phase.get(p, 0) <= 5.0
                        and p not in alarm_u_phases
                    ):
                        alarm_u_phases.append(p)

    data["alarm_u_phases"] = alarm_u_phases
    data["alarm_i_phases"] = alarm_i_phases

    conn_rule = db.query(AlertRule).filter(AlertRule.code == "conn_lost").first()
    conn_timeout_min = float(conn_rule.threshold) if conn_rule and conn_rule.threshold else 90.0
    data["meter_stale"] = bool(
        cab.telemetry_at is None
        or ((now_city() - cab.telemetry_at).total_seconds() / 60.0) > conn_timeout_min
    )
    parts_map = _get_maintenance_parts_map(db)
    data["maintenance_logs"] = [
        {
            "id": ml.id,
            "parts": ml.parts or [],
            "part_labels": [parts_map.get(p, p) for p in (ml.parts or [])],
            "comment": ml.comment or "",
            "performed_at": ml.performed_at.strftime("%d.%m.%Y %H:%M") if ml.performed_at else "",
            "performed_at_iso": ml.performed_at.strftime("%Y-%m-%d %H:%M:%S") if ml.performed_at else "",
            "author_name": ml.author_name or "",
        }
        for ml in mlogs
    ]
    data["incidents"] = [
        {
            "id": i.id,
            "rule_code": i.rule_code,
            "title": i.title,
            "details": i.details,
            "severity": i.severity,
            "status": i.status,
            "opened_at": i.opened_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for i in incs
    ]
    data["recent_commands"] = [
        {
            "id": cm.id,
            "circuit": cm.circuit,
            "action": cm.action,
            "user_name": cm.user_name,
            "soap_status": cm.soap_status,
            "relay_confirmed": cm.relay_confirmed,
            "current_confirmed": cm.current_confirmed,
            "created_at": cm.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
        for cm in cmds
    ]
    return data


@router.post("/cabinets")
def create_cabinet(
    payload: CabinetUpsert,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("cabinets_edit")),
):
    sw_map = {}
    try:
        sw_map = mssql_client.fetch_switch_param_map()
    except Exception:
        pass
    cab = Cabinet(
        **payload.model_dump(),
        switch_one_param_id=sw_map.get(payload.switch_one_sid) if payload.switch_one_sid else None,
        switch_two_param_id=sw_map.get(payload.switch_two_sid) if payload.switch_two_sid else None,
    )
    db.add(cab)
    db.flush()
    write_audit(
        db,
        f"Добавлен ШУНО №{cab.shuno_number}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet",
        entity_id=str(cab.id),
    )
    db.commit()
    db.refresh(cab)
    return _serialize_cabinet(cab)


@router.put("/cabinets/{cabinet_id}")
def update_cabinet(
    cabinet_id: int,
    payload: CabinetUpsert,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("cabinets_edit")),
):
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")

    old_sw1, old_sw2 = cab.switch_one_sid, cab.switch_two_sid
    old_lat, old_lon = cab.lat, cab.lon
    for k, v in payload.model_dump().items():
        setattr(cab, k, v)

    if cab.switch_one_sid != old_sw1 or cab.switch_two_sid != old_sw2:
        try:
            sw_map = mssql_client.fetch_switch_param_map()
            cab.switch_one_param_id = sw_map.get(cab.switch_one_sid) if cab.switch_one_sid else None
            cab.switch_two_param_id = sw_map.get(cab.switch_two_sid) if cab.switch_two_sid else None
        except Exception:
            cab.switch_one_param_id = None
            cab.switch_two_param_id = None

    audit_details = {}
    if abs(cab.lat - old_lat) > 1e-6 or abs(cab.lon - old_lon) > 1e-6:
        audit_details["old_coords"] = [old_lat, old_lon]
        audit_details["new_coords"] = [cab.lat, cab.lon]

    # Если ШУНО отключён в паспорте — сразу закрываем открытые инциденты
    now_dt = now_city()
    if not cab.is_enabled:
        cab.off_lights = 0
        sync_worker.reset_cabinet_streak(cab.id)
        for inc in (
            db.query(Incident)
            .filter(
                Incident.cabinet_id == cab.id,
                Incident.status.in_(["active", "acknowledged"]),
            )
            .all()
        ):
            inc.status = "resolved"
            inc.auto_resolved = True
            inc.resolved_at = now_dt
            inc.updated_at = now_dt
    # Если после обновления уставок текущий замер при ВКЛ укладывается в норму — сразу снимаем старую тревогу off_lights
    elif cab.state == "on" and cab.online_status == "online":
        _, _, _, is_norm = compute_off_lights_estimate(
            cab, cab.i1, cab.i2, cab.i3, cab.u1, cab.u2, cab.u3, cab.pwr_pp
        )
        if is_norm and cab.off_lights > 0:
            cab.off_lights = 0
            sync_worker.reset_cabinet_streak(cab.id)
            for inc in (
                db.query(Incident)
                .filter(
                    Incident.cabinet_id == cab.id,
                    Incident.rule_code == "off_lights",
                    Incident.status.in_(["active", "acknowledged"]),
                )
                .all()
            ):
                inc.status = "resolved"
                inc.auto_resolved = True
                inc.resolved_at = now_dt
                inc.updated_at = now_dt

    write_audit(
        db,
        f"Изменён ШУНО №{cab.shuno_number}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet",
        entity_id=str(cab.id),
        details=audit_details,
    )
    db.commit()
    return _serialize_cabinet(cab)


@router.delete("/cabinets/{cabinet_id}")
def delete_cabinet(
    cabinet_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("cabinets_delete")),
):
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")
    num = cab.shuno_number
    db.delete(cab)
    write_audit(
        db,
        f"Удалён ШУНО №{num} (ID={cabinet_id})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet",
        entity_id=str(cabinet_id),
    )
    db.commit()
    return {"ok": True}


def _can_edit_notes_or_maintenance(user: User) -> bool:
    if user.role.code == "admin":
        return True
    perms = user.role.permissions or {}
    return bool(perms.get("maintenance_edit", False))


@router.put("/cabinets/{cabinet_id}/notes")
def update_cabinet_notes(
    cabinet_id: int,
    payload: CabinetNotesRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if not _can_edit_notes_or_maintenance(actor):
        raise HTTPException(status_code=403, detail="Недостаточно прав для сохранения заметок")
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")
    cab.notes = (payload.notes or "").strip()
    write_audit(
        db,
        f"Обновлена заметка ШУНО №{cab.shuno_number}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet",
        entity_id=str(cab.id),
    )
    db.commit()
    return {"ok": True, "notes": cab.notes}


@router.get("/maintenance/parts")
def list_maintenance_parts(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    parts_map = _get_maintenance_parts_map(db)
    return [
        {"code": code, "label": label, "is_default": code in MAINTENANCE_PARTS}
        for code, label in parts_map.items()
    ]


@router.post("/maintenance/parts")
def add_maintenance_part(
    payload: MaintenancePartCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if not _can_edit_notes_or_maintenance(actor):
        raise HTTPException(status_code=403, detail="Недостаточно прав для добавления позиций")
    label = (payload.label or "").strip()
    if len(label) < 2:
        raise HTTPException(status_code=400, detail="Введите название детали (минимум 2 символа)")

    parts_map = _get_maintenance_parts_map(db)
    if any(v.lower() == label.lower() for v in parts_map.values()):
        raise HTTPException(status_code=400, detail="Такая деталь уже есть в списке")

    existing_custom = [
        {"code": k, "label": v}
        for k, v in parts_map.items()
        if k not in MAINTENANCE_PARTS
    ]
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    base_code = f"custom_{slug}" if slug else "custom_part"
    code = base_code
    idx = 2
    while code in parts_map:
        code = f"{base_code}_{idx}"
        idx += 1

    existing_custom.append({"code": code, "label": label})
    _save_custom_maintenance_parts(db, existing_custom)
    write_audit(
        db,
        f"Добавлена позиция детали обслуживания: «{label}» ({code})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="maintenance_part",
        entity_id=code,
    )
    db.commit()
    updated = _get_maintenance_parts_map(db)
    return {
        "created": {"code": code, "label": label, "is_default": False},
        "item": {"code": code, "label": label, "is_default": False},
        "parts": [
            {"code": k, "label": v, "is_default": k in MAINTENANCE_PARTS}
            for k, v in updated.items()
        ],
    }


@router.delete("/maintenance/parts/{part_code}")
def delete_maintenance_part(
    part_code: str,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("maintenance_delete")),
):
    if part_code in MAINTENANCE_PARTS:
        raise HTTPException(status_code=400, detail="Базовые позиции справочника нельзя удалить")
    parts_map = _get_maintenance_parts_map(db)
    if part_code not in parts_map:
        raise HTTPException(status_code=404, detail="Позиция не найдена")
    removed_label = parts_map[part_code]
    remaining = [
        {"code": k, "label": v}
        for k, v in parts_map.items()
        if k not in MAINTENANCE_PARTS and k != part_code
    ]
    _save_custom_maintenance_parts(db, remaining)
    write_audit(
        db,
        f"Удалена пользовательская позиция детали: «{removed_label}» ({part_code})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="maintenance_part",
        entity_id=part_code,
    )
    db.commit()
    return {"ok": True}


@router.get("/maintenance")
def list_all_maintenance(
    dt_from: Optional[str] = None,
    dt_to: Optional[str] = None,
    cabinet_id: Optional[int] = None,
    parts: Optional[str] = None,
    search: Optional[str] = None,
    export: Optional[str] = None,  # xlsx | pdf | None
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("maintenance_view")),
):
    parts_map = _get_maintenance_parts_map(db)
    d1 = _parse_maint_dt(dt_from, end_of_day=False)
    d2 = _parse_maint_dt(dt_to, end_of_day=True)

    q = db.query(CabinetMaintenanceLog, Cabinet).join(Cabinet, Cabinet.id == CabinetMaintenanceLog.cabinet_id)
    if d1:
        q = q.filter(CabinetMaintenanceLog.performed_at >= d1)
    if d2:
        q = q.filter(CabinetMaintenanceLog.performed_at <= d2)
    if cabinet_id:
        q = q.filter(CabinetMaintenanceLog.cabinet_id == cabinet_id)

    rows = q.order_by(CabinetMaintenanceLog.performed_at.desc(), CabinetMaintenanceLog.id.desc()).limit(3000).all()

    filter_parts = {p.strip() for p in (parts or "").split(",") if p.strip()}
    q_str = (search or "").strip().lower()

    out = []
    for ml, cab in rows:
        ml_parts = ml.parts or []
        if filter_parts and not any(p in filter_parts for p in ml_parts):
            continue
        labels = [parts_map.get(p, p) for p in ml_parts]
        if q_str:
            hay = f"{cab.shuno_number} {cab.object_name} {cab.address} {ml.comment} {ml.author_name} {' '.join(labels)}".lower()
            if q_str not in hay:
                continue
        out.append(
            {
                "id": ml.id,
                "cabinet_id": cab.id,
                "shuno_number": cab.shuno_number,
                "object_name": cab.object_name,
                "address": cab.address,
                "parts": ml_parts,
                "part_labels": labels,
                "comment": ml.comment or "",
                "performed_at": ml.performed_at.strftime("%d.%m.%Y %H:%M") if ml.performed_at else "",
                "performed_at_iso": ml.performed_at.strftime("%Y-%m-%d %H:%M:%S") if ml.performed_at else "",
                "author_name": ml.author_name or "",
            }
        )

    period_label = f" ({dt_from or '...'} — {dt_to or '...'})" if (dt_from or dt_to) else ""
    title = f"История обслуживания и замены деталей ШУНО{period_label}"
    if export == "xlsx":
        headers = ["Дата и время", "ШУНО №", "Объект", "Адрес", "Заменённые детали", "Комментарий", "Исполнитель"]
        widths = [18, 10, 18, 34, 34, 34, 22]
        matrix = [
            [
                r["performed_at"],
                r["shuno_number"],
                r["object_name"],
                r["address"],
                ", ".join(r["part_labels"]),
                r["comment"],
                r["author_name"],
            ]
            for r in out
        ]
        data = build_generic_excel(title, headers, widths, matrix)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="maintenance_history.xlsx"'},
        )
    if export == "pdf":
        cols = [
            ("Дата", 28),
            ("ШУНО", 16),
            ("Адрес", 58),
            ("Заменённые детали", 72),
            ("Комментарий", 62),
            ("Автор", 36),
        ]
        matrix = [
            [
                r["performed_at"],
                f"№{r['shuno_number']}",
                r["address"],
                ", ".join(r["part_labels"]),
                r["comment"],
                r["author_name"],
            ]
            for r in out
        ]
        data = build_generic_pdf(title, cols, matrix)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="maintenance_history.pdf"'},
        )

    return {
        "count": len(out),
        "parts_catalog": [
            {"code": k, "label": v, "is_default": k in MAINTENANCE_PARTS}
            for k, v in parts_map.items()
        ],
        "rows": out,
    }


class SimPhoneUpdateIn(BaseModel):
    sim_phone: str = ""


@router.get("/maintenance/sims")
def list_maintenance_sims(
    q: Optional[str] = None,
    operator: Optional[str] = None,
    export: Optional[str] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("maintenance_view")),
):
    cabs = db.query(Cabinet).order_by(Cabinet.shuno_number.asc()).all()
    stats = {
        "total": len(cabs),
        "beeline": sum(1 for c in cabs if c.sim_operator == "Beeline"),
        "kcell": sum(1 for c in cabs if c.sim_operator == "Kcell"),
        "other": sum(1 for c in cabs if c.sim_operator and c.sim_operator not in ("Beeline", "Kcell")),
        "empty": sum(1 for c in cabs if not c.sim_iccid),
        "with_phone": sum(1 for c in cabs if (c.sim_phone or "").strip()),
    }

    q_norm = (q or "").strip().lower()
    op_norm = (operator or "").strip()
    rows = []
    for c in cabs:
        iccid = (c.sim_iccid or "").strip()
        op = (c.sim_operator or "").strip()
        phone = (c.sim_phone or "").strip()
        if op_norm:
            if op_norm == "none":
                if iccid:
                    continue
            elif op != op_norm:
                continue
        if q_norm:
            hay = f"{c.shuno_number} {c.object_name or ''} {c.address or ''} {iccid} {op} {phone}".lower()
            if q_norm not in hay:
                continue
        rows.append(
            {
                "cabinet_id": c.id,
                "shuno_number": c.shuno_number,
                "object_name": c.object_name or "",
                "address": c.address or "",
                "sim_iccid": iccid,
                "sim_operator": op,
                "sim_phone": phone,
                "sim_active_at": c.sim_active_at.strftime("%d.%m.%Y %H:%M") if c.sim_active_at else "",
                "sim_active_at_iso": c.sim_active_at.strftime("%Y-%m-%d %H:%M:%S") if c.sim_active_at else "",
            }
        )

    title = "Реестр SIM-карт ШУНО" + (f" ({op_norm})" if op_norm and op_norm != "none" else "")
    if export == "xlsx":
        headers = ["ШУНО №", "Адрес", "ICCID", "Оператор", "Телефон", "Дата активности"]
        widths = [11, 38, 24, 14, 20, 20]
        matrix = [
            [
                r["shuno_number"],
                r["address"],
                r["sim_iccid"] or "—",
                r["sim_operator"] or "—",
                r["sim_phone"] or "—",
                r["sim_active_at"] or "—",
            ]
            for r in rows
        ]
        data = build_generic_excel(title, headers, widths, matrix)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="shuno_sim_cards.xlsx"'},
        )
    if export == "pdf":
        cols = [
            ("ШУНО", 16),
            ("Адрес", 78),
            ("ICCID", 54),
            ("Оператор", 28),
            ("Телефон", 42),
            ("Дата активности", 42),
        ]
        matrix = [
            [
                f"№{r['shuno_number']}",
                r["address"],
                r["sim_iccid"] or "—",
                r["sim_operator"] or "—",
                r["sim_phone"] or "—",
                r["sim_active_at"] or "—",
            ]
            for r in rows
        ]
        data = build_generic_pdf(title, cols, matrix)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="shuno_sim_cards.pdf"'},
        )

    return {"count": len(rows), "stats": stats, "rows": rows}


@router.put("/maintenance/sims/{cabinet_id}/phone")
def update_sim_phone(
    cabinet_id: int,
    payload: SimPhoneUpdateIn,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("cabinets_edit")),
):
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")
    phone_val = (payload.sim_phone or "").strip()[:32]
    cab.sim_phone = phone_val
    write_audit(
        db,
        f"Обновлён телефон SIM ШУНО №{cab.shuno_number}: {phone_val or 'очищен'}",
        user=user,
        ip_address=request.client.host if request.client else "",
        entity_type="cabinet_sim",
        entity_id=str(cab.id),
        details={"sim_phone": phone_val},
    )
    db.commit()
    return {"ok": True, "cabinet_id": cab.id, "sim_phone": cab.sim_phone or ""}


@router.get("/maintenance/analytics")
def maintenance_analytics(
    dt_from: Optional[str] = None,
    dt_to: Optional[str] = None,
    cabinet_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("maintenance_view")),
):
    parts_map = _get_maintenance_parts_map(db)
    d1 = _parse_maint_dt(dt_from, end_of_day=False)
    d2 = _parse_maint_dt(dt_to, end_of_day=True)

    q = db.query(CabinetMaintenanceLog, Cabinet).join(Cabinet, Cabinet.id == CabinetMaintenanceLog.cabinet_id)
    if d1:
        q = q.filter(CabinetMaintenanceLog.performed_at >= d1)
    if d2:
        q = q.filter(CabinetMaintenanceLog.performed_at <= d2)
    if cabinet_id:
        q = q.filter(CabinetMaintenanceLog.cabinet_id == cabinet_id)

    rows = q.order_by(CabinetMaintenanceLog.performed_at.asc()).all()

    part_counts: dict[str, int] = {k: 0 for k in parts_map}
    cab_stats: dict[int, dict] = {}
    month_stats: dict[str, dict] = {}
    total_parts = 0

    for ml, cab in rows:
        ml_parts = ml.parts or []
        total_parts += len(ml_parts)

        cs = cab_stats.setdefault(
            cab.id,
            {
                "cabinet_id": cab.id,
                "shuno_number": cab.shuno_number,
                "object_name": cab.object_name,
                "address": cab.address,
                "records_count": 0,
                "parts_count": 0,
                "_part_map": {},
            },
        )
        cs["records_count"] += 1
        cs["parts_count"] += len(ml_parts)

        for p in ml_parts:
            part_counts[p] = part_counts.get(p, 0) + 1
            lbl = parts_map.get(p, p)
            cs["_part_map"][lbl] = cs["_part_map"].get(lbl, 0) + 1

        if ml.performed_at:
            mk = ml.performed_at.strftime("%Y-%m")
            ms = month_stats.setdefault(
                mk,
                {
                    "month": mk,
                    "label": ml.performed_at.strftime("%m.%Y"),
                    "records": 0,
                    "parts": 0,
                },
            )
            ms["records"] += 1
            ms["parts"] += len(ml_parts)

    by_part = [
        {
            "code": code,
            "label": parts_map.get(code, code),
            "count": cnt,
            "share_pct": round((cnt / total_parts) * 100.0, 1) if total_parts > 0 else 0.0,
        }
        for code, cnt in sorted(part_counts.items(), key=lambda x: (-x[1], parts_map.get(x[0], x[0])))
    ]

    top_cabinets = []
    for cs in sorted(cab_stats.values(), key=lambda x: (-x["parts_count"], -x["records_count"], x["shuno_number"]))[:20]:
        pm = cs.pop("_part_map")
        cs["parts_summary"] = ", ".join(f"{k} ({v})" for k, v in sorted(pm.items(), key=lambda x: -x[1]))
        top_cabinets.append(cs)

    by_month = [month_stats[k] for k in sorted(month_stats.keys())]

    return {
        "total_records": len(rows),
        "total_parts_replaced": total_parts,
        "unique_cabinets": len(cab_stats),
        "by_part": by_part,
        "top_cabinets": top_cabinets,
        "by_month": by_month,
    }


@router.post("/cabinets/{cabinet_id}/maintenance")
def add_cabinet_maintenance(
    cabinet_id: int,
    payload: MaintenanceLogCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if not _can_edit_notes_or_maintenance(actor):
        raise HTTPException(status_code=403, detail="Недостаточно прав для записи в журнал обслуживания")
    cab = db.query(Cabinet).filter(Cabinet.id == cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")

    parts_map = _get_maintenance_parts_map(db)
    clean_parts = [p for p in dict.fromkeys(payload.parts or []) if p in parts_map]
    if not clean_parts:
        raise HTTPException(status_code=400, detail="Выберите хотя бы одну заменённую деталь")

    perf_dt = _parse_maint_dt(payload.performed_at) or now_city()
    author = f"{actor.last_name} {actor.first_name}".strip() or actor.email
    entry = CabinetMaintenanceLog(
        cabinet_id=cabinet_id,
        parts=clean_parts,
        comment=(payload.comment or "").strip(),
        performed_at=perf_dt,
        user_id=actor.id,
        author_name=author,
    )
    db.add(entry)
    db.flush()
    part_names = ", ".join(parts_map[p] for p in clean_parts)
    write_audit(
        db,
        f"Журнал обслуживания ШУНО №{cab.shuno_number}: замена ({part_names})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="maintenance",
        entity_id=str(entry.id),
        details={"cabinet_id": cabinet_id, "parts": clean_parts, "comment": entry.comment},
    )
    db.commit()
    return {
        "id": entry.id,
        "cabinet_id": cabinet_id,
        "parts": clean_parts,
        "part_labels": [parts_map[p] for p in clean_parts],
        "comment": entry.comment,
        "performed_at": entry.performed_at.strftime("%d.%m.%Y %H:%M"),
        "performed_at_iso": entry.performed_at.strftime("%Y-%m-%d %H:%M:%S"),
        "author_name": entry.author_name,
    }


@router.put("/cabinets/{cabinet_id}/maintenance/{log_id}")
def update_cabinet_maintenance(
    cabinet_id: int,
    log_id: int,
    payload: MaintenanceLogCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if not _can_edit_notes_or_maintenance(actor):
        raise HTTPException(status_code=403, detail="Недостаточно прав для редактирования журнала обслуживания")
    entry = (
        db.query(CabinetMaintenanceLog)
        .filter(CabinetMaintenanceLog.id == log_id, CabinetMaintenanceLog.cabinet_id == cabinet_id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Запись не найдена")

    parts_map = _get_maintenance_parts_map(db)
    clean_parts = [p for p in dict.fromkeys(payload.parts or []) if p in parts_map]
    if not clean_parts:
        raise HTTPException(status_code=400, detail="Выберите хотя бы одну заменённую деталь")

    target_cab_id = payload.cabinet_id or cabinet_id
    target_cab = db.query(Cabinet).filter(Cabinet.id == target_cab_id).first()
    if not target_cab:
        raise HTTPException(status_code=404, detail="Выбранный ШУНО не найден")

    entry.cabinet_id = target_cab_id
    entry.parts = clean_parts
    entry.comment = (payload.comment or "").strip()
    parsed_dt = _parse_maint_dt(payload.performed_at)
    if parsed_dt:
        entry.performed_at = parsed_dt

    part_names = ", ".join(parts_map[p] for p in clean_parts)
    write_audit(
        db,
        f"Изменена запись обслуживания #{log_id} ШУНО №{target_cab.shuno_number}: ({part_names})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="maintenance",
        entity_id=str(log_id),
        details={"cabinet_id": target_cab_id, "parts": clean_parts, "comment": entry.comment},
    )
    db.commit()
    return {
        "id": entry.id,
        "cabinet_id": entry.cabinet_id,
        "parts": clean_parts,
        "part_labels": [parts_map[p] for p in clean_parts],
        "comment": entry.comment,
        "performed_at": entry.performed_at.strftime("%d.%m.%Y %H:%M"),
        "performed_at_iso": entry.performed_at.strftime("%Y-%m-%d %H:%M:%S"),
        "author_name": entry.author_name,
    }


@router.delete("/cabinets/{cabinet_id}/maintenance/{log_id}")
def delete_cabinet_maintenance(
    cabinet_id: int,
    log_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("maintenance_delete")),
):
    entry = (
        db.query(CabinetMaintenanceLog)
        .filter(CabinetMaintenanceLog.id == log_id, CabinetMaintenanceLog.cabinet_id == cabinet_id)
        .first()
    )
    if not entry:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    db.delete(entry)
    write_audit(
        db,
        f"Удалена запись обслуживания #{log_id} (ШУНО ID={cabinet_id})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="maintenance",
        entity_id=str(log_id),
    )
    db.commit()
    return {"ok": True}


@router.get("/feeders")
def list_feeders(
    cabinet_id: Optional[int] = None,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    q = db.query(FeederLine)
    if cabinet_id is not None:
        q = q.filter(FeederLine.cabinet_id == cabinet_id)
    return [
        {
            "id": f.id,
            "cabinet_id": f.cabinet_id,
            "name": f.name,
            "circuit": f.circuit,
            "color": f.color,
            "coordinates": f.coordinates,
        }
        for f in q.order_by(FeederLine.id).all()
    ]


@router.post("/feeders")
def create_feeder(
    payload: FeederUpsert,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("lights_edit")),
):
    if len(payload.coordinates) < 2:
        raise HTTPException(status_code=400, detail="Линия питания должна содержать минимум 2 точки")
    f = FeederLine(**payload.model_dump())
    db.add(f)
    db.flush()
    write_audit(
        db,
        f"Создана линия питания «{f.name}» (ШУНО ID={f.cabinet_id})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="feeder",
        entity_id=str(f.id),
    )
    db.commit()
    return {"id": f.id, "cabinet_id": f.cabinet_id, "name": f.name, "circuit": f.circuit, "color": f.color, "coordinates": f.coordinates}


@router.put("/feeders/{feeder_id}")
def update_feeder(
    feeder_id: int,
    payload: FeederUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("lights_edit")),
):
    f = db.query(FeederLine).filter(FeederLine.id == feeder_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Линия не найдена")
    for k, v in payload.model_dump().items():
        setattr(f, k, v)
    db.commit()
    return {"id": f.id, "cabinet_id": f.cabinet_id, "name": f.name, "circuit": f.circuit, "color": f.color, "coordinates": f.coordinates}


@router.delete("/feeders/{feeder_id}")
def delete_feeder(
    feeder_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("lights_edit")),
):
    f = db.query(FeederLine).filter(FeederLine.id == feeder_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Линия не найдена")
    db.delete(f)
    write_audit(
        db,
        f"Удалена линия питания ID={feeder_id}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="feeder",
        entity_id=str(feeder_id),
    )
    db.commit()
    return {"ok": True}


@router.get("/groups")
def list_groups(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    groups = db.query(CabinetGroup).options(joinedload(CabinetGroup.items)).order_by(CabinetGroup.name).all()
    return [
        {
            "id": g.id,
            "name": g.name,
            "description": g.description,
            "color": g.color,
            "schedule_id": g.schedule_id,
            "cabinet_ids": [it.cabinet_id for it in g.items],
        }
        for g in groups
    ]


@router.post("/groups")
def create_group(
    payload: GroupUpsert,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("control_group")),
):
    g = CabinetGroup(
        name=payload.name.strip(),
        description=payload.description.strip(),
        color=payload.color,
        schedule_id=payload.schedule_id,
    )
    db.add(g)
    db.flush()
    for cid in set(payload.cabinet_ids):
        db.add(CabinetGroupItem(group_id=g.id, cabinet_id=cid))
    write_audit(
        db,
        f"Создана группа ШУНО «{g.name}» ({len(payload.cabinet_ids)} шт.)",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="group",
        entity_id=str(g.id),
    )
    db.commit()
    return {"id": g.id, "name": g.name, "description": g.description, "color": g.color, "schedule_id": g.schedule_id, "cabinet_ids": list(set(payload.cabinet_ids))}


@router.put("/groups/{group_id}")
def update_group(
    group_id: int,
    payload: GroupUpsert,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("control_group")),
):
    g = db.query(CabinetGroup).filter(CabinetGroup.id == group_id).first()
    if not g:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    g.name = payload.name.strip()
    g.description = payload.description.strip()
    g.color = payload.color
    g.schedule_id = payload.schedule_id
    db.query(CabinetGroupItem).filter(CabinetGroupItem.group_id == group_id).delete()
    for cid in set(payload.cabinet_ids):
        db.add(CabinetGroupItem(group_id=g.id, cabinet_id=cid))
    write_audit(
        db,
        f"Обновлена группа ШУНО «{g.name}»",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="group",
        entity_id=str(g.id),
    )
    db.commit()
    return {"id": g.id, "name": g.name, "description": g.description, "color": g.color, "schedule_id": g.schedule_id, "cabinet_ids": list(set(payload.cabinet_ids))}


@router.delete("/groups/{group_id}")
def delete_group(
    group_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("control_group")),
):
    g = db.query(CabinetGroup).filter(CabinetGroup.id == group_id).first()
    if not g:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    db.delete(g)
    db.commit()
    return {"ok": True}


@router.get("/schedules/mssql")
def get_mssql_schedule(
    schedule_id: Optional[int] = None,
    year: Optional[int] = None,
    month: Optional[int] = None,
    export: Optional[str] = None,  # xlsx | pdf | None
    _: User = Depends(require_permission("cabinets_view")),
):
    try:
        res = mssql_client.fetch_mcc_schedule_items(
            schedule_id=schedule_id,
            year=year,
            month=month,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Ошибка чтения расписания из MS SQL ENERGY: {exc}")

    if export in ("xlsx", "pdf"):
        month_names = {
            1: "Январь", 2: "Февраль", 3: "Март", 4: "Апрель",
            5: "Май", 6: "Июнь", 7: "Июль", 8: "Август",
            9: "Сентябрь", 10: "Октябрь", 11: "Ноябрь", 12: "Декабрь",
        }
        period_lbl = month_names.get(month, "Весь год") if month else "Весь год"
        title = f"Расписание MCC Energy 6: {res['caption']} ({period_lbl})"
        items = res["items"]
        matrix = [
            [
                x["date"],
                x["weekday"],
                x["off_time"],
                x["on_time"],
                x["off_duration"],
                x["burn_duration"],
            ]
            for x in items
        ]
        if export == "xlsx":
            data = build_generic_excel(
                title,
                ["Дата", "День", "Утреннее ОТКЛ", "Вечернее ВКЛ", "Днём выключено", "Время горения (ночь)"],
                [14, 8, 16, 16, 18, 22],
                matrix,
            )
            return Response(
                content=data,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": 'attachment; filename="mcc_schedule.xlsx"'},
            )
        data = build_generic_pdf(
            title,
            [
                ("Дата", 32),
                ("День", 18),
                ("Утреннее ОТКЛ", 40),
                ("Вечернее ВКЛ", 40),
                ("Днём выключено", 48),
                ("Время горения", 48),
            ],
            matrix,
        )
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="mcc_schedule.pdf"'},
        )

    return res


@router.get("/schedules")
def list_schedules(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    dusk_hm, dawn_hm = compute_twilight_times()
    rows = db.query(Schedule).order_by(Schedule.id).all()
    return [
        {
            "id": s.id,
            "name": s.name,
            "mode": s.mode,
            "on_time_str": s.on_time_str,
            "off_time_str": s.off_time_str,
            "on_offset_min": s.on_offset_min,
            "off_offset_min": s.off_offset_min,
            "circuit_mask": s.circuit_mask,
            "is_active": s.is_active,
            "today_twilight_on": dusk_hm,
            "today_twilight_off": dawn_hm,
        }
        for s in rows
    ]


@router.post("/schedules")
def create_schedule(
    payload: ScheduleUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("schedules_manage")),
):
    s = Schedule(**payload.model_dump())
    db.add(s)
    db.commit()
    db.refresh(s)
    return {"id": s.id, **payload.model_dump()}


@router.put("/schedules/{schedule_id}")
def update_schedule(
    schedule_id: int,
    payload: ScheduleUpsert,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("schedules_manage")),
):
    s = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Расписание не найдено")
    for k, v in payload.model_dump().items():
        setattr(s, k, v)
    db.commit()
    return {"id": s.id, **payload.model_dump()}


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("schedules_manage")),
):
    s = db.query(Schedule).filter(Schedule.id == schedule_id).first()
    if not s:
        raise HTTPException(status_code=404, detail="Расписание не найдено")
    db.delete(s)
    db.commit()
    return {"ok": True}


@router.post("/control/switch")
async def send_switch_command(
    payload: SwitchCommandRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("control_switch")),
):
    if not payload.cabinet_ids:
        raise HTTPException(status_code=400, detail="Не выбрано ни одного ШУНО")
    if len(payload.cabinet_ids) > 1 and actor.role.code != "admin":
        perms = actor.role.permissions or {}
        if not perms.get("control_group", False):
            raise HTTPException(status_code=403, detail="Недостаточно прав для группового переключения ШУНО")

    action = payload.action.upper()
    if action not in ("ON", "OFF"):
        raise HTTPException(status_code=400, detail="Команда должна быть ON или OFF")

    res = await control_service.enqueue_commands(
        db=db,
        cabinet_ids=payload.cabinet_ids,
        circuits=payload.circuits,
        action=action,
        user=actor,
        source="web",
    )
    write_audit(
        db,
        f"Телеуправление {action}: ШУНО ({len(payload.cabinet_ids)} шт.), цепи {payload.circuits}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="control",
        entity_id=res["batch_id"],
        details={"cabinet_ids": payload.cabinet_ids, "circuits": payload.circuits, "action": action},
    )
    db.commit()
    return res


@router.get("/control/logs")
def list_command_logs(
    limit: int = 100,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cabinets_view")),
):
    rows = (
        db.query(CommandLog, Cabinet)
        .join(Cabinet, Cabinet.id == CommandLog.cabinet_id)
        .order_by(CommandLog.created_at.desc())
        .limit(min(limit, 500))
        .all()
    )
    return [
        {
            "id": cm.id,
            "batch_id": cm.batch_id,
            "cabinet_id": cm.cabinet_id,
            "shuno_number": cab.shuno_number,
            "address": cab.address,
            "circuit": cm.circuit,
            "action": cm.action,
            "source": cm.source,
            "user_name": cm.user_name,
            "soap_status": cm.soap_status,
            "soap_response": cm.soap_response,
            "relay_confirmed": cm.relay_confirmed,
            "current_confirmed": cm.current_confirmed,
            "created_at": cm.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "confirmed_at": cm.confirmed_at.strftime("%Y-%m-%d %H:%M:%S") if cm.confirmed_at else None,
        }
        for cm, cab in rows
    ]
