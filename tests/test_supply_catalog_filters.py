import html
import re
import unittest
from urllib.parse import parse_qs, urlsplit

from flask import template_rendered

from support import application_module


class SupplyCatalogFilterTests(unittest.TestCase):
    def setUp(self):
        application_module.init_db()
        application_module.app.config.update(TESTING=True)
        self.client = application_module.app.test_client()
        with self.client.session_transaction() as session:
            session["admin_id"] = 1
            session["admin_name"] = "Администратор"
        with application_module.app.app_context():
            db = application_module.get_db()
            self.parent_id = db.execute(
                "INSERT INTO supply_categories (name, created_at) VALUES ('Тест фильтров', '2026-12-18')"
            ).lastrowid
            self.child_id = db.execute(
                "INSERT INTO supply_categories (name, parent_id, created_at) VALUES ('Подкатегория фильтров', ?, '2026-12-18')",
                (self.parent_id,),
            ).lastrowid
            self.product_ids = []
            for index in range(60):
                self._product(db, "Товар фильтров {:02d}".format(index), index * 10)
            self._product(db, "Дробная цена", 200.5)
            self._product(db, "УПАКОВКА тестовая", 200)
            self._product(db, "Товар без категории", 200, category_id=None)
            db.commit()

    def _product(self, db, name, price, **kwargs):
        product_id = db.execute(
            "INSERT INTO supply_products (name, sku, cost_price, sale_price, cost_unit, category_id, created_at) "
            "VALUES (?, ?, 9999, ?, 'piece', ?, '2026-12-18')",
            (name, "FILTERS-{}".format(len(self.product_ids)), price, kwargs.get("category_id", self.child_id)),
        ).lastrowid
        self.product_ids.append(product_id)

    def tearDown(self):
        with application_module.app.app_context():
            db = application_module.get_db()
            db.executemany("DELETE FROM supply_products WHERE id = ?", [(pid,) for pid in self.product_ids])
            db.executemany("DELETE FROM supply_categories WHERE id = ?", [(self.child_id,), (self.parent_id,)])
            db.commit()

    def _catalog(self, **args):
        contexts = []

        def capture(sender, template, context, **extra):
            if template.name == "supply_catalog.html":
                contexts.append(context)

        with template_rendered.connected_to(capture, application_module.app):
            response = self.client.get("/supply/catalog", query_string=dict(q="FILTERS-", **args))
        self.assertEqual(response.status_code, 200)
        return contexts[-1], response.get_data(as_text=True)

    def test_filter_panel_is_collapsed_and_packages_unchecked(self):
        context, body = self._catalog()
        details = re.search(r'<details[^>]*id="supply-catalog-filters"[^>]*>', body).group()
        self.assertNotIn(" open", details)
        self.assertFalse(context["show_packages"])
        self.assertIn('name="category_id"', body)
        self.assertIn('name="price_min"', body)
        self.assertIn('name="price_max"', body)
        self.assertIn('name="sort"', body)

    def test_inclusive_sale_price_range_and_nested_category(self):
        context, _ = self._catalog(category_id=self.parent_id, price_min="200", price_max="200,50")
        self.assertEqual(context["catalog_total"], 2)
        self.assertEqual(sorted(p["sale_price"] for p in context["products"]), [200, 200.5])
        context, _ = self._catalog(category_id=self.parent_id, price_min="200", price_max="200,50", show_packages="1")
        self.assertEqual(context["catalog_total"], 3)

    def test_one_sided_range_and_zero(self):
        for args, expected in (({"price_max": "0"}, [0]), ({"price_min": "590"}, [590])):
            with self.subTest(args=args):
                context, _ = self._catalog(**args)
                self.assertEqual([p["sale_price"] for p in context["products"]], expected)

    def test_price_sorting_and_filters_survive_pagination(self):
        for sort in ("price_asc", "price_desc"):
            with self.subTest(sort=sort):
                args = dict(category_id=str(self.parent_id), price_min="0", price_max="1 000,00", sort=sort, show_packages="1")
                first, body = self._catalog(**args)
                links = [html.unescape(href) for href in re.findall(r'href="([^"]+)"', body)]
                second_link = next(href for href in links if parse_qs(urlsplit(href).query).get("page") == ["2"])
                query = {key: values[0] for key, values in parse_qs(urlsplit(second_link).query).items()}
                self.assertEqual(query, dict(args, q="FILTERS-", page="2"))
                query.pop("q")
                second, _ = self._catalog(**query)
                products = first["products"] + second["products"]
                self.assertEqual(len(products), 62)
                expected = sorted(products, key=lambda p: (p["sale_price"] if sort == "price_asc" else -p["sale_price"], -p["id"]))
                self.assertEqual([p["id"] for p in products], [p["id"] for p in expected])

    def test_invalid_prices_show_error_and_keep_entered_values(self):
        for args in ({"price_min": "-1"}, {"price_max": "нет"}, {"price_min": "nan"}, {"price_max": "inf"}, {"price_min": "300", "price_max": "100"}):
            with self.subTest(args=args):
                context, body = self._catalog(**args)
                self.assertTrue(context["price_filter_error"])
                self.assertEqual(context["catalog_total"], 0)
                self.assertRegex(body, r'<details[^>]*id="supply-catalog-filters" open>')
                for key, value in args.items():
                    self.assertEqual(context[key], value)

    def test_unknown_sort_uses_default_order(self):
        context, _ = self._catalog(sort="price; DROP TABLE supply_products")
        self.assertEqual(context["price_sort"], "")
        ids = [p["id"] for p in context["products"]]
        self.assertEqual(ids, sorted(ids, reverse=True))


if __name__ == "__main__":
    unittest.main()
