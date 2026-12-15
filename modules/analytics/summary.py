"""A traceable ledger for the summary; every displayed total has source rows.

This follows the existing project accounting: payments, bank allocations,
warehouse write-offs, payroll and accepted contractor assignments. It does
not attempt to match independent bank operations to payments by amount.
"""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

DIRECTIONS = {"excursions": "Экскурсии", "tuning": "Тюнинг", "dealer": "Дилерский центр", "shared": "Общие / без направления"}
COLORS = ("#01748e", "#ff6700", "#003454", "#668c72", "#b3402c", "#a8631a", "#647c91", "#926e94")


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ledger(db, start, end, allowed):
    """Fetch only the requested period, using half-open ISO-date bounds."""
    if not allowed:
        return []
    result = []

    def add(date, amount, kind, direction, category, label, source, href):
        amount = money(amount)
        if amount and direction in allowed:
            result.append(dict(date=str(date)[:10], amount=amount, kind=kind,
                               direction=direction, category=category, label=label,
                               source=source, href=href))

    def rows(sql):
        return db.execute(sql, (start, end)).fetchall()

    # Split operations replace (never supplement) the parent transaction.
    for r in rows("""
        SELECT bt.id, bt.operation_date, bt.direction, bt.amount, bt.category,
               bt.purpose, bt.counterparty_name, bt.project_id, bt.cost_type
        FROM bank_transactions bt WHERE bt.operation_date >= ?1 AND bt.operation_date < ?2
          AND NOT EXISTS (SELECT 1 FROM transaction_splits s WHERE s.transaction_id=bt.id)
        UNION ALL
        SELECT bt.id, bt.operation_date, bt.direction, s.amount, bt.category,
               bt.purpose, bt.counterparty_name, s.project_id, s.cost_type
        FROM transaction_splits s JOIN bank_transactions bt ON bt.id=s.transaction_id
        WHERE bt.operation_date >= ?1 AND bt.operation_date < ?2
    """):
        category = r["category"] or {"work": "Работы", "materials": "Материалы и оборудование"}.get(r["cost_type"], "Без категории")
        add(r["operation_date"], r["amount"], "income" if r["direction"] == "in" else "expense",
            "tuning" if r["project_id"] else "shared", category,
            r["purpose"] or r["counterparty_name"] or f"Транзакция №{r['id']}",
            f"Транзакция №{r['id']}", f"/analytics?start={str(r['operation_date'])[:10]}&end={str(r['operation_date'])[:10]}")

    if "tuning" in allowed:
        for r in rows("""SELECT pay.*, p.id AS pid, p.name FROM tuning_payments pay
            JOIN projects p ON p.tuning_order_id=pay.order_id
            WHERE pay.paid_at >= ? AND pay.paid_at < ?"""):
            add(r["paid_at"], r["amount"], "income", "tuning", "Платежи клиентов", r["name"],
                f"Платёж тюнинга №{r['id']}", f"/analytics/projects/{r['pid']}")
        for r in rows("""SELECT a.id, a.assigned_at, a.rate*a.norm_hours AS amount,
            a.employee_name, i.work_name, p.id AS pid FROM tuning_item_assignments a
            JOIN tuning_order_items i ON i.id=a.item_id JOIN projects p ON p.tuning_order_id=i.order_id
            WHERE a.partner_id IS NOT NULL AND a.assignment_status != 'rejected'
            AND a.assigned_at >= ? AND a.assigned_at < ?"""):
            add(r["assigned_at"], r["amount"], "expense", "tuning", "Подрядчики",
                f"{r['work_name']} — {r['employee_name']}", f"Поручение №{r['id']}", f"/analytics/projects/{r['pid']}")

    if "dealer" in allowed:
        for r in rows("""SELECT pay.*, o.client_name FROM dealer_payments pay
            JOIN dealer_orders o ON o.id=pay.order_id WHERE pay.paid_at >= ? AND pay.paid_at < ?"""):
            add(r["paid_at"], r["amount"], "income", "dealer", "Платежи клиентов", r["client_name"],
                f"Платёж дилерского центра №{r['id']}", f"/dealer/orders/{r['order_id']}")

    for r in rows("SELECT * FROM supply_writeoffs WHERE created_at >= ? AND created_at < ?"):
        direction = "dealer" if r["dealer_order_id"] else "tuning" if r["project_id"] else "shared"
        href = f"/dealer/orders/{r['dealer_order_id']}" if direction == "dealer" else f"/analytics/projects/{r['project_id']}" if direction == "tuning" else "/supply/warehouses"
        add(r["created_at"], r["amount"], "expense", direction,
            "Себестоимость товаров" if direction == "dealer" else "Материалы", r["note"] or r["reason"],
            f"Списание №{r['id']}", href)

    # Labor already included in a trip must not enter again through payroll.
    for r in rows("""SELECT e.* FROM entries e WHERE e.work_date >= ? AND e.work_date < ?
        AND NOT EXISTS (SELECT 1 FROM trips t WHERE t.entry_id=e.id)
        AND NOT EXISTS (SELECT 1 FROM trip_labor l WHERE l.entry_id=e.id)"""):
        direction = "tuning" if r["project_id"] else "excursions" if r["schedule_item_id"] else "shared"
        add(r["work_date"], r["amount"], "expense", direction, "Зарплата", r["employee"],
            f"Начисление №{r['id']}", f"/analytics/projects/{r['project_id']}" if r["project_id"] else "/admin")

    if "excursions" in allowed:
        extras_by_trip = defaultdict(list)
        for extra in rows("""SELECT e.* FROM trip_expenses e JOIN trips t ON t.id=e.trip_id
                WHERE t.trip_date >= ? AND t.trip_date < ? AND t.tuning_order_id IS NULL"""):
            extras_by_trip[extra["trip_id"]].append(extra)
        # Synthetic own-boat repair bills are internal turnover. Real payroll,
        # materials and contractor costs are already included from the project.
        for r in rows("SELECT * FROM trips WHERE trip_date >= ? AND trip_date < ? AND tuning_order_id IS NULL"):
            label = f"{r['boat']} — {r['work_type']}"
            href = "/analytics/trips"
            add(r["trip_date"], r["revenue"], "income", "excursions", "Рейсы", label, f"Рейс №{r['id']}", href)
            for field, category in (("commission_amount", "Комиссии"), ("labor_cost", "Зарплата"),
                                    ("fuel_cost", "Топливо"), ("mooring_cost", "Швартовка")):
                add(r["trip_date"], r[field], "expense", "excursions", category, label, f"Рейс №{r['id']}", href)
            # Keep the original free-text categories, not an invented fixed list.
            extras = extras_by_trip[r["id"]]
            for extra in extras:
                add(r["trip_date"], extra["amount"], "expense", "excursions", extra["description"] or "Прочие расходы", label, f"Расход рейса №{r['id']}", href)
            difference = money(r["extra_total"]) - sum((money(e["amount"]) for e in extras), Decimal(0))
            add(r["trip_date"], difference, "expense", "excursions", "Прочие расходы", label, f"Рейс №{r['id']}", href)
        # Completed city excursions have no accounting trip; linked boat events
        # are deliberately excluded to avoid counting the same revenue twice.
        for r in rows("""SELECT * FROM schedule_items WHERE starts_at >= ? AND starts_at < ?
            AND deleted_at IS NULL AND accounting_trip_id IS NULL AND payroll_closed_at IS NOT NULL"""):
            add(r["starts_at"], r["revenue"], "income", "excursions", "Городские экскурсии", r["service_name"],
                f"Экскурсия №{r['id']}", "/schedule")
    return sorted(result, key=lambda r: (r["date"], r["source"]), reverse=True)


