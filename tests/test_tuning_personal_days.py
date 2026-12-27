import unittest
from support import application_module as m
from test_tuning_schedule_assignments import _TuningScheduleFixture
from modules.tuning_schedule.personal import list_todos

class PersonalDayTests(_TuningScheduleFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.login_admin()
        self.put_on_shift(self.EMPLOYEE_A,'09:00','18:00')
        self.put_on_shift(self.EMPLOYEE_B,'09:00','18:00')
        with m.app.app_context():
            db=m.get_db();db.execute('DELETE FROM tuning_schedule_todo_order');db.execute('DELETE FROM tuning_schedule_day_todos');db.commit()

    def data(self,**changes):
        data=dict(title='Сегодня проверить мотор',employee_name=self.EMPLOYEE_A,work_date=self.DAY)
        data.update(changes);return data

    def create(self,**changes):
        response=self.client.post('/schedule/tuning/day-todos',json=self.data(**changes))
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        return response.get_json()['task_id']

    def todos(self,name=None,day=None):
        with m.app.app_context():
            return list_todos(m.get_db(),name or self.EMPLOYEE_A,day or self.DAY)

    def test_person_calendar_and_todo_mode(self):
        self.create()
        person=self.employee_id(self.EMPLOYEE_A)
        page=self.client.get(f'/schedule/tuning?date={self.DAY}&employee={person}').get_data(as_text=True)
        self.assertEqual(page.count('class="tuning-calendar-head"'),1)
        page=self.client.get(f'/schedule/tuning?date={self.DAY}&employee={person}&view=todos').get_data(as_text=True)
        self.assertIn('Сегодня проверить мотор',page)
        self.assertIn('Без времени',page)
        self.assertIn('view=todos',page)

    def test_untimed_task_has_status_but_no_calendar_or_payroll(self):
        task=self.create()
        response=self.client.post(f'/schedule/tuning/tasks/{task}/status',json={'status':'done'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.todos()[0]['status'],'done')
        self.assertEqual(self.cards(self.EMPLOYEE_A),[])
        with m.app.app_context():
            row=m.get_db().execute('SELECT entry_id FROM tuning_schedule_tasks WHERE id=?',(task,)).fetchone()
            self.assertIsNone(row['entry_id'])

    def test_scheduling_keeps_single_task_in_list_and_calendar(self):
        task=self.create()
        response=self.client.post(f'/schedule/tuning/day-todos/{task}',json=self.data(start_time='11:00',planned_hours='1.5',rate='700'))
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertEqual(self.todos()[0]['start_time'],'11:00')
        self.assertEqual([c['task_id'] for c in self.cards(self.EMPLOYEE_A)],[task])
        self.client.post(f'/schedule/tuning/tasks/{task}/status',json={'status':'done'})
        with m.app.app_context():
            entry=m.get_db().execute('SELECT e.quantity,e.amount FROM entries e JOIN tuning_schedule_tasks t ON t.entry_id=e.id WHERE t.id=?',(task,)).fetchone()
            self.assertEqual((entry['quantity'],entry['amount']),(1.5,1050))

    def test_transfer_untimed_and_timed_tasks(self):
        task=self.create()
        response=self.client.post(f'/schedule/tuning/day-todos/{task}',json=self.data(employee_name=self.EMPLOYEE_B,work_date='2026-10-13'))
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.todos(),[])
        self.assertEqual(self.todos(self.EMPLOYEE_B,'2026-10-13')[0]['id'],task)
        response=self.client.post(f'/schedule/tuning/day-todos/{task}',json=self.data(employee_name=self.EMPLOYEE_B,start_time='14:00',planned_hours=1))
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertEqual(self.todos(self.EMPLOYEE_B)[0]['start_time'],'14:00')
        response=self.client.post(f'/schedule/tuning/day-todos/{task}',json=self.data(start_time='15:00',planned_hours=1))
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        self.assertEqual(self.todos(self.EMPLOYEE_B),[])
        self.assertEqual(self.todos()[0]['id'],task)

    def test_calendar_changes_are_reflected_in_the_list(self):
        task=self.create(start_time='11:00',planned_hours=1,rate=700)
        with m.app.app_context():
            day_id=m.get_db().execute('SELECT id FROM tuning_schedule_task_days WHERE task_id=?',(task,)).fetchone()[0]
        response=self.client.post(f'/schedule/tuning/tasks/{task}/days/{day_id}/move',json={'start_time':'15:00'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.todos()[0]['start_time'],'15:00')

    def test_schedule_conflict_does_not_remove_todo(self):
        task=self.create()
        self.client.post('/schedule/tuning/breaks',data={'work_date':self.DAY,'employee_id':self.employee_id(self.EMPLOYEE_A),'start_time':'13:00','end_time':'14:00'})
        response=self.client.post(f'/schedule/tuning/day-todos/{task}',json=self.data(start_time='13:00',planned_hours=1))
        self.assertEqual(response.status_code,400)
        self.assertIsNone(self.todos()[0]['start_time'])

    def reorder(self, ids, **changes):
        data=dict(employee_name=self.EMPLOYEE_A,work_date=self.DAY,task_ids=ids)
        data.update(changes)
        return self.client.post('/schedule/tuning/day-todos/reorder',json=data)

    def test_order_is_saved_across_sessions_and_edits(self):
        first=self.create(title='Первое')
        second=self.create(title='Второе',start_time='11:00',planned_hours=1)
        self.assertEqual(self.reorder([first,second]).status_code,200)
        self.assertEqual([t['id'] for t in self.todos()],[first,second])
        self.client.post(f'/schedule/tuning/tasks/{first}/status',json={'status':'done'})
        self.client.post(f'/schedule/tuning/day-todos/{second}',json=self.data(title='Правка',start_time='12:00',planned_hours=1))
        self.assertEqual([t['id'] for t in self.todos()],[first,second])
        other=m.app.test_client()
        with other.session_transaction() as session:
            session['admin_id']=1;session['admin_name']='Администратор'
        page=other.get(f'/schedule/tuning?date={self.DAY}&employee={self.employee_id(self.EMPLOYEE_A)}&view=todos').get_data(as_text=True)
        self.assertLess(page.index(f'data-todo-id="{first}"'),page.index(f'data-todo-id="{second}"'))
        self.assertIn('status-done',page)
        self.assertIn('aria-label="Номер дела">1</span>',page)
        self.assertIn('aria-label="Номер дела">2</span>',page)
        third=self.create(title='Новое')
        self.assertEqual([t['id'] for t in self.todos()],[first,second,third])

    def test_order_is_scoped_to_employee_and_day_and_rejects_stale_list(self):
        first=self.create();second=self.create(title='Второе')
        foreign=self.create(employee_name=self.EMPLOYEE_B)
        tomorrow=self.create(work_date='2026-10-13')
        self.assertEqual(self.reorder([second,first]).status_code,200)
        for ids in ([first],[first,first],[first,foreign],[first,tomorrow],[str(first),str(second)]):
            self.assertEqual(self.reorder(ids).status_code,400)
        self.assertEqual(self.reorder([first,second],work_date='bad').status_code,400)
        self.assertEqual([t['id'] for t in self.todos()],[second,first])
        self.assertEqual(self.todos(self.EMPLOYEE_B)[0]['id'],foreign)
        self.assertEqual(self.todos(day='2026-10-13')[0]['id'],tomorrow)

    def test_delete_removes_order_and_todo_metadata(self):
        first=self.create();second=self.create(title='Второе')
        self.reorder([second,first])
        self.client.post(f'/schedule/tuning/tasks/{second}/delete')
        self.assertEqual([t['id'] for t in self.todos()],[first])
        with m.app.app_context():
            db=m.get_db()
            for table in ('tuning_schedule_todo_order','tuning_schedule_day_todos'):
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table} WHERE task_id=?',(second,)).fetchone()[0],0)
        self.assertEqual(self.reorder([first]).status_code,200)

    def test_reorder_requires_manager_access(self):
        task=self.create()
        with self.client.session_transaction() as session: session.clear()
        self.assertEqual(self.reorder([task]).status_code,302)
