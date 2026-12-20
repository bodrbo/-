import base64
import io
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from PIL import Image

from support import application_module


PATH = "/api/integrations/dealer-leads"
AUTH = {"Authorization": "Bearer test-tuning"}


class DealerPublicLeadsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        settings = patch.multiple(
            application_module,
            DB_PATH=str(Path(directory.name) / "leads.db"),
            DEALER_SITE_WEBHOOK_SECRET="",
            DEALER_VISIT_WEBHOOK_SECRET="",
            TUNING_SITE_WEBHOOK_SECRET="test-tuning",
        )
        self.addCleanup(settings.stop)
        settings.start()
        application_module.init_db()
        self.app = application_module.app
        self.client = self.app.test_client()
        with self.app.app_context():
            db = application_module.get_db()
            self.profile_id = db.execute(
                "INSERT INTO tuning_boat_profiles (equipment_type, model_key, model_name, created_at, updated_at) "
                "VALUES ('boat', 'fx maran', 'FX Maran', 'test', 'test')"
            ).lastrowid
            db.execute(
                "INSERT INTO clients (client_name, token, created_at) VALUES ('Другой клиент', 'other-test-token', 'test')"
            )
            db.commit()

    def payload(self, **overrides):
        return {
            "request_id": "site-lead-1",
            "name": "Клиент с сайта",
            "phone": "+7 (921) 000-14-35",
            "boat_model": "fx  maran",
            "message": "Рассчитайте доставку в Казань, Татарстан.",
            "source_url": "https://bodrbo-tuning.ru/boats/fx-maran",
            "submitted_at": "2030-06-08T07:00:00Z",
            **overrides,
        }

    def lead(self, headers=AUTH, **overrides):
        return self.client.post(PATH, json=self.payload(**overrides), headers=headers)

    @staticmethod
    def photo(mime="image/png"):
        stream = io.BytesIO()
        formats = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
        Image.new("RGB", (4, 4), "navy").save(stream, formats[mime])
        return {"filename": "Лодка." + formats[mime].lower(), "content_type": mime,
                "data": base64.b64encode(stream.getvalue()).decode("ascii")}

    def login_admin(self):
        with self.client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_name"] = "Администратор"

    def test_authentication_priority(self):
        self.assertEqual(self.lead(headers={}).status_code, 401)
        with patch.object(application_module, "DEALER_VISIT_WEBHOOK_SECRET", "test-visits"):
            self.assertEqual(self.lead().status_code, 401)
            self.assertEqual(self.lead(headers={"Authorization": "Bearer test-visits"}).status_code, 201)
            with patch.object(application_module, "DEALER_SITE_WEBHOOK_SECRET", "test-site"):
                self.assertEqual(self.lead(headers={"Authorization": "Bearer test-visits"}).status_code, 401)
                self.assertEqual(self.lead(headers={"Authorization": "Bearer test-site"}).status_code, 200)

    def test_creates_only_dealer_order_and_request_event_and_keeps_delivery_message(self):
        response = self.lead(form_type="dealer_enquiry")
        self.assertEqual(response.status_code, 201, response.get_json())
        ack = response.get_json()
        self.assertEqual(ack.keys(), {"ok", "order_id", "event_id", "duplicate", "photo_received"})
        self.assertFalse(ack["duplicate"])
        self.assertFalse(ack["photo_received"])
        with self.app.app_context():
            db = application_module.get_db()
            order = db.execute("SELECT * FROM dealer_orders WHERE id = ?", (ack["order_id"],)).fetchone()
            self.assertEqual((order["order_type"], order["status"], order["total"]), ("equipment", "new_request", 0))
            self.assertIsNotNone(order["client_id"])
            item = db.execute("SELECT * FROM dealer_order_items WHERE order_id = ?", (order["id"],)).fetchone()
            self.assertEqual((item["kind"], item["name"], item["profile_id"]), ("boat", "FX Maran", self.profile_id))
            event = db.execute("SELECT * FROM order_events WHERE id = ?", (ack["event_id"],)).fetchone()
            self.assertEqual((event["order_kind"], event["order_id"], event["kind"]), ("dealer", order["id"], "new_request"))
            self.assertIn("Казань, Татарстан", event["text"])
            for table in ("tuning_orders", "projects", "tuning_request_photos"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
        retry = self.lead(submitted_at="2030-06-08T07:01:00Z")
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.get_json(), {**ack, "duplicate": True})
        self.assertEqual(self.lead(message="Другой город").status_code, 409)

    def test_callback_and_enquiry_without_a_model_and_admin_can_edit(self):
        for form_type in ("dealer_enquiry", "dealer_callback"):
            result = self.lead(
                request_id=form_type, form_type=form_type, name="Обратный звонок",
                boat_model=None, boat_profile_id="", message="Позвоните завтра.",
            )
            self.assertEqual(result.status_code, 201, result.get_json())
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dealer_orders").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dealer_order_items").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM order_events").fetchone()[0], 2)
        self.login_admin()
        order_id = result.get_json()["order_id"]
        response = self.client.post(f"/dealer/orders/{order_id}", data={
            "client_name": "Обратный звонок", "phone": self.payload()["phone"], "comment": "Связались.",
        })
        self.assertEqual(response.status_code, 302)

    def test_photo_retry_permissions_rendering_and_cleanup(self):
        original = self.lead().get_json()
        order_id = original["order_id"]
        photo = self.photo()
        retry = self.lead(photo=photo)
        self.assertEqual(retry.get_json(), {**original, "duplicate": True, "photo_received": True})
        self.assertEqual(self.lead(photo=photo).get_json(), retry.get_json())
        self.assertEqual(self.lead().get_json(), retry.get_json())
        with self.app.app_context():
            db = application_module.get_db()
            token = db.execute("SELECT token FROM clients WHERE phone = ?", (self.payload()["phone"],)).fetchone()["token"]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dealer_request_photos").fetchone()[0], 1)

        admin_path = f"/dealer/orders/{order_id}/request-photo"
        owner_path = f"/client/{token}/dealer/{order_id}/request-photo"
        self.assertNotEqual(self.client.get(admin_path).status_code, 200)
        self.assertEqual(self.client.get(f"/client/other-test-token/dealer/{order_id}/request-photo").status_code, 404)
        self.assertIn(owner_path, self.client.get(f"/client/{token}").get_data(as_text=True))
        owner = self.client.get(owner_path)
        self.assertEqual((owner.status_code, owner.mimetype, owner.data), (200, "image/png", base64.b64decode(photo["data"])))
        self.assertIn("no-store", owner.headers["Cache-Control"])
        self.assertEqual(owner.headers["X-Content-Type-Options"], "nosniff")

        self.login_admin()
        self.assertIn(admin_path, self.client.get(f"/dealer/orders/{order_id}").get_data(as_text=True))
        self.assertEqual(self.client.get(admin_path).data, owner.data)
        self.assertEqual(self.client.post(f"/dealer/orders/{order_id}/delete").status_code, 302)
        self.assertEqual(self.client.get(admin_path).status_code, 404)
        self.assertEqual(self.client.get(owner_path).status_code, 404)
        self.assertEqual(self.lead(photo=photo).get_json()["error"], "lead_deleted")
        with self.app.app_context():
            db = application_module.get_db()
            for table in ("dealer_orders", "dealer_order_items", "dealer_request_photos", "order_events"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)

    def test_invalid_images_and_unused_tuning_uploads(self):
        photo = self.photo()
        for candidate in (
            {**photo, "content_type": "image/svg+xml"},
            {**photo, "content_type": "image/jpeg"},
            {**photo, "data": "invalid base64"},
            {**photo, "data": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode("ascii")},
            {**photo, "data": "A" * (4 * ((5 * 1024 * 1024 + 2) // 3) + 4)},
        ):
            result = self.lead(photo=candidate)
            self.assertEqual((result.status_code, result.get_json()["error"]), (400, "invalid_photo"))
        with self.app.app_context():
            db = application_module.get_db()
            self.assertEqual(db.execute("SELECT COUNT(*) FROM dealer_orders").fetchone()[0], 0)
        for mime in ("image/jpeg", "image/webp"):
            response = self.lead(request_id=mime.split("/")[-1], photo=self.photo(mime))
            self.assertEqual(response.status_code, 201, response.get_json())
            self.assertTrue(response.get_json()["photo_received"])

    def test_rejects_bad_contact_and_conflicting_models(self):
        for overrides in (
            {"phone": ""}, {"name": None}, {"form_type": "service"},
            {"boat_profile_id": True}, {"boat_profile_id": self.profile_id, "boat_model": "GX Maran"},
        ):
            with self.subTest(overrides=overrides):
                result = self.lead(**overrides)
                self.assertEqual((result.status_code, result.get_json()["error"]), (400, "invalid_payload"))
        self.assertEqual(self.lead(boat_profile_id=str(self.profile_id), boat_model="").status_code, 201)

    def test_photo_write_failure_rolls_back_client_order_and_event(self):
        with self.app.app_context():
            db = application_module.get_db()
            db.execute("CREATE TRIGGER reject_photo BEFORE INSERT ON dealer_request_photos "
                       "BEGIN SELECT RAISE(ABORT, 'test write failure'); END")
            db.commit()
        with self.assertLogs(self.app.logger, level="ERROR"):
            failure = self.lead(photo=self.photo())
        self.assertEqual((failure.status_code, failure.get_json()["error"]), (503, "service_unavailable"))
        with self.app.app_context():
            db = application_module.get_db()
            for table in ("dealer_orders", "dealer_order_items", "order_events", "dealer_lead_requests", "dealer_request_photos"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0, table)
            self.assertIsNone(db.execute("SELECT id FROM clients WHERE phone = ?", (self.payload()["phone"],)).fetchone())

    def test_concurrent_retries_save_one_order_event_and_photo(self):
        barrier = Barrier(2)
        data = self.payload(photo=self.photo())

        def send():
            with self.app.test_client() as client:
                barrier.wait(timeout=10)
                response = client.post(PATH, json=data, headers=AUTH)
                return response.status_code, response.get_json()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(send) for _ in range(2)]
            created, duplicate = sorted((future.result() for future in futures), reverse=True)
        self.assertEqual((created[0], duplicate[0]), (201, 200))
        self.assertEqual(duplicate[1], {**created[1], "duplicate": True})
        self.assertTrue(created[1]["photo_received"])
        with self.app.app_context():
            db = application_module.get_db()
            for table in ("dealer_orders", "order_events", "dealer_request_photos"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 1, table)
