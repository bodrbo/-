"""Presentation currency for tuning orders. All accounting stays in RUB."""
from decimal import Decimal, InvalidOperation

from modules import currency_rates


def init_schema(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(tuning_orders)")}
    for name, definition in (
        ("currency", "TEXT NOT NULL DEFAULT 'RUB'"),
        ("rub_per_kzt", "TEXT"),
        ("exchange_rate_date", "TEXT"),
    ):
        if name not in columns:
            db.execute("ALTER TABLE tuning_orders ADD COLUMN " + name + " " + definition)


def resolve_currency(form, order=None):
    """Return currency, rubles per tenge and rate date before writing the order."""
    current = order["currency"] if order is not None else "RUB"
    currency = form.get("currency", current)
    if currency == "RUB":
        return "RUB", None, None
    if currency != "KZT":
        raise ValueError("Выберите рубли или тенге.")
    if current == "KZT" and order["rub_per_kzt"] and order["exchange_rate_date"]:
        return currency, order["rub_per_kzt"], order["exchange_rate_date"]

    try:
        rate, rate_date = currency_rates.get_kzt_rate()
        rate = Decimal(str(rate))
        if not rate.is_finite() or rate <= 0 or not rate_date:
            raise ValueError()
    except (InvalidOperation, ValueError) as error:
        raise ValueError("Не удалось получить курс тенге. Повторите попытку позже.") from error
    return currency, format(rate, "f"), rate_date


def save_currency(db, order_id, values):
    db.execute(
        "UPDATE tuning_orders SET currency=?, rub_per_kzt=?, exchange_rate_date=? WHERE id=?",
        (*values, order_id),
    )
