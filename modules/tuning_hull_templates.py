"""Per-model backgrounds for the four hull diagnostic views."""
import os
from flask import url_for

VIEWS = ('bottom', 'top', 'left', 'right')
LABELS = {'bottom': 'Днище', 'top': 'Палуба', 'left': 'Левый борт', 'right': 'Правый борт'}


def init_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS tuning_hull_template_images (
        profile_id INTEGER NOT NULL, view TEXT NOT NULL, filename TEXT NOT NULL,
        PRIMARY KEY (profile_id, view)
    )''')
    db.execute("""CREATE TABLE IF NOT EXISTS hull_defect_photos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, defect_id INTEGER NOT NULL, filename TEXT NOT NULL)""")
    db.execute('CREATE INDEX IF NOT EXISTS idx_hull_defect_photos_defect ON hull_defect_photos(defect_id)')
    if 'boat_profile_id' not in {r[1] for r in db.execute('PRAGMA table_info(hull_diagnostic_sheets)')}:
        db.execute('ALTER TABLE hull_diagnostic_sheets ADD COLUMN boat_profile_id INTEGER')


def profile_images(catalog_db, profile_id, static_folder):
    result = {}
    if profile_id is None:
        return result
    for row in catalog_db.execute('SELECT view, filename FROM tuning_hull_template_images WHERE profile_id=?', (profile_id,)):
        relative = 'tuning_boats/hull_templates/' + row['filename']
        if row['view'] in VIEWS and os.path.isfile(os.path.join(static_folder, relative)):
            result[row['view']] = url_for('static', filename=relative)
    return result


def sheet_profile(db, catalog_db, sheet):
    profile_id = sheet['boat_profile_id']
    if profile_id:
        row = catalog_db.execute("SELECT id FROM tuning_boat_profiles WHERE id=? AND equipment_type='boat'", (profile_id,)).fetchone()
        if row:
            return row['id']
    model = sheet['boat_name']
    if sheet['tuning_order_id']:
        order = db.execute("SELECT boat_model FROM tuning_orders WHERE id=? AND equipment_type='boat'", (sheet['tuning_order_id'],)).fetchone()
        if order:
            model = order['boat_model']
    key = ' '.join((model or '').split()).casefold()
    row = catalog_db.execute("SELECT id FROM tuning_boat_profiles WHERE model_key=? AND equipment_type='boat'", (key,)).fetchone()
    return row['id'] if row else None
