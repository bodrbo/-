import io
import os
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from support import application_module as m
import test_tuning_hull_templates as fixture
from test_tuning_goods_price import _GoodsFixture


class HullDefectPhotoTests(fixture.TuningHullTemplateTests):
    MARK = 'hull-defect-photo-test'

    def setUp(self):
        super().setUp()
        self.private = tempfile.TemporaryDirectory()
        self.addCleanup(self.private.cleanup)
        self.directory_patch = patch.object(m, '_work_photo_directory', return_value=self.private.name)
        self.directory_patch.start()
        self.addCleanup(self.directory_patch.stop)
        self.addCleanup(self.clear_defects)

    def clear_defects(self):
        with m.app.app_context():
            db = m.get_db()
            db.execute('DELETE FROM hull_defect_photos WHERE defect_id IN (SELECT id FROM hull_diagnostic_defects WHERE sheet_id=?)', (self.sheet_id,))
            db.execute('DELETE FROM hull_diagnostic_defects WHERE sheet_id=?', (self.sheet_id,))
            db.commit()

    def image(self):
        out = io.BytesIO()
        Image.new('RGB', (80, 60), 'red').save(out, 'PNG')
        return (io.BytesIO(out.getvalue()), 'photo.png')

    def create(self, photos=None):
        data = dict(view='bottom', x_pct='25', y_pct='30', defect_type='Скол', defect_size='3 см')
        if photos is not None:
            data['photos'] = photos
        return self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/add', data=data)

    def photos(self):
        with m.app.app_context():
            return m.get_db().execute('SELECT p.* FROM hull_defect_photos p JOIN hull_diagnostic_defects d ON d.id=p.defect_id WHERE d.sheet_id=?', (self.sheet_id,)).fetchall()

    def test_defect_numbers_continue_across_views_and_restart_per_sheet(self):
        import re
        for view in ('right', 'bottom', 'top', 'left'):
            self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/add', data=dict(view=view, x_pct=20, y_pct=30, defect_type='Скол', defect_size='1 см'))
        page = self.page()
        self.assertEqual(re.findall(r'class="hull-point-number">(\d+)</span>', page), ['2', '3', '4', '1'])
        self.assertEqual(re.findall(r'class="hull-defect-number">(\d+)</td>', page), ['1', '2', '3', '4'])
        self.assertIn('data-photo-description="Дефект №4 · Левый борт', page)
        with m.app.app_context():
            db = m.get_db()
            other_id = db.execute("INSERT INTO hull_diagnostic_sheets (boat_name,created_at) VALUES ('Второй лист','2026-12-04')").lastrowid
            try:
                db.execute("INSERT INTO hull_diagnostic_defects (sheet_id,view,x_pct,y_pct,defect_type,defect_size,created_at) VALUES (?, 'left', 1, 1, 'Скол','1 см','2026-12-04')", (other_id,))
                self.assertEqual(m._numbered_hull_defects(db, other_id)[0]['number'], 1)
            finally:
                db.execute('DELETE FROM hull_diagnostic_defects WHERE sheet_id=?', (other_id,))
                db.execute('DELETE FROM hull_diagnostic_sheets WHERE id=?', (other_id,))
                db.commit()

    def test_create_append_read_and_remove_photos(self):
        response = self.create([self.image(), self.image()])
        self.assertEqual(response.status_code, 200)
        defect_id = response.json['id']
        photo = self.photos()[0]
        self.assertTrue(os.path.isfile(os.path.join(self.private.name, photo['filename'])))
        self.assertIn('Открыть фото (2)', self.page())
        self.assertEqual(self.client.get(f'/tuning/diagnostics/hull/photos/{photo["id"]}', buffered=True).status_code, 200)
        self.assertEqual(self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/{defect_id}/photos', data={'photos': [self.image()]}).status_code, 200)
        self.assertEqual(len(self.photos()), 3)
        self.client.post(f'/tuning/diagnostics/hull/photos/{photo["id"]}/delete')
        self.assertEqual(len(self.photos()), 2)
        self.assertEqual(self.client.get(f'/tuning/diagnostics/hull/photos/{photo["id"]}').status_code, 404)
        self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/{defect_id}/delete')
        self.assertEqual(self.photos(), [])

    def test_invalid_batch_does_not_create_defect_or_photos(self):
        result = self.create([self.image(), (io.BytesIO(b'not an image'), 'bad.png')])
        self.assertEqual(result.status_code, 400)
        self.assertEqual(self.photos(), [])
        with m.app.app_context():
            self.assertIsNone(m.get_db().execute('SELECT id FROM hull_diagnostic_defects WHERE sheet_id=?', (self.sheet_id,)).fetchone())

    def test_photo_ownership_and_login(self):
        self.create([self.image()])
        photo = self.photos()[0]
        with m.app.app_context():
            db = m.get_db()
            token = 'hull-photo-owner-token'
            cid = db.execute("INSERT INTO clients (client_name, token, created_at) VALUES ('x', ?, '2026-11-30')", (token,)).lastrowid
            db.execute('UPDATE tuning_orders SET client_id=? WHERE id=?', (cid, self.order_id))
            db.commit()
        def cleanup_client():
            with m.app.app_context():
                db = m.get_db()
                db.execute('UPDATE tuning_orders SET client_id=NULL WHERE id=?', (self.order_id,))
                db.execute('DELETE FROM clients WHERE id=?', (cid,))
                db.commit()
        self.addCleanup(cleanup_client)
        self.assertEqual(self.client.get(f'/client/{token}/hull-photos/{photo["id"]}', buffered=True).status_code, 200)
        self.assertEqual(self.client.get(f'/client/invalid-token/hull-photos/{photo["id"]}').status_code, 404)
        self.assertIn('Открыть фото (1)', self.client.get(f'/client/{token}/hull-sheet/{self.sheet_id}').get_data(as_text=True))
        anonymous = m.app.test_client()
        self.assertEqual(anonymous.get(f'/tuning/diagnostics/hull/photos/{photo["id"]}').status_code, 302)
        self.assertEqual(anonymous.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/add').status_code, 302)

    def test_wrong_defect_sheet_and_too_many_images(self):
        result = self.create([self.image() for _ in range(11)])
        self.assertEqual(result.status_code, 400)
        response = self.create()
        defect_id = response.json['id']
        self.assertEqual(self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id+10000}/defect/{defect_id}/photos', data={'photos': self.image()}).status_code, 404)
