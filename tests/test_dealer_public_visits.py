import datetime as dt
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from support import application_module
from modules.dealer import public_visits
from modules.tuning_schedule import repository as schedule


class DealerPublicVisitsTests(unittest.TestCase):
    day = "2030-06-08"
    now = dt.datetime(2030, 6, 8, 10, 4, tzinfo=public_visits.MOSCOW)
    auth = {"Authorization": "Bearer test-tuning"}
    host_name = public_visits.VISIT_HOST_NAME

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = patch.multiple(
            application_module,
            DB_PATH=str(Path(directory.name) / "visits.db"),
            DEALER_VISIT_HOST_EMPLOYEE_ID="",
            DEALER_VISIT_WEBHOOK_SECRET="",
            TUNING_SITE_WEBHOOK_SECRET="test-tuning",
        )
        self.addCleanup(settings.stop)
        settings.start()
        clock = patch.object(public_visits, "_moscow_now", return_value=self.now)
        self.addCleanup(clock.stop)
        clock.start()
        application_module.init_db()
        self.app = application_module.app
        self.client = self.app.test_client()
        with self.app.app_context():
            db = application_module.get_db()
            self.host = self.add_employee(db, self.host_name)
            self.other = self.add_employee(db, "Другой сотрудник")
            self.profile_id = db.execute(
                "INSERT INTO tuning_boat_profiles (equipment_type, model_key, model_name, created_at, updated_at) "
                "VALUES ('boat', 'fx maran', 'FX Maran', 'test', 'test')"
            ).lastrowid
            db.commit()

    @staticmethod
    def add_employee(db, name):
        employee_id = db.execute(
            "INSERT INTO employees (name, created_at) VALUES (?, 'test')", (name,)
        ).lastrowid
        db.execute(
            "INSERT INTO employee_positions (employee_id, position, created_at) VALUES (?, 'Тюнингмэн', 'test')",
            (employee_id,),
        )
        return employee_id

    def login_admin(self):
        with self.client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_name"] = "Администратор"

    def payload(self, **overrides):
        return {
            "request_id": "site-visit-123",
            "visit_date": self.day,
            "name": "Клиент для теста",
            "phone": "+7 (921) 000-00-00",
            "boat_model": "fx  maran",
            "message": "Семейный просмотр",
            "source_url": "https://bodrbo-tuning.ru/boats/fx-maran",
            "submitted_at": "2030-06-08T07:00:00Z",
            **overrides,
        }

    def book(self, headers=None, **overrides):
        return self.client.post(
            public_visits.PATH, json=self.payload(**overrides), headers=self.auth if headers is None else headers,
        )

    def test_authentication_fallback_override_and_retired_availability(self):
        unauthorized = self.book(headers={})
        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(unauthorized.headers["WWW-Authenticate"], "Bearer")
        with patch.object(application_module, "DEALER_VISIT_WEBHOOK_SECRET", "test-dealer"):
            self.assertEqual(self.book().status_code, 401)
            self.assertEqual(self.book(headers={"Authorization": "Bearer test-dealer"}).status_code, 201)
        with patch.object(application_module, "TUNING_SITE_WEBHOOK_SECRET", None):
            self.assertEqual(self.book().get_json()["error"], "integration_not_configured")
        self.assertEqual(self.client.get(public_visits.PATH + "/availability", headers=self.auth).status_code, 404)

    def test_booking_with_no_shift_has_a_host_and_event_but_no_calendar_task(self):
        result = self.book()
        self.assertEqual(result.status_code, 201, result.get_json())
        ack = result.get_json()
        self.assertEqual(ack, {
            "ok": True, "duplicate": False, "order_id": ack["order_id"], "event_id": ack["event_id"],
            "visit_date": self.day,
        })
        with self.app.app_context():
            db = application_module.get_db()
            order = db.execute("SELECT * FROM dealer_orders WHERE id = ?", (ack["order_id"],)).fetchone()
            self.assertEqual((order["status"], order["total"]), ("viewing_scheduled", 0))
            item = db.execute("SELECT * FROM dealer_order_items WHERE order_id = ?", (order["id"],)).fetchone()
            self.assertEqual((item["kind"], item["name"], item["profile_id"]), ("boat", "FX Maran", self.profile_id))
            event = db.execute("SELECT * FROM order_events WHERE id = ?", (ack["event_id"],)).fetchone()
            self.assertEqual((event["order_kind"], event["order_id"], event["kind"]), ("dealer", order["id"], "visit"))
            self.assertEqual((event["host_employee"], event["text"]), (self.host_name, "Семейный просмотр"))
            self.assertEqual((event["event_date"], event["event_time"]), (self.day, ""))
            self.assertIsNone(event["duration_minutes"])
            self.assertIsNone(event["schedule_task_id"])
            self.assertEqual(schedule.list_day_crew_ids(db, self.day), [])
            self.assertEqual(schedule.list_day_tasks(db, self.day), [])

        repeat = self.book(submitted_at="2030-06-08T07:01:00Z")
        self.assertEqual(repeat.status_code, 200)
        self.assertEqual(repeat.get_json(), {**ack, "duplicate": True})
        self.assertEqual(self.book(visit_date="2030-06-09").get_json()["error"], "request_id_conflict")

    def test_tasks_breaks_and_days_off_do_not_block_date_requests(self):
        with self.app.app_context():
            db = application_module.get_db()
            task = schedule.create_task(db, None, self.host_name, "Работа", 0, "", "test")
            schedule.add_task_day(db, task, self.day, "10:00", 10)
            schedule.add_break(db, self.day, self.host, "09:00", "21:00", "dayoff", "test")
            db.commit()
        self.assertEqual(self.book().status_code, 201)
        self.assertEqual(self.book(request_id="other").status_code, 201)
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(len(schedule.list_day_tasks(db, self.day)), 1)
            self.assertEqual(schedule.list_day_crew_ids(db, self.day), [])

    def test_admin_can_confirm_in_place_and_schedule_only_once(self):
        ack = self.book().get_json()
        path = f"/events/{ack['event_id']}/confirm-visit"
        order_url = f"/dealer/orders/{ack['order_id']}"
        self.assertEqual(self.client.post(path, data={"event_time": "13:15"}).status_code, 302)
        self.login_admin()
        pending = self.client.get(order_url).get_data(as_text=True)
        self.assertIn("Время уточняется по телефону.", pending)
        self.assertIn("Указать время визита", pending)
        self.assertIn(path, pending)
        self.assertEqual(self.client.post(path, data={"event_time": "25:00"}).status_code, 302)
        self.assertIn("Время уточняется по телефону.", self.client.get(order_url).get_data(as_text=True))
        agreed_day = "2030-06-09"
        response = self.client.post(path, data={
            "event_date": agreed_day, "event_time": "13:15", "duration_minutes": "90",
        })
        self.assertTrue(response.headers["Location"].endswith(order_url + f"#event-{ack['event_id']}"))
        confirmed = self.client.get(order_url).get_data(as_text=True)
        self.assertIn("13:15–14:45", confirmed)
        self.assertIn("задача в расписании", confirmed)
        self.assertNotIn("Время уточняется по телефону.", confirmed)
        self.assertEqual(self.client.post(path, data={"event_time": "14:00"}).status_code, 302)
        with self.app.app_context():
            db = application_module.get_db()
            (event,) = db.execute("SELECT * FROM order_events").fetchall()
            self.assertEqual((event["id"], event["event_date"], event["event_time"], event["duration_minutes"]),
                             (ack["event_id"], agreed_day, "13:15", 90))
            self.assertEqual(event["host_employee"], self.host_name)
            (task,) = schedule.list_day_tasks(db, agreed_day)
            self.assertEqual((task["task_id"], task["start_time"], task["planned_hours"]),
                             (event["schedule_task_id"], "13:15", 1.5))
        self.assertEqual(self.book().get_json(), {**ack, "duplicate": True})

    def test_failed_calendar_update_leaves_pending_event_and_no_task(self):
        ack = self.book().get_json()
        self.login_admin()
        with self.app.app_context():
            db = application_module.get_db()
            db.execute("CREATE TRIGGER reject_update BEFORE UPDATE OF event_time ON order_events "
                       "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.client.post(f"/events/{ack['event_id']}/confirm-visit", data={"event_time": "13:00"})
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(schedule.list_day_tasks(db, self.day), [])
            self.assertEqual(schedule.list_day_crew_ids(db, self.day), [])
            self.assertEqual(db.execute("SELECT event_time FROM order_events").fetchone()[0], "")

    def test_only_accepts_moscow_dates_within_sixty_days_and_requires_a_model(self):
        for fields in (
            {"visit_date": "2030-06-07"}, {"visit_date": "2030-08-08"}, {"visit_date": "2030-02-31"},
            {"visit_date": "20300608"}, {"visit_date": None, "slot_id": self.day + "T11:00"},
            {"phone": "не телефон"}, {"boat_model": ""}, {"boat_profile_id": True},
        ):
            with self.subTest(fields=fields):
                self.assertEqual(self.book(**fields).status_code, 400)
        self.assertEqual(self.book(visit_date="2030-08-07").status_code, 201)

    def test_host_missing_and_configured_id_and_deleted_event(self):
        with patch.object(application_module, "DEALER_VISIT_HOST_EMPLOYEE_ID", "9999999"):
            self.assertEqual(self.book().get_json()["error"], "host_unavailable")
        with self.app.app_context():
            db = application_module.get_db()
            db.execute("UPDATE employees SET deleted_at = 'test' WHERE id = ?", (self.host,))
            db.commit()
        self.assertEqual(self.book().status_code, 503)
        with patch.object(application_module, "DEALER_VISIT_HOST_EMPLOYEE_ID", str(self.other)):
            self.assertEqual(self.book().status_code, 201)
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(db.execute("SELECT host_employee FROM order_events").fetchone()[0], "Другой сотрудник")
            db.execute("DELETE FROM order_events")
            db.commit()
        self.assertEqual(self.book().get_json()["error"], "booking_inactive")

    def test_booking_rolls_back_order_and_event_on_write_failure(self):
        with self.app.app_context():
            db = application_module.get_db()
            db.execute("CREATE TRIGGER reject_visit BEFORE INSERT ON dealer_visit_requests "
                       "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertLogs(self.app.logger, level="ERROR"):
            result = self.book()
        self.assertEqual((result.status_code, result.get_json()["error"]), (503, "service_unavailable"))
        with self.app.app_context():
            db = application_module.get_db()
            for table in ("dealer_orders", "dealer_order_items", "order_events", "dealer_visit_requests"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)

    def test_simultaneous_requests_can_share_date_but_deduplicate_request_id(self):
        barrier = Barrier(3)

        def book(payload):
            with self.app.test_client() as client:
                barrier.wait(timeout=10)
                return client.post(public_visits.PATH, json=payload, headers=self.auth).status_code

        payloads = [self.payload(), self.payload(), self.payload(request_id="other")]
        with ThreadPoolExecutor(max_workers=3) as executor:
            self.assertEqual(sorted(executor.map(book, payloads)), [200, 201, 201])
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM order_events").fetchone()[0], 2)
            self.assertEqual(schedule.list_day_tasks(db, self.day), [])

    def test_preserves_request_keys_if_the_local_slot_schema_existed(self):
        with self.app.app_context():
            db = application_module.get_db()
            db.execute("DROP TABLE dealer_visit_requests")
            db.execute(
                "CREATE TABLE dealer_visit_requests (request_id TEXT PRIMARY KEY, request_hash TEXT, order_id INTEGER, "
                "event_id INTEGER, starts_at TEXT, duration_minutes INTEGER)"
            )
            db.execute("INSERT INTO dealer_visit_requests VALUES ('legacy', 'hash', 7, 9, '2030-06-08T10:00:00+03:00', 60)")
            application_module.init_dealer_schema(db)
            application_module.init_dealer_schema(db)
            row = db.execute("SELECT request_id, order_id, event_id, visit_date FROM dealer_visit_requests").fetchone()
            self.assertEqual(tuple(row), ("legacy", 7, 9, self.day))
