"""Official Bank of Russia rate and RUB-based display conversion."""

import datetime as dt
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from functools import lru_cache
from xml.etree import ElementTree

import requests


CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"
MOSCOW = dt.timezone(dt.timedelta(hours=3))


class RateUnavailable(ValueError):
    """The provider returned no usable rate for the requested date."""


@lru_cache(maxsize=1)
def _daily_kzt_rate(day):
    try:
        response = requests.get(CBR_DAILY_URL, params={"date_req": day.strftime("%d/%m/%Y")}, timeout=(2, 3))
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        date = dt.datetime.strptime(root.attrib["Date"], "%d.%m.%Y").date()
        quote = root.find("./Valute[CharCode='KZT']")
        if quote is None or date > day:
            raise ValueError
        nominal = int(quote.findtext("Nominal", "0"))
        value = Decimal(quote.findtext("Value", "").replace(",", "."))
        if nominal <= 0 or not value.is_finite() or value <= 0:
            raise ValueError
        return value / nominal, date.isoformat()
    except (requests.RequestException, ElementTree.ParseError, DecimalException, KeyError, ValueError):
        raise RateUnavailable("Не удалось получить курс тенге Банка России. Попробуйте сохранить заказ позже.") from None


def get_kzt_rate():
    """Return (rubles per tenge, effective date in YYYY-MM-DD)."""
    return _daily_kzt_rate(dt.datetime.now(MOSCOW).date())


def amount_in_currency(rubles, currency, rub_per_kzt=None):
    """Convert a ruble amount to the currency shown to the customer."""
    amount = Decimal(str(rubles))
    if currency == "KZT":
        amount /= Decimal(str(rub_per_kzt))
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
