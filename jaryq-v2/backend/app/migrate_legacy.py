import os
import secrets
from datetime import datetime
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
import pyodbc

from app.config import settings
from app.utils import logger
from app.database import Base, engine, SessionLocal
from app.models import (
    Role,
    User,
    Cabinet,
    StreetLight,
    FeederLine,
    AlertRule,
    VisibilitySensor,
    SystemSetting,
    Schedule,
)
from app.security import DEFAULT_ROLE_PERMISSIONS, hash_password


def fetch_mssql_switch_params() -> dict[int, int]:
    mapping: dict[int, int] = {}
    try:
        with pyodbc.connect(settings.MSSQL_ODBC_CONN, timeout=5) as conn:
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
                mapping[int(dev_id)] = int(param_id)
    except Exception as exc:
        logger.warning("Не удалось предзагрузить ParamID из MS SQL: %s", exc)
    return mapping


def init_schema_and_seed(import_legacy: bool = True):
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        existing_cols = {
            r[0]
            for r in conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'cabinets'")
            ).fetchall()
        }
        if "ctl_mode1" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN ctl_mode1 INTEGER DEFAULT 2"))
        if "ctl_mode2" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN ctl_mode2 INTEGER DEFAULT 0"))
        if "active_circuit" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN active_circuit INTEGER DEFAULT 1"))
        if "photorelay_mode" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN photorelay_mode BOOLEAN DEFAULT FALSE"))
        if "notes" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN notes TEXT DEFAULT ''"))
        if "sim_iccid" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN sim_iccid VARCHAR(32)"))
        if "sim_operator" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN sim_operator VARCHAR(32)"))
        if "sim_active_at" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN sim_active_at TIMESTAMP"))
        if "sim_phone" not in existing_cols:
            conn.execute(text("ALTER TABLE cabinets ADD COLUMN sim_phone VARCHAR(32)"))

        user_cols = {
            r[0]
            for r in conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'users'")
            ).fetchall()
        }
        if "notify_email" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN notify_email VARCHAR(128) DEFAULT ''"))

        rule_cols = {
            r[0]
            for r in conn.execute(
                text("SELECT column_name FROM information_schema.columns WHERE table_name = 'alert_rules'")
            ).fetchall()
        }
        if "notify_telegram_group" not in rule_cols:
            conn.execute(text("ALTER TABLE alert_rules ADD COLUMN notify_telegram_group BOOLEAN DEFAULT TRUE"))
        if "telegram_user_ids" not in rule_cols:
            conn.execute(text("ALTER TABLE alert_rules ADD COLUMN telegram_user_ids JSON DEFAULT '[]'::json"))

        # Дедупликация открытых инцидентов (если были) и создание частичного уникального индекса
        conn.execute(
            text(
                """
                UPDATE incidents i
                SET status = 'resolved', auto_resolved = TRUE, resolved_at = NOW(), updated_at = NOW()
                WHERE status IN ('active', 'acknowledged')
                  AND id NOT IN (
                      SELECT MAX(id)
                      FROM incidents
                      WHERE status IN ('active', 'acknowledged')
                      GROUP BY cabinet_id, rule_code
                  )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_open_incident_cab_rule
                ON incidents (cabinet_id, rule_code)
                WHERE status IN ('active', 'acknowledged')
                """
            )
        )
    db: Session = SessionLocal()
    try:
        # 1. Roles
        role_defs = [
            ("admin", "Администратор"),
            ("engineer", "Инженер АСУНО"),
            ("dispatcher", "Диспетчер"),
            ("brigade", "Бригада / Электрик"),
            ("viewer", "Наблюдатель ЖКХ"),
        ]
        role_map: dict[str, Role] = {}
        for code, name in role_defs:
            r = db.query(Role).filter(Role.code == code).first()
            if not r:
                r = Role(
                    code=code,
                    name=name,
                    is_system=True,
                    permissions=DEFAULT_ROLE_PERMISSIONS[code],
                )
                db.add(r)
                db.flush()
            role_map[code] = r

        # 2. System Settings
        db.query(SystemSetting).filter(SystemSetting.key == "safe_mode").delete(synchronize_session=False)
        default_settings = [
            ("email_enabled", "false", "Разрешить отправку Email-уведомлений об авариях"),
            ("telegram_enabled", "true", "Разрешить отправку уведомлений в Telegram-бот"),
            ("telegram_bot_token", "", "Токен Telegram-бота (от @BotFather)"),
            ("telegram_group_chat_id", "", "ID Telegram-группы / чатов для общих уведомлений (через запятую)"),
            ("custom_schedules_enabled", "false", "Разрешить автоматическое выполнение индивидуальных расписаний"),
            ("manual_fallback_enabled", "false", "Подстраховка расписанием Jaryq v2 для ШУНО, оставшихся в ручном режиме (CTLMODE=0)"),
            ("last_fallback_on_date", "", "Дата последнего вечернего авто-включения ручных ШУНО"),
            ("last_fallback_off_date", "", "Дата последнего утреннего авто-отключения ручных ШУНО"),
            ("mcc_on_time", "", "Текущее время включения по расписанию MCC Energy 6"),
            ("mcc_off_time", "", "Текущее время отключения по расписанию MCC Energy 6"),
            ("yesterday_kwh", "0", "Суточное потребление за вчера (кВт·ч)"),
            ("last_sync_at", "", "Время последней синхронизации телеметрии"),
            ("last_sync_error", "", "Последняя ошибка синхронизации"),
            ("mcc_watchdog_enabled", "true", "Авто-перезапуск служб MCC Energy 6 при зависании опроса (Watchdog)"),
            ("mcc_preventive_restart_enabled", "true", "Профилактический дневной перезапуск служб MCC раз в 5 суток / при ISS.log > 3 ГБ"),
            ("mcc_last_restart_at", "", "Время последнего перезапуска служб MCC Energy 6"),
            ("mcc_last_restart_reason", "", "Причина последнего перезапуска служб MCC Energy 6"),
        ]
        for k, v, desc in default_settings:
            if not db.query(SystemSetting).filter(SystemSetting.key == k).first():
                db.add(SystemSetting(key=k, value=v, description=desc))

        # 3. Default Alert Rules
        default_rules = [
            ("door_open", "Открыта дверь ШУНО", "door_open", 1.0, "critical", True, False, ""),
            ("conn_lost", "Потеряна связь с ШУНО (мин)", "conn_lost", 90.0, "warning", True, False, ""),
            ("voltage_high", "Превышение напряжения на фазе (В)", "voltage_high", 250.0, "warning", True, False, ""),
            ("voltage_low", "Пониженное напряжение на фазе (В)", "voltage_low", 180.0, "warning", True, False, ""),
            ("current_high_on", "Превышение уставки тока при ВКЛ (А)", "current_high_on", 1.0, "critical", True, False, ""),
            ("current_low_on", "Отключён автомат / обрыв фазы при ВКЛ (А)", "current_low_on", 0.2, "critical", True, False, ""),
            ("current_leak_off", "Несанкционированная нагрузка при ВЫКЛ (А)", "current_leak_off", 1.2, "critical", True, False, ""),
            ("off_lights", "Не горят светильники на линии (шт.)", "off_lights", 2.0, "warning", True, False, ""),
        ]
        for code, name, rtype, thr, sev, tg, em, rec in default_rules:
            if not db.query(AlertRule).filter(AlertRule.code == code).first():
                db.add(
                    AlertRule(
                        code=code,
                        name=name,
                        rule_type=rtype,
                        threshold=thr,
                        severity=sev,
                        is_active=True,
                        notify_telegram=tg,
                        notify_email=em,
                        email_recipients=rec,
                    )
                )

        # 4. Visibility Sensors (ready for external weather/visibility hardware integration)
        if db.query(VisibilitySensor).count() == 0:
            sensor_seeds = [
                ("VIS-01", "Датчик видимости №1 (Север)", "Северный въезд / трасса", 51.2680, 51.4150),
                ("VIS-02", "Датчик видимости №2 (Центр)", "пр. Назарбаева", 51.2120, 51.3670),
                ("VIS-03", "Датчик видимости №3 (Запад)", "мкр. Зачаганск", 51.1930, 51.2980),
                ("VIS-04", "Датчик видимости №4 (Восток)", "мкр. Женис / Промзона", 51.2450, 51.4560),
            ]
            for code, name, loc, lat, lon in sensor_seeds:
                db.add(
                    VisibilitySensor(
                        code=code,
                        name=name,
                        location_desc=loc,
                        lat=lat,
                        lon=lon,
                        visibility_km=None,
                        threshold_km=5.0,
                        status="standby",
                        api_key=secrets.token_hex(16),
                        is_active=True,
                    )
                )

        # 5. Default custom schedule example
        if db.query(Schedule).count() == 0:
            db.add(
                Schedule(
                    name="Гражданские сумерки (авто)",
                    mode="twilight",
                    on_time_str="18:30",
                    off_time_str="07:30",
                    on_offset_min=0,
                    off_offset_min=0,
                    circuit_mask=1,
                    is_active=True,
                )
            )

        db.commit()

        # 6. Migrate data from legacy ECOTEC if cabinets table is empty
        if import_legacy and db.query(Cabinet).count() == 0:
            print("[MIGRATE] Начинаю перенос данных из ECOTEC...")
            switch_param_map = fetch_mssql_switch_params()
            legacy_engine = create_engine(settings.LEGACY_POSTGRES_DSN)
            with legacy_engine.connect() as lconn:
                # Migrate Users
                l_users = lconn.execute(
                    text(
                        "SELECT email, firstname, secondname, familyname, time_zone, groups, status, pass "
                        "FROM login_table ORDER BY login_id"
                    )
                ).fetchall()
                seen_emails = set()
                for row in l_users:
                    email = (row[0] or "").strip().lower()
                    if not email or email in seen_emails:
                        continue
                    seen_emails.add(email)
                    grp = (row[5] or "employee").strip().lower()
                    if grp == "admin":
                        rcode = "admin"
                    elif grp == "department":
                        rcode = "viewer"
                    else:
                        rcode = "dispatcher"
                    raw_pass = row[7] if row[7] else secrets.token_urlsafe(12)
                    db.add(
                        User(
                            email=email,
                            password_hash=hash_password(raw_pass),
                            first_name=row[1] or "",
                            middle_name=row[2] or "",
                            last_name=row[3] or "",
                            timezone=row[4] or "+05",
                            role_id=role_map[rcode].id,
                            is_active=bool(row[6]) if row[6] is not None else True,
                        )
                    )

                # Ensure a brigade template account exists if none (with random initial password unless env set)
                if "brigade@oraljaryq.kz" not in seen_emails:
                    init_brigade_pwd = os.environ.get("INITIAL_BRIGADE_PASSWORD") or secrets.token_urlsafe(12)
                    db.add(
                        User(
                            email="brigade@oraljaryq.kz",
                            password_hash=hash_password(init_brigade_pwd),
                            first_name="Выездная",
                            middle_name="",
                            last_name="Бригада №1",
                            timezone="+05",
                            role_id=role_map["brigade"].id,
                            is_active=True,
                        )
                    )
                db.commit()

                # Migrate Cabinets (431 SHUNO)
                l_shunos = lconn.execute(
                    text(
                        """
                        SELECT dev_id, shuno_number, COALESCE(object_name, ''), COALESCE(address, ''),
                               COALESCE(lat, 51.233175), COALESCE(lon, 51.417403),
                               COALESCE(light_count, 0), COALESCE(rated_power, 0),
                               COALESCE(status, true), meter_sid, rcu_sid, switch_one_sid, switch_two_sid,
                               COALESCE(ph1_active, true), COALESCE(ph2_active, true), COALESCE(ph3_active, true),
                               COALESCE(ph1_amp, 0), COALESCE(ph2_amp, 0), COALESCE(ph3_amp, 0),
                               COALESCE(dimm_active, false), COALESCE(state, 'off'), COALESCE(door, 'close'),
                               COALESCE(con_state, 'online'), COALESCE(meter_read, 0), COALESCE(pwr_ap, 0),
                               COALESCE(pwr_pp, 0), COALESCE(pwr_u1, 0), COALESCE(pwr_u2, 0), COALESCE(pwr_u3, 0),
                               COALESCE(pwr_i1, 0), COALESCE(pwr_i2, 0), COALESCE(pwr_i3, 0),
                               COALESCE(off_lights, 0), on_time, off_time, time_stamp
                        FROM shuno_table
                        ORDER BY dev_id
                        """
                    )
                ).fetchall()

                valid_cabinet_ids = set()
                for s in l_shunos:
                    dev_id = int(s[0])
                    valid_cabinet_ids.add(dev_id)
                    sw1 = int(s[11]) if s[11] else None
                    sw2 = int(s[12]) if s[12] else None
                    db.add(
                        Cabinet(
                            id=dev_id,
                            shuno_number=int(s[1]),
                            object_name=s[2].strip(),
                            address=s[3].strip(),
                            lat=float(s[4]),
                            lon=float(s[5]),
                            light_count=int(s[6]),
                            rated_power=float(s[7]),
                            is_enabled=bool(s[8]),
                            meter_sid=int(s[9]) if s[9] else None,
                            rcu_sid=int(s[10]) if s[10] else None,
                            switch_one_sid=sw1,
                            switch_two_sid=sw2,
                            switch_one_param_id=switch_param_map.get(sw1) if sw1 else None,
                            switch_two_param_id=switch_param_map.get(sw2) if sw2 else None,
                            ph1_active=bool(s[13]),
                            ph2_active=bool(s[14]),
                            ph3_active=bool(s[15]),
                            ph1_amp=float(s[16]),
                            ph2_amp=float(s[17]),
                            ph3_amp=float(s[18]),
                            dimm_active=bool(s[19]),
                            state="on" if str(s[20]).lower() == "on" else "off",
                            door_open=(str(s[21]).lower() == "open"),
                            online_status="lost" if str(s[22]).lower() == "lost" else "online",
                            meter_read=float(s[23]),
                            pwr_ap=float(s[24]),
                            pwr_pp=float(s[25]),
                            u1=float(s[26]),
                            u2=float(s[27]),
                            u3=float(s[28]),
                            i1=float(s[29]),
                            i2=float(s[30]),
                            i3=float(s[31]),
                            off_lights=max(0, int(s[32])),
                            mcc_on_time=s[33],
                            mcc_off_time=s[34],
                            telemetry_at=s[35],
                        )
                    )
                db.commit()
                db.execute(
                    text("SELECT setval(pg_get_serial_sequence('cabinets', 'id'), COALESCE((SELECT MAX(id) FROM cabinets), 1));")
                )
                db.commit()
                print(f"[MIGRATE] Перенесено ШУНО: {len(valid_cabinet_ids)}")

                # Migrate Street Lights (10,616)
                l_lights = lconn.execute(
                    text(
                        """
                        SELECT light_id, shuno_id, COALESCE(light_number, 1), COALESCE(light_model, 'Без названия'),
                               COALESCE(rated_power, 0), lat, lon, COALESCE(state, 'off'), COALESCE(status, true)
                        FROM light_table
                        WHERE lat IS NOT NULL AND lon IS NOT NULL
                        ORDER BY light_id
                        """
                    )
                ).fetchall()

                batch = []
                skipped = 0
                for lt in l_lights:
                    cab_id = int(lt[1])
                    if cab_id not in valid_cabinet_ids:
                        skipped += 1
                        continue
                    batch.append(
                        StreetLight(
                            id=int(lt[0]),
                            cabinet_id=cab_id,
                            light_number=int(lt[2]),
                            model=str(lt[3]).strip() or "Без названия",
                            rated_power=float(lt[4]),
                            lat=float(lt[5]),
                            lon=float(lt[6]),
                            circuit=1,
                            state="on" if str(lt[7]).lower() == "on" else "off",
                            is_active=bool(lt[8]),
                        )
                    )
                    if len(batch) >= 2000:
                        db.bulk_save_objects(batch)
                        db.commit()
                        batch.clear()
                if batch:
                    db.bulk_save_objects(batch)
                    db.commit()

                db.execute(
                    text("SELECT setval(pg_get_serial_sequence('street_lights', 'id'), COALESCE((SELECT MAX(id) FROM street_lights), 1));")
                )
                db.commit()
                print(f"[MIGRATE] Перенесено светильников: {len(l_lights) - skipped} (пропущено сирот: {skipped})")

                # Migrate Feeder Lines from light_line if present
                try:
                    l_lines = lconn.execute(
                        text("SELECT shuno_id, lat, lng FROM light_line WHERE lat IS NOT NULL AND lng IS NOT NULL ORDER BY shuno_id, light_id")
                    ).fetchall()
                    by_cab: dict[int, list[list[float]]] = {}
                    for sh_id, lat, lng in l_lines:
                        cid = int(sh_id)
                        if cid in valid_cabinet_ids:
                            by_cab.setdefault(cid, []).append([float(lat), float(lng)])
                    for cid, coords in by_cab.items():
                        if len(coords) >= 2:
                            db.add(
                                FeederLine(
                                    cabinet_id=cid,
                                    name="Линия 1 (импорт)",
                                    circuit=1,
                                    color="#f59e0b",
                                    coordinates=coords,
                                )
                            )
                    db.commit()
                    print(f"[MIGRATE] Перенесено фидерных линий: {len(by_cab)}")
                except Exception as exc:
                    print(f"[WARN] Пропуск импорта light_line: {exc}")

            legacy_engine.dispose()
    finally:
        db.close()


if __name__ == "__main__":
    init_schema_and_seed(import_legacy=True)
    print("[OK] База данных jaryq_v2 готова.")
