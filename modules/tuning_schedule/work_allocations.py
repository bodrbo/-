"""Split one calendar task's labor across works, without duplicating payroll."""
import math
from . import repository


def init_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS tuning_schedule_work_allocations (
        task_id INTEGER NOT NULL, item_id INTEGER NOT NULL, share REAL NOT NULL,
        PRIMARY KEY(task_id,item_id))''')


def get(db, task_id):
    return [dict(r) for r in db.execute('''SELECT a.item_id,a.share,i.work_name
        FROM tuning_schedule_work_allocations a JOIN tuning_order_items i ON i.id=a.item_id
        WHERE a.task_id=? ORDER BY a.item_id''',(task_id,))]


def clean(db, form, order_id, total_hours):
    if form.get('work_allocation_present') != '1':
        return None
    try:
        ids=list(dict.fromkeys(int(i) for i in form.getlist('order_item_ids[]')))
    except (ValueError,TypeError):
        raise ValueError('Некорректный список работ.')
    if len(ids)>100:
        raise ValueError('Выбрано слишком много работ.')
    if not ids:
        return []
    if not order_id:
        raise ValueError('Сначала выберите заказ.')
    if not math.isfinite(total_hours) or total_hours<=0:
        raise ValueError('Укажите длительность задачи.')
    values=[]
    for item_id in ids:
        item=repository.get_order_item(db,order_id,item_id)
        if item is None or item['status']=='removed':
            raise ValueError('Выбранная работа не найдена в этом заказе.')
        raw=str(form.get('work_hours[%s]'%item_id,'')).strip()
        try:
            hours=float(raw.replace(',','.')) if raw else total_hours/len(ids)
        except ValueError:
            raise ValueError('Часы по работам должны быть числами.')
        if not math.isfinite(hours) or hours<0:
            raise ValueError('Часы по работам не могут быть отрицательными.')
        values.append((item_id,hours))
    if abs(sum(h for _,h in values)-total_hours)>0.011:
        raise ValueError('Сумма часов по работам должна совпадать с длительностью задачи.')
    total=sum(h for _,h in values)
    return [(i,h/total) for i,h in values]


def save(db,task_id,values):
    if values is None:
        return
    db.execute('DELETE FROM tuning_schedule_work_allocations WHERE task_id=?',(task_id,))
    db.executemany('INSERT INTO tuning_schedule_work_allocations(task_id,item_id,share) VALUES (?,?,?)',
                   [(task_id,i,share) for i,share in values])
    db.commit()


def budget_delta(db,item_id):
    # Subtract a legacy assignment's full cost before allocating the same task.
    task_ids=[r[0] for r in db.execute('''SELECT DISTINCT t.id FROM tuning_schedule_tasks t
        LEFT JOIN tuning_item_assignments a ON a.id=t.assignment_id
        WHERE EXISTS(SELECT 1 FROM tuning_schedule_work_allocations w WHERE w.task_id=t.id)
        AND (a.item_id=? OR EXISTS(SELECT 1 FROM tuning_schedule_work_allocations w WHERE w.task_id=t.id AND w.item_id=?))''',(item_id,item_id))]
    result=0.0
    for task_id in task_ids:
        task=repository.get_task(db,task_id)
        assignment=repository.get_assignment(db,task['assignment_id']) if task['assignment_id'] else None
        status=assignment['assignment_status'] if assignment else task['status']
        if status=='rejected':
            continue
        total=sum(d['planned_hours'] for d in repository.list_task_days(db,task_id))
        if assignment:
            amount=assignment['rate']*assignment['norm_hours']
            if assignment['item_id']==item_id:
                result-=amount
        else:
            amount=task['rate']*total
            amount+=sum(m['rate']*(m['hours'] if m['hours'] is not None else total)
                        for m in repository.list_task_members(db,task_id))
        share=db.execute('SELECT share FROM tuning_schedule_work_allocations WHERE task_id=? AND item_id=?',(task_id,item_id)).fetchone()
        if share:
            result+=amount*share['share']
    return result
