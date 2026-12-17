from datetime import datetime, timedelta, timezone
from typing import Optional
import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload
from app.config import settings
from app.database import get_db
from app.models import User, AuditLog

bearer_scheme = HTTPBearer(auto_error=False)

ALL_PERMISSIONS = [
    "cabinets_view",
    "cabinets_edit",
    "cabinets_delete",
    "lights_edit",
    "control_switch",
    "control_group",
    "groups_schedules_view",
    "schedules_manage",
    "incidents_view",
    "incidents_manage",
    "work_orders_view",
    "work_orders_manage",
    "work_orders_execute",
    "maintenance_view",
    "maintenance_edit",
    "maintenance_delete",
    "reports_view",
    "rules_manage",
    "sensors_manage",
    "audit_view",
    "users_manage",
    "settings_manage",
]

DEFAULT_ROLE_PERMISSIONS = {
    "admin": {p: True for p in ALL_PERMISSIONS},
    "engineer": {
        "cabinets_view": True,
        "cabinets_edit": True,
        "cabinets_delete": True,
        "lights_edit": True,
        "control_switch": True,
        "control_group": True,
        "groups_schedules_view": True,
        "schedules_manage": True,
        "incidents_view": True,
        "incidents_manage": True,
        "work_orders_view": True,
        "work_orders_manage": True,
        "work_orders_execute": True,
        "maintenance_view": True,
        "maintenance_edit": True,
        "maintenance_delete": True,
        "reports_view": True,
        "rules_manage": True,
        "sensors_manage": True,
        "audit_view": False,
        "users_manage": False,
        "settings_manage": False,
    },
    "dispatcher": {
        "cabinets_view": True,
        "cabinets_edit": False,
        "cabinets_delete": False,
        "lights_edit": False,
        "control_switch": True,
        "control_group": False,
        "groups_schedules_view": False,
        "schedules_manage": False,
        "incidents_view": True,
        "incidents_manage": True,
        "work_orders_view": True,
        "work_orders_manage": True,
        "work_orders_execute": True,
        "maintenance_view": True,
        "maintenance_edit": True,
        "maintenance_delete": False,
        "reports_view": True,
        "rules_manage": False,
        "sensors_manage": False,
        "audit_view": False,
        "users_manage": False,
        "settings_manage": False,
    },
    "brigade": {
        "cabinets_view": True,
        "cabinets_edit": False,
        "cabinets_delete": False,
        "lights_edit": False,
        "control_switch": False,
        "control_group": False,
        "groups_schedules_view": False,
        "schedules_manage": False,
        "incidents_view": True,
        "incidents_manage": False,
        "work_orders_view": True,
        "work_orders_manage": False,
        "work_orders_execute": True,
        "maintenance_view": True,
        "maintenance_edit": True,
        "maintenance_delete": False,
        "reports_view": False,
        "rules_manage": False,
        "sensors_manage": False,
        "audit_view": False,
        "users_manage": False,
        "settings_manage": False,
    },
    "viewer": {
        "cabinets_view": True,
        "cabinets_edit": False,
        "cabinets_delete": False,
        "lights_edit": False,
        "control_switch": False,
        "control_group": False,
        "groups_schedules_view": False,
        "schedules_manage": False,
        "incidents_view": True,
        "incidents_manage": False,
        "work_orders_view": True,
        "work_orders_manage": False,
        "work_orders_execute": False,
        "maintenance_view": True,
        "maintenance_edit": False,
        "maintenance_delete": False,
        "reports_view": True,
        "rules_manage": False,
        "sensors_manage": False,
        "audit_view": False,
        "users_manage": False,
        "settings_manage": False,
    },
}


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: int, email: str, role_code: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=settings.JWT_EXPIRE_HOURS)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role_code,
        "exp": exp,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")


def decode_access_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=["HS256"])
    except Exception:
        return None


def get_current_user(
    request: Request,
    creds: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    token = creds.credentials if creds else request.query_params.get("token")
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Требуется авторизация")
    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Недействительный или истёкший токен")
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.id == int(payload["sub"]))
        .first()
    )
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Учётная запись отключена или не найдена")
    return user


def require_permission(perm: str):
    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role.code == "admin":
            return user
        perms = user.role.permissions or {}
        if not perms.get(perm, False):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Недостаточно прав ({perm})",
            )
        return user

    return _checker


def write_audit(
    db: Session,
    action: str,
    user: Optional[User] = None,
    ip_address: str = "",
    entity_type: str = "",
    entity_id: str = "",
    details: Optional[dict] = None,
):
    entry = AuditLog(
        user_id=user.id if user else None,
        user_email=user.email if user else "system",
        ip_address=ip_address,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else "",
        details=details or {},
    )
    db.add(entry)
