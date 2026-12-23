import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

from modules import currency_rates

import test_tuning_order_reorder as fixture_module


class TuningOrderCurrencyTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixture_module.TuningOrderReorderTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = self.fixture.client
        self.url = f"/tuning/{self.fixture.order_id}/edit-fields"
        currency_rates._daily_kzt_rate.cache_clear()
        self.addCleanup(currency_rates._daily_kzt_rate.cache_clear)
        patcher = patch.object(currency_rates.requests, "get", return_value=Mock(content=(
            b'<ValCurs Date="22.12.2026"><Valute><CharCode>KZT</CharCode>'
            b'<Nominal>100</Nominal><Value>18,432</Value></Valute></ValCurs>'
        )))
        self.get_rate = patcher.start()
        self.addCleanup(patcher.stop)

    def submit(self, currency, cost=150):
        work = self.fixture.works()[0]
        form = self.fixture.form([(work["work_name"], cost, work["id"])])
        form["currency"] = currency
        return self.client.post(self.url, data=form)

    def test_select_tenge_and_preserve_the_rate_on_an_ordinary_edit(self):
        self.assertEqual(self.fixture.order()["currency"], "RUB")
        self.assertEqual(self.submit("KZT").status_code, 302)
        currency_rates._daily_kzt_rate.cache_clear()
        self.get_rate.side_effect = currency_rates.requests.ConnectionError
        self.assertEqual(self.submit("KZT", cost=250).status_code, 302)
        order = self.fixture.order()
        self.assertEqual(order["currency"], "KZT")
        self.assertEqual(order["rub_per_kzt"], "0.18432")
        self.assertEqual(order["exchange_rate_date"], "2026-12-22")
        self.assertEqual(order["total"], 500)
        self.get_rate.assert_called_once()
        self.assertEqual(currency_rates.amount_in_currency(order["total"], order["currency"], order["rub_per_kzt"]), Decimal("2712.67"))

    def test_unavailable_rate_leaves_the_order_unchanged(self):
        before = self.fixture.order()
        currency_rates._daily_kzt_rate.cache_clear()
        self.get_rate.side_effect = currency_rates.requests.ConnectionError
        response = self.submit("KZT")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Не удалось получить курс тенге", response.get_data(as_text=True))
        self.assertEqual(before, self.fixture.order())
