import unittest
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from app.models import AlertRule, Cabinet, Incident, Schedule
from app.routers.incidents_orders import _detect_image_ext
from app.sync_worker import SyncWorker, compute_off_lights_estimate
from app.utils import parse_dt_optional


class _DummyQuery:
    def __init__(self, items):
        self._items = items

    def filter(self, *args, **kwargs):
        return self

    def all(self):
        return self._items


class _DummySession:
    def __init__(self, schedules=None, groups=None):
        self.schedules = schedules or []
        self.groups = groups or []
        self.added = []

    def query(self, model):
        if model is Schedule:
            return _DummyQuery(self.schedules)
        return _DummyQuery(self.groups)

    def add(self, obj):
        self.added.append(obj)

    def flush(self):
        pass


class CoreLogicTests(unittest.TestCase):
    def _make_cabinet(self, **overrides) -> Cabinet:
        defaults = dict(
            id=1,
            shuno_number=101,
            object_name="ТП-101 <Тест>",
            address="ул. Тестовая & 1",
            light_count=20,
            rated_power=150.0,
            is_enabled=True,
            active_circuit=1,
            photorelay_mode=False,
            ph1_active=True,
            ph2_active=True,
            ph3_active=True,
            ph1_amp=10.0,
            ph2_amp=10.0,
            ph3_amp=10.0,
            power1=1,
            power2=0,
            current1=1,
            current2=0,
            ctl_mode1=2,
            ctl_mode2=0,
            state="on",
            online_status="online",
            door_open=False,
            u1=225.0,
            u2=225.0,
            u3=225.0,
            i1=10.0,
            i2=10.0,
            i3=10.0,
            pwr_pp=6.75,
            off_lights=0,
            schedule_mode="mcc_default",
        )
        defaults.update(overrides)
        return Cabinet(**defaults)

    def test_off_lights_two_sided_voltage_compensation(self):
        cab = self._make_cabinet(light_count=30, ph1_amp=10.0, ph2_amp=10.0, ph3_amp=10.0)
        # При повышенном U=245В номинальный ток снижается (~27.55 А), поэтому 25.5 А — норма (в пределах 10%)
        est_hi, _, i_nom_hi, is_norm_hi = compute_off_lights_estimate(cab, 8.5, 8.5, 8.5, 245.0, 245.0, 245.0, 6.2)
        self.assertTrue(is_norm_hi)
        self.assertEqual(est_hi, 0)
        self.assertLess(i_nom_hi, 30.0)

        # При пониженном U=200В LED-драйверы потребляют больше (~33.75 А); ток 28.0 А — уже просадка > 10%
        est_lo, _, i_nom_lo, is_norm_lo = compute_off_lights_estimate(cab, 9.3, 9.3, 9.4, 200.0, 200.0, 200.0, 5.6)
        self.assertGreater(i_nom_lo, 30.0)
        self.assertFalse(is_norm_lo)
        self.assertGreaterEqual(est_lo, 4)

    def test_breaker_trip_detected_and_html_escaped(self):
        worker = SyncWorker()
        now = datetime(2026, 12, 16, 21, 0, 0)
        cab = self._make_cabinet(
            i1=10.0,
            i2=0.0,  # Обрыв / выбит автомат на Ф2
            i3=10.0,
            telemetry_at=now - timedelta(minutes=2),
            mcc_on_time=datetime(2026, 12, 16, 17, 30, 0),
            mcc_off_time=datetime(2026, 12, 16, 8, 30, 0),
        )
        rule = AlertRule(
            id=6,
            code="current_low_on",
            name="Отключён автомат",
            rule_type="current_low_on",
            threshold=0.2,
            severity="critical",
            is_active=True,
            notify_telegram=True,
            notify_telegram_group=True,
        )
        db = _DummySession()
        inc_index = {}
        tg_out = {}
        email_out = {}

        worker._evaluate_cabinet_rules(
            db=db,
            cab=cab,
            rules={"current_low_on": rule},
            inc_index=inc_index,
            now=now,
            meter_fresh_after_switch=True,
            evening_on_dt=datetime(2026, 12, 16, 17, 30, 0),
            tg_out=tg_out,
            email_out=email_out,
            tg_group_ids=[-100999],
            user_tg_map={},
        )
        self.assertIn((cab.id, "current_low_on"), inc_index)
        msg_line = tg_out[-100999][0]
        # Проверяем, что опасные символы < > & экранированы для Telegram HTML
        self.assertIn("&lt;Тест&gt;", msg_line)
        self.assertNotIn("<Тест>", msg_line)

    def test_voltage_low_clears_when_cabinet_turns_off_even_with_residual_current(self):
        worker = SyncWorker()
        now = datetime(2026, 12, 16, 9, 0, 0)
        cab = self._make_cabinet(state="off", i1=2.5, i2=0.0, i3=0.0)
        rule = AlertRule(
            id=4,
            code="voltage_low",
            name="Пониженное U",
            rule_type="voltage_low",
            threshold=180.0,
            severity="warning",
            is_active=True,
        )
        existing_inc = Incident(
            id=99,
            rule_id=4,
            rule_code="voltage_low",
            cabinet_id=cab.id,
            title="Пониженное U",
            status="active",
            opened_at=now - timedelta(hours=3),
            updated_at=now - timedelta(hours=3),
        )
        inc_index = {(cab.id, "voltage_low"): existing_inc}
        worker._evaluate_cabinet_rules(
            db=_DummySession(),
            cab=cab,
            rules={"voltage_low": rule},
            inc_index=inc_index,
            now=now,
            meter_fresh_after_switch=True,
            evening_on_dt=now - timedelta(hours=15),
            tg_out={},
            email_out={},
            tg_group_ids=[],
            user_tg_map={},
        )
        self.assertEqual(existing_inc.status, "resolved")
        self.assertTrue(existing_inc.auto_resolved)

    def test_lost_cabinet_auto_resolves_stale_electrical_incidents_but_keeps_door_and_conn(self):
        worker = SyncWorker()
        now = datetime(2026, 12, 16, 23, 20, 0)
        cab = self._make_cabinet(online_status="lost", door_open=True, off_lights=5)
        rules = {
            "conn_lost": AlertRule(id=2, code="conn_lost", name="Нет связи", rule_type="conn_lost", threshold=60.0, severity="warning", is_active=True),
            "door_open": AlertRule(id=1, code="door_open", name="Дверь", rule_type="door_open", threshold=1.0, severity="critical", is_active=True),
            "current_high_on": AlertRule(id=5, code="current_high_on", name="Ток", rule_type="current_high_on", threshold=1.0, severity="critical", is_active=True),
        }
        inc_cur = Incident(id=10, rule_id=5, rule_code="current_high_on", cabinet_id=cab.id, title="Ток", status="active", opened_at=now - timedelta(days=5), updated_at=now)
        inc_door = Incident(id=11, rule_id=1, rule_code="door_open", cabinet_id=cab.id, title="Дверь", status="active", opened_at=now - timedelta(days=5), updated_at=now)
        inc_index = {(cab.id, "current_high_on"): inc_cur, (cab.id, "door_open"): inc_door}

        worker._evaluate_cabinet_rules(
            db=_DummySession(),
            cab=cab,
            rules=rules,
            inc_index=inc_index,
            now=now,
            meter_fresh_after_switch=False,
            evening_on_dt=now - timedelta(hours=5),
            tg_out={},
            email_out={},
            tg_group_ids=[],
            user_tg_map={},
        )
        self.assertEqual(inc_cur.status, "resolved")
        self.assertTrue(inc_cur.auto_resolved)
        self.assertEqual(cab.off_lights, 0)
        self.assertEqual(inc_door.status, "active")
        self.assertIn((cab.id, "conn_lost"), inc_index)

    def test_image_magic_bytes_and_date_parser(self):
        self.assertEqual(_detect_image_ext(b"\xff\xd8\xff\xe0\x00\x10JFIF"), "jpg")
        self.assertEqual(_detect_image_ext(b"\x89PNG\r\n\x1a\n\x00\x00"), "png")
        self.assertEqual(_detect_image_ext(b"RIFF\x24\x00\x00\x00WEBP"), "webp")
        self.assertIsNone(_detect_image_ext(b"MZ\x90\x00\x03\x00\x00\x00"))
        dt_eod = parse_dt_optional("2026-12-16", end_of_day=True)
        self.assertEqual(dt_eod, datetime(2026, 12, 16, 23, 59, 59))


