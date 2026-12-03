import json
from support import application_module as m
import test_tuning_order_without_works as fixture
from modules import tuning_work_variants as variants


class WorkVariantTests(fixture.TuningOrderWithoutWorksTests):
    CLIENT_NAME = 'tuning-variants-test'
    OPTIONS = [dict(name='Базовая', cost_price=100, price=300), dict(name='Премиум', cost_price=250, price=700)]

    def variant_form(self, suffix='V', selected=0, item_id=None):
        data = self.form(suffix, works=[('Обшивка', 999, 9)], item_ids=[item_id] if item_id else [])
        data.add('variants_json[]', json.dumps(self.OPTIONS, ensure_ascii=False))
        data.add('selected_variant[]', str(selected))
        return data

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
