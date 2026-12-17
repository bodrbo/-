import io
import unittest
from PIL import Image
from support import application_module as appmod
import test_tuning_order_reorder as fixture_module
from modules import tuning_recommendations as recommendations


class TuningRecommendationsTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixture_module.TuningOrderReorderTests()
        self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.client=self.fixture.client;self.order_id=self.fixture.order_id
        self.url=f'/tuning/{self.order_id}/recommendations'

    def upload(self):
        stream=io.BytesIO();Image.new('RGB',(90,60),'red').save(stream,format='PNG');stream.seek(0)
        return stream,'photo.png'

    def create(self,text='Рекомендуем проверить корпус',photo=True):
        data={'text':text}
        if photo:data['photos']=self.upload()
        return self.client.post(self.url+'/save',data=data,content_type='multipart/form-data')

    def records(self):
        with appmod.app.app_context():
            return recommendations.list_recommendations(appmod.get_db(),self.order_id,lambda photo_id:f'/tuning/recommendations/photos/{photo_id}')

    def test_create_and_same_work_photo_viewer(self):
        self.assertEqual(self.create().status_code,302)
        record=self.records()[0];photo=record['photos'][0]
        self.assertEqual(photo['comment'],record['text'])
        self.assertTrue(photo['recommendation'])
        page=self.client.get(f'/tuning/edit/{self.order_id}').get_data(as_text=True)
        self.assertIn('Рекомендуем проверить корпус',page)
        self.assertIn('Открыть фотографии рекомендации',page)
        self.assertIn('openPhotoModal(',page)
        self.assertIn('id="recommendations"',page)
        self.assertNotIn('id="recommendations" open',page)
        response=self.client.get(photo['url'])
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,'image/jpeg')
        self.assertIn('no-store',response.headers['Cache-Control'])
        with Image.open(io.BytesIO(response.data)) as image:self.assertEqual(image.size,(90,60))

    def test_text_without_photos_and_edit_add_remove_photos(self):
        self.assertEqual(self.create(photo=False).status_code,302)
        record=self.records()[0]
        self.assertEqual(record['photos'],[])
        self.client.post(self.url+'/save',data={'recommendation_id':record['id'],'text':'Исправленный текст','photos':self.upload()},content_type='multipart/form-data')
        record=self.records()[0];self.assertEqual(record['text'],'Исправленный текст')
        self.assertEqual(len(record['photos']),1)
        self.client.post(self.url+f"/photos/{record['photos'][0]['id']}/delete")
        self.assertEqual(self.records()[0]['photos'],[])
        self.client.post(self.url+f"/{record['id']}/delete")
        self.assertEqual(self.records(),[])

    def test_client_sees_read_only_recommendations_after_order_contents(self):
        cabinet_url = f'/client/{fixture_module.TOKEN}'
        anonymous = appmod.app.test_client()
        block_id = f'id="order-recommendations-{self.order_id}"'
        self.assertNotIn(block_id, anonymous.get(cabinet_url).get_data(as_text=True))
        self.fixture.add_goods(['Товар для заказа'])
        self.assertEqual(self.create('Проверить <корпус>\nПроверить крепления').status_code, 302)
        self.assertEqual(self.create('Рекомендация без фото', photo=False).status_code, 302)
        response = anonymous.get(cabinet_url)
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertLess(page.index('Работы по заказу'), page.index('Товары по заказу'))
        self.assertLess(page.index('Товары по заказу'), page.index(block_id))
        self.assertIn(block_id + '>', page)
        block = page.split(block_id, 1)[1].split('</details>', 1)[0]
        self.assertIn('Проверить &lt;корпус&gt;\nПроверить крепления', block)
        self.assertIn('Рекомендация без фото', block)
        self.assertEqual(block.count('openPhotoModal('), 1)
        self.assertIn('Открыть фотографии рекомендации', block)
        self.assertIn(f'{cabinet_url}/recommendations/photos/', block)
        self.assertNotIn('<form', block)
        self.assertNotIn('Видимость фото', page)

        with appmod.app.app_context():
            db = appmod.get_db()
            db.execute("UPDATE tuning_orders SET client_id = NULL WHERE id = ?", (self.order_id,))
            db.commit()
        self.assertNotIn('Проверить крепления', anonymous.get(cabinet_url).get_data(as_text=True))

    def test_photos_private_and_bound_to_client_order(self):
        self.create();photo=self.records()[0]['photos'][0]
        anonymous=appmod.app.test_client()
        self.assertEqual(anonymous.get(photo['url']).status_code,302)
        self.assertEqual(anonymous.get(f"/client/wrong-token/recommendations/photos/{photo['id']}").status_code,404)
        self.assertEqual(anonymous.get(f"/client/{fixture_module.TOKEN}/recommendations/photos/{photo['id']}").status_code,200)
        self.assertEqual(anonymous.post(self.url+'/save',data={'text':'not allowed'}).status_code,302)
        self.assertEqual(self.client.post(f"/tuning/{self.order_id+999999}/recommendations/photos/{photo['id']}/delete").status_code,404)
        with appmod.app.app_context():
            db=appmod.get_db();db.execute("UPDATE tuning_orders SET client_id=NULL WHERE id=?",(self.order_id,));db.commit()
        self.assertEqual(anonymous.get(f"/client/{fixture_module.TOKEN}/recommendations/photos/{photo['id']}").status_code,404)

    def test_invalid_images_do_not_save_partial_recommendation(self):
        response=self.client.post(self.url+'/save',data={'text':'Текст сохранён в форме','photos':(io.BytesIO(b'not an image'),'bad.png')},content_type='multipart/form-data')
        self.assertEqual(response.status_code,400)
        self.assertIn('Текст сохранён в форме',response.get_data(as_text=True))
        self.assertEqual(self.records(),[])
        self.assertEqual(self.create(text='',photo=False).status_code,400)
        response=self.client.post(self.url+'/save',data={'text':'Фото','photos':[self.upload() for _ in range(11)]},content_type='multipart/form-data')
        self.assertEqual(response.status_code,400)
        self.assertEqual(self.records(),[])

    def test_order_deletion_cleans_recommendations_and_photos(self):
        self.create();photo_id=self.records()[0]['photos'][0]['id']
        self.client.post(f'/tuning/delete/{self.order_id}')
        with appmod.app.app_context():
            db=appmod.get_db()
            self.assertIsNone(db.execute('SELECT 1 FROM tuning_order_recommendations WHERE order_id=?',(self.order_id,)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM tuning_recommendation_photos WHERE id=?',(photo_id,)).fetchone())
