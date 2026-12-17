from datetime import datetime
from typing import Optional, List, Dict, Any
from sqlalchemy import (
    String,
    Integer,
    BigInteger,
    Float,
    Boolean,
    DateTime,
    Text,
    ForeignKey,
    JSON,
    UniqueConstraint,
    Index,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.database import Base


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=True)
    permissions: Mapped[Dict[str, bool]] = mapped_column(JSON, default=dict)

    users: Mapped[List["User"]] = relationship("User", back_populates="role")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    first_name: Mapped[str] = mapped_column(String(64), default="")
    middle_name: Mapped[str] = mapped_column(String(64), default="")
    last_name: Mapped[str] = mapped_column(String(64), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    notify_email: Mapped[str] = mapped_column(String(128), default="")
    timezone: Mapped[str] = mapped_column(String(16), default="+05")
    telegram_id: Mapped[Optional[int]] = mapped_column(BigInteger, unique=True, nullable=True, index=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    role: Mapped["Role"] = relationship("Role", back_populates="users")


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    mode: Mapped[str] = mapped_column(String(24), default="twilight")  # fixed | twilight
    on_time_str: Mapped[str] = mapped_column(String(8), default="19:00")
    off_time_str: Mapped[str] = mapped_column(String(8), default="07:00")
    on_offset_min: Mapped[int] = mapped_column(Integer, default=0)
    off_offset_min: Mapped[int] = mapped_column(Integer, default=0)
    circuit_mask: Mapped[int] = mapped_column(Integer, default=1)  # 1=c1, 2=c2, 3=both
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_on_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    last_off_date: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class Cabinet(Base):
    __tablename__ = "cabinets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    shuno_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    object_name: Mapped[str] = mapped_column(String(120), default="")
    address: Mapped[str] = mapped_column(String(255), default="")
    lat: Mapped[float] = mapped_column(Float, default=51.233175)
    lon: Mapped[float] = mapped_column(Float, default=51.417403)

    light_count: Mapped[int] = mapped_column(Integer, default=0)
    rated_power: Mapped[float] = mapped_column(Float, default=0.0)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    meter_sid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    rcu_sid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)
    switch_one_sid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    switch_two_sid: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    switch_one_param_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    switch_two_param_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    active_circuit: Mapped[int] = mapped_column(Integer, default=1)  # 1=Цепь 1, 2=Цепь 2, 3=Обе цепи (1+2)

    ph1_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ph2_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ph3_active: Mapped[bool] = mapped_column(Boolean, default=True)
    ph1_amp: Mapped[float] = mapped_column(Float, default=0.0)
    ph2_amp: Mapped[float] = mapped_column(Float, default=0.0)
    ph3_amp: Mapped[float] = mapped_column(Float, default=0.0)
    dimm_active: Mapped[bool] = mapped_column(Boolean, default=False)

    schedule_mode: Mapped[str] = mapped_column(String(24), default="mcc_default")  # mcc_default | custom
    custom_schedule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True)

    # Cached telemetry & state
    power1: Mapped[int] = mapped_column(Integer, default=0)
    power2: Mapped[int] = mapped_column(Integer, default=0)
    current1: Mapped[int] = mapped_column(Integer, default=0)
    current2: Mapped[int] = mapped_column(Integer, default=0)
    ctl_mode1: Mapped[int] = mapped_column(Integer, default=2)  # 0=Ручной, 1=Авто(сервер), 2=Авто(устройство)
    ctl_mode2: Mapped[int] = mapped_column(Integer, default=0)
    photorelay_mode: Mapped[bool] = mapped_column(Boolean, default=False)  # Работает через фотореле (независимо от ENERGY)
    state: Mapped[str] = mapped_column(String(16), default="off")  # on | off
    online_status: Mapped[str] = mapped_column(String(16), default="online")  # online | lost
    door_open: Mapped[bool] = mapped_column(Boolean, default=False)

    meter_read: Mapped[float] = mapped_column(Float, default=0.0)
    pwr_ap: Mapped[float] = mapped_column(Float, default=0.0)
    pwr_pp: Mapped[float] = mapped_column(Float, default=0.0)
    u1: Mapped[float] = mapped_column(Float, default=0.0)
    u2: Mapped[float] = mapped_column(Float, default=0.0)
    u3: Mapped[float] = mapped_column(Float, default=0.0)
    i1: Mapped[float] = mapped_column(Float, default=0.0)
    i2: Mapped[float] = mapped_column(Float, default=0.0)
    i3: Mapped[float] = mapped_column(Float, default=0.0)

    off_lights: Mapped[int] = mapped_column(Integer, default=0)
    mcc_on_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    mcc_off_time: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    telemetry_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    state_updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")

    # SIM-карта модема ШУНО (ICCID/оператор/дата активности из MS SQL SimCards; телефон — ручной ввод)
    sim_iccid: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sim_operator: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    sim_active_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    sim_phone: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)


