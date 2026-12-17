"""Customer-facing recommendations belonging to a tuning order; photos stay private."""
import datetime as dt
import io
import warnings
from flask import Blueprint, abort, g, redirect, request, send_file, session, url_for


def init_schema(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS tuning_order_recommendations (
        id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER NOT NULL,
        text TEXT NOT NULL, author_admin_id INTEGER, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS tuning_recommendations_order ON tuning_order_recommendations(order_id)')
    conn.execute('''CREATE TABLE IF NOT EXISTS tuning_recommendation_photos (
        id INTEGER PRIMARY KEY AUTOINCREMENT, recommendation_id INTEGER NOT NULL,
        image BLOB NOT NULL, created_at TEXT NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS tuning_recommendation_photos_parent ON tuning_recommendation_photos(recommendation_id)')


def list_recommendations(db, order_id, photo_url):
    """photo_url(photo_id) must point to a route authorized for the current viewer."""
    result = [dict(row) for row in db.execute('SELECT id,order_id,text,author_admin_id,created_at,updated_at FROM tuning_order_recommendations WHERE order_id=? ORDER BY created_at DESC,id DESC',(order_id,))]
    photos = {}
    for row in db.execute('SELECT p.id,p.recommendation_id FROM tuning_recommendation_photos p JOIN tuning_order_recommendations r ON r.id=p.recommendation_id WHERE r.order_id=? ORDER BY p.id',(order_id,)):
        photos.setdefault(row['recommendation_id'], []).append({'id':row['id'], 'url':photo_url(row['id'])})
    for row in result:
        row['photos'] = [dict(photo, comment=row['text'], recommendation=True) for photo in photos.get(row['id'], [])]
    return result


def _image(upload):
    from PIL import Image, ImageOps
    raw = upload.read(5*1024*1024+1)
    if len(raw)>5*1024*1024:
        raise ValueError('Каждая фотография должна быть не больше 5 МБ.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as original:
                if original.format not in ('JPEG','PNG','WEBP') or original.width*original.height>20000000:
                    raise ValueError()
                image=ImageOps.exif_transpose(original)
                image.thumbnail((1800,1800))
                result=Image.new('RGB',image.size,'white')
                if image.mode in ('RGBA','LA'): result.paste(image,mask=image.getchannel('A'))
                else: result.paste(image.convert('RGB'))
                output=io.BytesIO();result.save(output,format='JPEG',quality=85)
                return output.getvalue()
    except Exception as error:
        raise ValueError('Не удалось прочитать фото. Используйте JPEG, PNG или WebP до 20 мегапикселей.') from error


def create_blueprint(get_db, staff_required, render_order, subcontract_source):
    bp=Blueprint('tuning_recommendations',__name__)

    def order_exists(db,order_id):
        if db.execute('SELECT 1 FROM tuning_orders WHERE id=?',(order_id,)).fetchone() is None: abort(404)

    def back(order_id):
        return redirect(url_for('edit_tuning_order',order_id=order_id)+'#recommendations')

    @bp.route('/tuning/<int:order_id>/recommendations/save',methods=['POST'])
    @staff_required
    def save(order_id):
        db=get_db();order_exists(db,order_id)
        recommendation_id=request.form.get('recommendation_id',type=int)
        if request.form.get('recommendation_id') and not recommendation_id: abort(400)
        if recommendation_id and db.execute('SELECT 1 FROM tuning_order_recommendations WHERE id=? AND order_id=?',(recommendation_id,order_id)).fetchone() is None: abort(404)
        text=request.form.get('text','').strip()
        try:
            if not text or len(text)>4000: raise ValueError('Введите рекомендацию длиной от 1 до 4000 символов.')
            uploads=[f for f in request.files.getlist('photos') if f.filename]
            current=db.execute('SELECT COUNT(*) FROM tuning_recommendation_photos WHERE recommendation_id=?',(recommendation_id,)).fetchone()[0] if recommendation_id else 0
            if len(uploads)+current>10: raise ValueError('К рекомендации можно прикрепить до 10 фотографий.')
            images=[_image(upload) for upload in uploads]
        except ValueError as error:
            g.recommendation_error=str(error)
            g.recommendation_draft=text[:4000]
            g.recommendation_edit_id=recommendation_id
            return render_order(order_id),400
        now=dt.datetime.now().isoformat(timespec='seconds')
        if recommendation_id:
            db.execute('UPDATE tuning_order_recommendations SET text=?,updated_at=? WHERE id=? AND order_id=?',(text,now,recommendation_id,order_id))
        else:
            recommendation_id=db.execute('INSERT INTO tuning_order_recommendations(order_id,text,author_admin_id,created_at,updated_at) VALUES (?,?,?,?,?)',(order_id,text,session.get('admin_id'),now,now)).lastrowid
        db.executemany('INSERT INTO tuning_recommendation_photos(recommendation_id,image,created_at) VALUES (?,?,?)',[(recommendation_id,image,now) for image in images])
        db.commit()
        return back(order_id)

    @bp.route('/tuning/<int:order_id>/recommendations/<int:recommendation_id>/delete',methods=['POST'])
    @staff_required
    def delete(order_id,recommendation_id):
        db=get_db()
        if db.execute('SELECT 1 FROM tuning_order_recommendations WHERE id=? AND order_id=?',(recommendation_id,order_id)).fetchone() is None: abort(404)
        db.execute('DELETE FROM tuning_recommendation_photos WHERE recommendation_id=?',(recommendation_id,))
        db.execute('DELETE FROM tuning_order_recommendations WHERE id=? AND order_id=?',(recommendation_id,order_id));db.commit()
        return back(order_id)

    @bp.route('/tuning/<int:order_id>/recommendations/photos/<int:photo_id>/delete',methods=['POST'])
    @staff_required
    def delete_photo(order_id,photo_id):
        db=get_db()
        if db.execute('SELECT 1 FROM tuning_recommendation_photos p JOIN tuning_order_recommendations r ON r.id=p.recommendation_id WHERE p.id=? AND r.order_id=?',(photo_id,order_id)).fetchone() is None: abort(404)
        db.execute('DELETE FROM tuning_recommendation_photos WHERE id=?',(photo_id,));db.commit()
        return back(order_id)

    def photo_response(photo):
        if photo is None: abort(404)
        response=send_file(io.BytesIO(photo['image']),mimetype='image/jpeg')
        response.headers['Cache-Control']='private, no-store'
        response.headers['X-Content-Type-Options']='nosniff'
        return response

    @bp.route('/tuning/recommendations/photos/<int:photo_id>')
    @staff_required
    def photo(photo_id):
        return photo_response(get_db().execute('SELECT image FROM tuning_recommendation_photos WHERE id=?',(photo_id,)).fetchone())

    @bp.route('/client/<token>/recommendations/photos/<int:photo_id>')
    def client_photo(token,photo_id):
        photo=get_db().execute('''SELECT p.image FROM tuning_recommendation_photos p
            JOIN tuning_order_recommendations r ON r.id=p.recommendation_id
            JOIN tuning_orders o ON o.id=r.order_id JOIN clients c ON c.token=?
            WHERE p.id=? AND (o.client_id=c.id OR (o.partner_id=c.id AND o.source=?))''',(token,photo_id,subcontract_source)).fetchone()
        return photo_response(photo)

    return bp
