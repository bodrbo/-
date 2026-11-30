import io
import re
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from support import application_module as m
from test_tuning_goods_price import _GoodsFixture


class TuningHullTemplateTests(_GoodsFixture, unittest.TestCase):
    MARK = 'hull-template-test'

    def setUp(self):
        super().setUp()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        original_static = m.app.static_folder
        m.app.static_folder = self.directory.name
        self.addCleanup(setattr, m.app, 'static_folder', original_static)
        with m.app.app_context():
            db = m.get_db()
            db.execute('UPDATE tuning_orders SET boat_model=? WHERE id=?', (self.MARK, self.order_id))
            m._sync_tuning_boat_profiles(db)
            self.profile_id = m._tuning_equipment_profile_id(db, 'boat', self.MARK)
            self.sheet_id = db.execute("INSERT INTO hull_diagnostic_sheets (boat_name, created_at, tuning_order_id) VALUES ('Собственное имя лодки', '2026-11-30', ?)", (self.order_id,)).lastrowid
            db.commit()
        self.addCleanup(self.clear_templates)

    def clear_templates(self):
        with m.app.app_context():
            db = m.get_db()
            db.execute('DELETE FROM tuning_hull_template_images WHERE profile_id=?', (self.profile_id,))
            db.execute('DELETE FROM hull_diagnostic_sheets WHERE id=?', (self.sheet_id,))
            db.commit()

    def upload(self, view, content=None):
        if content is None:
            buffer = io.BytesIO()
            Image.new('RGB', (600, 240), '#d0e0ee').save(buffer, 'PNG')
            content = buffer.getvalue()
        return self.client.post(f'/tuning/boats/{self.profile_id}/hull-template/{view}',
                                data={'image': (io.BytesIO(content), 'test.png')})

    def page(self):
        return self.client.get(f'/tuning/diagnostics/hull/{self.sheet_id}').get_data(as_text=True)

    def test_four_images_are_used_by_order_model_with_individual_fallback(self):
        for view in ('bottom', 'top', 'left', 'right'):
            response = self.upload(view)
            self.assertEqual(response.status_code, 302)
        page = self.page()
        self.assertEqual(page.count('class="hull-template-image"'), 4)
        self.assertNotIn('hull-canvas-mirror', page)
        self.client.post(f'/tuning/boats/{self.profile_id}/hull-template/left', data={'action': 'delete'})
        page = self.page()
        self.assertEqual(page.count('class="hull-template-image"'), 3)
        self.assertIn('hull-canvas-mirror', page)
        self.assertIn('hull-outline', page)

    def test_standalone_sheet_matches_model_name_or_explicit_choice(self):
        self.upload('bottom')
        with m.app.app_context():
            db = m.get_db()
            db.execute('UPDATE hull_diagnostic_sheets SET tuning_order_id=NULL, boat_name=? WHERE id=?', (self.MARK.upper(), self.sheet_id))
            db.commit()
        self.assertIn('class="hull-template-image"', self.page())
        with m.app.app_context():
            db = m.get_db(); db.execute("UPDATE hull_diagnostic_sheets SET boat_name='Другая лодка' WHERE id=?", (self.sheet_id,)); db.commit()
        self.assertNotIn('class="hull-template-image"', self.page())
        self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/model', data={'boat_profile_id': self.profile_id})
        self.assertIn('class="hull-template-image"', self.page())

    def test_replacement_and_bad_upload_preserve_valid_images(self):
        self.upload('bottom')
        first = re.search(r'class="hull-template-image" src="([^"]+)"', self.page()).group(1)
        self.upload('bottom', b'not-an-image')
        self.assertIn(first, self.page())
        self.upload('bottom')
        self.assertNotIn(first, self.page())
        profile = self.client.get(f'/tuning/boats/{self.profile_id}').get_data(as_text=True)
        self.assertIn('Шаблон диагностического листа корпуса', profile)
        self.assertEqual(profile.count('name="image"'), 4)

    def test_default_and_defect_coordinates_stay_usable(self):
        self.assertNotIn('class="hull-template-image"', self.page())
        self.upload('left')
        response = self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/defect/add', data={
            'view': 'left', 'x_pct': '25', 'y_pct': '40', 'defect_type': 'Царапина', 'defect_size': '10 см'})
        # Uses the existing point interface, regardless of image source.
        self.assertEqual(response.status_code, 200)
        page = self.page()
        self.assertIn('left:25.0%; top:40.0%', page)

    def test_images_visible_in_own_client_sheet_only(self):
        self.upload('top')
        token = self.MARK + '-token'
        with m.app.app_context():
            db = m.get_db()
            cid = db.execute("INSERT INTO clients (client_name, token, created_at) VALUES ('x', ?, '2026-11-30')", (token,)).lastrowid
            db.execute('UPDATE tuning_orders SET client_id=? WHERE id=?', (cid, self.order_id)); db.commit()
        try:
            anonymous = m.app.test_client()
            response = anonymous.get(f'/client/{token}/hull-sheet/{self.sheet_id}')
            self.assertEqual(response.status_code, 200)
            self.assertIn('class="hull-template-image"', response.get_data(as_text=True))
            self.assertEqual(anonymous.get(f'/client/wrong-token/hull-sheet/{self.sheet_id}').status_code, 302)
        finally:
            with m.app.app_context():
                db = m.get_db(); db.execute('UPDATE tuning_orders SET client_id=NULL WHERE id=?', (self.order_id,)); db.execute('DELETE FROM clients WHERE id=?', (cid,)); db.commit()

    def test_upload_and_model_choice_require_valid_admin_and_boat(self):
        anon = m.app.test_client()
        self.assertEqual(anon.post(f'/tuning/boats/{self.profile_id}/hull-template/bottom').status_code, 302)
        self.assertEqual(self.upload('invalid').status_code, 404)
        self.assertEqual(self.client.post(f'/tuning/diagnostics/hull/{self.sheet_id}/model', data={'boat_profile_id': 'invalid'}).status_code, 400)
