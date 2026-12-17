import html
import uuid
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.config import UPLOADS_DIR, settings
from app.database import get_db
from app.models import (
    AlertRule,
    Incident,
    Cabinet,
    WorkOrder,
    WorkOrderIncident,
    WorkOrderComment,
    WorkOrderPhoto,
    User,
)
from app.security import get_current_user, require_permission, write_audit
from app.report_builder import build_work_order_pdf
from app.notifier import notify_telegram
from app.sync_worker import sync_worker
from app.utils import now_city

router = APIRouter(prefix="/api", tags=["incidents & work_orders"])


class RuleUpdateRequest(BaseModel):
    name: str
    threshold: float
    severity: str = "warning"
    is_active: bool = True
    notify_telegram: bool = True
    notify_telegram_group: bool = True
    telegram_user_ids: List[int] = []
    notify_email: bool = False
    email_recipients: str = ""


class WorkOrderCreateRequest(BaseModel):
    cabinet_id: int
    title: str
    description: str = ""
    priority: str = "normal"
    assigned_to_id: Optional[int] = None
    incident_ids: List[int] = []


class WorkOrderUpdateRequest(BaseModel):
    status: str  # new | in_progress | completed | cancelled
    assigned_to_id: Optional[int] = None
    priority: Optional[str] = None
    resolution_note: str = ""


class CommentCreateRequest(BaseModel):
    body: str


@router.get("/rules")
def list_rules(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("incidents_view")),
):
    rows = db.query(AlertRule).order_by(AlertRule.id).all()
    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "rule_type": r.rule_type,
            "threshold": r.threshold,
            "severity": r.severity,
            "is_active": r.is_active,
            "notify_telegram": r.notify_telegram,
            "notify_telegram_group": bool(r.notify_telegram_group) if r.notify_telegram_group is not None else True,
            "telegram_user_ids": list(r.telegram_user_ids or []),
            "notify_email": r.notify_email,
            "email_recipients": r.email_recipients,
        }
        for r in rows
    ]


@router.put("/rules/{rule_id}")
def update_rule(
    rule_id: int,
    payload: RuleUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("rules_manage")),
):
    r = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Правило не найдено")
    for k, v in payload.model_dump().items():
        setattr(r, k, v)
    write_audit(
        db,
        f"Обновлено правило диагностики «{r.name}»",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="alert_rule",
        entity_id=str(r.id),
    )
    db.commit()
    return {"ok": True}


@router.get("/incidents")
def list_incidents(
    status: Optional[str] = None,
    cabinet_id: Optional[int] = None,
    rule_codes: Optional[str] = None,
    limit: int = 1500,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("incidents_view")),
):
    q = db.query(Incident, Cabinet).join(Cabinet, Cabinet.id == Incident.cabinet_id)
    if status and status != "all":
        if status == "open":
            q = q.filter(Incident.status.in_(["active", "acknowledged"]))
        else:
            q = q.filter(Incident.status == status)
    if cabinet_id:
        q = q.filter(Incident.cabinet_id == cabinet_id)
    if rule_codes:
        codes = [c.strip() for c in rule_codes.split(",") if c.strip()]
        if codes:
            q = q.filter(Incident.rule_code.in_(codes))
    rows = q.order_by(Incident.opened_at.desc()).limit(min(limit, 3000)).all()
    return [
        {
            "id": inc.id,
            "rule_code": inc.rule_code,
            "cabinet_id": cab.id,
            "shuno_number": cab.shuno_number,
            "object_name": cab.object_name,
            "address": cab.address,
            "severity": inc.severity,
            "title": inc.title,
            "details": inc.details,
            "phase": inc.phase,
            "measured_value": inc.measured_value,
            "status": inc.status,
            "auto_resolved": inc.auto_resolved,
            "opened_at": inc.opened_at.strftime("%Y-%m-%d %H:%M:%S"),
            "acknowledged_at": inc.acknowledged_at.strftime("%Y-%m-%d %H:%M:%S") if inc.acknowledged_at else None,
            "resolved_at": inc.resolved_at.strftime("%Y-%m-%d %H:%M:%S") if inc.resolved_at else None,
        }
        for inc, cab in rows
    ]


