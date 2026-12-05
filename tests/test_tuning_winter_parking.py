import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import application_module as application
from modules import tuning_winter_parking as winter
from test_tuning_ship_ticket import TuningShipTicketTests


def complete_data():
    values = {key: 'Не имеется' for key in winter.FIELDS}
    values.update(number='ЗС-TEST', contract_date='2026-10-01', start_date='2026-10-15', end_date='2027-04-15',
                  amount='93750.50', length='4.85', width='2.25', year='2024',
                  customer_name='Тестов Тест Тестович', passport_series='0000', passport_number='000000',
                  passport_issued_by='Тестовое подразделение', passport_issue_date='2020-01-01', passport_code='000-000',
                  phone='+70000000000', email='', boat_model='Тестовая модель', registration_number='АА0000RUS78')
    return values


class WinterContractTests(TuningShipTicketTests):
    MARK = 'winter-contract-test'

    def test_contract_flow_saves_and_reopens_pdf_in_order_documents(self):
        url = f'/tuning/{self.order_id}/winter-parking'
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('no-store', page.headers['Cache-Control'])
        self.assertIn('Нет данных — заполните вручную', page.get_data(as_text=True))
        response = self.client.post(url, data=complete_data())
        self.assertEqual(response.status_code, 302)
        pdf = self.client.get(url+'.pdf')
        self.assertEqual(pdf.status_code, 200)
        self.assertTrue(pdf.data.startswith(b'%PDF-'))
        self.assertEqual(pdf.headers['Cache-Control'], 'no-store')
        import fitz
        with fitz.open(stream=pdf.data, filetype='pdf') as doc:
            text = '\n'.join(p.get_text() for p in doc)
        self.assertIn('Тестов Тест Тестович', text)
        self.assertIn('93750.50', text)
        self.assertIn('АА0000RUS78', text)
        self.assertIn('Жмаева Даниила Евгеньевича', text)
        self.assertNotIn('Румянцев', text)
        self.assertNotIn('2717', text)
        self.assertIn('Приложение № 1', text)
        self.assertNotIn('Приложение № 2', text)
        self.assertIn('000000', self.client.get(url).get_data(as_text=True))
        self.assertIn(url+'.pdf', self.client.get(f'/tuning/edit/{self.order_id}').get_data(as_text=True))
        self.assertNotIn('К заказу пока не привязано ни одного документа', self.client.get(f'/tuning/edit/{self.order_id}').get_data(as_text=True))
        Path('/private/tmp/winter-parking-test.pdf').write_bytes(pdf.data)

    def test_validation_does_not_save_incomplete_or_invalid_form(self):
        url = f'/tuning/{self.order_id}/winter-parking'
        values = complete_data()
        values.update(passport_number='', length='nan', end_date='2026-01-01', amount='<b>price</b>')
        result = self.client.post(url, data=values)
        self.assertEqual(result.status_code, 400)
        self.assertIn('Окончание стоянки', result.get_data(as_text=True))
        self.assertEqual(self.client.get(url+'.pdf').status_code, 404)

    def test_create_and_update_work_without_modern_sqlite_upsert(self):
        class LegacyDatabase:
            def __init__(self, connection): self.connection = connection
            def __getattr__(self, name): return getattr(self.connection, name)
            def execute(self, sql, *args):
                if 'ON CONFLICT' in sql.upper() and 'DO UPDATE' in sql.upper():
                    import sqlite3
                    raise sqlite3.OperationalError('near "ON": syntax error')
                return self.connection.execute(sql, *args)
        values = complete_data()
        url = f'/tuning/{self.order_id}/winter-parking'
        with application.app.app_context():
            db = application.get_db()
            with patch.object(application, 'get_db', return_value=LegacyDatabase(db)):
                self.assertEqual(self.client.post(url, data=values).status_code, 302)
                values['amount'] = '125000.25'
                self.assertEqual(self.client.post(url, data=values).status_code, 302)
            rows = db.execute('SELECT data_json FROM tuning_winter_parking_contracts WHERE order_id=?', (self.order_id,)).fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(json.loads(rows[0]['data_json'])['amount'], '125000.25')
        self.assertEqual(self.client.get(url+'.pdf').status_code, 200)

    def test_database_failure_keeps_entered_values_and_rolls_back(self):
        class FailingDatabase:
            def __init__(self, connection): self.connection = connection
            def __getattr__(self, name): return getattr(self.connection, name)
            def execute(self, sql, *args):
                if sql.startswith('UPDATE tuning_winter_parking_contracts'):
                    import sqlite3
                    raise sqlite3.OperationalError('test write failure')
                return self.connection.execute(sql, *args)
        with application.app.app_context():
            db = application.get_db()
            with patch.object(application, 'get_db', return_value=FailingDatabase(db)):
                with self.assertLogs(application.app.logger, level='ERROR'):
                    response = self.client.post(f'/tuning/{self.order_id}/winter-parking', data=complete_data())
            self.assertEqual(response.status_code, 400)
            self.assertIn('Тестов Тест Тестович', response.get_data(as_text=True))
            self.assertIn('Не удалось сохранить договор', response.get_data(as_text=True))
            self.assertIsNone(db.execute('SELECT 1 FROM tuning_winter_parking_contracts WHERE order_id=?', (self.order_id,)).fetchone())

    def test_auth_order_scope_and_motor_guard(self):
        url = f'/tuning/{self.order_id}/winter-parking'
        self.assertEqual(application.app.test_client().get(url).status_code, 302)
        self.assertEqual(self.client.get(f'/tuning/{self.motor_order_id}/winter-parking').status_code, 404)
        self.assertEqual(self.client.get('/tuning/999999999/winter-parking').status_code, 404)
        self.client.post(url, data=complete_data())
        self.assertEqual(self.client.get(f'/tuning/{self.motor_order_id}/winter-parking.pdf').status_code, 404)

    def test_delete_order_removes_private_contract(self):
        self.client.post(f'/tuning/{self.order_id}/winter-parking', data=complete_data())
        self.client.post(f'/tuning/delete/{self.order_id}')
        with application.app.app_context():
            self.assertIsNone(application.get_db().execute('SELECT * FROM tuning_winter_parking_contracts WHERE order_id=?', (self.order_id,)).fetchone())

    def test_move_cannot_silently_discard_contract(self):
        from modules.dealer import from_tuning
        self.client.post(f'/tuning/{self.order_id}/winter-parking', data=complete_data())
        with application.app.app_context():
            db=application.get_db()
            order=db.execute('SELECT * FROM tuning_orders WHERE id=?',(self.order_id,)).fetchone()
            message=from_tuning.problem(db,order,'goods',lambda *args:None)
            self.assertIn('договор зимней стоянки',message)

    def test_ticket_overrides_catalogue_and_order(self):
        text = 'Модель судна: Билетная модель\nБортовой номер: ВВ1234RUS78\nДлина: 7,5 м\nМатериал корпуса: алюминий'
        order = dict(id=1, boat_model='Из заказа', boat_registration_number='Из заказа', total=0)
        profile = dict(length_m=6, width_m=2, specifications='Материал корпуса: стеклопластик')
        with patch.object(winter, 'extract_ticket_text', return_value=text):
            values, sources, warnings = winter.prefill(order, profile, {}, [], [{'filename':'file.pdf','original_filename':'ticket.pdf'}], '/tmp')
        self.assertEqual(values['boat_model'], 'Билетная модель')
        self.assertEqual(values['registration_number'], 'ВВ1234RUS78')
        self.assertEqual(values['length'], '7.5')
        self.assertEqual(values['width'], '2')
        self.assertEqual(values['material'], 'алюминий')
        self.assertEqual(values['passport_number'], '')
        self.assertIn('судового билета', sources['length'])
        self.assertFalse(warnings)

    def test_unreadable_scan_retains_fallback_and_requests_manual_entry(self):
        with patch.object(winter, 'extract_ticket_text', side_effect=ValueError('Не удалось распознать скан')):
            values, sources, warnings = winter.prefill(dict(id=1,boat_model='Каталог',boat_registration_number='АА1234RUS78'),
                dict(length_m=5,width_m=2),{},[],[{'filename':'scan.jpg','original_filename':'scan.jpg'}], '/tmp')
        self.assertEqual(values['length'], '5')
        self.assertEqual(values['registration_number'], 'АА1234RUS78')
        self.assertTrue(warnings)
        self.assertEqual(values['hull_number'], '')

    def test_real_pdf_text_extraction_and_no_hin_registration_mixup(self):
        import fitz
        with tempfile.TemporaryDirectory() as directory:
            doc = fitz.open(); page = doc.new_page()
            page.insert_text((30,30), 'HIN: TEST01234567\nRegistration: AA1234RUS78\nBoat ticket with text')
            file = Path(directory)/'ticket.pdf';doc.save(file);doc.close()
            text = winter.extract_ticket_text(file)
            values = winter.parse_ticket_text(text)
        self.assertEqual(values['hull_number'], 'TEST01234567')
        self.assertEqual(values['registration_number'], 'AA1234RUS78')
        self.assertNotIn('hull_number', winter.parse_ticket_text('Идентификационный номер: АА1234RUS78'))

    def test_conflicting_model_fields_are_not_auto_selected(self):
        self.assertNotIn('boat_model', winter.parse_ticket_text('Модель судна: Первая\nМодель судна: Вторая'))

    def test_docx_table_extraction(self):
        import zipfile
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'ticket.docx'
            with zipfile.ZipFile(file,'w') as archive:
                archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Модель судна</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Из таблицы</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>')
            values=winter.parse_ticket_text(winter.extract_ticket_text(file))
        self.assertEqual(values['boat_model'],'Из таблицы')

    def test_scan_uses_local_ocr(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as directory:
            file=Path(directory)/'scan.webp';Image.new('RGB',(20,20),'white').save(file)
            with patch.object(winter,'_ocr',return_value='Материал корпуса: алюминий') as ocr:
                self.assertIn('алюминий',winter.extract_ticket_text(file))
                ocr.assert_called_once()


if __name__ == '__main__':
    unittest.main()
