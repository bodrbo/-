import json
import re
import unittest
from support import application_module
from test_tuning_schedule_assignments import _TuningScheduleFixture

class ColumnPreferencesTests(_TuningScheduleFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()
        with application_module.app.app_context():
            db=application_module.get_db()
            db.execute('DELETE FROM tuning_column_preferences')
            db.commit()

    def config(self, client):
        page=client.get('/schedule/tuning?date='+self.DAY).get_data(as_text=True)
        return json.loads(re.search(r'<script id="tuning-column-preferences" type="application/json">(.*?)</script>',page).group(1))

    def test_order_is_shared_across_sessions_and_protected(self):
        settings=self.config(self.client)
        self.assertIsNotNone(settings['token'])
        ids=[self.employee_id(self.EMPLOYEE_B),self.employee_id(self.EMPLOYEE_A)]
        response=self.client.post('/api/me/tuning-column-order',json={'order':ids,'token':settings['token']})
        self.assertEqual(response.status_code,200)
        other=application_module.app.test_client()
        with other.session_transaction() as session:
            session['admin_id']=1
            session['admin_name']='Администратор'
        self.assertEqual(self.config(other)['order'],ids)
        self.assertEqual(other.post('/api/me/tuning-column-order',json={'order':ids}).status_code,403)
        self.assertEqual(other.post('/api/me/tuning-column-order',json={'order':[ids[0],ids[0]],'token':settings['token']}).status_code,400)
        with other.session_transaction() as session:
            session.clear()
        self.assertEqual(other.post('/api/me/tuning-column-order',json={'order':ids,'token':settings['token']}).status_code,401)
        self.assertEqual(self.config(self.client)['order'],ids)
