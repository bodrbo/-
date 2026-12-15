import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from flask import template_rendered
from support import application_module as application
from modules.analytics.summary import ledger, aggregate, DIRECTIONS


class SummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        path = self.temp.name + '/summary.db'
        application.init_db(db_path=path, include_bootstrap_data=False)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.client = application.app.test_client()
        self.patch = patch.object(application, 'get_db', return_value=self.db)
        self.patch.start()
        self.admin_patch = patch.object(application, '_active_admin_account', return_value={'id': 1, 'admin_name': 'Тест', 'employee_id': None})
        self.admin_patch.start()
        self.db.execute("INSERT INTO projects(id,name,created_at) VALUES (10,'Тестовый проект','2026-01-01')")

    def tearDown(self):
        self.admin_patch.stop()
        self.patch.stop()
        self.db.close()
        self.temp.cleanup()

    def bank(self, id, amount, direction='in', project=None, date='2026-12-01', category='Аренда'):
        self.db.execute("INSERT INTO bank_transactions(id,operation_id,operation_date,amount,direction,project_id,category,created_at,account_number) VALUES (?,?,?,?,?,?,?,?,'test')",
                        (id, 'summary-'+str(id), date, amount, direction, project, category, date))

    def report(self, selected=None):
        selected = set(DIRECTIONS) if selected is None else selected
        records = ledger(self.db, '2026-12-01', '2027-01-01', selected)
        return records, aggregate(records, selected)

    def test_splits_replace_parent_and_filter_each_part(self):
        self.bank(1, 1000, 'out')
        self.db.execute("INSERT INTO transaction_splits(transaction_id,project_id,amount,created_at) VALUES (1,10,600,'2026-12-01')")
        self.db.execute("INSERT INTO transaction_splits(transaction_id,project_id,amount,created_at) VALUES (1,11,400,'2026-12-01')")
        self.bank(2, 300, 'out')
        records, totals = self.report()
        self.assertEqual(len(records), 3)
        self.assertEqual(totals['expense'], 1300)
        self.assertEqual(self.report({'tuning'})[1]['expense'], 1000)
        self.assertEqual(self.report({'shared'})[1]['expense'], 300)
        self.assertEqual(self.report(set())[1]['expense'], 0)

    def test_period_boundaries_and_category_reconciliation(self):
        self.bank(1, 1000)
        self.bank(2, 100, 'out', date='2026-12-31T23:59:59Z')
        self.bank(3, 9000, date='2027-01-01')
        self.bank(4, 8000, date='2026-11-30')
        records, totals = self.report()
        self.assertEqual(totals['income'], 1000)
        self.assertEqual(totals['profit'], 900)
        self.assertEqual(sum(c['amount'] for c in totals['categories']), totals['expense'])
        self.assertAlmostEqual(sum(c['share'] for c in totals['categories']), 100)
        self.assertEqual(sum(r['amount'] for r in records if r['kind']=='income'), totals['income'])

    def test_trip_payroll_not_doubled_and_investor_share_not_operating_cost(self):
        self.db.execute("INSERT INTO entries(id,employee,work_type,rate,quantity,amount,work_date,created_at) VALUES(1,'Капитан','Рейс',300,1,300,'2026-12-02','2026-12-02')")
        self.db.execute("""INSERT INTO trips(id,boat,trip_date,work_type,entry_id,revenue,sale_channel,commission_pct,
            commission_amount,labor_cost,fuel_cost,mooring_cost,extra_total,remainder,investor_payout,my_share,created_at)
            VALUES(1,'Катер','2026-12-02','Прогулка',1,2000,'direct',0,100,300,200,50,80,1270,500,770,'2026-12-02')""")
        self.db.execute("INSERT INTO trip_labor(trip_id,entry_id) VALUES(1,1)")
        self.db.execute("INSERT INTO trip_expenses(trip_id,description,amount) VALUES(1,'Аренда',80)")
        records, totals = self.report()
        self.assertEqual(totals['income'], 2000)
        self.assertEqual(totals['expense'], 730)
        self.assertEqual(totals['profit'], 1270)
        self.assertEqual(sum(r['amount'] for r in records if r['category']=='Зарплата'), 300)

    def test_dealer_income_and_recorded_cost(self):
        self.db.execute("""INSERT INTO dealer_orders(id,client_name,order_date,created_at,updated_at) VALUES(1,'Покупатель','2026-12-03','2026-12-03','2026-12-03')""")
        self.db.execute("INSERT INTO dealer_payments(order_id,amount,paid_at,created_at) VALUES(1,5000,'2026-12-03','2026-12-03')")
        self.db.execute("INSERT INTO supply_writeoffs(product_id,warehouse_id,quantity,reason,created_at,amount,dealer_order_id) VALUES(1,1,1,'Продажа','2026-12-03',3000,1)")
        records, totals = self.report({'dealer'})
        self.assertEqual(totals['profit'], 2000)
        self.assertEqual(totals['categories'][0]['label'], 'Себестоимость товаров')
        self.assertTrue(all(r['href']=='/dealer/orders/1' for r in records))

    def test_route_detail_pagination_preserves_selection(self):
        for id in range(1, 56):
            self.bank(id, 10, project=10)
        self.bank(56, 999)
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(capture, application.app):
            response = self.client.get('/analytics/summary?year=2026&month=12&filtered=1&dir=tuning&detail=income&page=2')
        self.assertEqual(response.status_code, 200)
        context = contexts[-1]
        self.assertEqual(context['totals']['income'], 550)
        self.assertEqual(context['detail_total'], 550)
        self.assertEqual(len(context['detail_rows']), 5)
        self.assertEqual(context['detail_count'], 55)
        html = response.get_data(as_text=True)
        self.assertIn('dir=tuning', html)
        self.assertIn('2 из 2', html)

    def test_year_all_months_empty_selection_and_bad_period(self):
        self.bank(1, 100, date='2026-01-01')
        self.bank(2, 200, date='2026-12-31')
        response = self.client.get('/analytics/summary?year=2026&month=all&detail=income')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Записей: 2', response.get_data(as_text=True))
        response = self.client.get('/analytics/summary?year=2026&month=12&filtered=1')
        self.assertIn('Выберите хотя бы одно', response.get_data(as_text=True))
        for query in ('year=no', 'year=9999', 'month=0', 'month=13', 'detail=invalid'):
            self.assertEqual(self.client.get('/analytics/summary?'+query).status_code, 400)

    def test_demo_cannot_select_disabled_directions(self):
        self.bank(1, 200, project=10)
        with self.client.session_transaction() as session:
            session['demo_tenant_id'] = 1
            session['demo_tenant_modules'] = 'analytics,excursions'
        response = self.client.get('/analytics/summary?year=2026&month=12&filtered=1&dir=tuning&detail=income')
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('Тестовый проект', response.get_data(as_text=True))
        with self.client.session_transaction() as session:
            session['demo_tenant_modules'] = 'excursions'
        self.assertEqual(self.client.get('/analytics/summary').status_code, 404)

    def test_tuning_payments_payroll_and_non_rejected_contractors(self):
        self.db.execute("UPDATE projects SET tuning_order_id=7 WHERE id=10")
        self.db.execute("INSERT INTO tuning_payments(order_id,project_id,amount,paid_at,created_at) VALUES(7,10,1200,'2026-12-05','2026-12-05')")
        self.db.execute("INSERT INTO tuning_order_items(id,order_id,work_name,cost_price,multiplier,price) VALUES(1,7,'Установка',0,1,1000)")
        self.db.execute("INSERT INTO tuning_item_assignments(item_id,employee_name,rate,norm_hours,partner_id,assigned_at) VALUES(1,'Подрядчик',100,2,1,'2026-12-05')")
        self.db.execute("INSERT INTO tuning_item_assignments(item_id,employee_name,rate,norm_hours,partner_id,assigned_at,assignment_status) VALUES(1,'Отказ',999,2,1,'2026-12-05','rejected')")
        self.db.execute("INSERT INTO entries(employee,work_type,rate,quantity,amount,work_date,created_at,project_id) VALUES('Мастер','Работа',300,1,300,'2026-12-05','2026-12-05',10)")
        records, totals = self.report({'tuning'})
        self.assertEqual(totals['income'], 1200)
        self.assertEqual(totals['expense'], 500)
        self.assertEqual(totals['profit'], 700)

    def test_city_closed_excursion_not_linked_schedule_duplicate(self):
        for id, linked, closed, deleted in ((1, None, '2026-12-01', None), (2, 55, '2026-12-01', None),
                                            (3, None, None, None), (4, None, '2026-12-01', '2026-12-02')):
            self.db.execute("""INSERT INTO schedule_items(id,kind,boat,service_name,starts_at,ends_at,revenue,
                accounting_trip_id,payroll_closed_at,deleted_at,created_at,updated_at)
                VALUES(?,'individual','','Экскурсия','2026-12-01 10:00','2026-12-01 11:00',1000,?,?,?,'2026-12-01','2026-12-01')""", (id,linked,closed,deleted))
        records, totals = self.report({'excursions'})
        self.assertEqual(totals['income'], 1000)
        self.assertEqual(len(records), 1)

    def test_internal_tuning_bill_does_not_duplicate_company_expenses(self):
        self.test_trip_payroll_not_doubled_and_investor_share_not_operating_cost()
        self.db.execute("UPDATE trips SET tuning_order_id=7, is_expense=1 WHERE id=1")
        self.assertEqual(self.report({'excursions'})[1]['expense'], 0)

    def test_profit_detail_reconciles_income_minus_expenses(self):
        self.bank(1, 1000)
        self.bank(2, 300, 'out')
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(capture, application.app):
            response = self.client.get('/analytics/summary?year=2026&month=12&detail=profit')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(contexts[-1]['detail_total'], contexts[-1]['totals']['profit'])
        self.assertEqual(contexts[-1]['detail_total'], 700)
        self.assertEqual(contexts[-1]['detail_count'], 2)

    def test_range_includes_last_day_and_preserves_filters_in_links(self):
        self.bank(1, 100, project=10, date='2026-11-30T12:00:00Z')
        self.bank(2, 200, project=10, date='2026-12-02T23:59:59Z')
        self.bank(3, 900, project=10, date='2026-12-03')
        self.bank(4, 800, date='2026-12-01')
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(capture, application.app):
            response = self.client.get('/analytics/summary?mode=range&date_from=2026-11-30&date_to=2026-12-02&filtered=1&dir=tuning&detail=income')
        self.assertEqual(response.status_code, 200)
        ctx = contexts[-1]
        self.assertEqual(ctx['totals']['income'], 300)
        self.assertEqual(ctx['detail_total'], 300)
        self.assertEqual(ctx['trends']['income']['series'][0]['amounts'], [100, 0, 200])
        html = response.get_data(as_text=True)
        self.assertIn('Динамика доходов', html)
        self.assertIn('Динамика расходов', html)
        self.assertNotIn('summary-donut', html)
        self.assertIn('date_from=2026-11-30', html)
        self.assertIn('date_to=2026-12-02', html)
        self.assertIn('dir=tuning', html)
        self.assertIn('<details class="panel tuning-orders-filter summary-filters" id="summary-filters">', html)

    def test_month_uses_donuts_and_year_uses_monthly_trends(self):
        self.bank(1, 100, project=10)
        month = self.client.get('/analytics/summary?year=2026&month=12').get_data(as_text=True)
        self.assertIn('summary-donut', month)
        self.assertNotIn('Динамика доходов', month)
        contexts = []
        def capture(sender, template, context, **extra):
            contexts.append(context)
        with template_rendered.connected_to(capture, application.app):
            response = self.client.get('/analytics/summary?year=2026&month=all')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(contexts[-1]['trends']['income']['buckets']), 12)
        self.assertIn('По месяцам', response.get_data(as_text=True))

    def test_range_rejects_reversed_invalid_or_missing_dates(self):
        for query in ('date_from=2026-12-02&date_to=2026-12-01',
                      'date_from=2026-02-30&date_to=2026-12-01',
                      'date_from=2026-12-01', 'date_to=2026-12-01',
                      'date_from=1899-12-01&date_to=2026-12-01'):
            self.assertEqual(self.client.get('/analytics/summary?mode=range&'+query).status_code, 400)

    def test_requires_admin(self):
        self.admin_patch.stop()
        self.assertEqual(self.client.get('/analytics/summary').status_code, 302)
        self.admin_patch.start()


