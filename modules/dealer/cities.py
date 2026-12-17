"""Local delivery directory. The bundled CSV and its attribution travel together."""

import csv
from pathlib import Path


def init_cities(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS dealer_delivery_cities (
            kladr_id TEXT PRIMARY KEY NOT NULL,
            city TEXT NOT NULL,
            region TEXT NOT NULL,
            destination TEXT NOT NULL,
            UNIQUE(city, region)
        )
    """)
    current = {row[0]: tuple(row[1:]) for row in db.execute(
        "SELECT kladr_id, city, region, destination FROM dealer_delivery_cities"
    )}
    # The host can run SQLite < 3.24. Keep inserts and updates separate;
    # REPLACE would delete rows already referenced by delivery items.
    additions, updates = [], []
    with Path(__file__).with_name("delivery_cities.csv").open(encoding="utf-8", newline="") as stream:
        rows = csv.reader(stream)
        next(rows)
        for key, city, region, destination in rows:
            if key not in current:
                additions.append((key, city, region, destination))
            elif current[key] != (city, region, destination):
                updates.append((city, region, destination, key))
    if updates:
        db.executemany("""
            UPDATE dealer_delivery_cities SET city=?, region=?, destination=? WHERE kladr_id=?
        """, updates)
    if additions:
        db.executemany("""
            INSERT OR IGNORE INTO dealer_delivery_cities (kladr_id, city, region, destination)
            VALUES (?, ?, ?, ?)
        """, additions)


def delivery_name(row):
    region = "" if row["city"] == row["region"] else f", {row['region']}"
    return f"Доставка в {row['destination']}{region}"


def choices(db):
    rows = db.execute("SELECT * FROM dealer_delivery_cities ORDER BY city, region")
    return [{"id": row["kladr_id"], "city": row["city"], "region": row["region"],
             "name": delivery_name(row)} for row in rows]


def selected_names(db, ids):
    result = {}
    for key in set(ids):
        if key:
            row = db.execute("SELECT * FROM dealer_delivery_cities WHERE kladr_id = ?", (key,)).fetchone()
            if row:
                result[key] = delivery_name(row)
    return result
