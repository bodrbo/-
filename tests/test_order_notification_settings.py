import sqlite3
import unittest
from unittest.mock import Mock

from modules.notifications.order_alerts import init_schema, send_pending, setting_key
from modules.settings.schema import init_schema as init_settings
from modules.settings.repository import set_value


class OrderNotificationTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            CREATE TABLE employees(id INTEGER, deleted_at TEXT);
            CREATE TABLE employee_positions(employee_id INTEGER, position TEXT);
            CREATE TABLE employee_telegram_accounts(employee_id INTEGER, chat_id TEXT);
            CREATE TABLE admin_accounts(employee_id INTEGER, telegram_chat_id TEXT);
            CREATE TABLE dealer_orders(id INTEGER PRIMARY KEY);
            CREATE TABLE tuning_orders(id INTEGER PRIMARY KEY);
            CREATE TABLE schedule_items(id INTEGER, service_name TEXT, starts_at TEXT,
                deleted_at TEXT, status TEXT);
            CREATE TABLE schedule_participants(id INTEGER PRIMARY KEY,
                schedule_item_id INTEGER, client_id INTEGER, client_name TEXT);
            INSERT INTO employees VALUES (1, NULL), (2, NULL), (3, '2026-01-01');
            INSERT INTO employee_positions VALUES
                (1, 'Администратор'), (2, 'Капитан'), (3, 'Администратор');
            INSERT INTO employee_telegram_accounts VALUES (1, '100'), (2, '200'), (3, '300');
            INSERT INTO admin_accounts VALUES (1, '100'), (NULL, '400');
            INSERT INTO schedule_items VALUES (1, 'Тур', '2027-01-01 12:00', NULL, 'scheduled');
        """)
        init_settings(self.db)
        init_schema(self.db)
        self.db.commit()
        self.sender = Mock(return_value="sent")

    def tearDown(self):
        self.db.close()

    def enable(self, kind, value="1"):
        set_value(self.db, setting_key(kind), value, "2026-12-23")
        self.db.commit()

    def flush(self):
        self.db.commit()
        send_pending(self.db, self.sender)

    def test_disabled_default_and_independent_preferences(self):
        self.db.execute("INSERT INTO dealer_orders VALUES (1)")
        self.flush()
        self.sender.assert_not_called()
        self.enable("tuning")
        self.db.execute("INSERT INTO dealer_orders VALUES (2)")
        self.db.execute("INSERT INTO tuning_orders VALUES (1)")
        self.flush()
        self.assertEqual(self.sender.call_count, 2)
        self.assertEqual({call.kwargs['chat_id'] for call in self.sender.call_args_list}, {'100', '400'})

    def test_committed_new_orders_only_and_no_duplicate_dispatch(self):
        self.enable("dealer")
        self.db.execute("INSERT INTO dealer_orders VALUES (1)")
        send_pending(self.db, self.sender)
        self.sender.assert_not_called()
        self.db.rollback()
        self.flush()
        self.sender.assert_not_called()
        self.db.execute("INSERT INTO dealer_orders VALUES (2)")
        self.flush()
        self.db.execute("UPDATE dealer_orders SET id=id WHERE id=2")
        self.flush()
        self.assertEqual(self.sender.call_count, 2)

    def test_excursion_reinsert_and_existing_bookings_are_not_new(self):
        self.db.execute("INSERT INTO schedule_participants VALUES (1, 1, 1, 'Анна')")
        self.flush()
        self.enable("excursions")
        self.db.execute("DELETE FROM schedule_participants")
        self.db.execute("INSERT INTO schedule_participants VALUES (2, 1, 1, 'Анна')")
        self.flush()
        self.sender.assert_not_called()
        self.db.execute("INSERT INTO schedule_participants VALUES (3, 1, 2, '<Иван>')")
        self.flush()
        self.assertEqual(self.sender.call_count, 2)
        self.assertIn('&lt;Иван&gt;', self.sender.call_args.args[0])

    def test_disable_blocks_already_queued_messages(self):
        self.enable("tuning")
        self.db.execute("INSERT INTO tuning_orders VALUES (1)")
        self.db.commit()
        self.enable("tuning", "0")
        self.flush()
        self.sender.assert_not_called()

    def test_existing_bookings_are_baselined_during_migration(self):
        self.db.execute("DROP TRIGGER notify_new_excursions")
        self.db.execute("INSERT INTO schedule_participants VALUES (1, 1, 1, 'Анна')")
        init_schema(self.db)
        self.db.commit()
        self.enable("excursions")
        self.db.execute("DELETE FROM schedule_participants")
        self.db.execute("INSERT INTO schedule_participants VALUES (2, 1, 1, 'Анна')")
        self.flush()
        self.sender.assert_not_called()
