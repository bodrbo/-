import unittest
from unittest.mock import patch
from support import application_module as appmod
from test_tuning_goods_quantity import _Fixture

class TuningProductPickerTests(_Fixture, unittest.TestCase):
    MARK='catalog-picker-test'

    def batch(self,items,warehouse=None):
        return self.client.post(f'/tuning/{self.order_id}/products/batch',json={'items':items,'warehouse_id':warehouse})

    def item(self,quantity=2):return {'product_id':self.product_id,'quantity':quantity,'unit_price':500}

    def lines(self):
        with appmod.app.app_context():return [dict(r) for r in appmod.get_db().execute('SELECT * FROM tuning_order_products WHERE order_id=?',(self.order_id,))]

    def test_batch_totals_positions_and_warehouse_writeoff(self):
        self.set_status('in_progress')
        response=self.batch([self.item(2.5)],self.warehouse_id)
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json['redirect'].endswith('/edit-fields#goods'))
        self.assertEqual(self.stock(),7.5)
        self.assertEqual(self.lines()[0]['quantity'],2.5)
        self.assertEqual(self.lines()[0]['unit_price'],500)
        with appmod.app.app_context():
            order=appmod.get_db().execute('SELECT total FROM tuning_orders WHERE id=?',(self.order_id,)).fetchone()
            self.assertEqual(order['total'],1250)

    def test_invalid_batch_inserts_nothing(self):
        for items in ([self.item(),{'product_id':99999999,'quantity':1}], [self.item(),self.item()], [self.item('NaN')], [self.item(-1)], [self.item(.0001)], [{'product_id':True,'quantity':1}], []):
            self.assertEqual(self.batch(items).status_code,400,items)
            self.assertEqual(self.lines(),[])
        self.assertEqual(self.batch([self.item()],9999999).status_code,400)
        changed=self.item();changed['unit_price']=1
        self.assertEqual(self.batch([changed]).status_code,400)
        self.assertEqual(self.lines(),[])

    def test_two_products_added_together_without_warehouse(self):
        with appmod.app.app_context():
            db=appmod.get_db()
            other=db.execute('INSERT INTO supply_products(name,cost_price,cost_unit,sale_price,created_at) VALUES (?,10,\'piece\',20,\'2026-12-19\')',(self.MARK+' другой',)).lastrowid;db.commit()
        try:
            self.assertEqual(self.batch([self.item(),{'product_id':other,'quantity':3,'unit_price':20}]).status_code,200)
            self.assertEqual(len(self.lines()),2)
            self.assertEqual([r['position'] for r in self.lines()],[0,1])
            self.assertEqual(self.stock(),10)
        finally:
            with appmod.app.app_context():db=appmod.get_db();db.execute('DELETE FROM supply_products WHERE id=?',(other,));db.commit()

    def test_catalog_search_stock_and_access(self):
        response=self.client.get('/tuning/catalog-picker',query_string={'q':self.MARK,'warehouse':self.warehouse_id,'in_stock':'1'})
        self.assertEqual(response.status_code,200)
        product=next(p for p in response.json['products'] if p['id']==self.product_id)
        self.assertEqual(product['stock'],10)
        self.assertEqual(product['warehouse_stock'],10)
        other=self.client.get('/tuning/catalog-picker',query_string={'q':self.MARK,'warehouse':self.other_warehouse_id})
        product=next(p for p in other.json['products'] if p['id']==self.product_id)
        self.assertEqual(product['stock'],10)
        self.assertEqual(product['warehouse_stock'],0)
        empty=self.client.get('/tuning/catalog-picker',query_string={'q':self.MARK,'warehouse':self.other_warehouse_id,'in_stock':'1'})
        self.assertEqual(empty.json['products'],[])
        literal=self.client.get('/tuning/catalog-picker',query_string={'q':self.MARK+'%'})
        self.assertEqual(literal.json['products'],[])
        anonymous=appmod.app.test_client()
        self.assertEqual(anonymous.get('/tuning/catalog-picker').status_code,302)
        self.assertEqual(anonymous.post(f'/tuning/{self.order_id}/products/batch',json={'items':[self.item()]}).status_code,302)

    def test_catalog_photos_use_external_url_and_prefer_uploaded_photo(self):
        def product():
            data=self.client.get('/tuning/catalog-picker',query_string={'q':self.MARK}).json
            return next(p for p in data['products'] if p['id']==self.product_id)
        self.assertIsNone(product()['photo_url'])
        with appmod.app.app_context():
            db=appmod.get_db()
            db.execute('UPDATE supply_products SET external_photo_url=? WHERE id=?',('https://example.com/product.jpg',self.product_id));db.commit()
        self.assertEqual(product()['photo_url'],'https://example.com/product.jpg')
        with appmod.app.app_context():
            db=appmod.get_db()
            db.execute('UPDATE supply_products SET photo_filename=? WHERE id=?',('uploaded.jpg',self.product_id));db.commit()
        self.assertTrue(product()['photo_url'].startswith('/static/supply_photos/uploaded.jpg'))

    def test_price_range_sort_and_packages(self):
        extra=[]
        with appmod.app.app_context():
            db=appmod.get_db()
            for name,price in ((self.MARK+' дешёвый',100),(self.MARK+' дорогой',900),(self.MARK+' УПАКОВКА',300)):
                extra.append(db.execute("INSERT INTO supply_products(name,cost_price,cost_unit,sale_price,created_at) VALUES (?,1,'piece',?,'2026-12-19')",(name,price)).lastrowid)
            db.commit()
        def search(**kwargs):return self.client.get('/tuning/catalog-picker',query_string=dict(q=self.MARK,**kwargs))
        try:
            self.assertEqual(len(search().json['products']),3)
            self.assertEqual(len(search(show_packages='1').json['products']),4)
            self.assertEqual([p['sale_price'] for p in search(sort='price_asc').json['products']],[100,500,900])
            self.assertEqual([p['sale_price'] for p in search(sort='price_desc').json['products']],[900,500,100])
            self.assertEqual([p['sale_price'] for p in search(price_min='500',price_max='9 00,00',sort='price_asc').json['products']],[500,900])
            self.assertEqual([p['sale_price'] for p in search(price_max='100').json['products']],[100])
            for bounds in ({'price_min':'-1'},{'price_max':'nan'},{'price_min':'inf'},{'price_min':'900','price_max':'100'},{'price_min':'не число'}):
                result=search(**bounds);self.assertEqual(result.status_code,400);self.assertIn('error',result.json)
            self.assertEqual(len(search(sort='invalid SQL').json['products']),3)
        finally:
            with appmod.app.app_context():
                db=appmod.get_db();db.executemany('DELETE FROM supply_products WHERE id=?',[(i,) for i in extra]);db.commit()

    def test_picker_stylesheet_is_css_and_loaded_in_document_head(self):
        from html.parser import HTMLParser
        class HeadStyles(HTMLParser):
            def __init__(self):super().__init__();self.in_head=False;self.styles=[]
            def handle_starttag(self,tag,attrs):
                if tag=='head':self.in_head=True
                if tag=='link' and self.in_head:self.styles.append(dict(attrs).get('href',''))
            def handle_endtag(self,tag):
                if tag=='head':self.in_head=False
        parser=HeadStyles();parser.feed(self.page())
        stylesheet=next(url for url in parser.styles if 'tuning-product-picker.css' in url)
        response=self.client.get(stylesheet)
        self.assertEqual(response.mimetype,'text/css')
        css=response.get_data(as_text=True)
        self.assertTrue(css.lstrip().startswith('.catalog-picker'))
        self.assertNotRegex(css,r'\bfunction\s*[\w(]')
        self.assertNotEqual(css,self.client.get('/static/tuning-product-picker.js').get_data(as_text=True))
