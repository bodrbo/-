"""Prepare a boat supply contract from a saved dealer order."""

import datetime as dt
import hashlib
import json
from collections import Counter
from decimal import Decimal

from . import repository


CUSTOMER_FIELDS = (
    ("customer_name", "ФИО покупателя", "text", True),
    ("birth_date", "Дата рождения", "date", False),
    ("birth_place", "Место рождения", "text", False),
    ("passport_series", "Серия паспорта", "text", False),
    ("passport_number", "Номер паспорта", "text", False),
    ("passport_issued_by", "Кем выдан паспорт", "text", False),
    ("passport_issue_date", "Дата выдачи паспорта", "date", False),
    ("passport_code", "Код подразделения", "text", False),
    ("customer_address", "Адрес регистрации", "text", False),
    ("phone", "Телефон", "text", False),
    ("email", "Электронная почта", "email", False),
)
BOAT_FIELDS = (
    ("material", "Материал корпуса", "text", False),
    ("thickness", "Толщина корпуса", "text", False),
    ("length", "Длина лодки", "text", False),
    ("width", "Ширина лодки", "text", False),
    ("hull_config", "Комплектация корпуса", "text", False),
    ("colour", "Цвет корпуса", "text", False),
    ("hin", "HIN или заводской номер", "text", False),
    ("specifications", "Другие характеристики", "textarea", False),
)
SPEC_LABELS = {
    "material": ("материал", "материал корпуса"),
    "thickness": ("толщина корпуса", "толщина днища / борта", "толщина днища"),
    "length": ("длина", "длина лодки", "длина корпуса", "наибольшая длина", "длина, м"),
    "width": ("ширина", "ширина лодки", "ширина корпуса", "наибольшая ширина", "ширина, м"),
    "hull_config": ("комплектация корпуса",),
    "colour": ("цвет", "цвет корпуса"),
}
CONTRACT_FIELDS = (
    ("number", "Номер договора", "text", True),
    ("contract_date", "Дата договора", "date", True),
    ("signing_place", "Место заключения", "text", True),
    ("payment", "Условия оплаты", "textarea", True),
    ("term", "Срок передачи", "textarea", True),
)
PAYMENT = ("Покупатель вносит 100% предоплаты в течение трёх рабочих дней после подписания "
           "договора или получения счёта Поставщика.")
TERM = ("В течение одного календарного месяца со дня, следующего за днём поступления полной "
        "предоплаты. Если в следующем месяце нет соответствующего числа, срок истекает "
        "в последний день этого месяца.")


def _date(value):
    for pattern in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(value or "", pattern).date().isoformat()
        except ValueError:
            pass
    return ""


def display_date(value):
    parsed = _date(value)
    return dt.date.fromisoformat(parsed).strftime("%d.%m.%Y") if parsed else ""


def money(value):
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    return f"{amount:,.2f}".replace(",", " ").replace(".", ",") + " ₽"


def _boat_defaults(profile, line):
    values = {"hin": line["serial_number"]}
    other = []
    labels = {alias: key for key, aliases in SPEC_LABELS.items() for alias in aliases}
    for row in (profile.get("specifications") or "").splitlines():
        label, sep, value = row.partition(":")
        key = labels.get(repository.model_name_key(label))
        if key and sep and value.strip() and key not in values:
            values[key] = value.strip()
        elif row.strip():
            other.append(row.strip())
    for key in ("length", "width"):
        dimension = profile.get(key + "_m")
        if dimension:
            values[key] = f"{dimension:g}".replace(".", ",") + " м"
    values["specifications"] = "\n".join(other)
    return values