@router.post("/incidents/{incident_id}/acknowledge")
def acknowledge_incident(
    incident_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("incidents_manage")),
):
    inc = db.query(Incident).filter(Incident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="Инцидент не найден")
    inc.status = "acknowledged"
    inc.acknowledged_at = now_city()
    inc.acknowledged_by_id = actor.id
    db.commit()
    return {"ok": True}


@router.post("/incidents/{incident_id}/resolve")
def resolve_incident_manually(
    incident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("incidents_manage")),
):
    inc = db.query(Incident).filter(Incident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="Инцидент не найден")
    inc.status = "resolved"
    inc.auto_resolved = False
    inc.resolved_at = now_city()
    if inc.rule_code == "off_lights":
        cab = db.query(Cabinet).filter(Cabinet.id == inc.cabinet_id).first()
        if cab:
            cab.off_lights = 0
            sync_worker.reset_cabinet_streak(cab.id)
    write_audit(
        db,
        f"Вручную закрыт инцидент #{inc.id} ({inc.title})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="incident",
        entity_id=str(inc.id),
    )
    db.commit()
    return {"ok": True}


@router.get("/incidents/print-pdf")
def print_incidents_pdf(
    ids: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("incidents_view")),
):
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    if not id_list:
        raise HTTPException(status_code=400, detail="Не выбраны инциденты для печати")
    rows = (
        db.query(Incident, Cabinet)
        .join(Cabinet, Cabinet.id == Incident.cabinet_id)
        .filter(Incident.id.in_(id_list))
        .all()
    )
    items = [
        {
            "object": f"ШУНО №{cab.shuno_number} ({cab.object_name or '—'})",
            "address": cab.address,
            "issue": f"{inc.title} {inc.details or ''}".strip(),
        }
        for inc, cab in rows
    ]
    pdf_bytes = build_work_order_pdf("Заявка на ремонт (по активным уведомлениям)", items)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="repair_request.pdf"'},
    )


