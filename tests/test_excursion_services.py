import sqlite3
import unittest

from support import application_module
from modules.excursion_services.schema import init_schema


class ExcursionServicesIntegrationTests(unittest.TestCase):
    def setUp(self):
        application_module.init_db()
        application_module.app.config.update(TESTING=True)
        self.client = application_module.app.test_client()
        with application_module.app.app_context():
            db = application_module.get_db()
            db.execute(
                "DELETE FROM excursion_service_boat_prices WHERE service_id IN ("
                "SELECT id FROM excursion_services WHERE name IN "
                "('Ночной тестовый маршрут', 'ночной тестовый маршрут', "
                "'Тестовая индивидуальная экскурсия', "
                "'Пешеходная групповая экскурсия', "
                "'Индивидуальная прогулка по центру', "
                "'Экскурсия с повторным Tripster ID'))"
            )
            db.execute(
                "DELETE FROM excursion_services WHERE name IN "
                "('Ночной тестовый маршрут', 'ночной тестовый маршрут', "
                "'средний тур', 'Тестовая индивидуальная экскурсия', "
                "'Пешеходная групповая экскурсия', "
                "'Индивидуальная прогулка по центру', "
                "'Экскурсия с повторным Tripster ID')"
            )
            db.execute(
                "UPDATE excursion_services SET service_type = 'group', price = 0 "
                "WHERE name = 'Средний тур'"
            )
            db.execute(
                "DELETE FROM schedule_items WHERE source_ref = ?",
                ("demo-tripster-hidden",),
            )
            db.execute(
                "DELETE FROM excursion_service_boat_prices WHERE service_id IN ("
                "SELECT id FROM excursion_services WHERE name = 'Средний тур')"
            )
            db.commit()

    def tearDown(self):
        with application_module.app.app_context():
            db = application_module.get_db()
            db.execute(
                "DELETE FROM excursion_service_boat_prices WHERE service_id IN ("
                "SELECT id FROM excursion_services WHERE name IN "
                "('Ночной тестовый маршрут', 'ночной тестовый маршрут', "
                "'Тестовая индивидуальная экскурсия', "
                "'Пешеходная групповая экскурсия', "
                "'Индивидуальная прогулка по центру', "
                "'Экскурсия с повторным Tripster ID'))"
            )
            db.execute(
                "DELETE FROM excursion_services WHERE name IN "
                "('Ночной тестовый маршрут', 'ночной тестовый маршрут', "
                "'средний тур', 'Тестовая индивидуальная экскурсия', "
                "'Пешеходная групповая экскурсия', "
                "'Индивидуальная прогулка по центру', "
                "'Экскурсия с повторным Tripster ID')"
            )
            db.execute(
                "UPDATE excursion_services SET service_type = 'group', price = 0 "
                "WHERE name = 'Средний тур'"
            )
            db.execute(
                "DELETE FROM schedule_items WHERE source_ref = ?",
                ("demo-tripster-hidden",),
            )
            db.execute(
                "DELETE FROM excursion_service_boat_prices WHERE service_id IN ("
                "SELECT id FROM excursion_services WHERE name = 'Средний тур')"
            )
            db.commit()

    def login(self):
        with self.client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_name"] = "Администратор"

    def login_demo(self):
        with self.client.session_transaction() as demo_session:
            demo_session.clear()
            demo_session["demo_tenant_id"] = 905
            demo_session["demo_tenant_name"] = "Демо без агрегаторов"
            demo_session["demo_tenant_db_path"] = application_module.DB_PATH
            demo_session["demo_tenant_modules"] = "excursions"

    def test_services_require_admin_login(self):
        self.assertEqual(self.client.get('/services/tuning').status_code, 302)
        self.assertEqual(self.client.get("/services").status_code, 302)
        self.assertEqual(self.client.post("/services", data={}).status_code, 302)

    def test_services_have_two_workspaces_and_excursion_categories_stay_inside(self):
        self.login()
        for section in ('group', 'individual', 'goods'):
            response = self.client.get('/services?section=' + section)
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn('aria-label="Направления услуг"', html)
            self.assertIn('href="/services/tuning"', html)
            self.assertIn('aria-label="Категории экскурсионных услуг"', html)
        response = self.client.get('/services/tuning')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Услуги тюнинга пока не добавлены', html)
        self.assertNotIn('id="new-service"', html)
        self.assertNotIn('Категории экскурсионных услуг', html)

    def test_service_workspaces_follow_demo_modules(self):
        self.login_demo()
        self.assertEqual(self.client.get('/services/tuning').status_code, 404)
        self.assertNotIn('href="/services/tuning"', self.client.get('/services').get_data(as_text=True))
        with self.client.session_transaction() as session:
            session['demo_tenant_modules'] = 'tuning'
        response = self.client.get('/services/tuning')
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('Услуги тюнинга пока не добавлены', html)
        self.assertNotIn('href="/services"', html)
        self.assertEqual(self.client.get('/services').status_code, 404)

    def test_demo_hides_tripster_and_ignores_submitted_tripster_id(self):
        self.login_demo()
        with application_module.app.app_context():
            db = application_module.get_db()
            db.execute(
                "INSERT INTO schedule_items "
                "(kind, boat, service_name, starts_at, ends_at, capacity, "
                "participants_count, customer_name, customer_phone, revenue, "
                "note, status, source, source_ref, created_at, updated_at) "
                "VALUES ('event', '', 'Скрытая заявка Tripster', "
                "'2026-09-12 13:00', '2026-09-12 14:00', 10, 1, '', '', "
                "0, '', 'scheduled', 'tripster', ?, "
                "'2026-09-23 12:00', '2026-09-23 12:00')",
                ("demo-tripster-hidden",),
            )
            db.commit()

        services_html = self.client.get("/services").get_data(as_text=True)
        schedule_html = self.client.get(
            "/schedule?date=2026-09-12"
        ).get_data(as_text=True)
        self.assertNotIn("Tripster", services_html)
        self.assertNotIn("Tripster", schedule_html)
        self.assertNotIn("schedule-tripster-button", schedule_html)
        self.assertEqual(
            self.client.post("/schedule/tripster/sync", data={}).status_code,
            404,
        )

        response = self.client.post(
            "/services",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "duration_hours": "1",
                "duration_minutes": "20",
                "price": "2500",
                "tripster_id": "998877",
            },
        )
        self.assertEqual(response.status_code, 302)
        with application_module.app.app_context():
            service = application_module.get_db().execute(
                "SELECT tripster_id FROM excursion_services WHERE name = ?",
                ("Ночной тестовый маршрут",),
            ).fetchone()
        self.assertIsNotNone(service)
        self.assertIsNone(service["tripster_id"])

    def test_bootstrap_catalog_is_visible(self):
        self.login()
        response = self.client.get("/services")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('aria-label="Направления услуг"', html)
        self.assertIn("Малый тур", html)
        self.assertNotIn('value="Индивидуальная аренда 2 часа"', html)
        self.assertIn("Цена за гостя, ₽", html)
        self.assertIn("Групповая экскурсия", html)
        self.assertIn("Индивидуальная экскурсия", html)
        self.assertIn('name="service_type"', html)
        self.assertIn('name="activity_type"', html)
        self.assertIn("Морская прогулка", html)
        self.assertIn("Экскурсия по городу", html)
        self.assertIn('name="tripster_id"', html)
        self.assertIn('name="duration_hours"', html)
        self.assertIn('name="duration_minutes"', html)
        self.assertNotIn('name="hours"', html)
        self.assertIn("Tripster ID", html)
        self.assertIn('data-pricing-mode="fixed"', html)
        self.assertIn('data-pricing-mode="boat"', html)
        self.assertIn('class="active"', html)
        individual_html = self.client.get(
            "/services?section=individual"
        ).get_data(as_text=True)
        self.assertIn("Индивидуальная аренда 2 часа", individual_html)
        self.assertIn("Цена за час по катерам", individual_html)
        self.assertNotIn('value="Малый тур"', individual_html)

    def test_bootstrap_does_not_restore_a_renamed_service(self):
        connection = sqlite3.connect(":memory:")
        init_schema(connection)
        connection.execute(
            "UPDATE excursion_services SET name = 'Обновлённый малый тур' "
            "WHERE name = 'Малый тур'"
        )
        init_schema(connection)
        original_count = connection.execute(
            "SELECT COUNT(*) FROM excursion_services WHERE name = 'Малый тур'"
        ).fetchone()[0]
        total_count = connection.execute(
            "SELECT COUNT(*) FROM excursion_services"
        ).fetchone()[0]
        connection.close()
        self.assertEqual(original_count, 0)
        self.assertEqual(total_count, 8)

    def test_existing_catalog_is_classified_during_migration(self):
        connection = sqlite3.connect(":memory:")
        connection.execute(
            "CREATE TABLE excursion_services ("
            "id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, "
            "duration_hours REAL NOT NULL, price REAL NOT NULL DEFAULT 0, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        connection.executemany(
            "INSERT INTO excursion_services VALUES (?, ?, ?, 0, '', '')",
            [
                (1, "Средний тур", 1.5),
                (2, "Индивидуальная аренда 2 часа", 2.0),
            ],
        )
        init_schema(connection)
        rows = connection.execute(
            "SELECT name, service_type, activity_type FROM excursion_services"
        ).fetchall()
        connection.close()
        types = {name: (service_type, activity_type) for name, service_type, activity_type in rows}
        self.assertEqual(types["Средний тур"], ("group", "boat"))
        self.assertEqual(
            types["Индивидуальная аренда 2 часа"], ("individual", "boat")
        )

    def test_admin_can_create_and_update_service(self):
        self.login()
        response = self.client.post(
            "/services",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "duration_hours": "2",
                "duration_minutes": "35",
                "price": "3 500",
                "tripster_id": "987654",
            },
        )
        self.assertEqual(response.status_code, 302)
        with application_module.app.app_context():
            service = application_module.get_db().execute(
                "SELECT * FROM excursion_services "
                "WHERE name = 'Ночной тестовый маршрут'"
            ).fetchone()
        self.assertIsNotNone(service)
        self.assertAlmostEqual(service["duration_hours"], 2 + 35 / 60)
        self.assertEqual(service["price"], 3500)
        self.assertEqual(service["tripster_id"], 987654)

        response = self.client.post(
            f"/services/{service['id']}",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "duration_hours": "3",
                "duration_minutes": "17",
                "price": "4200",
                "tripster_id": "987655",
            },
        )
        self.assertEqual(response.status_code, 302)
        with application_module.app.app_context():
            updated = application_module.get_db().execute(
                "SELECT * FROM excursion_services WHERE id = ?", (service["id"],)
            ).fetchone()
        self.assertAlmostEqual(updated["duration_hours"], 3 + 17 / 60)
        self.assertEqual(updated["price"], 4200)
        self.assertEqual(updated["tripster_id"], 987655)

    def test_admin_can_create_individual_service_with_boat_hourly_rates(self):
        self.login()
        boat_names = [boat["name"] for boat in application_module.BOATS]
        response = self.client.post(
            "/services",
            data={
                "name": "Тестовая индивидуальная экскурсия",
                "service_type": "individual",
                "hours": "2",
                "boat_name[]": boat_names,
                "boat_price[]": ["4000", "5500", "6200"],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("section=individual", response.headers["Location"])
        with application_module.app.app_context():
            db = application_module.get_db()
            service = db.execute(
                "SELECT * FROM excursion_services "
                "WHERE name = 'Тестовая индивидуальная экскурсия'"
            ).fetchone()
            prices = {
                row["boat"]: row["hourly_price"]
                for row in db.execute(
                    "SELECT boat, hourly_price FROM excursion_service_boat_prices "
                    "WHERE service_id = ?",
                    (service["id"],),
                ).fetchall()
            }
        self.assertEqual(service["service_type"], "individual")
        self.assertEqual(service["price"], 0)
        self.assertEqual(prices, dict(zip(boat_names, [4000, 5500, 6200])))

    def test_admin_can_create_city_services_with_fixed_prices(self):
        self.login()
        group_response = self.client.post(
            "/services",
            data={
                "name": "Пешеходная групповая экскурсия",
                "service_type": "group",
                "activity_type": "city",
                "duration_hours": "1",
                "duration_minutes": "30",
                "price": "1800",
                "boat_name[]": ["Подставной катер"],
                "boat_price[]": ["999999"],
            },
        )
        individual_response = self.client.post(
            "/services",
            data={
                "name": "Индивидуальная прогулка по центру",
                "service_type": "individual",
                "activity_type": "city",
                "duration_hours": "2",
                "duration_minutes": "15",
                "price": "7500",
                "boat_name[]": ["Подставной катер"],
                "boat_price[]": ["999999"],
            },
        )

        self.assertEqual(group_response.status_code, 302)
        self.assertEqual(individual_response.status_code, 302)
        with application_module.app.app_context():
            db = application_module.get_db()
            rows = {
                row["name"]: row
                for row in db.execute(
                    "SELECT id, name, service_type, activity_type, "
                    "duration_hours, price FROM excursion_services "
                    "WHERE name IN (?, ?)",
                    (
                        "Пешеходная групповая экскурсия",
                        "Индивидуальная прогулка по центру",
                    ),
                ).fetchall()
            }
            price_rows = db.execute(
                "SELECT COUNT(*) FROM excursion_service_boat_prices "
                "WHERE service_id IN (?, ?)",
                (
                    rows["Пешеходная групповая экскурсия"]["id"],
                    rows["Индивидуальная прогулка по центру"]["id"],
                ),
            ).fetchone()[0]
        group = rows["Пешеходная групповая экскурсия"]
        individual = rows["Индивидуальная прогулка по центру"]
        self.assertEqual((group["service_type"], group["activity_type"]), ("group", "city"))
        self.assertEqual(group["price"], 1800)
        self.assertEqual(
            (individual["service_type"], individual["activity_type"]),
            ("individual", "city"),
        )
        self.assertAlmostEqual(individual["duration_hours"], 2.25)
        self.assertEqual(individual["price"], 7500)
        self.assertEqual(price_rows, 0)

    def test_admin_can_change_service_type_in_both_directions(self):
        self.login()
        boat_names = [boat["name"] for boat in application_module.BOATS]
        with application_module.app.app_context():
            service = application_module.get_db().execute(
                "SELECT * FROM excursion_services WHERE name = 'Средний тур'"
            ).fetchone()

        to_individual = self.client.post(
            f"/services/{service['id']}",
            data={
                "name": "Средний тур",
                "service_type": "individual",
                "hours": "1.5",
                "boat_name[]": boat_names,
                "boat_price[]": ["4100", "5200", "6300"],
            },
        )
        self.assertEqual(to_individual.status_code, 302)
        self.assertIn("section=individual", to_individual.headers["Location"])
        with application_module.app.app_context():
            db = application_module.get_db()
            changed = db.execute(
                "SELECT service_type, price FROM excursion_services WHERE id = ?",
                (service["id"],),
            ).fetchone()
            rates = db.execute(
                "SELECT COUNT(*) FROM excursion_service_boat_prices "
                "WHERE service_id = ?",
                (service["id"],),
            ).fetchone()[0]
        self.assertEqual(changed["service_type"], "individual")
        self.assertEqual(changed["price"], 0)
        self.assertEqual(rates, len(boat_names))

        to_group = self.client.post(
            f"/services/{service['id']}",
            data={
                "name": "Средний тур",
                "service_type": "group",
                "hours": "1.5",
                "price": "2900",
            },
        )
        self.assertEqual(to_group.status_code, 302)
        self.assertIn("section=group", to_group.headers["Location"])
        with application_module.app.app_context():
            db = application_module.get_db()
            restored = db.execute(
                "SELECT service_type, price FROM excursion_services WHERE id = ?",
                (service["id"],),
            ).fetchone()
            rates = db.execute(
                "SELECT COUNT(*) FROM excursion_service_boat_prices "
                "WHERE service_id = ?",
                (service["id"],),
            ).fetchone()[0]
        self.assertEqual(restored["service_type"], "group")
        self.assertEqual(restored["price"], 2900)
        self.assertEqual(rates, 0)

    def test_duplicate_and_invalid_values_are_rejected(self):
        self.login()
        duplicate = self.client.post(
            "/services",
            data={"name": "средний тур", "service_type": "group", "hours": "1.5", "price": "2500"},
            follow_redirects=True,
        )
        self.assertIn(
            "Услуга с таким названием уже есть",
            duplicate.get_data(as_text=True),
        )
        invalid = self.client.post(
            "/services",
            data={"name": "Ночной тестовый маршрут", "service_type": "group", "hours": "0", "price": "-1"},
            follow_redirects=True,
        )
        invalid_html = invalid.get_data(as_text=True)
        self.assertIn("Длительность должна быть от", invalid_html)
        self.assertIn("Цена должна быть от", invalid_html)

        invalid_minutes = self.client.post(
            "/services",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "duration_hours": "0",
                "duration_minutes": "75",
                "price": "1000",
            },
            follow_redirects=True,
        )
        invalid_minutes_html = invalid_minutes.get_data(as_text=True)
        self.assertIn("Минуты должны быть от 0 до 59", invalid_minutes_html)

        too_short = self.client.post(
            "/services",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "duration_hours": "0",
                "duration_minutes": "15",
                "price": "1000",
            },
            follow_redirects=True,
        )
        self.assertIn(
            "Длительность должна быть от 30 минут",
            too_short.get_data(as_text=True),
        )

    def test_duplicate_and_invalid_tripster_ids_are_rejected(self):
        self.login()
        first = self.client.post(
            "/services",
            data={
                "name": "Ночной тестовый маршрут",
                "service_type": "group",
                "hours": "2",
                "price": "3500",
                "tripster_id": "7654321",
            },
        )
        self.assertEqual(first.status_code, 302)

        duplicate = self.client.post(
            "/services",
            data={
                "name": "Экскурсия с повторным Tripster ID",
                "service_type": "group",
                "hours": "1",
                "price": "2000",
                "tripster_id": "7654321",
            },
            follow_redirects=True,
        )
        self.assertIn(
            "Этот Tripster ID уже указан",
            duplicate.get_data(as_text=True),
        )

        invalid = self.client.post(
            "/services",
            data={
                "name": "Экскурсия с повторным Tripster ID",
                "service_type": "group",
                "hours": "1",
                "price": "2000",
                "tripster_id": "не число",
            },
            follow_redirects=True,
        )
        self.assertIn(
            "Tripster ID должен быть целым числом",
            invalid.get_data(as_text=True),
        )

    def test_schedule_receives_catalog_price_and_pricing_logic(self):
        self.login()
        with application_module.app.app_context():
            db = application_module.get_db()
            db.execute(
                "UPDATE excursion_services SET price = 2750 "
                "WHERE name = 'Средний тур'"
            )
            db.commit()
        html = self.client.get("/schedule?date=2026-09-12").get_data(as_text=True)
        self.assertIn('data-name="Средний тур"', html)
        self.assertIn('data-service-type="group"', html)
        self.assertIn('data-activity-type="boat"', html)
        self.assertIn('data-price="2750.0"', html)
        self.assertIn("selected.dataset.serviceType === 'group'", html)
        self.assertIn("selected.dataset.activityType === 'city'", html)
        self.assertIn("scheduleSelectedHours()", html)
        self.assertIn("data-boat-prices=", html)


if __name__ == "__main__":
    unittest.main()