def order_data(db, order, items):
    """Get server-owned terms of sale and defaults for the editable contract fields."""
    catalog = {row["id"]: dict(row) for row in db.execute(
        "SELECT id, model_name, equipment_type, length_m, width_m, specifications "
        "FROM tuning_boat_profiles WHERE equipment_type = 'boat'"
    )}
    known = dict.fromkeys(catalog, "boat")
    models = repository.boat_profile_names(catalog.values())
    buyer = db.execute(
        "SELECT client_name, phone, email, birth_date FROM clients WHERE id=?", (order["client_id"],),
    ).fetchone()
    buyer_key = order["client_id"] or repository.model_name_key(order["client_name"])
    deadline = display_date(order["deadline_date"])
    defaults = {
        "number": f"Д-{order['id']}", "contract_date": dt.date.today().isoformat(),
        "signing_place": "Санкт-Петербург", "payment": PAYMENT,
        "term": "Не позднее " + deadline if deadline else TERM,
        "customer_name": (buyer["client_name"] if buyer else "") or order["client_name"],
        "phone": (buyer["phone"] if buyer else "") or order["phone"],
        "email": buyer["email"] if buyer else "",
        "birth_date": _date(buyer["birth_date"]) if buyer else "",
    }
    boats, deliveries, prices, motors = [], [], [], []
    groups = [("Договор", CONTRACT_FIELDS), ("Покупатель", CUSTOMER_FIELDS)]
    occurrences = Counter()
    for item in items:
        kind, name, qty = item["kind"], item["name"], item["quantity"]
        if kind == "boat":
            profile_id = repository.resolve_boat_profile(item["profile_id"], name, known, models)
            identity = ("boat", profile_id or repository.model_name_key(name), item["serial_number"])
            prefix = _field_prefix(identity, occurrences)
            boats.append({
                "model": name, "quantity": qty, "prefix": prefix,
                "options": [option["name"] for option in item["options"]],
            })
            groups.append((name, _prefixed_fields(prefix, BOAT_FIELDS)))
            defaults.update({prefix + key: val for key, val in _boat_defaults(catalog.get(profile_id, {}), item).items()})
            boat_price = Decimal(str(item["price"])) - sum(Decimal(str(o["price"])) for o in item["options"])
            prices.append(_price_line(f"Лодка {name}", qty, boat_price))
            for option in item["options"]:
                prices.append(_price_line(option["name"], qty, option["price"], parent=name))
        elif kind == "delivery":
            city = db.execute(
                "SELECT city, region FROM dealer_delivery_cities WHERE kladr_id=?", (item["delivery_city_id"],),
            ).fetchone()
            destination = (", ".join(dict.fromkeys((city["city"], city["region"]))) if city else name)
            prefix = _field_prefix(("delivery", item["delivery_city_id"] or name), occurrences)
            if city:
                defaults[prefix + "origin"] = "Санкт-Петербург"
            deliveries.append({
                "destination": destination, "prefix": prefix, "from_catalog": bool(city),
                "amount": _price_line(name, qty, item["price"])["amount"],
            })
            fields = (
                ("origin", "Пункт отправления", "text", False),
                ("address", "Точный адрес передачи", "text", False),
            ) if city else (("address", "Точный адрес передачи", "text", False),)
            groups.append(("Доставка. " + destination, _prefixed_fields(prefix, fields)))
            prices.append(_price_line(name, qty, item["price"]))
        elif kind == "motor":
            motors.append({"name": name, "quantity": qty, "serial": item["serial_number"]})
            prices.append(_price_line(name, qty, item["price"]))
    if not deliveries:
        groups.append(("Передача заказа", (("pickup_place", "Место передачи", "text", False),)))
    models_in_order = ", ".join(dict.fromkeys(boat["model"] for boat in boats))
    quantity = sum(boat["quantity"] for boat in boats)
    return {
        "buyer_key": buyer_key, "groups": groups, "defaults": defaults, "boats": boats, "motors": motors,
        "deliveries": deliveries, "prices": prices, "total": order["total"], "subtotal": order["subtotal"],
        "title": f"Договор поставки {'лодки' if quantity == 1 else 'лодок'} {models_in_order}",
        "models": models_in_order, "quantity": quantity,
    }


def _field_prefix(identity, occurrences):
    occurrences[identity] += 1
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:20]
    return f"{digest}_{occurrences[identity]}_"


def _prefixed_fields(prefix, fields):
    return tuple((prefix + key, label, kind, required) for key, label, kind, required in fields)


def _price_line(name, quantity, unit_price, parent=""):
    price = Decimal(str(unit_price))
    return {"name": name, "parent": parent, "quantity": quantity, "price": str(price),
            "amount": str(price * Decimal(str(quantity)))}


def form_values(data, saved):
    overrides = dict(saved.get("overrides", {}))
    if saved.get("buyer_key") != data["buyer_key"]:
        for key, *_ in CUSTOMER_FIELDS:
            overrides.pop(key, None)
    return {
        key: overrides.get(key, data["defaults"].get(key, ""))
        for _, fields in data["groups"] for key, *_ in fields
    }


def validate(data, form, existing_values):
    values, errors = {}, []
    for _, fields in data["groups"]:
        for key, label, kind, required in fields:
            value = form.get(key, existing_values.get(key, "")).strip()
            limit = 4000 if key.endswith("_specifications") else 1200 if kind == "textarea" else 250
            if len(value) > limit:
                errors.append(f"Поле «{label}» должно содержать не более {limit} символов.")
            if not value and required:
                errors.append(f"Заполните поле «{label}».")
            if value and kind == "date":
                normalized = _date(value)
                if normalized:
                    value = normalized
                else:
                    errors.append(f"Проверьте дату в поле «{label}».")
            values[key] = value
    return values, errors


def saved_fields(data, values):
    return {
        "buyer_key": data["buyer_key"],
        "overrides": {key: value for key, value in values.items()
                      if key == "contract_date" or value != data["defaults"].get(key, "")},
    }


def order_revision(data):
    source = {key: data[key] for key in ("buyer_key", "boats", "motors", "deliveries", "prices", "subtotal", "total")}
    source["defaults"] = {key: value for key, value in data["defaults"].items() if key != "contract_date"}
    return hashlib.sha256(json.dumps(source, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def versions(db, order_id):
    return db.execute(
        "SELECT id, created_at FROM dealer_supply_contracts WHERE order_id=? ORDER BY id DESC", (order_id,),
    ).fetchall()


def last_fields(db, order_id):
    row = db.execute(
        "SELECT fields_json FROM dealer_supply_contracts WHERE order_id=? ORDER BY id DESC LIMIT 1", (order_id,),
    ).fetchone()
    return json.loads(row["fields_json"]) if row else {}


def save_pdf(db, order_id, fields, pdf, created_at):
    row = db.execute(
        "INSERT INTO dealer_supply_contracts (order_id, fields_json, pdf, created_at) "
        "SELECT id, ?, ?, ? FROM dealer_orders WHERE id=? AND order_type='equipment'",
        (json.dumps(fields, ensure_ascii=False), pdf, created_at, order_id),
    )
    if not row.rowcount:
        raise ValueError("Заказ больше недоступен.")
    db.commit()
    return row.lastrowid
