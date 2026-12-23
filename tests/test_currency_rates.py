import datetime as dt
import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

from modules import currency_rates


class CurrencyRatesTests(unittest.TestCase):
    def setUp(self):
        currency_rates._daily_kzt_rate.cache_clear()
        self.addCleanup(currency_rates._daily_kzt_rate.cache_clear)

    def test_cbr_rate_respects_nominal_and_caches_by_requested_date(self):
        response = Mock(content=(
            b'<ValCurs Date="22.12.2026">'
            b'<Valute><CharCode>KZT</CharCode><Nominal>100</Nominal><Value>17,9714</Value></Valute>'
            b'</ValCurs>'
        ))
        day = dt.date(2026, 12, 22)
        with patch.object(currency_rates.requests, "get", return_value=response) as get:
            self.assertEqual(currency_rates._daily_kzt_rate(day), (Decimal("0.179714"), "2026-12-22"))
            currency_rates._daily_kzt_rate(day)
        get.assert_called_once_with(currency_rates.CBR_DAILY_URL, params={"date_req": "22/12/2026"}, timeout=(2, 3))

    def test_missing_kzt_and_nonfinite_quotes_are_unavailable(self):
        for data in (
            b'<ValCurs Date="22.12.2026"/>',
            b'<ValCurs Date="22.12.2026"><Valute><CharCode>KZT</CharCode><Nominal>100</Nominal>'
            b'<Value>NaN</Value></Valute></ValCurs>',
        ):
            with self.subTest(data=data), patch.object(currency_rates.requests, "get", return_value=Mock(content=data)):
                with self.assertRaises(currency_rates.RateUnavailable):
                    currency_rates._daily_kzt_rate(dt.date(2026, 12, 22))

    def test_conversion_keeps_cents_and_rounds_half_up(self):
        self.assertEqual(currency_rates.amount_in_currency("1.005", "KZT", "1"), Decimal("1.01"))
        self.assertEqual(currency_rates.amount_in_currency("17.9714", "KZT", "0.179714"), Decimal("100.00"))
