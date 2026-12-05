"""Named planning areas of a person's working day, independent of payroll."""
import datetime as dt
import re
from flask import jsonify, request
from . import repository


def init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tuning_schedule_zone_categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, color TEXT NOT NULL,
        archived INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS tuning_schedule_zones (
        id INTEGER PRIMARY KEY AUTOINCREMENT, employee_id INTEGER NOT NULL,
        work_date TEXT NOT NULL, category_id INTEGER NOT NULL,
        start_time TEXT NOT NULL, end_time TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_tuning_zones_day ON tuning_schedule_zones(work_date, employee_id)")


def categories(db):
    return [dict(r) for r in db.execute(
        'SELECT * FROM tuning_schedule_zone_categories ORDER BY archived, name, id')]


def day_zones(db, day):
    return [dict(r) for r in db.execute(
        'SELECT z.*, c.name, c.color FROM tuning_schedule_zones z '
        'JOIN tuning_schedule_zone_categories c ON c.id=z.category_id '
        'WHERE z.work_date=? ORDER BY z.start_time', (day,))]


def save_category(db, data, category_id=None):
    name = str(data.get('name') or '').strip()
    color = str(data.get('color') or '#4596bb')
    if not name or len(name) > 80:
        raise ValueError('Укажите название категории — до 80 символов.')
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError('Некорректный цвет.')
    if db.execute('SELECT id FROM tuning_schedule_zone_categories WHERE lower(name)=lower(?) '
                  'AND archived=0 AND id != ?', (name, category_id or 0)).fetchone():
        raise ValueError('Категория с таким названием уже есть.')
    if category_id:
        if not db.execute('UPDATE tuning_schedule_zone_categories SET name=?,color=? WHERE id=? AND archived=0',
                          (name, color, category_id)).rowcount:
            raise ValueError('Категория не найдена.')
    else:
        db.execute('INSERT INTO tuning_schedule_zone_categories(name,color) VALUES (?,?)', (name,color))
    db.commit()


def save_zone(db, data, zone_id=None):
    try:
        employee_id = int(data.get('employee_id'))
        category_id = int(data.get('category_id'))
        day = dt.date.fromisoformat(str(data.get('work_date'))).isoformat()
        start, end = str(data.get('start_time')), str(data.get('end_time'))
        if not all(re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', t) for t in (start,end)):
            raise ValueError()
    except (ValueError,TypeError):
        raise ValueError('Укажите сотрудника, категорию, дату и время.')
    if end <= start:
        raise ValueError('Окончание зоны должно быть позже начала.')
    shift = repository.list_day_crew_shifts(db, day).get(employee_id)
    if shift is None:
        raise ValueError('Сотрудник не стоит в смене на эту дату.')
    if start < (shift[0] or '09:00') or end > (shift[1] or '18:00'):
        raise ValueError('Зона должна находиться внутри смены сотрудника.')
    existing = db.execute('SELECT category_id FROM tuning_schedule_zones WHERE id=?', (zone_id or 0,)).fetchone()
    if not db.execute('SELECT id FROM tuning_schedule_zone_categories WHERE id=? AND (archived=0 OR id=?)',
                      (category_id, existing['category_id'] if existing else 0)).fetchone():
        raise ValueError('Выберите действующую категорию.')
    if db.execute('SELECT id FROM tuning_schedule_zones WHERE employee_id=? AND work_date=? '
                  'AND start_time < ? AND end_time > ? AND id != ?',
                  (employee_id,day,end,start,zone_id or 0)).fetchone():
        raise ValueError('На это время уже назначена другая зона.')
    if zone_id:
        if not db.execute('UPDATE tuning_schedule_zones SET employee_id=?,work_date=?,category_id=?,start_time=?,end_time=? WHERE id=?',
                          (employee_id,day,category_id,start,end,zone_id)).rowcount:
            raise ValueError('Зона не найдена.')
    else:
        db.execute('INSERT INTO tuning_schedule_zones(employee_id,work_date,category_id,start_time,end_time) VALUES (?,?,?,?,?)',
                   (employee_id,day,category_id,start,end))
    db.commit()


def register_routes(bp, get_db, manage_required):
    def respond(action):
        try:
            action(get_db(), request.get_json(silent=True) or {})
            return jsonify(ok=True)
        except ValueError as error:
            return jsonify(ok=False,message=str(error)),400

    @bp.route('/schedule/tuning/zone-categories', methods=['POST'])
    @manage_required
    def create_zone_category():
        return respond(save_category)

    @bp.route('/schedule/tuning/zone-categories/<int:category_id>', methods=['POST'])
    @manage_required
    def change_zone_category(category_id):
        return respond(lambda db,data: save_category(db,data,category_id))

    @bp.route('/schedule/tuning/zone-categories/<int:category_id>/delete', methods=['POST'])
    @manage_required
    def archive_zone_category(category_id):
        db=get_db()
        db.execute('UPDATE tuning_schedule_zone_categories SET archived=1 WHERE id=?',(category_id,))
        db.commit()
        return jsonify(ok=True)

    @bp.route('/schedule/tuning/zones', methods=['POST'])
    @manage_required
    def create_zone():
        return respond(save_zone)

    @bp.route('/schedule/tuning/zones/<int:zone_id>', methods=['POST'])
    @manage_required
    def change_zone(zone_id):
        return respond(lambda db,data: save_zone(db,data,zone_id))

    @bp.route('/schedule/tuning/zones/<int:zone_id>/delete', methods=['POST'])
    @manage_required
    def delete_zone(zone_id):
        db=get_db()
        db.execute('DELETE FROM tuning_schedule_zones WHERE id=?',(zone_id,))
        db.commit()
        return jsonify(ok=True)
