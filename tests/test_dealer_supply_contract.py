import re
import unittest

import fitz

from support import application_module as app
from modules.dealer import repository, supply_contract
import test_dealer_center as dealer_tests
import test_dealer_options as option_tests


class DealerSupplyContractTests(unittest.TestCase):
    def setUp(self):
        fixture = option_tests.DealerOptionsTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture.fixture
        self.client = fixture.client
        self.addCleanup(self.clean_contracts)
        canopy = fixture.create_option(name="Транспортировочный тент", price="10800")
        form = self.fixture.form(items=[
            ("boat", self.fixture.boat_id, dealer_tests.BOAT, "HIN-42", "1", "170000"),
            ("delivery", "", "", "", "1", ""),
        ], deadline_date="2027-01-19", discount_type="amount", discount_value="1000")
        form.setlist("item_option_ids[]", [f"[{canopy['id']}]", "[]"])
        form.setlist("item_option_discounts[]", ['{"%s":{"type":"amount","value":"800"}}' % canopy["id"], "{}"])
        form.setlist("item_discount_type[]", ["percent", "amount"])
        form.setlist("item_discount_value[]", ["10", "5000"])
        form.setlist("item_delivery_city_id[]", ["", "4300000100000"])
        form.setlist("item_cost_price[]", ["", "55000"])
        form.setlist("item_multiplier[]", ["", "1"])
        self.assertEqual(self.client.post("/dealer/orders/new", data=form).status_code, 302)
        self.order = self.fixture.order()
        self.order_url = f"/dealer/orders/{self.order['id']}"
        self.url = self.order_url + "/supply-contract"
        with app.app.app_context():
            db = app.get_db()
            db.execute("UPDATE clients SET email=?, birth_date=?, phone=? WHERE id=?",
                       ("contract-test@example.test", "16.08.1980", "+70000000001", self.order["client_id"]))
            db.execute("UPDATE tuning_boat_profiles SET length_m=?, width_m=?, specifications=? WHERE id=?",
                       (4.45, 1.55, "Материал корпуса: ПНД\nТолщина корпуса: 8 мм\nМасса: 210 кг", self.fixture.boat_id))
            db.commit()

    def clean_contracts(self):
        if hasattr(self, "order"):
            with app.app.app_context():
                db = app.get_db()
                db.execute("DELETE FROM dealer_supply_contracts WHERE order_id=?", (self.order["id"],))
                db.commit()

    def current_data(self):
        with app.app.app_context():
            db = app.get_db()
            order_id = self.order["id"]
            return supply_contract.order_data(db, repository.get_order(db, order_id), repository.list_items(db, order_id))

    def submit(self, revision=None, **values):
        values["order_revision"] = revision or supply_contract.order_revision(self.current_data())
        return self.client.post(self.url, data=values)

    def read_pdf(self, url=None):
        response = self.client.get(url or self.url + ".pdf")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertIn("no-store", response.headers["Cache-Control"])
        with fitz.open(stream=response.data, filetype="pdf") as document:
            return response.data, " ".join(" ".join(page.get_text().split()) for page in document)

    def test_contract_uses_order_prices_catalog_and_client_and_accepts_manual_fields(self):
        order_page = self.client.get(self.order_url).get_data(as_text=True)
        self.assertIn('id="documents">', order_page)
        self.assertIn('Добавить документ', order_page)
        self.assertIn(f'href="{self.url}">Договор поставки</a>', order_page)
        self.assertNotIn(self.url + ".pdf", order_page)
        page = self.client.get(self.url)
        self.assertEqual(page.status_code, 200)
        self.assertIn("no-store", page.headers["Cache-Control"])
        html = page.get_data(as_text=True)
        self.assertIn(f'href="{self.order_url}?show_documents=1#documents"', html)
        for value in (dealer_tests.BOAT, "contract-test@example.test", "1980-08-16", "4,45 м", "1,55 м", "ПНД", "Киров"):
            self.assertIn(value, html)
        data = self.current_data()
        boat, delivery = data["boats"][0]["prefix"], data["deliveries"][0]["prefix"]
        response = self.submit(
            passport_series="9999", passport_number="000001", customer_address="Тестовый адрес покупателя",
            **{boat + "colour": "Светло-серый", delivery + "address": "Киров, тестовый причал"},
        )
        self.assertEqual(response.status_code, 302)
        order_page = self.client.get(self.order_url + "?show_documents=1").get_data(as_text=True)
        self.assertIn('id="documents" open>', order_page)
        self.assertIn(f'href="{self.url}">Договор поставки — посмотреть и изменить</a>', order_page)
        self.assertIn(f'href="{self.url}.pdf">Скачать PDF</a>', order_page)
        _, pdf = self.read_pdf()
        for value in (
            dealer_tests.BOAT, "Транспортировочный тент", "Тестовый адрес покупателя", "ПНД", "8 мм",
            "4,45 м", "1,55 м", "210 кг", "Светло-серый", "Киров, тестовый причал", "19.01.2027",
            "Санкт-Петербург - Киров, Кировская область", "153 000,00", "10 000,00", "50 000,00",
            "212 000,00", "Акт приёма-передачи", "HIN-42", "+70000000001", "9999 № 000001",
        ):
            self.assertIn(value, pdf)
        self.assertNotIn("FX Maran", pdf)
        self.assertNotIn("55 000,00", pdf)

    def test_versions_preserve_old_pdf_and_changed_order_must_be_reviewed(self):
        self.assertEqual(self.submit(customer_address="Первый адрес").status_code, 302)
        pdf, _ = self.read_pdf()
        version_url = re.search(
            r'href="([^"]+supply-contract\.pdf\?version=\d+)"',
            self.client.get(self.url).get_data(as_text=True),
        )[1]
        previous_revision = supply_contract.order_revision(self.current_data())
        with app.app.app_context():
            db = app.get_db()
            db.execute("UPDATE dealer_orders SET total=total-100 WHERE id=?", (self.order["id"],))
            db.commit()
        self.assertEqual(self.submit(revision=previous_revision).status_code, 400)
        self.assertEqual(self.submit(customer_address="Второй адрес").status_code, 302)
        _, latest = self.read_pdf()
        self.assertIn("Второй адрес", latest)
        self.assertIn("211 900,00", latest)
        self.assertEqual(self.read_pdf(version_url)[0], pdf)
        anonymous = app.app.test_client()
        self.assertEqual(anonymous.get(self.url + ".pdf").status_code, 302)
        self.assertEqual(self.client.get(self.url + ".pdf?version=99999").status_code, 404)

    def test_order_without_delivery_has_pickup_fields_and_motor_only_is_ineligible(self):
        self.assertEqual(self.fixture.create().status_code, 302)
        self.order = self.fixture.order()
        self.url = f"/dealer/orders/{self.order['id']}/supply-contract"
        self.assertEqual(self.submit(pickup_place="Склад выдачи").status_code, 302)
        _, pdf = self.read_pdf()
        self.assertIn("Склад выдачи", pdf)
        self.assertNotIn("Стоимость доставки", pdf)
        self.assertEqual(self.fixture.create(items=[
            ("motor", self.fixture.motor_id, dealer_tests.MOTOR, "", "1", "1000"),
        ]).status_code, 302)
        order_url = f"/dealer/orders/{self.fixture.order()['id']}"
        self.assertEqual(self.client.get(order_url + "/supply-contract").status_code, 404)
        self.assertNotIn('id="documents"', self.client.get(order_url).get_data(as_text=True))
