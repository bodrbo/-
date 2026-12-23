import json
import re
import sqlite3
import unittest
from unittest.mock import patch

from support import application_module as a
import test_dealer_center as dealer_tests
from modules.dealer import schema


class DeliveryDirectoryMigrationTests(unittest.TestCase):
    def test_legacy_sqlite_can_load_and_refresh_cities_without_replacing_referenced_rows(self):
        class LegacyConnection(sqlite3.Connection):
            def check_sql(self, sql):
                if 'ON CONFLICT' in sql.upper() and 'DO UPDATE' in sql.upper():
                    raise sqlite3.OperationalError('near "ON": syntax error')

            def execute(self, sql, *args):
                self.check_sql(sql)
                return super().execute(sql, *args)

            def executemany(self, sql, rows):
                self.check_sql(sql)
                return super().executemany(sql, rows)

        db = sqlite3.connect(':memory:', factory=LegacyConnection)
        self.addCleanup(db.close)
        db.execute('PRAGMA foreign_keys=ON')
        schema.init_schema(db)
        count = db.execute('SELECT COUNT(*) FROM dealer_delivery_cities').fetchone()[0]
        self.assertGreater(count, 1100)
        db.execute("""INSERT INTO dealer_order_items (order_id, kind, name, delivery_city_id)
                      VALUES (1, 'delivery', 'Доставка в Москву', '7700000000000')""")
        db.execute("UPDATE dealer_delivery_cities SET destination='Москва' WHERE kladr_id='7700000000000'")
        db.execute("DELETE FROM dealer_delivery_cities WHERE kladr_id='4700700100000'")
        schema.init_schema(db)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM dealer_delivery_cities').fetchone()[0], count)
        self.assertEqual(db.execute("""SELECT c.destination, i.name FROM dealer_order_items i
                                       JOIN dealer_delivery_cities c ON c.kladr_id=i.delivery_city_id""").fetchone(),
                         ('Москву', 'Доставка в Москву'))
        changes = db.total_changes
        schema.init_schema(db)
        self.assertEqual(db.total_changes, changes)


class DealerDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = dealer_tests.DealerCenterTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        notice = patch.dict(a.app.config, RELEASE_NOTICE=None)
        notice.start()
        self.addCleanup(notice.stop)

    def form(self, cost='10000,50', multiplier='1,25', mixed=False, city='4700700100000', **values):
        items = [('delivery', self.fixture.boat_id, 'Доставка до причала клиента', 'NO-SERIAL', '2', '1')]
        if mixed:
            items.insert(0, ('boat', self.fixture.boat_id, dealer_tests.BOAT, 'HIN', '1', '100000'))
        form = self.fixture.form(items=items, **values)
        form.setlist('item_cost_price[]', ([''] if mixed else []) + [cost])
        form.setlist('item_multiplier[]', (['1'] if mixed else []) + [multiplier])
        form.setlist('item_delivery_city_id[]', ([''] if mixed else []) + [city])
        return form

    def saved_items(self, response):
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:500])
        order = self.fixture.order()
        return order, self.fixture.items(order['id'])

    def test_delivery_discount_is_based_on_calculated_sale_price(self):
        form = self.form(cost='10000', multiplier='1,25', mixed=True)
        form.setlist('item_discount_type[]', ['percent', 'amount'])
        form.setlist('item_discount_value[]', ['', '500'])
        order, items = self.saved_items(self.client.post('/dealer/orders/new', data=form))
        self.assertEqual((items[1]['cost_price'], items[1]['multiplier']), (10000, 1.25))
        self.assertEqual((items[1]['list_price'], items[1]['price'], order['total']), (12500, 12000, 124000))
        with a.app.app_context():
            token = a.get_db().execute('SELECT token FROM clients WHERE id = ?', (order['client_id'],)).fetchone()['token']
        page = a.app.test_client().get(f'/client/{token}').get_data(as_text=True)
        self.assertIn('Цена до скидки">12\u00a0500 ₽', page)
        self.assertIn('Скидка 500 ₽', page)
        self.assertIn('<strong>12\u00a0000 ₽</strong>', page)
        for private in ('Себестоимость', 'Коэффициент', 'cost_price', 'multiplier'):
            self.assertNotIn(private, page)

    def test_delivery_calculates_price_and_order_discount_in_a_mixed_order(self):
        order, items = self.saved_items(self.client.post(
            '/dealer/orders/new', data=self.form(mixed=True, discount_value='10')))
        boat, delivery = items
        self.assertEqual(boat['price'], 100000)
        self.assertEqual((delivery['kind'], delivery['cost_price'], delivery['multiplier'], delivery['price']),
                         ('delivery', 10000.5, 1.25, 12500.63))
        self.assertEqual(delivery['name'], 'Доставка в Гатчину, Ленинградская область')
        self.assertEqual(delivery['delivery_city_id'], '4700700100000')
        self.assertIsNone(boat['delivery_city_id'])
        self.assertIsNone(delivery['profile_id'])
        self.assertEqual((delivery['serial_number'], delivery['options_json']), ('', '[]'))
        self.assertEqual((order['subtotal'], order['total']), (125001.26, 112501.13))

    def test_delivery_values_survive_editing_and_price_cannot_be_submitted_directly(self):
        order, _ = self.saved_items(self.client.post('/dealer/orders/new', data=self.form()))
        url = f"/dealer/orders/{order['id']}"
        page = self.client.get(url).get_data(as_text=True)
        data = json.loads(re.search(r'<script id="dealerItemsData" type="application/json">(.*?)</script>', page, re.S)[1])
        self.assertEqual((data[0]['cost_price'], data[0]['multiplier']), (10000.5, 1.25))
        self.assertNotIn('>Создать заказ на тюнинг</button>', page)
        form = self.form(cost='500', multiplier='2', city='7700000000000')
        form['item_price[]'] = '999999'
        form['item_name[]'] = 'Доставка на новый адрес'
        form['item_quantity[]'] = '1'
        saved, items = self.saved_items(self.client.post(url, data=form))
        self.assertEqual((items[0]['name'], items[0]['price'], saved['total']),
                         ('Доставка в Москву', 1000, 1000))
        form = self.fixture.form()
        self.saved_items(self.client.post(url, data=form))
        line = self.fixture.items(order['id'])[0]
        self.assertEqual((line['kind'], line['cost_price'], line['multiplier']), ('boat', 0, 1))

    def test_invalid_delivery_is_rejected_without_changing_a_saved_order(self):
        order, _ = self.saved_items(self.client.post('/dealer/orders/new', data=self.form()))
        url = f"/dealer/orders/{order['id']}"
        before = self.fixture.items(order['id'])
        for field in ('item_cost_price[]', 'item_multiplier[]'):
            for value in ('', '-1', 'abc', 'NaN', 'Infinity', '1e100'):
                with self.subTest(field=field, value=value):
                    form = self.form()
                    form[field] = value
                    response = self.client.post(url, data=form)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(self.fixture.items(order['id']), before)
        response = self.client.post(url, data=self.form(cost='1000000000', multiplier='1000000000'))
        self.assertEqual(response.status_code, 400)
        for city in ('', '9999999999999', 'Гатчина'):
            response = self.client.post(url, data=self.form(city=city))
            self.assertEqual(response.status_code, 400)
            self.assertIn('выберите город доставки из списка', response.get_data(as_text=True))
        self.assertEqual(self.fixture.items(order['id']), before)

    def test_same_city_names_are_distinguished_by_region(self):
        form = self.form()
        for key in list(form):
            if key.startswith('item_'):
                form.add(key, form[key])
        form.setlist('item_delivery_city_id[]', ['4701000100000', '5100000500000'])
        form.setlist('item_name[]', ['', 'произвольное название'])
        order, items = self.saved_items(self.client.post('/dealer/orders/new', data=form))
        self.assertEqual([i['name'] for i in items], [
            'Доставка в Кировск, Ленинградская область', 'Доставка в Кировск, Мурманская область'])
        self.assertEqual(order['total'], 50002.52)

    def test_legacy_name_is_preserved_until_a_city_is_chosen(self):
        order, items = self.saved_items(self.client.post('/dealer/orders/new', data=self.form()))
        url = f"/dealer/orders/{order['id']}"
        with a.app.app_context():
            db = a.get_db()
            db.execute("UPDATE dealer_order_items SET delivery_city_id=NULL, name='До причала' WHERE id=?",
                       (items[0]['id'],))
            db.commit()
        form = self.form(city='')
        form['item_id[]'] = str(items[0]['id'])
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 400)
        _, lines = self.saved_items(self.client.post(url, data=form))
        self.assertEqual(lines[0]['name'], 'До причала')
        form['item_id[]'] = str(lines[0]['id'])
        form['item_delivery_city_id[]'] = '0200000100000'
        _, lines = self.saved_items(self.client.post(url, data=form))
        self.assertEqual(lines[0]['name'], 'Доставка в Уфу, Республика Башкортостан')

    def test_zero_cost_or_multiplier_is_allowed_like_in_tuning(self):
        for cost, multiplier in [('0', '1.5'), ('100', '0')]:
            with self.subTest(cost=cost, multiplier=multiplier):
                order, items = self.saved_items(self.client.post(
                    '/dealer/orders/new', data=self.form(cost=cost, multiplier=multiplier)))
                self.assertEqual((items[0]['price'], order['total']), (0, 0))

    def test_validation_error_preserves_delivery_fields(self):
        response = self.client.post('/dealer/orders/new', data=self.form(client_name=''))
        self.assertEqual(response.status_code, 400)
        page = response.get_data(as_text=True)
        item = json.loads(re.search(r'<script id="dealerItemsData" type="application/json">(.*?)</script>', page, re.S)[1])[0]
        self.assertEqual((item['kind'], item['cost_price'], item['multiplier']), ('delivery', '10000,50', '1,25'))
        self.assertEqual(item['delivery_city_id'], '4700700100000')

    def test_delivery_has_no_catalog_card_or_boat_options(self):
        form = self.form()
        form['item_option_ids[]'] = '[1]'
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 400)
        self.client.post('/dealer/prices/add', data={
            'mode': 'new', 'kind': 'delivery', 'name': 'Доставка', 'price': '1000'})
        self.assertEqual(self.fixture.notice()['type'], 'error')

    def test_client_sees_delivery_without_internal_costs(self):
        order, _ = self.saved_items(self.client.post('/dealer/orders/new', data=self.form()))
        with a.app.app_context():
            db = a.get_db()
            public = a._client_dealer_orders(db, order['client_id'], False)[0]['items'][0]
            internal = a._client_dealer_orders(db, order['client_id'], True)[0]['items'][0]
            token = db.execute('SELECT token FROM clients WHERE id = ?', (order['client_id'],)).fetchone()[0]
        self.assertEqual((public['kind_label'], public['price']), ('Доставка', 12500.63))
        self.assertNotIn('cost_price', public)
        self.assertNotIn('multiplier', public)
        self.assertEqual(internal['cost_price'], 10000.5)
        page = a.app.test_client().get(f'/client/{token}').get_data(as_text=True)
        self.assertIn('Доставка в Гатчину, Ленинградская область', page)
        self.assertNotIn('Доставка до причала клиента', page)
        self.assertNotIn('10000.5', page)
        self.assertNotIn('Себестоимость', page)

    def test_schema_upgrade_preserves_existing_selling_prices(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('''CREATE TABLE dealer_order_items (
                id INTEGER PRIMARY KEY, order_id INTEGER, kind TEXT, profile_id INTEGER, name TEXT,
                serial_number TEXT, quantity INTEGER, price REAL, position INTEGER)''')
            db.execute("INSERT INTO dealer_order_items VALUES (1, 1, 'boat', NULL, 'Лодка', '', 1, 123456.78, 0)")
            schema.init_schema(db)
            schema.init_schema(db)
            self.assertGreater(db.execute('SELECT COUNT(*) FROM dealer_delivery_cities').fetchone()[0], 1100)
            self.assertEqual(db.execute('SELECT price, cost_price, multiplier FROM dealer_order_items').fetchone(),
                             (123456.78, 0, 1))
