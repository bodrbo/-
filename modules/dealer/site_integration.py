"""Shared validation and order creation for boat forms on the public site."""

import datetime as dt
import hashlib
import json
import re
import secrets
import sqlite3
from urllib.parse import urlsplit

from flask import Blueprint, current_app, jsonify, request

from . import repository, services
from .constants import DEFAULT_GOODS_UNIT, ORDER_TYPE_EQUIPMENT


# Moscow has used UTC+3 year-round since 2014. Passenger may run Python 3.7,
# so the current booking calendar must not depend on the zoneinfo module.
MOSCOW = dt.timezone(dt.timedelta(hours=3))

BOAT_TEXT_LIMITS = {
    "request_id": 128, "name": 200, "phone": 64, "boat_model": 200,
    "message": 5000, "source_url": 2048, "submitted_at": 100,
}
BOAT_REQUIRED_FIELDS = ("request_id", "name", "phone")


class IntegrationError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code


def invalid_payload(message):
    return IntegrationError(400, "invalid_payload", message)


def validate_boat_request(payload, text_limits, required_fields, *, require_model=True):
    if not isinstance(payload, dict) or payload.keys() - (text_limits.keys() | {"boat_profile_id"}):
        raise invalid_payload("Передайте JSON с полями заявки.")
    data = {}
    for field, limit in text_limits.items():
        value = payload.get(field)
        if value is None and field not in required_fields:
            value = ""
        if not isinstance(value, str) or len(value) > limit:
            raise invalid_payload(f"Поле «{field}» должно быть строкой до {limit} символов.")
        if any(
            (ord(ch) < 32 and (field != "message" or ch not in "\r\n\t"))
            or 127 <= ord(ch) <= 159 or 0xD800 <= ord(ch) <= 0xDFFF
            for ch in value
        ):
            raise invalid_payload(f"Поле «{field}» содержит недопустимые символы.")
        data[field] = value.strip()
        if field in required_fields and not data[field]:
            raise invalid_payload(f"Укажите «{field}».")
    if not re.fullmatch(r"[A-Za-z0-9._:-]+", data["request_id"]):
        raise invalid_payload("Идентификатор запроса содержит недопустимые символы.")
    phone = data["phone"]
    if not re.fullmatch(r"\+?[0-9() .-]+", phone) or not 10 <= sum(ch.isdigit() for ch in phone) <= 15:
        raise invalid_payload("Укажите телефон с 10–15 цифрами.")
    if data["source_url"]:
        try:
            url = urlsplit(data["source_url"])
            valid_url = url.scheme in ("https", "http") and url.hostname and url.username is None
        except ValueError:
            valid_url = False
        if not valid_url or any(ch.isspace() for ch in data["source_url"]):
            raise invalid_payload("Укажите корректный адрес страницы.")
    if data["submitted_at"]:
        try:
            sent_at = dt.datetime.fromisoformat(data["submitted_at"].replace("Z", "+00:00"))
            if sent_at.utcoffset() is None:
                raise ValueError
        except ValueError:
            raise invalid_payload("Время отправки должно быть в формате ISO 8601 с часовым поясом.") from None
    profile_id = payload.get("boat_profile_id")
    if profile_id is not None:
        if isinstance(profile_id, str) and re.fullmatch(r"[1-9][0-9]{0,18}", profile_id):
            profile_id = int(profile_id)
        if type(profile_id) is not int or not 0 < profile_id <= 2**63 - 1:
            raise invalid_payload("Идентификатор модели должен быть положительным целым числом.")
    if require_model and profile_id is None and not data["boat_model"]:
        raise invalid_payload("Укажите модель лодки.")
    data["boat_profile_id"] = profile_id
    return data


def resolve_boat(db, data):
    name = data["boat_model"]
    profile_id = data["boat_profile_id"]
    if profile_id is not None:
        row = db.execute(
            "SELECT model_name FROM tuning_boat_profiles WHERE id = ? AND equipment_type = 'boat'",
            (profile_id,),
        ).fetchone()
        if row is None or (name and repository.model_name_key(name) != repository.model_name_key(row["model_name"])):
            raise invalid_payload("Указанный профиль лодки не соответствует модели.")
        return profile_id, row["model_name"]
    if not name:
        return None, ""
    positions = repository.catalog_positions(db)
    profile_id = repository.boat_profile_names(positions).get(repository.model_name_key(name))
    if profile_id is not None:
        name = next(row["model_name"] for row in positions if row["id"] == profile_id)
    return profile_id, name


def create_boat_order(db, data, status, source_note, now, resolve_client):
    """Save a site request and its boat position in the caller’s transaction."""
    profile_id, boat_name = resolve_boat(db, data)
    client_id = resolve_client(db, data["phone"], data["name"])
    stamp = now.strftime("%Y-%m-%d %H:%M")
    note_lines = [source_note]
    if data["source_url"]:
        note_lines.append(data["source_url"])
    if data["submitted_at"]:
        note_lines.append("Отправлено: " + data["submitted_at"])
    if data["message"]:
        note_lines.append(data["message"])
    order_id = db.execute(
        "INSERT INTO dealer_orders "
        "(client_id, client_name, phone, status, order_date, order_type, comment, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (client_id, data["name"], data["phone"], status, now.date().isoformat(),
         ORDER_TYPE_EQUIPMENT, "\n".join(note_lines)[:2000], stamp, stamp),
    ).lastrowid
    if boat_name:
        services.insert_items(db, order_id, [{
            "kind": "boat", "profile_id": profile_id, "product_id": None, "unit": DEFAULT_GOODS_UNIT,
            "name": boat_name, "serial_number": "", "quantity": 1, "price": 0,
        }])
    return order_id, boat_name


def request_fingerprint(data):
    # The sender can timestamp a retry without changing the request.
    return hashlib.sha256(json.dumps(
        {key: value for key, value in data.items() if key != "submitted_at"},
        sort_keys=True,
    ).encode("utf-8")).hexdigest()


def create_site_blueprint(name, secret_provider, unavailable_message):
    blueprint = Blueprint(name, __name__)

    @blueprint.before_request
    def authorize():
        secret = secret_provider()
        if not secret:
            raise IntegrationError(503, "integration_not_configured", unavailable_message)
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(
            token.strip().encode("utf-8"), secret.encode("utf-8")
        ):
            raise IntegrationError(401, "unauthorized", "Неверный токен авторизации.")

    @blueprint.errorhandler(IntegrationError)
    def integration_error(error):
        response = jsonify(ok=False, error=error.code, message=str(error))
        if error.status == 401:
            response.headers["WWW-Authenticate"] = "Bearer"
        return response, error.status

    @blueprint.errorhandler(sqlite3.Error)
    def database_error(error):
        current_app.logger.exception("Database error in %s", name)
        return jsonify(
            ok=False, error="service_unavailable", message="Сервис временно недоступен. Попробуйте позже.",
        ), 503

    @blueprint.after_request
    def disable_cache(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    return blueprint