def aggregate(records, selected):
    by_direction = {key: dict(key=key, label=label, income=Decimal(0), expense=Decimal(0))
                    for key, label in DIRECTIONS.items() if key in selected}
    categories = defaultdict(Decimal)
    for r in records:
        if r["direction"] not in by_direction:
            continue
        by_direction[r["direction"]][r["kind"]] += r["amount"]
        if r["kind"] == "expense":
            categories[r["category"]] += r["amount"]
    for d in by_direction.values():
        d["profit"] = d["income"] - d["expense"]
    income = sum((d["income"] for d in by_direction.values()), Decimal(0))
    expense = sum((d["expense"] for d in by_direction.values()), Decimal(0))
    expense_segments = chart_segments([
        dict(label=label, amount=amount, color=COLORS[i % len(COLORS)])
        for i, (label, amount) in enumerate(sorted(categories.items(), key=lambda item: (-item[1], item[0])))
    ])
    income_segments = chart_segments([
        dict(key=key, label=DIRECTIONS[key], amount=by_direction[key]["income"], color=COLORS[i])
        for i, key in enumerate(DIRECTIONS)
        if key in by_direction and by_direction[key]["income"]
    ])
    return dict(income=income, expense=expense, profit=income-expense,
                directions=list(by_direction.values()), categories=expense_segments,
                income_segments=income_segments)


def chart_segments(items):
    """Use identical arc geometry for both charts, preserving signed totals."""
    chart_total = sum((item["amount"] for item in items if item["amount"] > 0), Decimal(0))
    segments, offset = [], 0
    for item in items:
        share = float(item["amount"] / chart_total * 100) if chart_total and item["amount"] > 0 else 0
        segments.append(dict(item, share=share, offset=offset))
        offset += share
    return segments
