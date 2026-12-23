import json
import re
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from support import application_module as m
import test_tuning_order_without_works as fixture
from modules import currency_rates, tuning_work_variants as variants


class WorkVariantTests(fixture.TuningOrderWithoutWorksTests):
    CLIENT_NAME = 'tuning-variants-test'
    OPTIONS = [dict(name='Базовая', cost_price=100, price=300), dict(name='Премиум', cost_price=250, price=700)]

    def variant_form(self, suffix='V', selected=0, item_id=None):
        data = self.form(suffix, works=[('Обшивка', 999, 9)], item_ids=[item_id] if item_id else [])
        data.add('variants_json[]', json.dumps(self.OPTIONS, ensure_ascii=False))
        data.add('selected_variant[]', str(selected))
        return data

    def client_quote(self, *, status='estimate', suffix='V', currency='RUB'):
        data = self.variant_form(suffix=suffix)
        data.add('item_discount_value[]', '10')
        data.add('item_discount_type[]', 'percent')
        data['discount_value'] = '20'
        data['currency'] = currency
        self.assertEqual(self.client.post('/tuning/add', data=data).status_code, 302)
        order = self.order(suffix)
        with m.app.app_context():
            db = m.get_db()
            db.execute('UPDATE tuning_orders SET status=? WHERE id=?', (status, order['id']))
            token = db.execute('SELECT token FROM clients WHERE id=?', (order['client_id'],)).fetchone()['token']
            db.commit()
        return f'/client/{token}', self.items(order['id'])[0]

    def quote_revision(self, page):
        match = re.search(r'name="variant_revision" value="([a-f0-9]{64})"', page)
        self.assertIsNotNone(match)
        return match.group(1)

    def test_client_selects_then_approves_the_saved_variant(self):
        page_url, item = self.client_quote()
        http = m.app.test_client()
        page = http.get(page_url).get_data(as_text=True)
        original_revision = self.quote_revision(page)
        self.assertIn('<summary>Базовая</summary>', page)
        self.assertNotIn('Обшивка', page)
        self.assertIn('Премиум', page)
        self.assertNotIn('cost_price', page)
        self.assertNotIn('Себестоимость', page)
        item_url = f"{page_url}/item/{item['id']}"
        picked = http.post(item_url + '/variant', data={
            'variant_revision': original_revision, 'variant_index': 1, 'price': 1,
        }, follow_redirects=True)
        self.assertEqual(picked.status_code, 200)
        updated_page = picked.get_data(as_text=True)
        self.assertIn('<summary>Премиум</summary>', updated_page)
        self.assertIn('504 ₽', updated_page)
        self.assertIn('630 ₽', updated_page)
        order = self.order('V')
        item = self.items(order['id'])[0]
        self.assertEqual((item['work_name'], item['selected_variant'], item['cost_price'], item['price'], order['total']),
                         ('Премиум', 1, 250, 630, 504))

        stale = http.post(item_url + '/approve', data={
            'variant_revision': original_revision, 'variant_index': 0,
        }, follow_redirects=True)
        self.assertIn('Условия работы изменились', stale.get_data(as_text=True))
        self.assertEqual(self.items(order['id'])[0]['status'], 'pending')

        revision = self.quote_revision(updated_page)
        with mock.patch.object(m, 'dispatch_notification') as notify, mock.patch.object(m, 'send_push_notification'):
            approved = http.post(item_url + '/approve', data={
                'variant_revision': revision, 'variant_index': 1,
            }, follow_redirects=True).get_data(as_text=True)
            self.assertEqual(notify.call_args.args[2].splitlines()[-1], 'Работа: Премиум')
        self.assertRegex(approved, r'<td>\s*Премиум\s*</td>')
        self.assertNotIn('data-client-variant>', approved)
        http.post(item_url + '/variant', data={'variant_revision': revision, 'variant_index': 0})
        item = self.items(order['id'])[0]
        self.assertEqual((item['status'], item['selected_variant'], self.order('V')['total']), ('approved', 1, 504))

    def test_tenge_quote_updates_in_the_cabinet_and_guards_against_a_stale_price(self):
        with TemporaryDirectory() as directory, mock.patch.object(m, 'DB_PATH', str(Path(directory) / 'tuning.db')):
            m.init_db()
            self.check_tenge_quote()

    def check_tenge_quote(self):
        with mock.patch.object(currency_rates, 'get_kzt_rate', return_value=(Decimal('0.2'), '2026-12-22')) as get_quote:
            page_url, item = self.client_quote(currency='KZT')
        get_quote.assert_called_once_with()
        other_url, _ = self.client_quote(suffix='other')
        order = self.order('V')
        terms = {'type': 'schedule', 'payments': [{'date': '2026-12-24', 'amount': '123.45'}]}
        with m.app.app_context():
            db = m.get_db()
            db.execute(
                "UPDATE tuning_orders SET payment_terms_json=? WHERE id=?",
                (json.dumps(terms), order['id']),
            )
            db.execute(
                "INSERT INTO tuning_order_products (order_id, product_id, product_name, quantity, unit_price, "
                "cost_price, unit, list_price, discount_type, discount_value, created_at) "
                "VALUES (?, 0, 'Крепёж', 2, 60, 2, 'piece', 70, 'amount', 10, '2026-12-22')",
                (order['id'],),
            )
            db.execute(
                "INSERT INTO tuning_payments (order_id, amount, paid_at, created_at) "
                "VALUES (?, 40, '2026-12-22', '2026-12-22')",
                (order['id'],),
            )
            m._recompute_order_totals(db, order['id'])
            db.commit()

        http = m.app.test_client()
        suffix = f"/item/{item['id']}"
        with mock.patch.object(currency_rates, 'get_kzt_rate', side_effect=AssertionError('Use the saved rate')):
            page = http.get(page_url).get_data(as_text=True)
            request_data = {'variant_revision': self.quote_revision(page), 'variant_index': 1, 'price': 1}
            self.assertEqual(http.post(other_url + suffix + '/variant', data=request_data).status_code, 404)
            self.assertEqual(self.items(order['id'])[0]['selected_variant'], 0)
            changed = http.post(page_url + suffix + '/variant', data=request_data, follow_redirects=True)
            self.assertEqual(changed.status_code, 200)
        self.assertIn('К доплате 1 360,00 ₸', page)
        self.assertIn('617,25 ₸', page)
        self.assertNotIn('Себестоимость', page)
        self.assertNotIn('cost_price', page)

        changed_html = changed.get_data(as_text=True)
        self.assertIn('<summary>Премиум</summary>', changed_html)
        self.assertIn('3 150,00 ₸', changed_html)
        self.assertIn('К доплате 2 800,00 ₸', changed_html)
        self.assertIn('<span class="v">3 000,00 ₸</span>', changed_html)
        self.assertIn('−50,00 ₸', changed_html)
        self.assertEqual(self.order('V')['total'], 600)
        self.assertEqual(self.items(order['id'])[0]['price'], 630)
        admin = self.client.get(f"/admin/clients/{order['client_id']}/cabinet").get_data(as_text=True)
        self.assertIn('К доплате 560 ₽', admin)
        self.assertNotIn('2 800,00 ₸', admin)

        with m.app.app_context():
            db = m.get_db()
            db.execute("UPDATE tuning_orders SET rub_per_kzt='0.25' WHERE id=?", (order['id'],))
            db.commit()
        stale = http.post(page_url + suffix + '/approve', data={
            'variant_revision': self.quote_revision(changed_html), 'variant_index': 1,
        }, follow_redirects=True)
        self.assertIn('Условия работы изменились', stale.get_data(as_text=True))
        self.assertEqual(self.items(order['id'])[0]['status'], 'pending')

    def test_variant_changes_require_ownership_and_an_active_quote(self):
        page_url, item = self.client_quote()
        other_url, _ = self.client_quote(suffix='other')
        http = m.app.test_client()
        revision = self.quote_revision(http.get(page_url).get_data(as_text=True))
        path = f"/item/{item['id']}/variant"
        request_data = {'variant_revision': revision, 'variant_index': 1}
        self.assertEqual(http.post(other_url + path, data=request_data).status_code, 404)
        self.assertEqual(http.post(page_url + path, data=request_data,
                                   headers={'Sec-Fetch-Site': 'cross-site'}).status_code, 403)
        invalid = http.post(page_url + path, data={**request_data, 'variant_index': 20}, follow_redirects=True)
        self.assertIn('Условия работы изменились', invalid.get_data(as_text=True))
        order = self.order('V')
        with m.app.app_context():
            db = m.get_db()
            db.execute("UPDATE tuning_orders SET status='cancelled' WHERE id=?", (order['id'],))
            db.commit()
        rejected = http.post(page_url + path, data=request_data, follow_redirects=True)
        self.assertIn('Эту работу уже нельзя изменить', rejected.get_data(as_text=True))
        self.assertEqual(self.items(order['id'])[0]['selected_variant'], 0)
        self.assertEqual(self.order('V')['total'], 216)

    def test_edit_validation_error_keeps_variants_and_saved_work_panels(self):
        self.client.post('/tuning/add', data=self.variant_form())
        order = self.order('V');item = self.items(order['id'])[0]
        data = self.variant_form(selected=1,item_id=item['id'])
        data.add('item_discount_value[]','900');data.add('item_discount_type[]','amount')
        response = self.client.post(f"/tuning/edit/{order['id']}", data=data)
        self.assertEqual(response.status_code,400)
        html = response.get_data(as_text=True)
        self.assertIn('скидка не может быть больше цены работы', html)
        self.assertIn('Премиум',html)
        self.assertIn('Остаток бюджета на труд',html)
        self.assertEqual(self.items(order['id'])[0]['selected_variant'],0)
        self.assertEqual(self.order('V')['total'],300)
        data['item_discount_value[]']='90'
        retry = self.client.post(f"/tuning/edit/{order['id']}", data=data, follow_redirects=True)
        self.assertEqual(retry.status_code,200)
        self.assertEqual(self.items(order['id'])[0]['selected_variant'],1)
        self.assertEqual(self.order('V')['total'],610)

    def test_invalid_new_variant_row_does_not_render_unsaved_work_status(self):
        self.client.post('/tuning/add', data=self.variant_form())
        order = self.order('V')
        data = self.variant_form(item_id=None)
        data['order_date']='invalid'
        response = self.client.post(f"/tuning/edit/{order['id']}", data=data)
        self.assertEqual(response.status_code,400)
        self.assertIn('Премиум',response.get_data(as_text=True))
        self.assertEqual(len(self.items(order['id'])),1)

    def test_selected_variant_is_the_only_work_name(self):
        data = self.variant_form()
        data['work_name[]']=''
        self.assertEqual(self.client.post('/tuning/add',data=data).status_code,302)
        order=self.order('V');item=self.items(order['id'])[0]
        self.assertEqual(item['work_name'],'Базовая')
        with m.app.app_context():
            db=m.get_db()
            variants.select_variant(db,item,1)
            db.commit()
        self.assertEqual(self.items(order['id'])[0]['work_name'],'Премиум')

    def test_existing_names_are_backfilled_on_plain_sqlite_connection(self):
        import sqlite3
        db=sqlite3.connect(':memory:')
        try:
            db.execute('CREATE TABLE tuning_order_items (id INTEGER, work_name TEXT, variants_json TEXT, selected_variant INTEGER)')
            db.execute('INSERT INTO tuning_order_items VALUES (1, ?, ?, 1)', ('Отдельное название',json.dumps(self.OPTIONS)))
            variants.sync_names(db)
            variants.sync_names(db)
            self.assertEqual(db.execute('SELECT work_name FROM tuning_order_items').fetchone()[0],'Премиум')
        finally:
            db.close()

    def test_create_and_switch_persist_exact_selected_cost_and_total(self):
        self.assertEqual(self.client.post('/tuning/add', data=self.variant_form()).status_code, 302)
        order = self.order('V');item = self.items(order['id'])[0]
        self.assertEqual((item['cost_price'], item['price'], order['total']), (100, 300, 300))
        self.assertEqual(len(json.loads(item['variants_json'])), 2)
        response = self.client.post(f"/tuning/edit/{order['id']}", data=self.variant_form(selected=1,item_id=item['id']))
        self.assertEqual(response.status_code, 302)
        item = self.items(order['id'])[0]
        self.assertEqual((item['cost_price'], item['price'], self.order('V')['total']), (250,700,700))
        self.assertEqual(item['selected_variant'], 1)
        html = self.client.get(f"/tuning/edit/{order['id']}").get_data(as_text=True)
        self.assertIn('workVariantsDialog', html)
        self.assertIn('Премиум', html)

    def test_discount_and_server_selection_use_only_one_variant(self):
        data = self.variant_form()
        data.add('item_discount_value[]','10');data.add('item_discount_type[]','percent')
        data['discount_value']='20'
        self.client.post('/tuning/add', data=data)
        order = self.order('V');item = self.items(order['id'])[0]
        self.assertEqual((item['list_price'],item['price'],order['total']),(300,270,216))
        with m.app.app_context():
            db = m.get_db();variants.select_variant(db, item, 1);m._recompute_order_totals(db,order['id']);db.commit()
            projected = db.execute('SELECT * FROM tuning_order_items WHERE id=?',(item['id'],)).fetchone()
            public = variants.public_variants(projected)
        self.assertEqual(self.order('V')['total'],504)
        self.assertEqual(public['variants'][1]['price'],630)
        self.assertNotIn('cost_price',json.dumps(public))

    def test_invalid_prices_and_selected_index_are_rejected(self):
        for raw, selected in [(json.dumps(self.OPTIONS), '10'), ('[{"name":"x","cost_price":NaN,"price":3},{"name":"y","cost_price":1,"price":3}]','0'), ('{}','0')]:
            data=self.variant_form();data['variants_json[]']=raw;data['selected_variant[]']=selected
            self.assertEqual(self.client.post('/tuning/add',data=data).status_code,400)
            self.assertIsNone(self.order('V'))

    def test_zero_cost_positive_price_and_copy(self):
        data=self.variant_form();options=[dict(name='Бесплатные материалы',cost_price=0,price=400),self.OPTIONS[1]]
        data['variants_json[]']=json.dumps(options)
        self.assertEqual(self.client.post('/tuning/add',data=data).status_code,302)
        order=self.order('V');item=self.items(order['id'])[0]
        self.assertEqual((item['cost_price'],item['price']), (0,400))
        self.assertEqual(self.client.post(f"/tuning/{order['id']}/copy").status_code,302)
        with m.app.app_context():
            copy=m.get_db().execute('SELECT * FROM tuning_order_items WHERE order_id!=? AND variants_json=?',(order['id'],item['variants_json'])).fetchone()
            self.assertIsNotNone(copy)
            self.assertEqual(copy['selected_variant'],0)

    def test_draft_variants_survive_other_validation_error(self):
        data=self.variant_form();data['order_date']='invalid'
        response=self.client.post('/tuning/add',data=data)
        self.assertEqual(response.status_code,400)
        html=response.get_data(as_text=True)
        self.assertIn('Премиум',html)
        self.assertIn('Обшивка',html)
