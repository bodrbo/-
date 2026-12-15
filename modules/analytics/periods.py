"""Calendar filters and zero-filled time series for the financial summary."""
import datetime as dt
from bisect import bisect_right
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from .summary import DIRECTIONS, COLORS


def parse_period(args, today):
    mode = args.get("mode", "month")
    if mode not in ("month", "range"):
        raise ValueError("Выберите месяц или период.")
    if mode == "range":
        start = dt.date.fromisoformat(args.get("date_from", ""))
        last = dt.date.fromisoformat(args.get("date_to", ""))
        if start > last or start.year < 1900 or last.year > 9998:
            raise ValueError("Дата начала должна быть не позже даты окончания.")
        year, month = start.year, start.month
        end = last + dt.timedelta(days=1)
    else:
        year = int(args.get("year", today.year))
        raw_month = args.get("month", str(today.month))
        month = None if raw_month == "all" else int(raw_month)
        if not 1900 <= year <= 9998 or (month is not None and not 1 <= month <= 12):
            raise ValueError("Некорректный год или месяц.")
        start = dt.date(year, month or 1, 1)
        end = dt.date(year+1, 1, 1) if month in (None, 12) else dt.date(year, month+1, 1)
        last = end - dt.timedelta(days=1)
    return dict(mode=mode, start=start, end=end, year=year, month=month,
                date_from=start.isoformat(), date_to=last.isoformat(),
                show_trends=mode == "range" or month is None)


def time_series(records, start, end, selected):
    """Amounts per calendar bucket (not cumulative), with both date edges included.

    At most 62 daily or 60 monthly buckets; longer spans are shown by year.
    Buckets at either edge are clipped to the selected date range.
    """
    days = (end-start).days
    unit = "day" if days <= 62 else "month" if days <= 366*5 else "year"
    caption = {"day": "По дням", "month": "По месяцам", "year": "По годам"}[unit]
    buckets, cursor = [], start
    while cursor < end:
        if unit == "day":
            next_date = cursor + dt.timedelta(days=1)
            label = cursor.strftime("%d.%m" if start.year == (end-dt.timedelta(days=1)).year else "%d.%m.%Y")
        elif unit == "month":
            next_date = dt.date(cursor.year+1, 1, 1) if cursor.month == 12 else dt.date(cursor.year, cursor.month+1, 1)
            label = cursor.strftime("%m.%Y")
        else:
            next_date = dt.date(cursor.year+1, 1, 1)
            label = str(cursor.year)
        next_date = min(end, next_date)
        buckets.append(dict(label=label, date_from=cursor.isoformat(), date_to=(next_date-dt.timedelta(days=1)).isoformat()))
        cursor = next_date
    # Keep direction colors stable across filters and chart types.
    series = {kind: [dict(key=key, label=label, color=COLORS[i], amounts=[Decimal(0)]*len(buckets))
                     for i, (key, label) in enumerate(DIRECTIONS.items()) if key in selected]
              for kind in ("income", "expense")}
    lookup = {(kind, s["key"]): s for kind, values in series.items() for s in values}
    starts = [b["date_from"] for b in buckets]
    for r in records:
        if r["direction"] not in selected or not start.isoformat() <= r["date"] < end.isoformat():
            continue
        index = bisect_right(starts, r["date"]) - 1
        lookup[(r["kind"], r["direction"])]["amounts"][index] += r["amount"]
    charts = {}
    for kind, lines in series.items():
        values = [value for line in lines for value in line["amounts"]] + [Decimal(0)]
        low, high = min(values), max(values)
        if low == high:
            high = low + 1
        target = (high-low) / 4
        magnitude = Decimal(10) ** target.adjusted()
        step = next(magnitude*factor for factor in (1, 2, 5, 10) if magnitude*factor >= target)
        low = (low/step).to_integral_value(rounding=ROUND_FLOOR)*step
        high = (high/step).to_integral_value(rounding=ROUND_CEILING)*step

        def y(value):
            return round(244 - float((value-low)/(high-low))*220, 2)

        ticks, value = [], low
        while value <= high:
            ticks.append(dict(y=y(value), label=axis_label(value)))
            value += step
        for line in lines:
            line["total"] = sum(line["amounts"], Decimal(0))
            line["points"] = [dict(bucket, amount=amount,
                                   x=round(64 + i*680/(len(buckets)-1), 2) if len(buckets)>1 else 404,
                                   y=y(amount))
                              for i, (bucket, amount) in enumerate(zip(buckets, line["amounts"]))]
            line["path"] = " ".join(f"{p['x']},{p['y']}" for p in line["points"])
        tick_count = min(6, len(buckets))
        tick_indices = sorted({round(i*(len(buckets)-1)/(tick_count-1))
                               for i in range(tick_count)}) if tick_count > 1 else [0]
        x_ticks = [dict(label=buckets[i]["label"], x=round(64+i*680/(len(buckets)-1), 2) if len(buckets)>1 else 404) for i in tick_indices]
        charts[kind] = dict(series=lines, ticks=ticks, x_ticks=x_ticks, zero_y=y(Decimal(0)),
                            caption=caption, buckets=buckets,
                            has_data=any(r["kind"] == kind and r["direction"] in selected for r in records))
    return charts


def axis_label(value):
    for divisor, suffix in ((Decimal(1000000000), " млрд"), (Decimal(1000000), " млн"), (Decimal(1000), " тыс.")):
        if abs(value) >= divisor:
            return format(value/divisor, ".1f").rstrip("0").rstrip(".").replace(".", ",") + suffix
    return format(value, ".2f").rstrip("0").rstrip(".").replace(".", ",")
