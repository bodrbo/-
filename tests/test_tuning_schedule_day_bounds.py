import datetime as dt
import unittest
from support import application_module
from test_tuning_schedule_assignments import _TuningScheduleFixture
from modules.tuning_schedule import services

class DayBoundsTests(_TuningScheduleFixture, unittest.TestCase):
    def test_calendar_ends_at_latest_shift_to_the_minute(self):
        self.put_on_shift(self.EMPLOYEE_A, '09:00', '18:30')
        self.put_on_shift(self.EMPLOYEE_B, '09:00', '19:15')
        with application_module.app.app_context():
            db=application_module.get_db()
            day=dt.date.fromisoformat(self.DAY)
            view=services.day_view(db,day)
            calendar=services.calendar_view(db,day,view['day_crew'])
            self.assertEqual(calendar['grid_start_minutes']+calendar['grid_minutes'],19*60+15)
            self.assertEqual(calendar['hour_marks'][-1]['label'],'19:15')
        page=self.client.get('/schedule/tuning?date='+self.DAY).get_data(as_text=True)
        self.assertNotIn('id="tuningScheduleTaskForm"',page)
        self.assertIn('id="quickTaskForm"',page)
