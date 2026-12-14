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

    def test_editor_preview_populates_fields_without_saving_version(self):
        import re
        self.seed();url=f'/tuning/{self.order_id}/repair-contract'
        data=self.values();data['action']='edit_clauses'
        response=self.client.post(url,data=data);self.assertEqual(response.status_code,200)
        text=response.get_data(as_text=True)
        clauses=json.loads(re.search(r'<script id="contract-clause-data" type="application/json">(.*?)</script>',text,re.S).group(1))
        self.assertEqual(len(clauses),10);self.assertIn(data['boat_model'],clauses[0])
        self.assertFalse(clauses[0].startswith('1.'))
        self.assertEqual(self.client.get(url+'.pdf').status_code,404)
        Path('/private/tmp/contract-editor-preview.html').write_text(text)

    def test_custom_clauses_are_numbered_saved_and_versioned(self):
        self.seed();url=f'/tuning/{self.order_id}/repair-contract';data=self.values()
        data.update(action='save_editor',clauses_json=json.dumps(['Первый изменённый пункт','Новый пункт договора','Последний пункт']))
        self.assertEqual(self.client.post(url,data=data).status_code,302)
        pdf=self.client.get(url+'.pdf?version=1').data
        import fitz
        with fitz.open(stream=pdf,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        self.assertIn('1. Первый изменённый пункт',text)
        self.assertIn('2. Новый пункт договора',text)
        self.assertIn('4. Реквизиты и подписи сторон',text)
        Path('/private/tmp/repair-custom-editor.pdf').write_bytes(pdf)
        data['clauses_json']=json.dumps(['Новый пункт договора','Первый изменённый пункт'])
        self.assertEqual(self.client.post(url,data=data).status_code,302)
        self.assertEqual(pdf,self.client.get(url+'.pdf?version=1').data)
        with appmod.app.app_context():
            record=appmod.get_db().execute('SELECT data_json FROM tuning_repair_contracts WHERE order_id=?',(self.order_id,)).fetchone()
            self.assertEqual(json.loads(record['data_json'])['custom_clauses'],['Новый пункт договора','Первый изменённый пункт'])

    def test_refresh_and_back_keep_fields_and_do_not_create_versions(self):
        import re
        self.seed();url=f'/tuning/{self.order_id}/repair-contract';data=self.values()
        data.update(action='back_fields',clauses_json=json.dumps(['Ручная редакция']))
        response=self.client.post(url,data=data)
        self.assertEqual(response.status_code,200);self.assertIn('Перейти к редактору пунктов',response.get_data(as_text=True))
        data.update(action='refresh_clauses',boat_model='Другая модель')
        response=self.client.post(url,data=data);text=response.get_data(as_text=True)
        clauses=json.loads(re.search(r'<script id="contract-clause-data" type="application/json">(.*?)</script>',text,re.S).group(1))
        self.assertIn('Другая модель',clauses[0]);self.assertNotIn('Ручная редакция',clauses)
        self.assertEqual(self.client.get(url+'.pdf').status_code,404)

    def test_invalid_editor_payload_is_rejected(self):
        url=f'/tuning/{self.order_id}/repair-contract'
        for payload in ['{bad','{}','[null]',json.dumps(['x']*101),json.dumps(['x'*12001])]:
            response=self.client.post(url,data={'action':'save_editor','clauses_json':payload})
            self.assertEqual(response.status_code,400)
        self.assertEqual(self.client.get(url+'.pdf').status_code,404)

    def test_empty_custom_editor_is_valid(self):
        url=f'/tuning/{self.order_id}/repair-contract'
        self.assertEqual(self.client.post(url,data={'action':'save_editor','clauses_json':'[]'}).status_code,302)
        import fitz
        with fitz.open(stream=self.client.get(url+'.pdf').data,filetype='pdf') as doc:text='\n'.join(p.get_text() for p in doc)
        self.assertIn('1. Реквизиты и подписи сторон',text)

    def test_clause_photos_saved_in_pdf_and_old_version_unchanged(self):
        import base64, io, fitz
        from PIL import Image
        import os
        image = io.BytesIO(); Image.frombytes('RGB',(600,400),os.urandom(600*400*3)).save(image,format='PNG')
        photo = 'data:image/png;base64,' + base64.b64encode(image.getvalue()).decode('ascii')
        self.seed(); url=f'/tuning/{self.order_id}/repair-contract'; data=self.values()
        data.update(action='save_editor',clauses_json=json.dumps(['Пункт с фото','Без фото']),photos_json=json.dumps([[photo],[]]))
        self.assertEqual(self.client.post(url,data=data).status_code,302)
        first=self.client.get(url+'.pdf?version=1').data
        with fitz.open(stream=first,filetype='pdf') as doc:
            self.assertEqual(len(doc[0].get_images()),1)
        with appmod.app.app_context():
            record=appmod.get_db().execute('SELECT data_json FROM tuning_repair_contracts WHERE order_id=?',(self.order_id,)).fetchone()
            saved=json.loads(record['data_json'])
        self.assertTrue(saved['clause_photos'][0][0].startswith('data:image/jpeg;base64,'))
        saved.update(action='back_fields',clauses_json=json.dumps(saved['custom_clauses']),photos_json=json.dumps(saved['clause_photos']))
        response=self.client.post(url,data=saved)
        self.assertEqual(response.status_code,200)
        self.assertIn(b'name="photos_json"',response.data)
        data['photos_json']='[[],[]]'
        self.assertEqual(self.client.post(url,data=data).status_code,302)
        second=self.client.get(url+'.pdf?version=2').data
        with fitz.open(stream=second,filetype='pdf') as doc:self.assertEqual(len(doc[0].get_images()),0)
        self.assertEqual(first,self.client.get(url+'.pdf?version=1').data)

    def test_invalid_clause_photos_rejected_without_saving(self):
        self.seed(); url=f'/tuning/{self.order_id}/repair-contract'
        for photos in ('null','{}','[]','[["https://example.com/image.jpg"]]','[["data:image/png;base64,YmFk"]]','[[1]]','[["x"]]*6'):
            response=self.client.post(url,data={'action':'save_editor','clauses_json':'["Пункт"]','photos_json':photos})
            self.assertEqual(response.status_code,400,photos)
        with appmod.app.app_context():
            self.assertIsNone(appmod.get_db().execute('SELECT 1 FROM tuning_repair_contract_versions WHERE order_id=?',(self.order_id,)).fetchone())
