import unittest
from support import application_module
from test_tuning_schedule_assignments import _TuningScheduleFixture


class TuningZonesTests(_TuningScheduleFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()
        self.put_on_shift(self.EMPLOYEE_A, '09:00', '18:00')
        with application_module.app.app_context():
            db = application_module.get_db()
            db.execute('DELETE FROM tuning_schedule_zones')
            db.execute('DELETE FROM tuning_schedule_zone_categories')
            db.commit()
        self.post('/zone-categories', {'name': 'Маркетинг', 'color': '#4596bb'})
        with application_module.app.app_context():
            self.category_id = application_module.get_db().execute('SELECT id FROM tuning_schedule_zone_categories').fetchone()[0]

    def post(self, path, data):
        return self.client.post('/schedule/tuning'+path, json=data)

    def zone(self, **overrides):
        data = dict(employee_id=self.employee_id(self.EMPLOYEE_A), category_id=self.category_id,
                    work_date=self.DAY, start_time='10:00', end_time='12:00')
        data.update(overrides)
        return data

    def test_create_render_edit_delete(self):
        self.assertEqual(self.post('/zones', self.zone()).status_code, 200)
        page = self.client.get('/schedule/tuning?date='+self.DAY).get_data(as_text=True)
        self.assertIn('Маркетинг · 10:00–12:00', page)
        with application_module.app.app_context():
            zone_id = application_module.get_db().execute('SELECT id FROM tuning_schedule_zones').fetchone()[0]
        self.assertEqual(self.post('/zones/'+str(zone_id), self.zone(end_time='13:00')).status_code, 200)
        self.assertEqual(self.post('/zones/'+str(zone_id)+'/delete', {}).status_code, 200)
        with application_module.app.app_context():
            self.assertEqual(application_module.get_db().execute('SELECT count(*) FROM tuning_schedule_zones').fetchone()[0], 0)

    def test_overlap_invalid_shift_and_category(self):
        self.post('/zones', self.zone())
        for data in (self.zone(start_time='11:00'), self.zone(start_time='12:00', end_time='10:00'),
                     self.zone(start_time='08:00'), self.zone(category_id=999999), self.zone(work_date='bad')):
            self.assertEqual(self.post('/zones', data).status_code, 400)
        self.assertEqual(self.post('/zones', self.zone(start_time='12:00', end_time='13:00')).status_code, 200)

    def test_category_edits_and_archive_preserve_existing_zones(self):
        self.post('/zones', self.zone())
        self.assertEqual(self.post('/zone-categories/'+str(self.category_id), {'name':'Продажи','color':'#ff0000'}).status_code, 200)
        page = self.client.get('/schedule/tuning?date='+self.DAY).get_data(as_text=True)
        self.assertIn('Продажи · 10:00–12:00', page)
        self.post('/zone-categories/'+str(self.category_id)+'/delete', {})
        self.assertEqual(self.post('/zones', self.zone(start_time='13:00', end_time='14:00')).status_code, 400)
        page = self.client.get('/schedule/tuning?date='+self.DAY).get_data(as_text=True)
        self.assertIn('Продажи · 10:00–12:00', page)

    def test_category_validation_and_access(self):
        self.assertEqual(self.post('/zone-categories', {'name':'x','color':'red; background:url(x)'}).status_code, 400)
        with self.client.session_transaction() as session:
            session.clear()
        self.assertNotEqual(self.post('/zones', self.zone()).status_code, 200)
