"""Day-bound personal to-dos share the ordinary task/status/payroll record."""
import datetime as dt
import math
from werkzeug.datastructures import MultiDict
from flask import jsonify, request
from . import repository, services


def init_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS tuning_schedule_day_todos (
        task_id INTEGER PRIMARY KEY, work_date TEXT NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS idx_tuning_day_todos_date ON tuning_schedule_day_todos(work_date)')
    db.execute('''CREATE TABLE IF NOT EXISTS tuning_schedule_todo_order (
        task_id INTEGER NOT NULL, employee_name TEXT NOT NULL, work_date TEXT NOT NULL,
        position INTEGER NOT NULL, PRIMARY KEY(task_id,employee_name,work_date))''')


def list_todos(db, employee_name, day):
    # Once timed, the calendar is authoritative, even after an edit or a drag.
    return [dict(row) for row in db.execute('''
        SELECT t.id, t.title, t.employee_name, t.rate, t.status, t.comment,
               d.start_time, d.planned_hours, COALESCE(d.work_date, todo.work_date) AS work_date
        FROM tuning_schedule_day_todos todo
        JOIN tuning_schedule_tasks t ON t.id=todo.task_id
        LEFT JOIN tuning_schedule_task_days d ON d.task_id=t.id
        LEFT JOIN tuning_schedule_todo_order ordering ON ordering.task_id=t.id
            AND ordering.employee_name=t.employee_name
            AND ordering.work_date=COALESCE(d.work_date,todo.work_date)
        WHERE t.employee_name=? AND COALESCE(d.work_date,todo.work_date)=?
        ORDER BY ordering.position IS NULL, ordering.position, d.start_time IS NULL, d.start_time, t.id''',(employee_name,day))]


def reorder_todos(db, data):
    name = data.get('employee_name')
    try:
        day = dt.date.fromisoformat(str(data.get('work_date'))).isoformat()
    except (ValueError, TypeError):
        raise ValueError('Укажите дату списка дел.')
    if name not in {e['name'] for e in repository.list_tuning_crew_employees(db)}:
        raise ValueError('Выберите сотрудника.')
    ids = data.get('task_ids')
    if not isinstance(ids, list) or any(type(i) is not int for i in ids):
        raise ValueError('Некорректный порядок дел.')
    actual = {t['id'] for t in list_todos(db, name, day)}
    if len(ids) != len(actual) or set(ids) != actual:
        raise ValueError('Список дел изменился. Обновите страницу и повторите перетаскивание.')
    with db:
        db.execute('DELETE FROM tuning_schedule_todo_order WHERE employee_name=? AND work_date=?', (name, day))
        db.executemany('INSERT INTO tuning_schedule_todo_order(task_id,employee_name,work_date,position) VALUES (?,?,?,?)',
                       [(task_id, name, day, i) for i, task_id in enumerate(ids)])


def save_todo(db, data, hooks, task_id=None):
    title=str(data.get('title') or '').strip()
    name=str(data.get('employee_name') or '').strip()
    if not title or len(title)>200:
        raise ValueError('Укажите название дела — до 200 символов.')
    if name not in {e['name'] for e in repository.list_tuning_crew_employees(db)}:
        raise ValueError('Выберите сотрудника.')
    try:
        day=dt.date.fromisoformat(str(data.get('work_date'))).isoformat()
    except (ValueError,TypeError):
        raise ValueError('Укажите дату дела.')
    task=repository.get_task(db,task_id) if task_id else None
    if task_id and (task is None or not db.execute('SELECT task_id FROM tuning_schedule_day_todos WHERE task_id=?',(task_id,)).fetchone()):
        raise ValueError('Дело не найдено.')
    status=task['status'] if task else 'pending'
    comment=str(data.get('comment') or '')[:2000]
    start=str(data.get('start_time') or '').strip()
    days=repository.list_task_days(db,task_id) if task else []
    if days and not start:
        raise ValueError('У запланированного дела нужно сохранить время начала.')
    if start:
        if len(days) > 1:
            raise ValueError('У задачи несколько дней выполнения — измените её через окно задачи в календаре.')
        try:
            hours = float(str(data.get('planned_hours') or '').replace(',', '.'))
            rate = float(str(data.get('rate') or (task['rate'] if task else 0) or 0).replace(',', '.'))
        except (ValueError, TypeError):
            raise ValueError('Часы и ставка должны быть числами.')
        if not math.isfinite(hours) or not math.isfinite(rate) or hours <= 0 or rate < 0:
            raise ValueError('Укажите положительное число часов и неотрицательную ставку.')
        form=MultiDict({'title':title,'employee_name':name,'comment':comment,
                        'rate':str(data.get('rate') or (task['rate'] if task else '') or ''),
                        'status':status,'work_date[]':day,'start_time[]':start,
                        'planned_hours[]':str(data.get('planned_hours') or '')})
        if task:
            ok,message=services.update_task(db,task_id,form,hooks)
        else:
            ok,message,task_id=services.create_free_task(db,name,title,form['rate'],comment,
                [(day,start,form['planned_hours[]'])],unpaid=not data.get('rate'))
        if not ok:
            raise ValueError(message)
    elif task:
        if task['entry_id'] and name!=task['employee_name']:
            raise ValueError('По делу уже есть начисление — сменить исполнителя нельзя.')
        repository.set_free_task_employee(db,task_id,name)
        repository.update_free_task(db,task_id,title,task['rate'],comment,task['order_id'])
    else:
        task_id=repository.create_task(db,None,name,title,0,comment,services.current_timestamp())
    db.execute('DELETE FROM tuning_schedule_day_todos WHERE task_id=?',(task_id,))
    db.execute('INSERT INTO tuning_schedule_day_todos(task_id,work_date) VALUES (?,?)',(task_id,day))
    db.commit()
    # A previously completed, untimed task may acquire paid hours now.
    if start and status=='done':
        services.set_task_status(db,task_id,status,hooks['pay_free_task'],hooks['update_status'])
    return task_id


def register_routes(bp,get_db,manage_required,hooks):
    @bp.route('/schedule/tuning/day-todos/reorder', methods=['POST'])
    @manage_required
    def reorder_day_todos():
        try:
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                raise ValueError('Некорректный порядок дел.')
            reorder_todos(get_db(), data)
            return jsonify(ok=True)
        except ValueError as error:
            return jsonify(ok=False, message=str(error)), 400

    @bp.route('/schedule/tuning/day-todos',methods=['POST'])
    @manage_required
    def create_day_todo():
        return save(None)

    @bp.route('/schedule/tuning/day-todos/<int:task_id>',methods=['POST'])
    @manage_required
    def update_day_todo(task_id):
        return save(task_id)

    def save(task_id):
        try:
            result=save_todo(get_db(),request.get_json(silent=True) or {},hooks,task_id)
            return jsonify(ok=True,task_id=result)
        except ValueError as error:
            return jsonify(ok=False,message=str(error)),400
