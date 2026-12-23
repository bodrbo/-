import unittest
from werkzeug.datastructures import MultiDict
from support import application_module as m
from test_tuning_schedule_assignments import _TuningScheduleFixture

class WorkAllocationTests(_TuningScheduleFixture, unittest.TestCase):
    def setUp(self):
        super().setUp();self.login_admin();self.put_on_shift(self.EMPLOYEE_A)
        with m.app.app_context():
            db=m.get_db();db.execute('DELETE FROM tuning_schedule_work_allocations')
            self.second=db.execute("INSERT INTO tuning_order_items(order_id,work_name,cost_price,multiplier,price,price_pending,status) VALUES (?,'Вторая работа',500,2,1000,0,'in_progress')",(self.order_id,)).lastrowid;db.commit()

    def form(self,hours='4',first=None,second=None):
        data=MultiDict({'title':'Комплексная задача','employee_name':self.EMPLOYEE_A,'rate':'700',
            'return_date':self.DAY,'work_date[]':self.DAY,'start_time[]':'10:00','planned_hours[]':hours,
            'order_id':str(self.order_id),'work_allocation_present':'1','status':'pending'})
        data.setlist('order_item_ids[]',[str(self.item_id),str(self.second)])
        if first is not None:data[f'work_hours[{self.item_id}]']=str(first)
        if second is not None:data[f'work_hours[{self.second}]']=str(second)
        return data

    def budget(self):
        with m.app.app_context():
            db=m.get_db()
            totals=[m._tuning_item_assigned_labor_total(db,i) for i in (self.item_id,self.second)]
            items=m._tuning_order_items_with_assignments(db,self.order_id)
            self.assertEqual(totals,[next(i['labor_assigned_total'] for i in items if i['id']==key) for key in (self.item_id,self.second)])
            return totals

    def create(self,data=None):
        response=self.client.post('/schedule/tuning/tasks',data=data or self.form(),headers={'X-Requested-With':'XMLHttpRequest'})
        self.assertEqual(response.status_code,200,response.get_data(as_text=True))
        return self.cards(self.EMPLOYEE_A)[0]['task_id']

    def test_equal_split_single_card_single_payout(self):
        task=self.create();self.assertEqual(self.budget(),[1400,1400])
        self.assertEqual(len(self.cards(self.EMPLOYEE_A)),1)
        self.client.post(f'/schedule/tuning/tasks/{task}/status',json={'status':'done'})
        with m.app.app_context():
            row=m.get_db().execute('SELECT e.quantity,e.amount FROM entries e JOIN tuning_schedule_tasks t ON t.entry_id=e.id WHERE t.id=?',(task,)).fetchone()
            self.assertEqual((row['quantity'],row['amount']),(4,2800))
        self.assertEqual(self.budget(),[1400,1400])

    def test_manual_split_edit_and_rejection(self):
        task=self.create(self.form(first=1,second=3));self.assertEqual(self.budget(),[700,2100])
        response=self.client.post(f'/schedule/tuning/tasks/{task}/update',data=self.form(first=3,second=1),headers={'X-Requested-With':'XMLHttpRequest'})
        self.assertEqual(response.status_code,200,response.get_data(as_text=True));self.assertEqual(self.budget(),[2100,700])
        self.client.post(f'/schedule/tuning/tasks/{task}/status',json={'status':'rejected'})
        self.assertEqual(self.budget(),[0,0])

    def test_legacy_linked_task_is_not_double_counted(self):
        self.assign([(self.EMPLOYEE_A,700,4)])
        task=self.cards(self.EMPLOYEE_A)[0]['task_id']
        response=self.client.post(f'/schedule/tuning/tasks/{task}/update',data=self.form(first=1,second=3),headers={'X-Requested-With':'XMLHttpRequest'})
        self.assertEqual(response.status_code,200,response.get_data(as_text=True));self.assertEqual(self.budget(),[700,2100])

    def test_invalid_distribution_and_foreign_work_create_nothing(self):
        for data in (self.form(first=1,second=1),self.form(first=-1,second=5)):
            response=self.client.post('/schedule/tuning/tasks',data=data,headers={'X-Requested-With':'XMLHttpRequest'})
            self.assertEqual(response.status_code,400)
        foreign=self.form();foreign.setlist('order_item_ids[]',['999999'])
        self.assertEqual(self.client.post('/schedule/tuning/tasks',data=foreign,headers={'X-Requested-With':'XMLHttpRequest'}).status_code,400)
        self.assertEqual(self.cards(self.EMPLOYEE_A),[])

    def test_deleting_paid_shared_task_removes_all_payouts_and_allocations(self):
        task=self.create()
        with m.app.app_context():
            db=m.get_db()
            db.execute("INSERT INTO tuning_schedule_task_members(task_id,employee_name,rate,hours) VALUES (?,?,500,2)",(task,self.EMPLOYEE_B))
            db.commit()
        self.client.post(f'/schedule/tuning/tasks/{task}/status',json={'status':'done'})
        with m.app.app_context():
            db=m.get_db()
            ids=[db.execute('SELECT entry_id FROM tuning_schedule_tasks WHERE id=?',(task,)).fetchone()[0],
                 db.execute('SELECT entry_id FROM tuning_schedule_task_members WHERE task_id=?',(task,)).fetchone()[0]]
            self.assertTrue(all(ids))
        response=self.client.post(f'/schedule/tuning/tasks/{task}/delete',headers={'X-Requested-With':'XMLHttpRequest'})
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json['ok'])
        with m.app.app_context():
            db=m.get_db()
            self.assertEqual(db.execute('SELECT COUNT(*) FROM entries WHERE id IN (?,?)',ids).fetchone()[0],0)
            for table in ('tuning_schedule_tasks','tuning_schedule_task_members','tuning_schedule_task_days','tuning_schedule_work_allocations'):
                key='id' if table=='tuning_schedule_tasks' else 'task_id'
                self.assertEqual(db.execute(f'SELECT COUNT(*) FROM {table} WHERE {key}=?',(task,)).fetchone()[0],0)
        self.assertEqual(self.budget(),[0,0])
