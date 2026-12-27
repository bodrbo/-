"""Role preferences and transactional Telegram outbox for new business records."""
import html

from modules.settings import repository

ALERTS = (
    ("dealer", "Новые заказы в дилерском центре"),
    ("tuning", "Новые заказы в тюнинг-центре"),
    ("excursions", "Новые записи по экскурсиям"),
)


def setting_key(kind):
    return "telegram.administrator." + kind


def init_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS order_notification_outbox (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        event TEXT NOT NULL, entity_key TEXT NOT NULL, chat_id TEXT NOT NULL,
        message TEXT NOT NULL, claimed INTEGER NOT NULL DEFAULT 0,
        UNIQUE(event, entity_key, chat_id)
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS order_notification_seen (
        event TEXT NOT NULL, entity_key TEXT NOT NULL,
        PRIMARY KEY(event, entity_key)
    )""")
    db.execute("""INSERT OR IGNORE INTO order_notification_seen
        SELECT 'excursions', CAST(schedule_item_id AS TEXT) || ':' || client_id
        FROM schedule_participants""")
    # Resolve each employee's current role and linked Telegram account at creation.
    recipients = """SELECT eta.chat_id FROM employee_telegram_accounts eta
        JOIN employees e ON e.id = eta.employee_id
        JOIN employee_positions ep ON ep.employee_id = e.id
        WHERE e.deleted_at IS NULL AND ep.position = 'Администратор'
        UNION SELECT a.telegram_chat_id FROM admin_accounts a
        LEFT JOIN employees e ON e.id = a.employee_id
        WHERE a.employee_id IS NULL OR (e.deleted_at IS NULL AND EXISTS
          (SELECT 1 FROM employee_positions ep WHERE ep.employee_id=e.id
           AND ep.position='Администратор'))"""
    definitions = (
        ("dealer", "dealer_orders", "CAST(NEW.id AS TEXT)",
         "'Новый заказ в дилерском центре №' || NEW.id", "1"),
        ("tuning", "tuning_orders", "CAST(NEW.id AS TEXT)",
         "'Новый заказ в тюнинг-центре №' || NEW.id", "1"),
        ("excursions", "schedule_participants",
         "CAST(NEW.schedule_item_id AS TEXT) || ':' || NEW.client_id",
         "'Новая запись по экскурсии: ' || NEW.client_name || ' · ' || "
         "COALESCE((SELECT service_name || ' · ' || starts_at FROM schedule_items "
         "WHERE id=NEW.schedule_item_id), '')",
         "EXISTS (SELECT 1 FROM schedule_items WHERE id=NEW.schedule_item_id "
         "AND deleted_at IS NULL AND status != 'cancelled')"),
    )
    for event, table, key, message, condition in definitions:
        remember = ""
        if event == "excursions":
            condition += (" AND NOT EXISTS (SELECT 1 FROM order_notification_seen "
                          "WHERE event='excursions' AND entity_key=" + key + ")")
            remember = ("INSERT OR IGNORE INTO order_notification_seen VALUES "
                        "('excursions', " + key + ");")
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS notify_new_{event}
            AFTER INSERT ON {table}
            BEGIN
              INSERT OR IGNORE INTO order_notification_outbox
                (event, entity_key, chat_id, message)
              SELECT '{event}', {key}, chat_id, {message}
              FROM ({recipients}) WHERE TRIM(COALESCE(chat_id, '')) != ''
              AND ({condition}) AND EXISTS (SELECT 1 FROM system_settings
                WHERE key='{setting_key(event)}' AND value='1');
              {remember}
            END""")


def send_pending(db, sender):
    """Claim committed rows before sending, so parallel requests do not duplicate them."""
    if db.in_transaction:
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        rows = db.execute(
            "SELECT * FROM order_notification_outbox WHERE claimed=0 ORDER BY id LIMIT 50"
        ).fetchall()
        for row in rows:
            db.execute("UPDATE order_notification_outbox SET claimed=1 WHERE id=?", (row["id"],))
        db.commit()
    except Exception:
        db.rollback()
        raise
    for row in rows:
        if repository.get_value(db, setting_key(row["event"])) == "1":
            sender(html.escape(row["message"]), chat_id=row["chat_id"])
