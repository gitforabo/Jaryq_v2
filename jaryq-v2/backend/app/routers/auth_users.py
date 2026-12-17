import time
from collections import defaultdict, deque
from threading import Lock
from typing import Optional, Dict, Deque
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db
from app.models import User, Role
from app.security import (
    ALL_PERMISSIONS,
    verify_password,
    hash_password,
    create_access_token,
    get_current_user,
    require_permission,
    write_audit,
)

router = APIRouter(prefix="/api", tags=["auth & users"])

_login_attempts: Dict[str, Deque[float]] = defaultdict(deque)
_login_lock = Lock()


def _check_login_rate_limit(client_ip: str) -> None:
    limit = max(3, int(settings.LOGIN_RATE_LIMIT_PER_MIN or 10))
    now_ts = time.monotonic()
    cutoff = now_ts - 60.0
    with _login_lock:
        q = _login_attempts[client_ip]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(
                status_code=429,
                detail="Слишком много попыток входа. Подождите 1 минуту и повторите.",
            )


def _record_login_failure(client_ip: str) -> None:
    now_ts = time.monotonic()
    with _login_lock:
        _login_attempts[client_ip].append(now_ts)


def _clear_login_failures(client_ip: str) -> None:
    with _login_lock:
        _login_attempts.pop(client_ip, None)


class LoginRequest(BaseModel):
    email: str
    password: str


class UserUpsertRequest(BaseModel):
    email: str
    password: Optional[str] = None
    first_name: str = ""
    middle_name: str = ""
    last_name: str = ""
    phone: str = ""
    notify_email: str = ""
    timezone: str = "+05"
    telegram_id: Optional[int] = None
    role_id: int
    is_active: bool = True


class RolePermUpdateRequest(BaseModel):
    permissions: Dict[str, bool]


def _serialize_user(u: User) -> dict:
    perms = {p: True for p in ALL_PERMISSIONS} if u.role.code == "admin" else (u.role.permissions or {})
    return {
        "id": u.id,
        "email": u.email,
        "first_name": u.first_name,
        "middle_name": u.middle_name,
        "last_name": u.last_name,
        "full_name": f"{u.last_name} {u.first_name} {u.middle_name}".strip() or u.email,
        "phone": u.phone,
        "notify_email": u.notify_email or "",
        "timezone": u.timezone,
        "telegram_id": u.telegram_id,
        "role_id": u.role_id,
        "role_code": u.role.code,
        "role_name": u.role.name,
        "is_active": u.is_active,
        "permissions": perms,
    }


def _serialize_user_brief(u: User) -> dict:
    """Публичный минимальный профиль сотрудника для выпадающих списков назначения бригад (без ПДн и прав)."""
    return {
        "id": u.id,
        "full_name": f"{u.last_name} {u.first_name} {u.middle_name}".strip() or u.email,
        "role_id": u.role_id,
        "role_code": u.role.code,
        "role_name": u.role.name,
        "is_active": u.is_active,
    }


@router.post("/auth/login")
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    _check_login_rate_limit(ip)
    email = payload.email.strip().lower()
    user = (
        db.query(User)
        .options(joinedload(User.role))
        .filter(User.email == email)
        .first()
    )
    pwd_ok = bool(
        user
        and (
            verify_password(payload.password, user.password_hash)
            or verify_password(payload.password.strip(), user.password_hash)
        )
    )
    if not user or not pwd_ok:
        _record_login_failure(ip)
        raise HTTPException(status_code=401, detail="Неверный логин (email) или пароль")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Учётная запись отключена (включите её в разделе Пользователи)")

    _clear_login_failures(ip)
    token = create_access_token(user.id, user.email, user.role.code)
    write_audit(db, "Вход в систему", user=user, ip_address=ip, entity_type="auth")
    db.commit()
    return {"access_token": token, "user": _serialize_user(user)}


@router.get("/auth/me")
def me(user: User = Depends(get_current_user)):
    return _serialize_user(user)