class AsyncScheduleTests(unittest.IsolatedAsyncioTestCase):
    async def test_custom_schedule_fires_inside_20min_window_and_skips_disabled_or_photorelay(self):
        worker = SyncWorker()
        sch = Schedule(
            id=10,
            name="Парк",
            mode="fixed",
            on_time_str="18:30",
            off_time_str="07:30",
            circuit_mask=0,
            is_active=True,
            last_on_date=None,
            last_off_date=None,
        )
        c_ok = Cabinet(id=1, shuno_number=1, is_enabled=True, photorelay_mode=False, schedule_mode="custom", custom_schedule_id=10)
        c_dis = Cabinet(id=2, shuno_number=2, is_enabled=False, photorelay_mode=False, schedule_mode="custom", custom_schedule_id=10)
        c_pho = Cabinet(id=3, shuno_number=3, is_enabled=True, photorelay_mode=True, schedule_mode="custom", custom_schedule_id=10)

        db = _DummySession(schedules=[sch], groups=[])
        # Имитируем задержку цикла: время уже 18:31:12 (минута 18:30 прошла!)
        late_now = datetime(2026, 12, 16, 18, 31, 12)

        with patch("app.sync_worker.control_service.enqueue_commands", new_callable=AsyncMock) as mock_enq:
            await worker._run_custom_schedules(db, [c_ok, c_dis, c_pho], late_now)
            mock_enq.assert_awaited_once_with(db, [1], [0], "ON", source="schedule")
            self.assertEqual(sch.last_on_date, "2026-12-16")


if __name__ == "__main__":
    unittest.main()
