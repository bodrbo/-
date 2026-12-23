"""SQLite schema for the tuning-center work schedule — day-based roster and
task placement, alongside (not instead of) the excursion schedule's
schema.py. Deliberately separate tables from schedule_day_crew /
tuning_item_assignments — see modules/tuning_schedule/repository.py and
services.py for why."""


def init_schema(conn):
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_day_crew (
            work_date TEXT NOT NULL,
            employee_id INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (work_date, employee_id)
        )
        """
    )
    day_crew_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(tuning_schedule_day_crew)")
    }
    for column in ("shift_start", "shift_end"):
        # Working hours of the person's shift that day (HH:MM). NULL on rows
        # from before shifts had hours: read as the default 09:00-18:00.
        if column not in day_crew_columns:
            conn.execute(f"ALTER TABLE tuning_schedule_day_crew ADD COLUMN {column} TEXT")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            assignment_id INTEGER,
            employee_name TEXT NOT NULL,
            title TEXT NOT NULL,
            rate REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            comment TEXT NOT NULL DEFAULT '',
            entry_id INTEGER,
            created_at TEXT NOT NULL,
            responded_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_task_days (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            work_date TEXT NOT NULL,
            start_time TEXT NOT NULL DEFAULT '09:00',
            planned_hours REAL NOT NULL,
            UNIQUE(task_id, work_date)
        )
        """
    )
    # More people on one task: the task's own employee_name is the first
    # participant, every further one is a row here with their own rate (and
    # their own payout once a task without a work item is done).
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_task_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL,
            employee_name TEXT NOT NULL,
            rate REAL NOT NULL DEFAULT 0,
            entry_id INTEGER,
            UNIQUE(task_id, employee_name)
        )
        """
    )
    member_columns = {row[1] for row in conn.execute("PRAGMA table_info(tuning_schedule_task_members)")}
    if "hours" not in member_columns:
        # this person's own norm-hours for the whole task (NULL = the same as
        # the task's own hours); spread over the task's days in proportion
        conn.execute("ALTER TABLE tuning_schedule_task_members ADD COLUMN hours REAL")
    task_columns = {row[1] for row in conn.execute("PRAGMA table_info(tuning_schedule_tasks)")}
    if "order_id" not in task_columns:
        # A task not tied to a work item may still belong to a project
        # (a tuning order) — it is then shown with that order on its card.
        conn.execute("ALTER TABLE tuning_schedule_tasks ADD COLUMN order_id INTEGER")
    task_day_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(tuning_schedule_task_days)")
    }
    if "start_time" not in task_day_columns:
        conn.execute(
            "ALTER TABLE tuning_schedule_task_days "
            "ADD COLUMN start_time TEXT NOT NULL DEFAULT '09:00'"
        )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tuning_schedule_task_days_date "
        "ON tuning_schedule_task_days(work_date, task_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tuning_schedule_task_days_task "
        "ON tuning_schedule_task_days(task_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tuning_schedule_tasks_assignment "
        "ON tuning_schedule_tasks(assignment_id)"
    )
    # "Входящие": tasks jotted down before anyone is chosen or a day is set.
    # Deliberately NOT tuning_schedule_tasks — those need an employee, a rate
    # and a day, and payroll/calendar/reminders all rely on that. A draft
    # turns into a real task (and is deleted) when it is placed on the calendar.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_backlog (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            comment TEXT NOT NULL DEFAULT '',
            order_id INTEGER,
            employee_name TEXT,
            est_hours REAL,
            sort INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )
    # Breaks and days off: a stretch of a person's day closed to tasks.
    # kind 'break' = a pause the user set, 'dayoff' = the whole shift.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS tuning_schedule_breaks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            work_date TEXT NOT NULL,
            employee_id INTEGER NOT NULL,
            start_time TEXT NOT NULL,
            end_time TEXT NOT NULL,
            kind TEXT NOT NULL DEFAULT 'break',
            created_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_tuning_schedule_breaks_date "
        "ON tuning_schedule_breaks(work_date, employee_id)"
    )

    backlog_columns = {row[1] for row in conn.execute("PRAGMA table_info(tuning_schedule_backlog)")}
    if "status" not in backlog_columns:
        conn.execute("ALTER TABLE tuning_schedule_backlog ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'")

    from .zones import init_schema as init_zones_schema
    init_zones_schema(conn)

    conn.execute("""CREATE TABLE IF NOT EXISTS tuning_column_preferences (
        owner_type TEXT NOT NULL, owner_id INTEGER NOT NULL, employee_ids TEXT NOT NULL,
        PRIMARY KEY(owner_type, owner_id))""")

    from .personal import init_schema as init_personal_schema
    init_personal_schema(conn)

    from .work_allocations import init_schema as init_work_allocations
    init_work_allocations(conn)
