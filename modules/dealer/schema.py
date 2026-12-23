"""SQLite schema of the dealer center."""

import json

from .cities import init_cities


def init_schema(conn):
    init_cities(conn)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id INTEGER,
            client_name TEXT NOT NULL,
            phone TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new_request',
            order_date TEXT NOT NULL,
            deadline_date TEXT,
            discount_type TEXT NOT NULL DEFAULT 'percent',
            discount_value REAL NOT NULL DEFAULT 0,
            subtotal REAL NOT NULL DEFAULT 0,
            total REAL NOT NULL DEFAULT 0,
            comment TEXT NOT NULL DEFAULT '',
            order_type TEXT NOT NULL DEFAULT 'equipment',
            completed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_order_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            profile_id INTEGER,
            name TEXT NOT NULL,
            serial_number TEXT NOT NULL DEFAULT '',
            quantity INTEGER NOT NULL DEFAULT 1,
            price REAL NOT NULL DEFAULT 0,
            position INTEGER NOT NULL DEFAULT 0,
            product_id INTEGER,
            unit TEXT NOT NULL DEFAULT 'piece'
        )
        """
    )
    # Databases created before the "Морские товары" subsection: orders there
    # were all boats and motors; a goods line names a warehouse product
    # (product_id, NULL = typed by hand) and its unit.
    order_cols = {row[1] for row in conn.execute("PRAGMA table_info(dealer_orders)").fetchall()}
    if "order_type" not in order_cols:
        conn.execute("ALTER TABLE dealer_orders ADD COLUMN order_type TEXT NOT NULL DEFAULT 'equipment'")
    if "ship_warehouse_id" not in order_cols:
        # The warehouse a goods order was shipped from (NULL = not shipped).
        conn.execute("ALTER TABLE dealer_orders ADD COLUMN ship_warehouse_id INTEGER")
    for column, definition in (
        ("currency", "TEXT NOT NULL DEFAULT 'RUB'"),
        ("rub_per_kzt", "TEXT"),
        ("exchange_rate_date", "TEXT"),
    ):
        if column not in order_cols:
            conn.execute(f"ALTER TABLE dealer_orders ADD COLUMN {column} {definition}")
    # Goods orders got their own statuses; the few made before that move to
    # the nearest new one (idempotent: nothing is left to move the next time).
    from .constants import GOODS_LEGACY_STATUSES
    for old, new in GOODS_LEGACY_STATUSES.items():
        conn.execute(
            "UPDATE dealer_orders SET status = ? WHERE order_type = 'goods' AND status = ?", (new, old)
        )
    item_cols = {row[1] for row in conn.execute("PRAGMA table_info(dealer_order_items)").fetchall()}
    if "product_id" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN product_id INTEGER")
    if "unit" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN unit TEXT NOT NULL DEFAULT 'piece'")
    if "options_json" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN options_json TEXT NOT NULL DEFAULT '[]'")
    if "cost_price" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN cost_price REAL NOT NULL DEFAULT 0")
    if "multiplier" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN multiplier REAL NOT NULL DEFAULT 1")
    if "delivery_city_id" not in item_cols:
        conn.execute("ALTER TABLE dealer_order_items ADD COLUMN delivery_city_id TEXT REFERENCES dealer_delivery_cities(kladr_id)")
    for column, definition in (
        ("list_price", "REAL"),
        ("discount_type", "TEXT NOT NULL DEFAULT 'percent'"),
        ("discount_value", "REAL NOT NULL DEFAULT 0"),
    ):
        if column not in item_cols:
            conn.execute(f"ALTER TABLE dealer_order_items ADD COLUMN {column} {definition}")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dealer_boat_options (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_id INTEGER,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            price REAL NOT NULL,
            photo_filename TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    option_cols = {row[1] for row in conn.execute("PRAGMA table_info(dealer_boat_options)").fetchall()}
    if "profile_ids_json" not in option_cols:
        conn.execute("ALTER TABLE dealer_boat_options ADD COLUMN profile_ids_json TEXT")
    # NULL denotes a legacy row; [] explicitly means compatible with every boat.
    for row in conn.execute("SELECT id, profile_id FROM dealer_boat_options WHERE profile_ids_json IS NULL").fetchall():
        conn.execute("UPDATE dealer_boat_options SET profile_ids_json = ? WHERE id = ?",
                     (json.dumps([row[1]] if row[1] is not None else []), row[0]))
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dealer_order_items_order ON dealer_order_items (order_id)"
    )
    # Keep the request ID even if the order or visit is deleted. A delayed
    # retry must never recreate an appointment that staff removed.
    visit_columns = {row[1] for row in conn.execute("PRAGMA table_info(dealer_visit_requests)")}
    if "starts_at" in visit_columns:
        # Preserve any local requests made while testing the earlier slot API.
        conn.execute("SAVEPOINT dealer_visit_dates")
        conn.execute("ALTER TABLE dealer_visit_requests RENAME TO dealer_visit_slot_requests")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dealer_visit_requests (
            request_id TEXT PRIMARY KEY NOT NULL,
            request_hash TEXT NOT NULL,
            order_id INTEGER NOT NULL,
            event_id INTEGER NOT NULL,
            visit_date TEXT NOT NULL
        )
    """)
    if "starts_at" in visit_columns:
        conn.execute("""
            INSERT INTO dealer_visit_requests (request_id, request_hash, order_id, event_id, visit_date)
            SELECT request_id, request_hash, order_id, event_id, SUBSTR(starts_at, 1, 10)
            FROM dealer_visit_slot_requests
        """)
        conn.execute("DROP TABLE dealer_visit_slot_requests")
        conn.execute("RELEASE dealer_visit_dates")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dealer_lead_requests (
            request_id TEXT PRIMARY KEY NOT NULL,
            request_hash TEXT NOT NULL,
            order_id INTEGER NOT NULL UNIQUE,
            event_id INTEGER NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dealer_request_photos (
            order_id INTEGER PRIMARY KEY REFERENCES dealer_orders(id) ON DELETE CASCADE,
            original_name TEXT NOT NULL,
            mime_type TEXT NOT NULL,
            contents BLOB NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dealer_supply_contracts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES dealer_orders(id) ON DELETE CASCADE,
            fields_json TEXT NOT NULL,
            pdf BLOB NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dealer_supply_contract_order ON dealer_supply_contracts (order_id, id)"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            amount REAL NOT NULL,
            paid_at TEXT NOT NULL,
            payment_type TEXT,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dealer_payments_order ON dealer_payments (order_id)"
    )
    # Fiscal receipts of the payments (ModulKassa), as in the tuning center.
    payment_cols = {row[1] for row in conn.execute("PRAGMA table_info(dealer_payments)").fetchall()}
    if "is_correction" not in payment_cols:
        # 1 = the money was taken earlier (on paid_at) without a receipt, so
        # its receipt is a correction receipt dated that day.
        conn.execute("ALTER TABLE dealer_payments ADD COLUMN is_correction INTEGER NOT NULL DEFAULT 0")
    if "no_receipt" not in payment_cols:
        # 1 = recorded without punching a receipt. The payments that exist
        # when the column appears were all recorded that way.
        conn.execute("ALTER TABLE dealer_payments ADD COLUMN no_receipt INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE dealer_payments SET no_receipt = 1")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_modulkassa_receipts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id INTEGER NOT NULL,
            doc_id TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'queued',
            fiscal_info_json TEXT,
            failure_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_dealer_modulkassa_receipts_payment "
        "ON dealer_modulkassa_receipts (payment_id)"
    )
    # Selling price of a catalog position (the catalog itself has none).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_prices (
            profile_id INTEGER PRIMARY KEY,
            price REAL NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    # Positions the price list shows on top of those that stand in orders:
    # the ones added to it by hand (the price itself is in dealer_prices).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS dealer_price_list (
            profile_id INTEGER PRIMARY KEY,
            added_at TEXT NOT NULL
        )
        """
    )