@router.get("/users")
def list_users(
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    users = db.query(User).options(joinedload(User.role)).order_by(User.id).all()
    actor_perms = actor.role.permissions or {}
    can_see_full = actor.role.code == "admin" or actor_perms.get("users_manage") or actor_perms.get("rules_manage")
    if can_see_full:
        return [_serialize_user(u) for u in users]
    return [_serialize_user_brief(u) for u in users if u.is_active]


@router.post("/users")
def create_user(
    payload: UserUpsertRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("users_manage")),
):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="Пользователь с таким email уже существует")
    if not payload.password or len(payload.password.strip()) < 8:
        raise HTTPException(status_code=400, detail="Укажите пароль (минимум 8 символов)")

    u = User(
        email=email,
        password_hash=hash_password(payload.password),
        first_name=payload.first_name.strip(),
        middle_name=payload.middle_name.strip(),
        last_name=payload.last_name.strip(),
        phone=payload.phone.strip(),
        notify_email=(payload.notify_email or "").strip(),
        timezone=payload.timezone,
        telegram_id=payload.telegram_id,
        role_id=payload.role_id,
        is_active=payload.is_active,
    )
    db.add(u)
    db.flush()
    write_audit(
        db,
        f"Создан пользователь {email}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="user",
        entity_id=str(u.id),
    )
    db.commit()
    db.refresh(u)
    return _serialize_user(db.query(User).options(joinedload(User.role)).filter(User.id == u.id).first())


@router.put("/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpsertRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("users_manage")),
):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    email = payload.email.strip().lower()
    dup = db.query(User).filter(User.email == email, User.id != user_id).first()
    if dup:
        raise HTTPException(status_code=400, detail="Email уже занят другим пользователем")

    u.email = email
    u.first_name = payload.first_name.strip()
    u.middle_name = payload.middle_name.strip()
    u.last_name = payload.last_name.strip()
    u.phone = payload.phone.strip()
    u.notify_email = (payload.notify_email or "").strip()
    u.timezone = payload.timezone
    u.telegram_id = payload.telegram_id
    u.role_id = payload.role_id
    u.is_active = payload.is_active
    if payload.password and payload.password.strip():
        if len(payload.password.strip()) < 8:
            raise HTTPException(status_code=400, detail="Новый пароль должен содержать минимум 8 символов")
        u.password_hash = hash_password(payload.password.strip())

    write_audit(
        db,
        f"Обновлён пользователь {email}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="user",
        entity_id=str(u.id),
    )
    db.commit()
    return _serialize_user(db.query(User).options(joinedload(User.role)).filter(User.id == u.id).first())


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("users_manage")),
):
    if user_id == actor.id:
        raise HTTPException(status_code=400, detail="Нельзя удалить собственную учётную запись")

    u = db.query(User).options(joinedload(User.role)).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    if u.role and u.role.code == "admin":
        other_admins = (
            db.query(User)
            .join(Role, User.role_id == Role.id)
            .filter(Role.code == "admin", User.is_active == True, User.id != user_id)
            .count()
        )
        if other_admins < 1:
            raise HTTPException(status_code=400, detail="Нельзя удалить последнего активного администратора системы")

    email = u.email
    db.delete(u)
    write_audit(
        db,
        f"Удалён пользователь {email}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="user",
        entity_id=str(user_id),
    )
    db.commit()
    return {"status": "deleted", "id": user_id}


ROLE_SORT_ORDER = {"admin": 1, "engineer": 2, "dispatcher": 3, "brigade": 4, "viewer": 5}


@router.get("/roles")
def list_roles(
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    roles = db.query(Role).all()
    roles.sort(key=lambda r: (ROLE_SORT_ORDER.get(r.code, 99), r.id))
    return [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "is_system": r.is_system,
            "permissions": (
                {p: True for p in ALL_PERMISSIONS}
                if r.code == "admin"
                else {p: bool((r.permissions or {}).get(p, False)) for p in ALL_PERMISSIONS}
            ),
        }
        for r in roles
    ]


@router.put("/roles/{role_id}/permissions")
def update_role_permissions(
    role_id: int,
    payload: RolePermUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("users_manage")),
):
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="Роль не найдена")
    if role.code == "admin":
        raise HTTPException(status_code=400, detail="Права роли Администратор всегда полные")

    cleaned = {k: bool(payload.permissions.get(k, False)) for k in ALL_PERMISSIONS}
    role.permissions = cleaned
    write_audit(
        db,
        f"Обновлена матрица прав роли {role.name}",
        user=actor,
        ip_address=request.client.host if request.client else "",
        entity_type="role",
        entity_id=str(role.id),
        details=cleaned,
    )
    db.commit()
    return {"id": role.id, "code": role.code, "name": role.name, "permissions": role.permissions}
