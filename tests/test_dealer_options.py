import io
import html
import json
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from support import application_module as a
import test_dealer_center as dealer_tests


class DealerOptionsTests(unittest.TestCase):
    def setUp(self):
        self.fixture = dealer_tests.DealerCenterTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        settings = patch.dict(a.app.config, DEALER_OPTION_PHOTO_DIR=self.directory.name)
        settings.start()
        self.addCleanup(settings.stop)
        self.addCleanup(self.clear_options)

    def clear_options(self):
        with a.app.app_context():
            db = a.get_db()
            db.execute("DELETE FROM dealer_boat_options")
            db.commit()

    def rows(self, sql, args=()):
        with a.app.app_context():
            return [dict(r) for r in a.get_db().execute(sql, args).fetchall()]

    def photo(self):
        output = io.BytesIO()
        Image.new('RGB', (8, 6), 'blue').save(output, 'PNG')
        output.seek(0)
        return output, 'photo.png'

    def option_form(self, **values):
        data = dict(name='Тент для лодки', description='Защита от дождя и солнца', price='25000',
                    profile_id=str(self.fixture.boat_id))
        data.update(values)
        return data

    def create_option(self, **values):
        response = self.client.post('/dealer/options', data={**self.option_form(**values), 'photo': self.photo()})
        self.assertEqual(response.status_code, 302)
        return self.rows('SELECT * FROM dealer_boat_options ORDER BY id DESC LIMIT 1')[0]

    def order_form(self, option_ids, quantity='1', item_id='', price='100000', **overrides):
        form = self.fixture.form(items=[('boat', str(self.fixture.boat_id), 'Дилерская лодка Тест', '', quantity, price)], **overrides)
        form['item_option_ids[]'] = json.dumps(option_ids)
        form['item_id[]'] = str(item_id)
        return form

    def create_order(self, option_ids, **fields):
        response = self.client.post('/dealer/orders/new', data=self.order_form(option_ids, **fields))
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True))
        return self.fixture.order()

    def add_boat(self, suffix):
        with a.app.app_context():
            db = a.get_db()
            boat_id = db.execute(
                "INSERT INTO tuning_boat_profiles (model_key, model_name, equipment_type, specifications, created_at, updated_at) "
                "VALUES (?, ?, 'boat', '', '2026-12-14 10:00', '2026-12-14 10:00')",
                ('dealer-test-' + suffix, 'Совместимая лодка ' + suffix),
            ).lastrowid
            db.commit()
            return boat_id

    def test_multiple_models_work_in_catalog_orders_and_saved_details(self):
        second = self.add_boat('second')
        third = self.add_boat('third')
        ids = [self.fixture.boat_id, second]
        option = self.create_option(compatibility_scope='selected', **{'profile_ids[]': [str(i) for i in ids]})
        self.assertEqual(json.loads(option['profile_ids_json']), ids)
        page = self.client.get(f"/dealer/prices/options/{option['id']}").get_data(as_text=True)
        self.assertIn('Совместимая лодка second', page)
        for boat_id in ids:
            self.assertIn(f'value="{boat_id}" checked', page)
            form = self.order_form([option['id']])
            form['item_profile_id[]'] = str(boat_id)
            self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 302)
            order = self.fixture.order()
            self.assertEqual(order['total'], 125000)
            snapshot = json.loads(self.fixture.items(order['id'])[0]['options_json'])[0]
            self.assertEqual(snapshot['profile_ids'], ids)
            self.assertEqual(len(snapshot['boat_names']), 2)
        form['item_profile_id[]'] = str(third)
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 400)

    def test_existing_boat_without_catalog_link_offers_and_saves_its_compatible_option(self):
        second = self.add_boat('second')
        option = self.create_option(compatibility_scope='selected', **{
            'profile_ids[]': [str(self.fixture.boat_id), str(second)],
        })
        self.assertEqual(self.fixture.create(items=[(
            'boat', '', 'СОВМЕСТИМАЯ  ЛОДКА second', '', '1', '100000',
        )]).status_code, 302)
        order = self.fixture.order()
        item = self.fixture.items(order['id'])[0]
        # Simulate an existing order line that predates the catalog link.
        with a.app.app_context():
            db = a.get_db()
            db.execute('UPDATE dealer_order_items SET profile_id=NULL WHERE id=?', (item['id'],))
            db.commit()
        url = f"/dealer/orders/{order['id']}"
        page = self.client.get(url).get_data(as_text=True)
        data = json.loads(re.search(
            r'<script id="dealerItemsData" type="application/json">(.*?)</script>', page, re.S,
        )[1])
        self.assertEqual(data[0]['profile_id'], second)
        self.assertIsNone(self.fixture.items(order['id'])[0]['profile_id'])

        form = self.order_form([option['id']], item_id=item['id'])
        form['item_name[]'] = 'Совместимая\u00a0  лодка second'
        form['item_profile_id[]'] = ''
        self.assertEqual(self.client.post(url, data=form).status_code, 302)
        saved = self.fixture.items(order['id'])[0]
        self.assertEqual((saved['profile_id'], saved['price']), (second, 125000))

    def test_recovering_old_boat_link_preserves_option_price(self):
        boat_id = self.add_boat('old-link')
        option = self.create_option(profile_id=str(boat_id))
        form = self.order_form([option['id']])
        form['item_name[]'] = 'Совместимая лодка old-link'
        form['item_profile_id[]'] = str(boat_id)
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 302)
        order = self.fixture.order()
        item = self.fixture.items(order['id'])[0]
        with a.app.app_context():
            db = a.get_db()
            db.execute('UPDATE dealer_order_items SET profile_id=NULL WHERE id=?', (item['id'],))
            db.execute('UPDATE dealer_boat_options SET active=0, price=30000 WHERE id=?', (option['id'],))
            db.commit()
        form['item_id[]'] = str(item['id'])
        response = self.client.post(f"/dealer/orders/{order['id']}", data=form)
        self.assertEqual(response.status_code, 302)
        saved = self.fixture.items(order['id'])[0]
        self.assertEqual((saved['profile_id'], saved['options_json'], saved['price']),
                         (boat_id, item['options_json'], 125000))

    def test_compatibility_can_change_without_rewriting_sold_options(self):
        second = self.add_boat('second')
        option = self.create_option(compatibility_scope='selected', **{'profile_ids[]': [str(self.fixture.boat_id), str(second)]})
        order = self.create_order([option['id']])
        item = self.fixture.items(order['id'])[0]
        # A snapshot written before the multiple-model change remains readable.
        old_snapshot = json.loads(item['options_json'])
        for snapshot in old_snapshot:
            for key in ('profile_ids', 'boat_names', 'boat_name'):
                snapshot.pop(key, None)
        with a.app.app_context():
            db = a.get_db()
            db.execute('UPDATE dealer_order_items SET options_json=? WHERE id=?', (json.dumps(old_snapshot), item['id']))
            db.commit()
        data = self.option_form(compatibility_scope='selected', **{'profile_ids[]': [str(second)]})
        self.assertEqual(self.client.post(f"/dealer/prices/options/{option['id']}", data=data).status_code, 302)
        self.assertEqual(self.client.post('/dealer/orders/new', data=self.order_form([option['id']])).status_code, 400)
        self.assertEqual(self.client.post(f"/dealer/orders/{order['id']}", data=self.order_form([option['id']], item_id=item['id'])).status_code, 302)
        self.assertEqual(self.fixture.order()['total'], 125000)
        self.assertEqual(json.loads(self.fixture.items(order['id'])[0]['options_json']), old_snapshot)
        data['compatibility_scope'] = 'all'
        self.assertEqual(self.client.post(f"/dealer/prices/options/{option['id']}", data=data).status_code, 302)
        self.assertEqual(json.loads(self.rows('SELECT profile_ids_json FROM dealer_boat_options')[0]['profile_ids_json']), [])
        self.create_order([option['id']])

    def test_invalid_compatibility_preserves_the_existing_option(self):
        option = self.create_option()
        for raw_ids in ([], [str(self.fixture.motor_id)], ['999999'], ['bad'], [str(self.fixture.boat_id), 'bad']):
            with self.subTest(raw_ids=raw_ids):
                data = self.option_form(compatibility_scope='selected', **{'profile_ids[]': raw_ids})
                response = self.client.post(f"/dealer/prices/options/{option['id']}", data=data)
                self.assertEqual(response.status_code, 400)
                self.assertIn('value="selected" checked', response.get_data(as_text=True))
                self.assertEqual(self.rows('SELECT * FROM dealer_boat_options')[0], option)

    def test_legacy_compatibility_migrates_once_and_global_stays_global(self):
        from modules.dealer.schema import init_schema
        from modules.dealer.options import catalog

        with sqlite3.connect(':memory:') as db:
            db.row_factory = sqlite3.Row
            db.execute('CREATE TABLE tuning_boat_profiles (id INTEGER, model_name TEXT, equipment_type TEXT)')
            db.execute("INSERT INTO tuning_boat_profiles VALUES (7, 'Старая модель', 'boat')")
            db.execute('CREATE TABLE dealer_boat_options (id INTEGER PRIMARY KEY, profile_id INTEGER, name TEXT, description TEXT, price REAL, photo_filename TEXT, active INTEGER, created_at TEXT, updated_at TEXT)')
            for oid, model in ((1, 7), (2, None)):
                db.execute("INSERT INTO dealer_boat_options VALUES (?, ?, 'Опция', 'Описание', 100, 'photo.jpg', 1, '', '')", (oid, model))
            init_schema(db)
            self.assertEqual([o['profile_ids'] for o in catalog(db)], [[7], []])
            db.execute("UPDATE dealer_boat_options SET profile_ids_json='[]' WHERE id=1")
            init_schema(db)
            self.assertEqual([o['profile_ids'] for o in catalog(db)], [[], []])

    def test_catalog_photo_and_admin_access(self):
        option = self.create_option()
        page = self.client.get('/dealer/options').get_data(as_text=True)
        self.assertIn(option['name'], page)
        self.assertIn(option['description'], page)
        photo = self.client.get('/dealer/options/photos/' + option['photo_filename'])
        self.assertEqual(photo.status_code, 200)
        self.assertEqual(photo.mimetype, 'image/jpeg')
        self.assertEqual(Image.open(io.BytesIO(photo.get_data())).size, (8, 6))
        photo.close()
        anonymous = a.app.test_client()
        self.assertEqual(anonymous.get('/dealer/options').status_code, 302)
        self.assertEqual(anonymous.post('/dealer/options', data={}).status_code, 302)
        self.assertEqual(anonymous.post(f"/dealer/options/{option['id']}/active", data={}).status_code, 302)
        self.assertEqual(self.client.get('/dealer/options/photos/invalid.jpg').status_code, 404)

    def test_schema_upgrade_preserves_old_selling_prices(self):
        from modules.dealer.schema import init_schema
        from modules.dealer.options import item_view

        with sqlite3.connect(':memory:') as db:
            db.row_factory = sqlite3.Row
            db.execute('CREATE TABLE dealer_order_items (id INTEGER PRIMARY KEY, order_id INTEGER, price REAL)')
            db.execute('INSERT INTO dealer_order_items VALUES (1, 1, 100000)')
            init_schema(db)
            init_schema(db)
            item = item_view(db.execute('SELECT * FROM dealer_order_items').fetchone())
            self.assertEqual((item['price'], item['base_price'], item['options']), (100000, 100000, []))

    def test_required_photo_description_and_valid_cost(self):
        cases = [self.option_form(), self.option_form(description=''), self.option_form(price='-1'),
                 self.option_form(price='nan'), self.option_form(profile_id=str(self.fixture.motor_id))]
        for data in cases:
            with self.subTest(data=data):
                response = self.client.post('/dealer/options', data=data)
                self.assertEqual(response.status_code, 400)
        response = self.client.post('/dealer/options', data={**self.option_form(), 'photo': (io.BytesIO(b'<svg/>'), 'photo.jpg')})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.rows('SELECT id FROM dealer_boat_options'), [])

    def test_options_are_per_boat_and_count_in_quantity_and_discount(self):
        option = self.create_option()
        order = self.create_order([option['id']], quantity='2', discount_value='10')
        self.assertEqual((order['subtotal'], order['total']), (250000, 225000))
        item = self.fixture.items(order['id'])[0]
        self.assertEqual(item['price'], 125000)
        self.assertEqual(json.loads(item['options_json'])[0]['description'], option['description'])
        page = self.client.get(f"/dealer/orders/{order['id']}").get_data(as_text=True)
        data = json.loads(page.split('<script id="dealerItemsData" type="application/json">')[1].split('</script>')[0])
        self.assertEqual(data[0]['base_price'], 100000)
        self.assertEqual(data[0]['options'][0]['id'], option['id'])
        with a.app.app_context():
            cabinet = a._client_dealer_orders(a.get_db(), order['client_id'], False)
            token = a.get_db().execute('SELECT token FROM clients WHERE id = ?', (order['client_id'],)).fetchone()['token']
        self.assertEqual(cabinet[0]['items'][0]['options'][0]['name'], option['name'])
        page = a.app.test_client().get(f'/client/{token}').get_data(as_text=True)
        self.assertIn('data-dealer-option=', page)
        self.assertIn(html.escape(json.dumps(option['description'], ensure_ascii=True)[1:-1]), page)
        self.assertIn(option['photo_filename'], page)
        self.assertEqual(self.rows('SELECT id FROM supply_writeoffs WHERE dealer_order_id = ?', (order['id'],)), [])

    def test_line_and_option_discounts_are_independent_and_survive_editing(self):
        canopy = self.create_option()
        cover = self.create_option(name='Чехол', price='10000')
        form = self.order_form([canopy['id'], cover['id']], quantity='2', discount_value='5')
        form['item_discount_type[]'] = 'percent'
        form['item_discount_value[]'] = '10'
        form['item_option_discounts[]'] = json.dumps({
            str(canopy['id']): {'type': 'amount', 'value': '2500'},
            str(cover['id']): {'type': 'percent', 'value': '50'},
        })
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 302)
        order = self.fixture.order()
        self.assertEqual((order['subtotal'], order['total']), (235000, 223250))
        line = self.fixture.items(order['id'])[0]
        self.assertEqual((line['price'], line['list_price'], line['discount_value']), (117500, 100000, 10))
        snapshots = json.loads(line['options_json'])
        self.assertEqual([(o['price'], o['list_price']) for o in snapshots], [(22500, 25000), (5000, 10000)])

        url = f"/dealer/orders/{order['id']}"
        page = self.client.get(url).get_data(as_text=True)
        data = json.loads(re.search(
            r'<script id="dealerItemsData" type="application/json">(.*?)</script>', page, re.S,
        )[1])
        self.assertEqual((data[0]['base_price'], data[0]['discount_value'], data[0]['options']),
                         (100000, 10, snapshots))

        self.assertEqual(self.fixture.pay(order['id'], amount='20000,45').status_code, 302)
        token = self.rows('SELECT token FROM clients WHERE id = ?', (order['client_id'],))[0]['token']
        cabinet = a.app.test_client().get(f'/client/{token}').get_data(as_text=True)
        card = cabinet.split(f'id="dealer-order-{order["id"]}"', 1)[1].split('</details>', 1)[0]
        self.assertEqual(card.count('data-dealer-option='), 2)
        for before, discount, after in (
            ('100\u00a0000', '10%', '90\u00a0000'),
            ('25\u00a0000', '2\u00a0500 ₽', '22\u00a0500'),
            ('10\u00a0000', '50%', '5\u00a0000'),
        ):
            with self.subTest(discount=discount):
                self.assertRegex(card, (
                    rf'Цена до скидки">{before} ₽</s>\s*'
                    rf'<span class="work-discount-badge">Скидка {discount}</span>\s*'
                    rf'<strong>{after} ₽</strong>'
                ))
        self.assertIn('С опциями: 117\u00a0500 ₽', card)
        self.assertIn('Скидка на заказ</span><strong class="work-discount-total">−11\u00a0750 ₽', card)
        self.assertIn('Общая сумма</span><strong>223\u00a0250 ₽', card)
        self.assertIn('К доплате 203\u00a0249,55 ₽', card)

        with a.app.app_context():
            db = a.get_db()
            db.execute("UPDATE dealer_boat_options SET price=40000 WHERE id=?", (canopy['id'],))
            db.commit()
        form['item_id[]'] = str(line['id'])
        form['item_discount_value[]'] = ''
        form['item_option_discounts[]'] = json.dumps({
            str(canopy['id']): {'type': 'amount', 'value': ''},
            str(cover['id']): {'type': 'percent', 'value': '50'},
        })
        self.assertEqual(self.client.post(url, data=form).status_code, 302)
        line = self.fixture.items(order['id'])[0]
        self.assertIsNone(line['list_price'])
        self.assertEqual(line['price'], 130000)
        self.assertEqual([o['price'] for o in json.loads(line['options_json'])], [25000, 5000])
        self.assertEqual(self.fixture.order()['total'], 247000)

    def test_rejects_discount_larger_than_its_own_price_and_preserves_input(self):
        option = self.create_option()
        form = self.order_form([option['id']])
        form['item_discount_type[]'] = 'amount'
        form['item_discount_value[]'] = '100001'
        discount = {str(option['id']): {'type': 'percent', 'value': '12,5'}}
        form['item_option_discounts[]'] = json.dumps(discount)
        response = self.client.post('/dealer/orders/new', data=form)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Скидка не может быть больше цены за единицу.', response.get_data(as_text=True))
        data = json.loads(re.search(
            r'<script id="dealerItemsData" type="application/json">(.*?)</script>', response.get_data(as_text=True), re.S,
        )[1])
        self.assertEqual((data[0]['discount_value'], json.loads(data[0]['option_discounts_raw'])), ('100001', discount))
        form['item_discount_value[]'] = '100'
        form['item_option_discounts[]'] = json.dumps({str(option['id']): {'type': 'amount', 'value': '25001'}})
        response = self.client.post('/dealer/orders/new', data=form)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Доп. опция «Тент для лодки»: Скидка не может быть больше цены', response.get_data(as_text=True))
        self.assertIsNone(self.fixture.order())

    def test_saved_snapshots_survive_price_photo_changes_and_archiving(self):
        option = self.create_option()
        order = self.create_order([option['id']])
        item = self.fixture.items(order['id'])[0]
        response = self.client.post(f"/dealer/options/{option['id']}", data={
            **self.option_form(price='50000', description='Новое описание'), 'photo': self.photo(),
        })
        self.assertEqual(response.status_code, 302)
        self.client.post(f"/dealer/options/{option['id']}/active", data={'active': '0'})
        response = self.client.post(f"/dealer/orders/{order['id']}", data=self.order_form([option['id']], item_id=item['id']))
        self.assertEqual(response.status_code, 302)
        saved = self.fixture.items(order['id'])[0]
        self.assertEqual(saved['price'], 125000)
        snapshot = json.loads(saved['options_json'])[0]
        self.assertEqual(snapshot['description'], option['description'])
        self.assertEqual(snapshot['photo_filename'], option['photo_filename'])
        photo = self.client.get('/dealer/options/photos/' + option['photo_filename'])
        self.assertEqual(photo.status_code, 200)
        photo.close()
        self.assertEqual(self.client.post('/dealer/orders/new', data=self.order_form([option['id']])).status_code, 400)
        self.assertEqual(self.client.post(f"/dealer/orders/{order['id']}", data=self.order_form([], item_id=saved['id'])).status_code, 302)
        self.assertEqual(self.fixture.order()['total'], 100000)

    def test_unknown_duplicate_and_incompatible_options_are_rejected(self):
        option = self.create_option()
        cases = [self.order_form([999999]), self.order_form([option['id'], option['id']])]
        motor = self.order_form([option['id']])
        motor['item_kind[]'] = 'motor'
        motor['item_profile_id[]'] = str(self.fixture.motor_id)
        cases.append(motor)
        free_boat = self.order_form([option['id']])
        free_boat['item_profile_id[]'] = ''
        free_boat['item_name[]'] = 'Лодка вне каталога'
        cases.append(free_boat)
        invalid_json = self.order_form([])
        invalid_json['item_option_ids[]'] = '{"price":1}'
        cases.append(invalid_json)
        for form in cases:
            with self.subTest(form=list(form.items())):
                self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 400)
        self.assertIsNone(self.fixture.order())

    def test_order_validation_keeps_options_and_never_trusts_submitted_prices(self):
        option = self.create_option()
        form = self.order_form([option['id']])
        form['option_price[]'] = '1'
        form['client_name'] = ''
        response = self.client.post('/dealer/orders/new', data=form)
        self.assertEqual(response.status_code, 400)
        data = json.loads(response.get_data(as_text=True).split('<script id="dealerItemsData" type="application/json">')[1].split('</script>')[0])
        self.assertEqual(json.loads(data[0]['option_ids_raw']), [option['id']])
        form['client_name'] = dealer_tests.CLIENT
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 302)
        self.assertEqual(self.fixture.order()['total'], 125000)

    def test_two_boats_have_independent_options_and_global_option_works(self):
        option = self.create_option(profile_id='')
        form = self.order_form([option['id']])
        second = self.fixture.form(items=[('boat', '', 'Вторая лодка', '', '1', '50000')])
        for key in ('item_kind[]', 'item_profile_id[]', 'item_name[]', 'item_serial[]', 'item_quantity[]', 'item_price[]'):
            form.add(key, second[key])
        form.add('item_option_ids[]', '[]')
        form.add('item_id[]', '')
        self.assertEqual(self.client.post('/dealer/orders/new', data=form).status_code, 302)
        order = self.fixture.order()
        self.assertEqual(order['total'], 175000)
        first, second = self.fixture.items(order['id'])
        self.assertEqual(len(json.loads(first['options_json'])), 1)
        self.assertEqual(json.loads(second['options_json']), [])


if __name__ == '__main__':
    unittest.main()
