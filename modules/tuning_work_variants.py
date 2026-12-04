"""Validated work alternatives and projection of the selected option."""
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


def parse(raw, selected=0):
    if not raw or raw == '[]':
        return [], 0
    try:
        variants = json.loads(raw)
        if not isinstance(variants, list) or not 2 <= len(variants) <= 20:
            raise ValueError('Добавьте от 2 до 20 вариантов работы.')
        result = []
        for variant in variants:
            if not isinstance(variant, dict):
                raise ValueError('Некорректный вариант работы.')
            name = ' '.join(str(variant.get('name', '')).split())
            if not name or len(name) > 250:
                raise ValueError('Укажите название каждого варианта (до 250 символов).')
            entry = {'name': name}
            for field in ('cost_price', 'price'):
                value = Decimal(str(variant.get(field, '')).replace(',', '.'))
                if not value.is_finite() or not 0 <= value <= Decimal('999999999.99'):
                    raise ValueError('Цена и себестоимость варианта должны быть от 0 до 999 999 999,99 ₽.')
                entry[field] = float(value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP))
            result.append(entry)
        index = int(selected)
        if str(index) != str(selected) or not 0 <= index < len(result):
            raise ValueError('Выберите один из вариантов работы.')
        return result, index
    except (TypeError, InvalidOperation, OverflowError, json.JSONDecodeError):
        raise ValueError('Проверьте варианты работы и их цены.')


def amounts(variant, discount_type='percent', discount_value=0):
    base = Decimal(str(variant['price']))
    discount = Decimal(str(discount_value or 0))
    deduction = base * discount / 100 if discount_type == 'percent' else discount
    price = max(Decimal(0), base - min(base, deduction))
    cost = variant['cost_price']
    return cost, (variant['price'] / cost if cost else 0), float(price.quantize(Decimal('.01'), rounding=ROUND_HALF_UP))


def select_variant(db, item, index):
    """Caller checks ownership, then recomputes order/accounting and commits."""
    variants, index = parse(item['variants_json'], index)
    if not variants:
        raise ValueError('У этой работы нет вариантов.')
    cost, multiplier, price = amounts(variants[index], item['discount_type'], item['discount_value'])
    db.execute('UPDATE tuning_order_items SET work_name=?, selected_variant=?, cost_price=?, multiplier=?, list_price=?, price=?, price_pending=0 WHERE id=?',
               (variants[index]['name'], index, cost, multiplier, variants[index]['price'], price, item['id']))
    return variants[index]


def public_variants(item):
    """Only public names/prices; never serialize cost_price to a customer."""
    variants, selected = parse(item['variants_json'], item['selected_variant'])
    return {'variants': [{'name': v['name'], 'price': amounts(v, item['discount_type'], item['discount_value'])[2]} for v in variants], 'selected_variant': selected}


def sync_names(db):
    """Normalize existing variant works on startup without changing prices."""
    for item_id, name, raw, selected in db.execute("SELECT id, work_name, variants_json, selected_variant FROM tuning_order_items WHERE variants_json IS NOT NULL AND variants_json != '' AND variants_json != '[]'").fetchall():
        try:
            variants, index = parse(raw, selected)
        except ValueError:
            continue
        if variants and name != variants[index]['name']:
            db.execute('UPDATE tuning_order_items SET work_name=? WHERE id=?', (variants[index]['name'], item_id))