class CabinetMaintenanceLog(Base):
    """Ручной журнал обслуживания ШУНО (история замены узлов и комплектующих для аналитики)."""

    __tablename__ = "cabinet_maintenance_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    parts: Mapped[List[str]] = mapped_column(JSON, default=list)
    comment: Mapped[str] = mapped_column(Text, default="")
    performed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name: Mapped[str] = mapped_column(String(128), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class CabinetGroup(Base):
    __tablename__ = "cabinet_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(255), default="")
    color: Mapped[str] = mapped_column(String(16), default="#0ea5e9")
    schedule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("schedules.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    items: Mapped[List["CabinetGroupItem"]] = relationship(
        "CabinetGroupItem", back_populates="group", cascade="all, delete-orphan"
    )


class CabinetGroupItem(Base):
    __tablename__ = "cabinet_group_items"
    __table_args__ = (UniqueConstraint("group_id", "cabinet_id", name="uq_group_cabinet"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("cabinet_groups.id", ondelete="CASCADE"), nullable=False)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)

    group: Mapped["CabinetGroup"] = relationship("CabinetGroup", back_populates="items")


class StreetLight(Base):
    __tablename__ = "street_lights"
    __table_args__ = (Index("ix_street_lights_cabinet_id", "cabinet_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)
    light_number: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[str] = mapped_column(String(80), default="Без названия")
    rated_power: Mapped[float] = mapped_column(Float, default=0.0)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lon: Mapped[float] = mapped_column(Float, nullable=False)
    circuit: Mapped[int] = mapped_column(Integer, default=1)
    phase: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String(16), default="off")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class FeederLine(Base):
    __tablename__ = "feeder_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), default="Фидер 1")
    circuit: Mapped[int] = mapped_column(Integer, default=1)
    color: Mapped[str] = mapped_column(String(16), default="#f59e0b")
    coordinates: Mapped[List[List[float]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class CommandLog(Base):
    __tablename__ = "command_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name: Mapped[str] = mapped_column(String(128), default="Система")
    source: Mapped[str] = mapped_column(String(24), default="web")  # web | schedule
    circuit: Mapped[int] = mapped_column(Integer, default=1)  # 1 | 2
    action: Mapped[str] = mapped_column(String(8), nullable=False)  # ON | OFF
    param_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    soap_status: Mapped[str] = mapped_column(String(24), default="pending")  # pending | sent | failed
    soap_response: Mapped[str] = mapped_column(Text, default="")
    relay_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    current_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    rule_type: Mapped[str] = mapped_column(String(48), nullable=False)
    # door_open | conn_lost | voltage_high | voltage_low | current_high_on | current_low_on | current_leak_off | off_lights
    threshold: Mapped[float] = mapped_column(Float, default=0.0)
    severity: Mapped[str] = mapped_column(String(16), default="warning")  # critical | warning
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_telegram: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_telegram_group: Mapped[bool] = mapped_column(Boolean, default=True)
    telegram_user_ids: Mapped[List[int]] = mapped_column(JSON, default=list)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=False)
    email_recipients: Mapped[str] = mapped_column(String(255), default="")


class Incident(Base):
    __tablename__ = "incidents"
    __table_args__ = (
        Index("ix_incidents_status_cabinet", "status", "cabinet_id"),
        Index(
            "uq_open_incident_cab_rule",
            "cabinet_id",
            "rule_code",
            unique=True,
            postgresql_where=text("status IN ('active', 'acknowledged')"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("alert_rules.id", ondelete="SET NULL"), nullable=True)
    rule_code: Mapped[str] = mapped_column(String(48), default="custom", index=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), default="warning")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    details: Mapped[str] = mapped_column(String(255), default="")
    phase: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    measured_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active")  # active | acknowledged | resolved
    auto_resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    notified_telegram: Mapped[bool] = mapped_column(Boolean, default=False)
    notified_email: Mapped[bool] = mapped_column(Boolean, default=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    acknowledged_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    acknowledged_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class WorkOrder(Base):
    __tablename__ = "work_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cabinet_id: Mapped[int] = mapped_column(ForeignKey("cabinets.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(16), default="normal")  # low | normal | high | urgent
    status: Mapped[str] = mapped_column(String(24), default="new", index=True)  # new | in_progress | completed | cancelled
    assigned_to_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    resolution_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    incidents: Mapped[List["WorkOrderIncident"]] = relationship(
        "WorkOrderIncident", back_populates="work_order", cascade="all, delete-orphan"
    )
    comments: Mapped[List["WorkOrderComment"]] = relationship(
        "WorkOrderComment", back_populates="work_order", cascade="all, delete-orphan"
    )
    photos: Mapped[List["WorkOrderPhoto"]] = relationship(
        "WorkOrderPhoto", back_populates="work_order", cascade="all, delete-orphan"
    )


class WorkOrderIncident(Base):
    __tablename__ = "work_order_incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False)

    work_order: Mapped["WorkOrder"] = relationship("WorkOrder", back_populates="incidents")


class WorkOrderComment(Base):
    __tablename__ = "work_order_comments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    author_name: Mapped[str] = mapped_column(String(120), default="")
    source: Mapped[str] = mapped_column(String(16), default="web")
    body: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    work_order: Mapped["WorkOrder"] = relationship("WorkOrder", back_populates="comments")


class WorkOrderPhoto(Base):
    __tablename__ = "work_order_photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    work_order_id: Mapped[int] = mapped_column(ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    file_path: Mapped[str] = mapped_column(String(255), nullable=False)
    caption: Mapped[str] = mapped_column(String(255), default="")
    source: Mapped[str] = mapped_column(String(16), default="web")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    work_order: Mapped["WorkOrder"] = relationship("WorkOrder", back_populates="photos")


class VisibilitySensor(Base):
    __tablename__ = "visibility_sensors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    location_desc: Mapped[str] = mapped_column(String(200), default="")
    lat: Mapped[float] = mapped_column(Float, default=51.233175)
    lon: Mapped[float] = mapped_column(Float, default=51.417403)
    visibility_km: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    threshold_km: Mapped[float] = mapped_column(Float, default=5.0)
    temperature_c: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    humidity_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="standby")  # online | offline | standby
    api_key: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class VisibilityReading(Base):
    __tablename__ = "visibility_readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sensor_id: Mapped[int] = mapped_column(ForeignKey("visibility_sensors.id", ondelete="CASCADE"), nullable=False, index=True)
    visibility_km: Mapped[float] = mapped_column(Float, nullable=False)
    temperature_c: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    humidity_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_email: Mapped[str] = mapped_column(String(128), default="system")
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(160), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(48), default="")
    entity_id: Mapped[str] = mapped_column(String(48), default="")
    details: Mapped[Dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
    description: Mapped[str] = mapped_column(String(255), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