class TimeSeriesTests(unittest.TestCase):
    def test_month_edges_negative_adjustments_and_reconciliation(self):
        from modules.analytics.periods import parse_period, time_series
        import datetime as dt
        from decimal import Decimal
        period = parse_period({'mode': 'range', 'date_from': '2025-12-20', 'date_to': '2026-03-10'}, dt.date(2026, 12, 15))
        records = [dict(date=date, kind=kind, direction=direction, amount=Decimal(amount))
                   for date, kind, direction, amount in (
                       ('2025-12-20', 'income', 'tuning', '100'),
                       ('2026-01-31', 'income', 'tuning', '-20'),
                       ('2026-02-28', 'expense', 'dealer', '30'),
                       ('2026-03-10', 'income', 'dealer', '200'))]
        charts = time_series(records, period['start'], period['end'], {'tuning', 'dealer'})
        totals = aggregate([dict(r, category='Прочее') for r in records], {'tuning', 'dealer'})
        self.assertEqual(charts['income']['caption'], 'По месяцам')
        self.assertEqual(charts['income']['buckets'][0]['date_from'], '2025-12-20')
        self.assertEqual(charts['income']['buckets'][-1]['date_to'], '2026-03-10')
        self.assertEqual(charts['income']['series'][0]['amounts'], [100, -20, 0, 0])
        for kind in ('income', 'expense'):
            self.assertEqual(sum(line['total'] for line in charts[kind]['series']), totals[kind])
            self.assertTrue(all(24 <= point['y'] <= 244 for line in charts[kind]['series'] for point in line['points']))

    def test_leap_day_single_day_empty_selection_and_long_period(self):
        from modules.analytics.periods import parse_period, time_series
        import datetime as dt
        for date_from, date_to, expected, caption in (
                ('2024-02-28', '2024-03-01', 3, 'По дням'),
                ('2026-12-15', '2026-12-15', 1, 'По дням'),
                ('2020-06-05', '2026-12-15', 7, 'По годам')):
            p = parse_period({'mode': 'range', 'date_from': date_from, 'date_to': date_to}, dt.date.today())
            c = time_series([], p['start'], p['end'], set())['income']
            self.assertEqual(len(c['buckets']), expected)
            self.assertEqual(c['caption'], caption)
            self.assertFalse(c['has_data'])
            self.assertEqual(c['series'], [])
