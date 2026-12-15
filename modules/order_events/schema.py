"""SQLite schema of the order events."""


def init_schema(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS order_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_kind TEXT NOT NULL,
            order_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            text TEXT NOT NULL DEFAULT '',
            event_date TEXT NOT NULL,
            event_time TEXT NOT NULL DEFAULT '',
            duration_minutes INTEGER,
            host_employee TEXT NOT NULL DEFAULT '',
            schedule_task_id INTEGER,
            author_admin_id INTEGER,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_order_events_order ON order_events (order_kind, order_id)"
    )
    # Tasks made from an event ("Создать задачу" under it): a tuning-schedule
    # task of someone, usually with a Telegram reminder. One event can have
    # several.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS order_event_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id INTEGER NOT NULL,
            schedule_task_id INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_order_event_tasks_event ON order_event_tasks (event_id)"
    )

    conn.execute("""CREATE TABLE IF NOT EXISTS tuning_note_events (
        note_id INTEGER PRIMARY KEY, event_id INTEGER NOT NULL UNIQUE
    )""")


def migrate_tuning_notes(conn, order_id=None):
    """Idempotent backfill. Caller owns the transaction; legacy reminder IDs stay valid."""
    where = ' AND n.order_id=?' if order_id is not None else ''
    params = (order_id,) if order_id is not None else ()
    conn.execute('UPDATE tuning_order_notes SET text=text WHERE id IN (SELECT n.id FROM tuning_order_notes n LEFT JOIN tuning_note_events m ON m.note_id=n.id WHERE m.note_id IS NULL'+where+')', params)
    rows = conn.execute('SELECT n.id,n.order_id,n.text,n.created_at,n.author_admin_id FROM tuning_order_notes n LEFT JOIN tuning_note_events m ON m.note_id=n.id WHERE m.note_id IS NULL'+where,params).fetchall()
    for note in rows:
        event_id = conn.execute("INSERT INTO order_events (order_kind,order_id,kind,text,event_date,event_time,author_admin_id,created_at) VALUES ('tuning',?,'note',?,?,?,?,?)", (note[1],note[2],note[3][:10],note[3][11:16],note[4],note[3])).lastrowid
        conn.execute('INSERT INTO tuning_note_events (note_id,event_id) VALUES (?,?)', (note[0],event_id))