def _serialize_wo(wo: WorkOrder, cab: Cabinet, assignee: Optional[User]) -> dict:
    return {
        "id": wo.id,
        "cabinet_id": cab.id,
        "shuno_number": cab.shuno_number,
        "object_name": cab.object_name,
        "address": cab.address,
        "lat": cab.lat,
        "lon": cab.lon,
        "title": wo.title,
        "description": wo.description,
        "priority": wo.priority,
        "status": wo.status,
        "assigned_to_id": wo.assigned_to_id,
        "assigned_to_name": (f"{assignee.first_name} {assignee.last_name}".strip() or assignee.email) if assignee else "Не назначена",
        "resolution_note": wo.resolution_note,
        "created_at": wo.created_at.strftime("%Y-%m-%d %H:%M:%S"),
        "started_at": wo.started_at.strftime("%Y-%m-%d %H:%M:%S") if wo.started_at else None,
        "completed_at": wo.completed_at.strftime("%Y-%m-%d %H:%M:%S") if wo.completed_at else None,
        "comments": [
            {
                "id": c.id,
                "author_name": c.author_name,
                "source": c.source,
                "body": c.body,
                "created_at": c.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
            for c in sorted(wo.comments, key=lambda x: x.created_at)
        ],
        "photos": [
            {
                "id": p.id,
                "file_path": p.file_path,
                "caption": p.caption,
                "source": p.source,
                "created_at": p.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
            for p in sorted(wo.photos, key=lambda x: x.created_at)
        ],
    }


@router.get("/work-orders")
def list_work_orders(
    status: Optional[str] = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("work_orders_view")),
):
    q = (
        db.query(WorkOrder, Cabinet)
        .options(joinedload(WorkOrder.comments), joinedload(WorkOrder.photos))
        .join(Cabinet, Cabinet.id == WorkOrder.cabinet_id)
    )
    if status and status != "all":
        q = q.filter(WorkOrder.status == status)
    if user.role.code == "brigade":
        q = q.filter((WorkOrder.assigned_to_id == user.id) | (WorkOrder.assigned_to_id.is_(None)))
    rows = q.order_by(WorkOrder.created_at.desc()).limit(300).all()
    users_by_id = {u.id: u for u in db.query(User).all()}
    return [_serialize_wo(wo, cab, users_by_id.get(wo.assigned_to_id)) for wo, cab in rows]


@router.post("/work-orders")
async def create_work_order(
    payload: WorkOrderCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("work_orders_manage")),
):
    cab = db.query(Cabinet).filter(Cabinet.id == payload.cabinet_id).first()
    if not cab:
        raise HTTPException(status_code=404, detail="ШУНО не найден")

    wo = WorkOrder(
        cabinet_id=cab.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        priority=payload.priority,
        status="new",
        assigned_to_id=payload.assigned_to_id,
        created_by_id=actor.id,
    )
    db.add(wo)
    db.flush()

    for iid in payload.incident_ids:
        inc = db.query(Incident).filter(Incident.id == iid).first()
        if inc:
            db.add(WorkOrderIncident(work_order_id=wo.id, incident_id=inc.id))
            if inc.status == "active":
                inc.status = "acknowledged"
                inc.acknowledged_at = now_city()
                inc.acknowledged_by_id = actor.id

    assignee = db.query(User).filter(User.id == payload.assigned_to_id).first() if payload.assigned_to_id else None
    write_audit(
        db,
        f"Создана заявка на ремонт #{wo.id} (ШУНО №{cab.shuno_number})",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="work_order",
        entity_id=str(wo.id),
    )
    db.commit()

    # Уведомление назначенной бригаде в Telegram (с экранированием HTML)
    safe_loc = html.escape(f"{cab.object_name or '—'}, {cab.address}")
    safe_title = html.escape(wo.title)
    safe_desc = html.escape(wo.description or "")
    msg = (
        f"🛠 <b>Новая заявка на ремонт #{wo.id}</b>\n"
        f"📍 <b>ШУНО №{cab.shuno_number}</b> ({safe_loc})\n"
        f"📝 {safe_title}\n{safe_desc}\n"
        f"Откройте <code>/orders</code> для приёма в работу."
    )
    await notify_telegram(msg, target_telegram_id=assignee.telegram_id if (assignee and assignee.telegram_id) else None)

    db.refresh(wo)
    return _serialize_wo(wo, cab, assignee)


@router.put("/work-orders/{order_id}")
def update_work_order(
    order_id: int,
    payload: WorkOrderUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("work_orders_execute")),
):
    wo = (
        db.query(WorkOrder)
        .options(joinedload(WorkOrder.comments), joinedload(WorkOrder.photos), joinedload(WorkOrder.incidents))
        .filter(WorkOrder.id == order_id)
        .first()
    )
    if not wo:
        raise HTTPException(status_code=404, detail="Заявка не найдена")

    now = now_city()
    if payload.status == "in_progress" and wo.status == "new":
        wo.started_at = now
        if not wo.assigned_to_id and actor.role.code == "brigade":
            wo.assigned_to_id = actor.id
    elif payload.status == "completed" and wo.status != "completed":
        wo.completed_at = now
        for link in wo.incidents:
            inc = db.query(Incident).filter(Incident.id == link.incident_id).first()
            if inc and inc.status != "resolved":
                inc.status = "resolved"
                inc.resolved_at = now

    wo.status = payload.status
    if payload.assigned_to_id is not None:
        wo.assigned_to_id = payload.assigned_to_id
    if payload.priority:
        wo.priority = payload.priority
    if payload.resolution_note:
        wo.resolution_note = payload.resolution_note.strip()

    write_audit(
        db,
        f"Обновлён статус заявки #{wo.id} -> {wo.status}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="work_order",
        entity_id=str(wo.id),
    )
    db.commit()
    cab = db.query(Cabinet).filter(Cabinet.id == wo.cabinet_id).first()
    assignee = db.query(User).filter(User.id == wo.assigned_to_id).first() if wo.assigned_to_id else None
    return _serialize_wo(wo, cab, assignee)


