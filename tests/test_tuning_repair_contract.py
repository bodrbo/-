import json
from pathlib import Path
from support import application_module as appmod
from test_tuning_ship_ticket import TuningShipTicketTests
from test_tuning_winter_parking import complete_data
from modules import tuning_repair_contract as repair

class RepairContractTests(TuningShipTicketTests):
    MARK='repair-contract-test'

    def values(self):
        data={k:'Не имеется' for k in repair.FIELDS};data.update({k:v for k,v in complete_data().items() if k in repair.FIELDS})
        data.update(number='ПР-TEST',handover_date='2026-10-02',term='Один месяц после предоплаты',warranty='12 месяцев')
        return data

    def seed(self,terms=None):
        with appmod.app.app_context():
            db=appmod.get_db()
            db.execute('UPDATE tuning_orders SET total=690,subtotal=690,payment_terms_json=? WHERE id=?',(json.dumps(terms or {'type':'prepayment','percent':'30'}),self.order_id))
            db.execute("INSERT INTO tuning_order_items (order_id,work_name,cost_price,multiplier,price,status) VALUES (?,'Работа из заказа',0,1,450,'approved')",(self.order_id,))
            db.execute("INSERT INTO tuning_order_items (order_id,work_name,cost_price,multiplier,price,status) VALUES (?,'Снятая работа',0,1,999,'removed')",(self.order_id,))
            db.execute("INSERT INTO tuning_order_products (order_id,product_id,product_name,quantity,unit_price,cost_price,unit,position,created_at) VALUES (?,0,'Товар из заказа',2,120,0,'piece',0,'2026-10-01')",(self.order_id,))
            db.commit()

    def test_create_update_pdf_current_terms_and_order_lines(self):
        self.seed();url=f'/tuning/{self.order_id}/repair-contract'
        self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(self.client.post(url,data=self.values()).status_code,302)
        response=self.client.get(url+'.pdf');self.assertEqual(response.status_code,200)
        import fitz
        with fitz.open(stream=response.data,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        for phrase in ['ДОГОВОР ПОДРЯДА','Приложение № 1','Приложение № 2','Работа из заказа','Товар из заказа','Покупные товары','207.00']:
            self.assertIn(phrase,text)
        self.assertNotIn('Снятая работа',text);self.assertNotIn('Капустина',text)
        Path('/private/tmp/repair-contract-preview.pdf').write_bytes(response.data)
        with appmod.app.app_context():
            db=appmod.get_db();db.execute('UPDATE tuning_orders SET payment_terms_json=? WHERE id=?',(json.dumps({'type':'schedule','payments':[{'date':'2026-12-20','amount':'690.00'}]}),self.order_id));db.commit()
        with fitz.open(stream=self.client.get(url+'.pdf').data,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        self.assertIn('207.00',text)
        old=self.client.get(url+'.pdf?version=1').data
        self.assertEqual(self.client.post(url,data=self.values()).status_code,302)
        self.assertEqual(self.client.get(url+'.pdf?version=1').data,old)
        with fitz.open(stream=self.client.get(url+'.pdf?version=2').data,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        self.assertIn('20.12.2026',text);self.assertNotIn('207.00',text)
        self.assertIn(url,self.client.get(f'/tuning/edit/{self.order_id}').get_data(as_text=True))
        self.assertEqual(self.client.post(url,data=self.values()).status_code,302)

    def test_all_fields_optional_and_blank_pdf_can_be_saved(self):
        url=f'/tuning/{self.order_id}/repair-contract'
        self.assertFalse(any(required for _,fields in repair.GROUPS for _,_,_,required in fields))
        response=self.client.post(url,data={})
        self.assertEqual(response.status_code,302)
        pdf=self.client.get(url+'.pdf')
        self.assertEqual(pdf.status_code,200)
        self.assertTrue(pdf.data.startswith(b'%PDF-'))
        Path('/private/tmp/repair-empty.pdf').write_bytes(pdf.data)
        self.assertIn('Версия 1',self.client.get(url).get_data(as_text=True))
        self.assertEqual(self.client.get(url+'.pdf?version=99999').status_code,404)

    def test_auth_validation_and_delete_cleanup(self):
        url=f'/tuning/{self.order_id}/repair-contract'
        self.assertEqual(appmod.app.test_client().get(url).status_code,302)
        self.assertEqual(self.client.get(f'/tuning/{self.motor_order_id}/repair-contract').status_code,404)
        self.assertEqual(self.client.post(url,data={'contract_date':'bad-date'}).status_code,400)
        self.seed();self.client.post(url,data=self.values());self.client.post(f'/tuning/delete/{self.order_id}')
        self.assertEqual(self.client.get(url+'.pdf').status_code,404)

    def test_pending_work_blocks_pdf_and_preserves_input(self):
        self.seed()
        with appmod.app.app_context():
            db=appmod.get_db();db.execute("UPDATE tuning_order_items SET price_pending=1 WHERE order_id=? AND status!='removed'",(self.order_id,));db.commit()
        response=self.client.post(f'/tuning/{self.order_id}/repair-contract',data=self.values())
        self.assertEqual(response.status_code,400)
        self.assertIn('рассчитайте стоимость',response.get_data(as_text=True))

    def test_existing_contract_is_kept_as_first_version_when_edited(self):
        data=self.values()
        with appmod.app.app_context():
            db=appmod.get_db();db.execute('INSERT INTO tuning_repair_contracts (order_id,data_json,updated_at) VALUES (?,?,?)',(self.order_id,json.dumps(data),'2026-12-14'));db.commit()
        url=f'/tuning/{self.order_id}/repair-contract'
        self.assertEqual(self.client.post(url,data={}).status_code,302)
        import fitz
        with fitz.open(stream=self.client.get(url+'.pdf?version=1').data,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        self.assertIn('Тестов Тест Тестович',text)
        self.assertEqual(self.client.get(url+'.pdf').data,self.client.get(url+'.pdf?version=2').data)
        self.client.post(f'/tuning/delete/{self.order_id}')
        with appmod.app.app_context():
            self.assertIsNone(appmod.get_db().execute('SELECT 1 FROM tuning_repair_contract_versions WHERE order_id=?',(self.order_id,)).fetchone())
