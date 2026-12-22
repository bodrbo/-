"""Catalog selection for tuning orders; batch writes use current catalog prices."""
import datetime as dt
import math
from decimal import Decimal, InvalidOperation
from flask import Blueprint, abort, jsonify, request, url_for


def create_blueprint(get_db, staff_required, recompute, units):
    bp=Blueprint('tuning_product_picker',__name__)

    @bp.after_request
    def private_response(response):
        response.headers['Cache-Control']='private, no-store'
        return response

    @bp.route('/tuning/catalog-picker')
    @staff_required
    def catalog():
        db=get_db();q=request.args.get('q','').strip()[:120].casefold()
        category=request.args.get('category',type=int);warehouse=request.args.get('warehouse',type=int)
        offset=min(1000000,max(0,request.args.get('offset',0,type=int)));where=[];params=[]
        if category and (not 0<category<9223372036854775807 or db.execute('SELECT 1 FROM supply_categories WHERE id=?',(category,)).fetchone() is None):category=None
        if warehouse and not 0<warehouse<9223372036854775807:warehouse=None
        if request.args.get('show_packages')!='1':
            where.append("CASEFOLD(p.name) NOT LIKE ?");params.append('%упаковка%')
        bounds=[]
        for key,label in (('price_min','Цена от'),('price_max','Цена до')):
            raw=request.args.get(key,'').strip()[:40]
            value=None
            if raw:
                try:
                    value=float(''.join(raw.split()).replace(',','.'))
                    if not math.isfinite(value) or value<0:raise ValueError()
                except ValueError:return jsonify(error=label+': укажите неотрицательное число.'),400
            bounds.append(value)
        if all(value is not None for value in bounds) and bounds[0]>bounds[1]:
            return jsonify(error='Цена от не должна превышать цену до.'),400
        for value,comparison in zip(bounds,('>=','<=')):
            if value is not None:where.append('p.sale_price '+comparison+' ?');params.append(value)
        order_sql={'price_asc':'p.sale_price ASC,p.id DESC','price_desc':'p.sale_price DESC,p.id DESC'}.get(request.args.get('sort'),'p.created_at DESC,p.id DESC')
        for word in q.split():
            where.append("CASEFOLD(p.name || ' ' || COALESCE(p.sku,'') || ' ' || COALESCE(p.supplier,'')) LIKE ? ESCAPE '\\'")
            params.append('%'+word.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
        if category:
            where.append('p.category_id IN (WITH RECURSIVE tree(id) AS (SELECT id FROM supply_categories WHERE id=? UNION SELECT c.id FROM supply_categories c JOIN tree t ON c.parent_id=t.id) SELECT id FROM tree)');params.append(category)
        total_stock = "COALESCE((SELECT SUM(s.quantity) FROM supply_stock s WHERE s.product_id=p.id),0)"
        warehouse_stock = "COALESCE((SELECT SUM(s.quantity) FROM supply_stock s WHERE s.product_id=p.id AND s.warehouse_id=?),0)"
        stock_columns = total_stock + " AS stock"
        stock_params = []
        if warehouse:
            stock_columns += ", " + warehouse_stock + " AS warehouse_stock"
            stock_params.append(warehouse)
        if request.args.get('in_stock') == '1':
            where.append((warehouse_stock if warehouse else total_stock) + '>0')
            params.extend(stock_params)
        clause = ' WHERE ' + ' AND '.join(where) if where else ''
        rows = db.execute(
            'SELECT p.id,p.name,p.sku,p.supplier,p.sale_price,p.cost_unit,p.photo_filename,p.external_photo_url,'
            + stock_columns + ' FROM supply_products p' + clause + ' ORDER BY ' + order_sql + ' LIMIT 61 OFFSET ?',
            stock_params + params + [offset],
        ).fetchall()
        result=[dict(row) for row in rows[:60]]
        labels={unit['value']:unit['label'] for unit in units}
        for product in result:
            product['unit_label']=labels.get(product['cost_unit'],product['cost_unit'])
            filename=product.pop('photo_filename')
            external_url=product.pop('external_photo_url')
            product['photo_url']=url_for('static',filename='supply_photos/'+filename) if filename else external_url or None
        categories=[dict(r) for r in db.execute('SELECT id,name,parent_id FROM supply_categories ORDER BY name')]
        lookup={category['id']:category for category in categories}
        for category in categories:
            parts=[category['name']];parent=category['parent_id'];visited={category['id']}
            while parent in lookup and parent not in visited:
                visited.add(parent);parts.insert(0,lookup[parent]['name']);parent=lookup[parent]['parent_id']
            category['path']=' / '.join(parts)
        categories.sort(key=lambda category:category['path'].casefold())
        return jsonify(products=result,more=len(rows)>60,categories=categories,warehouses=[dict(r) for r in db.execute('SELECT id,name FROM supply_warehouses ORDER BY name')])

    @bp.route('/tuning/<int:order_id>/products/batch',methods=['POST'])
    @staff_required
    def add(order_id):
        db=get_db()
        if db.execute('SELECT 1 FROM tuning_orders WHERE id=?',(order_id,)).fetchone() is None:abort(404)
        payload=request.get_json(silent=True)
        if not isinstance(payload,dict) or not isinstance(payload.get('items'),list) or not 1<=len(payload['items'])<=100:
            return jsonify(error='Выберите от 1 до 100 товаров.'),400
        warehouse=payload.get('warehouse_id')
        if warehouse is not None and (isinstance(warehouse,bool) or not isinstance(warehouse,int) or not 0<warehouse<9223372036854775807 or db.execute('SELECT 1 FROM supply_warehouses WHERE id=?',(warehouse,)).fetchone() is None):
            return jsonify(error='Выбранный склад не найден.'),400
        prepared=[];seen=set()
        try:
            for item in payload['items']:
                if not isinstance(item,dict):raise ValueError('Некорректный товар.')
                product_id=item.get('product_id')
                if type(product_id) is not int or not 0<product_id<9223372036854775807 or product_id in seen:raise ValueError('Товар указан некорректно или повторяется.')
                seen.add(product_id)
                quantity=Decimal(str(item.get('quantity','')).replace(',','.'))
                if not quantity.is_finite() or not 0<quantity<=1000000 or quantity!=quantity.quantize(Decimal('.001')):raise ValueError('Количество должно быть положительным числом с точностью до 0,001.')
                product=db.execute('SELECT * FROM supply_products WHERE id=?',(product_id,)).fetchone()
                if product is None:raise ValueError('Один из товаров удалён из каталога. Обновите список.')
                if not math.isfinite(product['sale_price']) or product['sale_price']<0:raise ValueError('В каталоге указана некорректная цена товара.')
                expected=item.get('unit_price')
                if expected is not None and Decimal(str(expected))!=Decimal(str(product['sale_price'])):raise ValueError('Цена товара изменилась. Удалите его из выбранных и выберите заново.')
                prepared.append((product,float(quantity)))
        except (ValueError,TypeError,InvalidOperation) as error:
            return jsonify(error=str(error) if isinstance(error,ValueError) else 'Проверьте количество и цены товаров.'),400
        now=dt.datetime.now().isoformat(timespec='seconds')
        try:
            position=db.execute('SELECT COALESCE(MAX(position),-1)+1 FROM tuning_order_products WHERE order_id=?',(order_id,)).fetchone()[0]
            for product,quantity in prepared:
                db.execute('INSERT INTO tuning_order_products(order_id,product_id,product_name,quantity,unit_price,cost_price,unit,created_at,warehouse_id,position) VALUES (?,?,?,?,?,?,?,?,?,?)',(order_id,product['id'],product['name'],quantity,product['sale_price'],product['cost_price'],product['cost_unit'],now,warehouse,position));position+=1
            recompute(db,order_id)
        except Exception:
            db.rollback();raise
        return jsonify(ok=True,redirect=url_for('tuning_order_edit_fields',order_id=order_id)+'#goods')
    return bp
