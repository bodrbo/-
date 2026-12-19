"""Cross-device column order for the authenticated account."""
import json
from flask import jsonify, request
from itsdangerous import URLSafeTimedSerializer, BadSignature


def register(app, get_db, get_owner):
    def signer():
        return URLSafeTimedSerializer(app.secret_key, salt='tuning-column-order')

    @app.context_processor
    def column_order_context():
        if request.endpoint != 'tuning_schedule.index':
            return {}
        owner = get_owner()
        if owner is None:
            return {'tuning_column_preferences': {'order': [], 'token': None}}
        row = get_db().execute(
            'SELECT employee_ids FROM tuning_column_preferences WHERE owner_type=? AND owner_id=?', owner
        ).fetchone()
        return {'tuning_column_preferences': {
            'order': json.loads(row['employee_ids']) if row else [],
            'token': signer().dumps(list(owner)),
        }}

    @app.route('/api/me/tuning-column-order', methods=['POST'])
    def save_tuning_column_order():
        owner = get_owner()
        if owner is None:
            return jsonify(ok=False, message='Войдите в систему.'), 401
        data = request.get_json(silent=True) or {}
        try:
            signed_owner = signer().loads(data.get('token', ''), max_age=86400)
        except (BadSignature, TypeError):
            return jsonify(ok=False, message='Обновите страницу и повторите попытку.'), 403
        if signed_owner != list(owner):
            return jsonify(ok=False, message='Обновите страницу и повторите попытку.'), 403
        order = data.get('order')
        if not isinstance(order, list) or len(order) > 2000 or any(type(i) is not int or i <= 0 for i in order) or len(set(order)) != len(order):
            return jsonify(ok=False, message='Некорректный порядок колонок.'), 400
        db = get_db()
        db.execute('DELETE FROM tuning_column_preferences WHERE owner_type=? AND owner_id=?', owner)
        db.execute('INSERT INTO tuning_column_preferences(owner_type,owner_id,employee_ids) VALUES (?,?,?)',
                   (*owner, json.dumps(order)))
        db.commit()
        return jsonify(ok=True)
