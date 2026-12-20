"""Server-to-server enquiries and callbacks from the boat pages."""

import datetime as dt
import io
from zoneinfo import ZoneInfo

from flask import abort, current_app, jsonify, request, send_file

from modules.order_events.services import add_new_request

from .constants import DEFAULT_STATUS
from .site_integration import (
    BOAT_REQUIRED_FIELDS, BOAT_TEXT_LIMITS, IntegrationError, create_boat_order,
    create_site_blueprint, invalid_payload, request_fingerprint, validate_boat_request,
)


PATH = "/api/integrations/dealer-leads"
MOSCOW = ZoneInfo("Europe/Moscow")
MAX_BODY_SIZE = 8 * 1024 * 1024
MAX_PHOTO_PIXELS = 40_000_000
FORM_NOTES = {
    "dealer_enquiry": "Заявка на лодку с bodrbo-tuning.ru.",
    "dealer_callback": "Запрос обратного звонка с bodrbo-tuning.ru.",
}
PHOTO_FORMATS = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}


def _validate_photo(value, decode_photo):
    try:
        photo = decode_photo(value)
        if photo is None:
            return None
        name = photo["original_name"]
        if name in ("", ".", "..") or any(127 <= ord(ch) <= 159 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name):
            raise ValueError("Некорректное имя фотографии.")
    except ValueError as error:
        raise IntegrationError(400, "invalid_photo", str(error)) from None
    try:
        from PIL import Image
    except ImportError:
        raise IntegrationError(503, "service_unavailable", "Приём фотографий временно недоступен.") from None
    try:
        with Image.open(io.BytesIO(photo["contents"]), formats=list(PHOTO_FORMATS.values())) as image:
            if image.format != PHOTO_FORMATS[photo["mime_type"]] or image.width * image.height > MAX_PHOTO_PIXELS:
                raise ValueError
            image.verify()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise IntegrationError(400, "invalid_photo", "Фотография повреждена или слишком велика.") from None
    return photo


def _create_lead(db, data, photo, resolve_client):
    request_hash = request_fingerprint(data)
    with db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute(
            "SELECT r.*, o.id AS active_order_id, p.order_id IS NOT NULL AS has_photo "
            "FROM dealer_lead_requests r LEFT JOIN dealer_orders o ON o.id = r.order_id "
            "LEFT JOIN dealer_request_photos p ON p.order_id = o.id WHERE r.request_id = ?",
            (data["request_id"],),
        ).fetchone()
        if previous is not None:
            if previous["request_hash"] != request_hash:
                raise IntegrationError(409, "request_id_conflict", "Этот идентификатор уже использован для другой заявки.")
            if previous["active_order_id"] is None:
                raise IntegrationError(409, "lead_deleted", "Эта заявка была удалена.")
            order_id, event_id = previous["order_id"], previous["event_id"]
            has_photo = bool(previous["has_photo"])
        else:
            now = dt.datetime.now(MOSCOW)
            source_note = FORM_NOTES[data["form_type"]]
            order_id, _ = create_boat_order(db, data, DEFAULT_STATUS, source_note, now, resolve_client)
            event_lines = [source_note]
            if data["message"]:
                event_lines.append(data["message"])
            if data["source_url"]:
                event_lines.append("Страница отправки: " + data["source_url"])
            if data["submitted_at"]:
                event_lines.append("Отправлено: " + data["submitted_at"])
            event_id = add_new_request(db, "dealer", order_id, "\n".join(event_lines), now.strftime("%Y-%m-%d %H:%M"))
            db.execute(
                "INSERT INTO dealer_lead_requests (request_id, request_hash, order_id, event_id) VALUES (?, ?, ?, ?)",
                (data["request_id"], request_hash, order_id, event_id),
            )
            has_photo = False

        if photo and not has_photo:
            db.execute(
                "INSERT INTO dealer_request_photos (order_id, original_name, mime_type, contents) VALUES (?, ?, ?, ?)",
                (order_id, photo["original_name"], photo["mime_type"], photo["contents"]),
            )
            has_photo = True
        return {
            "ok": True, "duplicate": previous is not None, "order_id": order_id,
            "event_id": event_id, "photo_received": has_photo,
        }, 200 if previous is not None else 201


def request_photo_response(db, order_id, *, client_token=None):
    """Only call without a client token behind the dealer admin guard."""
    photo = db.execute(
        "SELECT p.original_name, p.mime_type, p.contents FROM dealer_request_photos p "
        "JOIN dealer_orders o ON o.id = p.order_id LEFT JOIN clients c ON c.id = o.client_id "
        "WHERE p.order_id = ? AND (? IS NULL OR c.token = ?)",
        (order_id, client_token, client_token),
    ).fetchone()
    if photo is None:
        abort(404)
    response = send_file(io.BytesIO(photo["contents"]), mimetype=photo["mime_type"], download_name=photo["original_name"])
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


def create_public_leads_blueprint(get_db, secret_provider, resolve_client, decode_photo):
    blueprint = create_site_blueprint(
        "dealer_public_leads", secret_provider, "Приём заявок дилерского центра пока не настроен.",
    )

    @blueprint.post(PATH)
    def create_lead():
        if not request.is_json:
            raise invalid_payload("Передайте заявку в формате JSON.")
        if request.content_length is not None and request.content_length > MAX_BODY_SIZE:
            raise invalid_payload("Заявка слишком большая.")
        raw = request.stream.read(MAX_BODY_SIZE + 1)
        if len(raw) > MAX_BODY_SIZE:
            raise invalid_payload("Заявка слишком большая.")
        try:
            payload = current_app.json.loads(raw)
        except (ValueError, RecursionError):
            raise invalid_payload("Передайте заявку в формате JSON.") from None
        if not isinstance(payload, dict):
            raise invalid_payload("Передайте JSON с полями заявки.")
        photo_value = payload.pop("photo", None)
        form_type = payload.pop("form_type", "dealer_enquiry")
        if not isinstance(form_type, str) or form_type not in FORM_NOTES:
            raise invalid_payload("Неизвестный тип дилерской формы.")
        if payload.get("boat_profile_id") == "":
            payload["boat_profile_id"] = None
        data = validate_boat_request(
            payload, dict(BOAT_TEXT_LIMITS, name=160, phone=50), BOAT_REQUIRED_FIELDS, require_model=False,
        )
        data["form_type"] = form_type
        photo = _validate_photo(photo_value, decode_photo)
        result, status = _create_lead(get_db(), data, photo, resolve_client)
        return jsonify(result), status

    return blueprint
