"""Server-to-server boat viewing appointments for the tuning website."""

import datetime as dt
import re
from zoneinfo import ZoneInfo

from flask import jsonify, request

from modules.order_events import repository as events
from modules.order_events.constants import TEXT_MAX_LENGTH
from modules.tuning_schedule import repository as schedule

from .site_integration import (
    BOAT_REQUIRED_FIELDS, BOAT_TEXT_LIMITS, IntegrationError, create_boat_order,
    create_site_blueprint, invalid_payload, request_fingerprint, validate_boat_request,
)


MOSCOW = ZoneInfo("Europe/Moscow")
VISIT_HOST_NAME = "Жмаев Даниил Евгеньевич"
VISIT_STATUS = "viewing_scheduled"
BOOKING_DAYS_AHEAD = 60
PATH = "/api/integrations/dealer-visits"
TEXT_LIMITS = dict(BOAT_TEXT_LIMITS, visit_date=10, message=TEXT_MAX_LENGTH)
REQUIRED_FIELDS = (*BOAT_REQUIRED_FIELDS, "visit_date")
DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"


def _moscow_now():
    return dt.datetime.now(MOSCOW)


def _parse_visit_date(value):
    try:
        if not re.fullmatch(DATE_PATTERN, value):
            raise ValueError
        return dt.date.fromisoformat(value)
    except ValueError:
        raise IntegrationError(400, "invalid_date", "Укажите дату просмотра в формате ГГГГ-ММ-ДД.") from None


def _host(db, configured_id):
    crew = schedule.list_tuning_crew_employees(db)
    if configured_id:
        if re.fullmatch(r"[1-9][0-9]{0,18}", configured_id):
            matches = [employee for employee in crew if employee["id"] == int(configured_id)]
        else:
            matches = []
    else:
        matches = [employee for employee in crew if employee["name"] == VISIT_HOST_NAME]
    if len(matches) == 1:
        return matches[0]
    raise IntegrationError(503, "host_unavailable", "Онлайн-запись на просмотр пока недоступна.")


def _create_visit(db, data, day, host_id, resolve_client):
    request_hash = request_fingerprint(data)
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            "SELECT r.*, o.status, e.id AS active_event_id FROM dealer_visit_requests r "
            "LEFT JOIN dealer_orders o ON o.id = r.order_id "
            "LEFT JOIN order_events e ON e.id = r.event_id "
            "WHERE r.request_id = ?",
            (data["request_id"],),
        ).fetchone()
        if previous is not None:
            if previous["request_hash"] != request_hash:
                raise IntegrationError(409, "request_id_conflict", "Этот идентификатор уже использован для другой записи.")
            if previous["status"] in (None, "cancelled") or previous["active_event_id"] is None:
                raise IntegrationError(409, "booking_inactive", "Эта запись на просмотр больше не действует.")
            return {
                "duplicate": True, "order_id": previous["order_id"], "event_id": previous["event_id"],
                "visit_date": previous["visit_date"],
            }, 200

        now = _moscow_now()
        if not 0 <= (day - now.date()).days <= BOOKING_DAYS_AHEAD:
            raise IntegrationError(
                400, "invalid_date", f"Выберите дату в пределах {BOOKING_DAYS_AHEAD} дней от сегодня.",
            )
        host = _host(db, host_id)
        order_id, _ = create_boat_order(
            db, data, VISIT_STATUS, "Запись на просмотр с bodrbo-tuning.ru.", now, resolve_client,
        )
        visit_date = day.isoformat()
        event_id = events.add_event(
            db, "dealer", order_id, "visit", data["message"], visit_date, "", None,
            host["name"], None, None, now.strftime("%Y-%m-%d %H:%M"),
        )
        db.execute(
            "INSERT INTO dealer_visit_requests (request_id, request_hash, order_id, event_id, visit_date) "
            "VALUES (?, ?, ?, ?, ?)",
            (data["request_id"], request_hash, order_id, event_id, visit_date),
        )
        return {"duplicate": False, "order_id": order_id, "event_id": event_id, "visit_date": visit_date}, 201


def create_public_visits_blueprint(get_db, secret_provider, host_id_provider, resolve_client):
    blueprint = create_site_blueprint(
        "dealer_public_visits", secret_provider, "Онлайн-запись на просмотр пока не настроена.",
    )

    @blueprint.post(PATH)
    def create_booking():
        if request.content_length is not None and request.content_length > 64 * 1024:
            raise invalid_payload("Запрос на просмотр слишком большой.")
        payload = request.get_json(silent=True) if request.is_json else None
        data = validate_boat_request(payload, TEXT_LIMITS, REQUIRED_FIELDS)
        day = _parse_visit_date(data["visit_date"])
        result, status = _create_visit(get_db(), data, day, host_id_provider(), resolve_client)
        return jsonify(ok=True, **result), status

    return blueprint
