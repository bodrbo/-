import re
import unittest
from pathlib import Path
from support import application_module as appmod
import test_tuning_order_reorder as fixture_module


class TuningOrderCardTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture_module.TuningOrderReorderTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        self.order_id = self.fixture.order_id

    def test_card_has_summary_actions_and_only_works_open(self):
        response = self.client.get(f'/tuning/edit/{self.order_id}')
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn(f"Заказ №{self.order_id:03d} от 10.09.2026", page)
        self.assertIn('Работы и товары', page)
        self.assertNotIn('id="tuning-form"', page)
        self.assertNotIn('id="product_quantity"', page)
        self.assertIn(f'/tuning/{self.order_id}/edit-fields', page)
        self.assertIn('id="order-card-menu"', page)
        self.assertLess(page.index('Работы и товары'), page.index('id="documents"'))
        self.assertEqual(len(re.findall(r'<details\b[^>]*\bopen\b', page)), 1)
        self.assertNotIn('Оплата через ЮKassa</span>', page)
        self.assertNotIn('id="notes"', page)
        Path('/private/tmp/tuning-card-preview.html').write_text(page)

    def test_separate_editor_has_full_form_and_goods_controls(self):
        response = self.client.get(f'/tuning/{self.order_id}/edit-fields')
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('id="tuning-form"', page)
        self.assertIn('id="catalog-picker-open"', page)
        self.assertNotIn('id="payments"', page)
        self.assertNotIn('id="events"', page)
        self.assertNotIn('id="order-card-menu"', page)
        Path('/private/tmp/tuning-edit-preview.html').write_text(page)

    def test_notes_migrate_once_with_author_date_and_reminders(self):
        with appmod.app.app_context():
            db = appmod.get_db()
            note_id = db.execute("INSERT INTO tuning_order_notes(order_id,text,created_at,author_admin_id) VALUES (?,'Старая заметка','2026-10-01 12:34',1)",(self.order_id,)).lastrowid
            db.execute("INSERT INTO tuning_order_note_reminders(note_id,remind_admin_id,remind_at,created_at) VALUES (?,1,'2027-01-01 10:00','2026-10-01 12:34')",(note_id,))
            db.commit()
        appmod.init_db()  # Startup backfill also covers orders not yet opened.
        appmod.init_db()
        for _ in range(2):
            page = self.client.get(f'/tuning/edit/{self.order_id}').get_data(as_text=True)
            self.assertIn('Старая заметка', page)
            self.assertIn('Напомнить сотруднику', page)
        with appmod.app.app_context():
            db=appmod.get_db()
            rows=db.execute("SELECT * FROM order_events WHERE order_kind='tuning' AND order_id=? AND kind='note'",(self.order_id,)).fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['event_date'],'2026-10-01')
            self.assertEqual(rows[0]['event_time'],'12:34')
            self.assertEqual(rows[0]['author_admin_id'],1)
            event_id=rows[0]['id']
        self.client.post(f'/events/{event_id}/delete')
        with appmod.app.app_context():
            db=appmod.get_db()
            self.assertIsNone(db.execute('SELECT 1 FROM tuning_order_note_reminders WHERE note_id=?',(note_id,)).fetchone())

    def test_new_note_uses_events(self):
        response=self.client.post(f'/events/tuning/{self.order_id}/add',data={'kind':'note','text':'Новая заметка','event_date':'2026-12-15'})
        self.assertEqual(response.status_code,302)
        with appmod.app.app_context():
            row=appmod.get_db().execute("SELECT text FROM order_events WHERE order_kind='tuning' AND order_id=? AND kind='note'",(self.order_id,)).fetchone()
            self.assertEqual(row['text'],'Новая заметка')