@router.post("/work-orders/{order_id}/comments")
def add_work_order_comment(
    order_id: int,
    payload: CommentCreateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("work_orders_execute")),
):
    wo = db.query(WorkOrder).filter(WorkOrder.id == order_id).first()
    if not wo:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    author = f"{actor.first_name} {actor.last_name}".strip() or actor.email
    cm = WorkOrderComment(
        work_order_id=wo.id,
        user_id=actor.id,
        author_name=author,
        source="web",
        body=payload.body.strip(),
    )
    db.add(cm)
    db.commit()
    db.refresh(cm)
    return {
        "id": cm.id,
        "author_name": cm.author_name,
        "source": cm.source,
        "body": cm.body,
        "created_at": cm.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _detect_image_ext(header_bytes: bytes) -> Optional[str]:
    if header_bytes.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(header_bytes) >= 12 and header_bytes[:4] == b"RIFF" and header_bytes[8:12] == b"WEBP":
        return "webp"
    return None


@router.post("/work-orders/{order_id}/photos")
async def upload_work_order_photo(
    order_id: int,
    caption: str = Form(""),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("work_orders_execute")),
):
    wo = db.query(WorkOrder).filter(WorkOrder.id == order_id).first()
    if not wo:
        raise HTTPException(status_code=404, detail="Заявка не найдена")

    max_bytes = max(1, int(settings.MAX_UPLOAD_MB or 10)) * 1024 * 1024
    chunks: List[bytes] = []
    total_read = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"Размер фото превышает допустимый лимит ({settings.MAX_UPLOAD_MB} МБ)",
            )
        chunks.append(chunk)

    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=400, detail="Загружен пустой файл")

    detected_ext = _detect_image_ext(content[:16])
    if not detected_ext:
        raise HTTPException(status_code=400, detail="Разрешены только изображения JPEG, PNG или WebP")

    fname = f"wo{order_id}_{uuid.uuid4().hex[:8]}.{detected_ext}"
    dest = UPLOADS_DIR / fname
    dest.write_bytes(content)

    ph = WorkOrderPhoto(
        work_order_id=wo.id,
        user_id=actor.id,
        file_path=f"/uploads/{fname}",
        caption=caption.strip(),
        source="web",
    )
    db.add(ph)
    db.commit()
    db.refresh(ph)
    return {
        "id": ph.id,
        "file_path": ph.file_path,
        "caption": ph.caption,
        "created_at": ph.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


@router.get("/work-orders/{order_id}/pdf")
def download_work_order_pdf(
    order_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("work_orders_view")),
):
    wo = db.query(WorkOrder).filter(WorkOrder.id == order_id).first()
    if not wo:
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    cab = db.query(Cabinet).filter(Cabinet.id == wo.cabinet_id).first()
    assignee = db.query(User).filter(User.id == wo.assigned_to_id).first() if wo.assigned_to_id else None
    assignee_name = (f"{assignee.first_name} {assignee.last_name}".strip() or assignee.email) if assignee else ""

    pdf_bytes = build_work_order_pdf(
        f"Наряд-заявка на ремонт №{wo.id}",
        [
            {
                "object": f"ШУНО №{cab.shuno_number} ({cab.object_name or '—'})",
                "address": cab.address,
                "issue": f"{wo.title}. {wo.description or ''}".strip(),
            }
        ],
        assignee_name=assignee_name,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="work_order_{wo.id}.pdf"'},
    )
