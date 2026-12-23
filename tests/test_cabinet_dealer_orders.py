import json
import re
import unittest

from support import application_module


class CabinetDealerOrdersTests(unittest.TestCase):
    """Dealer-center orders (boats and motors) show up in the client's cabinet:
    the client sees the composition and what is left to pay, the admin also
    sees the payments; a cancelled one is listed but not counted."""

    NAME = "cabinet-dealer-orders-test"
    OTHER = "cabinet-dealer-orders-other"
    TOKEN = "cabinet-dealer-orders-token"
    OTHER_TOKEN = "cabinet-dealer-orders-other-token"

    def setUp(self):
        application_module.init_db()
        application_module.app.config.update(TESTING=True)
        self.client = application_module.app.test_client()
        with application_module.app.app_context():
            self.cleanup(application_module.get_db())
        self.addCleanup(self.cleanup_now)
        with application_module.app.app_context():
            db = application_module.get_db()
            self.client_id = self.make_client(db, self.NAME, self.TOKEN)
            self.other_id = self.make_client(db, self.OTHER, self.OTHER_TOKEN)
            db.commit()

    def cleanup_now(self):
        with application_module.app.app_context():
            self.cleanup(application_module.get_db())

    def cleanup(self, db):
        for name in (self.NAME, self.OTHER):
            tuning_ids = [row["id"] for row in db.execute(
                "SELECT id FROM tuning_orders WHERE client_name = ?", (name,)
            )]
            if tuning_ids:
                application_module._delete_tuning_order_records(db, tuning_ids)
            for row in db.execute("SELECT id FROM dealer_orders WHERE client_name = ?", (name,)).fetchall():
                db.execute(
                    "DELETE FROM dealer_modulkassa_receipts WHERE payment_id IN "
                    "(SELECT id FROM dealer_payments WHERE order_id = ?)", (row["id"],),
                )
                db.execute("DELETE FROM dealer_payments WHERE order_id = ?", (row["id"],))
                db.execute("DELETE FROM dealer_order_items WHERE order_id = ?", (row["id"],))
                db.execute("DELETE FROM dealer_orders WHERE id = ?", (row["id"],))
        for token in (self.TOKEN, self.OTHER_TOKEN):
            for row in db.execute("SELECT id FROM clients WHERE token = ?", (token,)).fetchall():
                db.execute("DELETE FROM client_segments WHERE client_id = ?", (row["id"],))
                db.execute("DELETE FROM clients WHERE id = ?", (row["id"],))
        db.commit()

    def make_client(self, db, name, token):
        client_id = db.execute(
            "INSERT INTO clients (client_name, boat_model, phone, token, status, created_at) "
            "VALUES (?, '', '', ?, 'neutral', '2026-09-01 10:00')", (name, token)).lastrowid
        db.execute(
            "INSERT INTO client_segments (client_id, segment, relationship_type, created_at) "
            "VALUES (?, 'tuning', 'client', '2026-09-01 10:00')", (client_id,))
        return client_id

    def add_order(self, client_id, name, status, total, paid, item="Лодка Тест-500", serial="SN-777"):
        with application_module.app.app_context():
            db = application_module.get_db()
            order_id = db.execute(
                "INSERT INTO dealer_orders (client_id, client_name, status, order_date, subtotal, total, "
                "created_at, updated_at) VALUES (?, ?, ?, '2026-09-10', ?, ?, '2026-09-10 10:00', '2026-09-10 10:00')",
                (client_id, name, status, total, total)).lastrowid
            db.execute(
                "INSERT INTO dealer_order_items (order_id, kind, name, serial_number, quantity, price, position) "
                "VALUES (?, 'boat', ?, ?, 1, ?, 0)", (order_id, item, serial, total))
            if paid:
                db.execute(
                    "INSERT INTO dealer_payments (order_id, amount, paid_at, payment_type, created_at) "
                    "VALUES (?, ?, '2026-09-11', 'CARD', '2026-09-11 10:00')", (order_id, paid))
            db.commit()
        return order_id

    def login_admin(self):
        with self.client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_name"] = "Администратор"

    def test_the_client_sees_the_order_without_payment_rows(self):
        self.add_order(self.client_id, self.NAME, "approved", 1000000, 300000)
        html = self.client.get(f"/client/{self.TOKEN}").get_data(as_text=True)
        self.assertIn("Лодки и моторы", html)
        self.assertIn("Лодка Тест-500", html)
        self.assertIn("SN-777", html)
        self.assertIn("К доплате", html)
        self.assertIn("Цена за единицу", html)
        self.assertNotIn("work-discount-badge", html)
        self.assertNotIn("Открыть заказ в дилерском центре", html)
        self.assertNotIn("Платежи", html)
        self.assertNotIn("Заказов пока нет", html)
        self.assertIn("Всего заказов: 1", html)

    def test_public_balance_uses_latest_active_tenge_rate_and_admin_balance_uses_rubles(self):
        order_id = self.add_order(self.client_id, self.NAME, "approved", 120000, 20000)
        older_id = self.add_order(self.client_id, self.NAME, "approved", 1000, 2000)
        cancelled_id = self.add_order(self.client_id, self.NAME, "cancelled", 75000, 30000)
        self.add_order(self.client_id, self.NAME, "approved", 5000, 1000)
        with application_module.app.app_context():
            db = application_module.get_db()
            db.executemany(
                "UPDATE dealer_orders SET currency = 'KZT', rub_per_kzt = ?, exchange_rate_date = ? WHERE id = ?",
                [("0.2", "2026-12-22", order_id), ("0.25", "2026-12-21", older_id), ("0.1", "2026-12-23", cancelled_id)],
            )
            option = {
                "name": "Тент", "price": 10000, "list_price": 12500,
                "discount_type": "percent", "discount_value": 20,
            }
            db.execute(
                "UPDATE dealer_order_items SET list_price = 115000, discount_type = 'amount', "
                "discount_value = 5000, options_json = ? WHERE order_id = ?",
                (json.dumps([option]), order_id),
            )
            db.execute(
                "INSERT INTO dealer_modulkassa_receipts "
                "(payment_id, doc_id, status, fiscal_info_json, created_at, updated_at) "
                "SELECT id, 'test-cabinet-tenge-receipt', 'printed', ?, paid_at, paid_at "
                "FROM dealer_payments WHERE order_id = ?",
                (json.dumps({"qr": "fixture-qr"}), order_id),
            )
            db.commit()

        self.login_admin()
        html = self.client.get(f"/client/{self.TOKEN}").get_data(as_text=True)
        admin_html = self.client.get(f"/admin/clients/{self.client_id}/cabinet").get_data(as_text=True)
        self.assertIn(f'id="dealer-order-{order_id}"', html)
        for value in ("600 000,00 ₸", "500 000,00 ₸", "575 000,00 ₸", "550 000,00 ₸", "25 000,00 ₸", "62 500,00 ₸"):
            self.assertIn(value, html)
        self.assertIn("Скидка 20%", html)
        self.assertIn('data-option-price-label="50 000,00 ₸"', html)
        self.assertIn("Курс Банка России для общего баланса на 22/12/2026", html)
        for page, ordered, paid, due in (
            (html, "630 000,00 ₸", "115 000,00 ₸", "515 000,00 ₸"),
            (admin_html, "126 000 ₽", "23 000 ₽", "103 000 ₽"),
        ):
            totals = dict(re.findall(r'<span class="k">([^<]+)</span>\s*<span class="v"[^>]*>([^<]*)</span>', page))
            self.assertEqual(totals["Сумма по заказам"], ordered)
            self.assertEqual(totals["Оплачено"], paid)
            self.assertEqual(totals["Осталось доплатить"], due)
        self.assertRegex(html, r'Кассовый чек от [^<]+</span>\s*<strong>20 000 ₽</strong>')

    def test_the_admin_sees_payments_and_the_link(self):
        order_id = self.add_order(self.client_id, self.NAME, "approved", 1000000, 300000)
        self.login_admin()
        html = self.client.get(f"/admin/clients/{self.client_id}/cabinet").get_data(as_text=True)
        self.assertIn("Лодка Тест-500", html)
        self.assertIn("Платежи", html)
        self.assertIn(f"/dealer/orders/{order_id}", html)

    def test_the_orders_are_counted_in_the_totals_but_cancelled_ones_are_not(self):
        self.add_order(self.client_id, self.NAME, "approved", 1000000, 300000)
        self.add_order(self.client_id, self.NAME, "cancelled", 500000, 0, item="Мотор Отмена-9")
        html = self.client.get(f"/client/{self.TOKEN}").get_data(as_text=True)
        self.assertIn("Мотор Отмена-9", html)
        self.assertIn("1\u00a0000\u00a0000", html)
        self.assertNotIn("1\u00a0500\u00a0000", html)
        self.assertIn("700\u00a0000", html)

    def test_balance_is_the_difference_between_all_order_totals_and_payments(self):
        self.add_order(self.client_id, self.NAME, "approved", 1000.20, 1300.30)
        self.add_order(self.client_id, self.NAME, "cancelled", 700, 500)
        with application_module.app.app_context():
            db = application_module.get_db()
            tuning_order = db.execute(
                "INSERT INTO tuning_orders (client_id, client_name, boat_model, order_date, "
                "created_at, updated_at, total, subtotal, phone, sale_channel, status) "
                "VALUES (?, ?, 'Salute', '2026-09-10', '2026-09-10 10:00', "
                "'2026-09-10 10:00', 1000.70, 1000.70, '', 'direct', 'approved')",
                (self.client_id, self.NAME),
            ).lastrowid
            db.execute(
                "INSERT INTO tuning_payments (order_id, amount, paid_at, created_at) "
                "VALUES (?, 200.20, '2026-09-11', '2026-09-11 10:00')", (tuning_order,),
            )
            db.commit()

        self.login_admin()
        for tuning_paid, paid, label, difference in (
            (200.20, "1 500,50 ₽", "Осталось доплатить", "500,40 ₽"),
            (700.60, "2 000,90 ₽", "Осталось доплатить", "0 ₽"),
            (900.60, "2 200,90 ₽", "Переплата", "200 ₽"),
        ):
            with application_module.app.app_context():
                db = application_module.get_db()
                db.execute("UPDATE tuning_payments SET amount = ? WHERE order_id = ?", (tuning_paid, tuning_order))
                db.commit()
            for http, url in (
                (application_module.app.test_client(), f"/client/{self.TOKEN}"),
                (self.client, f"/admin/clients/{self.client_id}/cabinet"),
            ):
                with self.subTest(tuning_paid=tuning_paid, url=url):
                    page = http.get(url).get_data(as_text=True)
                    totals = dict(re.findall(r'<span class="k">([^<]+)</span>\s*<span class="v"[^>]*>([^<]*)</span>', page))
                    self.assertIn("Всего заказов: 2", page)
                    self.assertEqual(totals["Сумма по заказам"], "2 000,90 ₽")
                    self.assertEqual(totals["Оплачено"], paid)
                    self.assertEqual(totals[label], difference)

    def test_another_clients_order_is_not_shown(self):
        self.add_order(self.other_id, self.OTHER, "approved", 900000, 0, item="Чужая лодка-1")
        html = self.client.get(f"/client/{self.TOKEN}").get_data(as_text=True)
        self.assertNotIn("Чужая лодка-1", html)
        self.assertNotIn("Лодки и моторы", html)
        self.assertIn("Заказов пока нет", html)


if __name__ == "__main__":
    unittest.main()
