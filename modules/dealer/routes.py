"""Administrator routes of the Дилерский центр."""

import datetime as dt
import io
import os

from flask import Blueprint, abort, current_app, jsonify, make_response, redirect, render_template, request, send_file, send_from_directory, session, url_for

from modules import currency_rates

from . import cities, options, repository, services, shipping, supply_contract
from .constants import (
    GOODS_UNITS, ITEM_KINDS, ORDER_ITEM_KINDS, ORDER_TYPE_EQUIPMENT, ORDER_TYPE_GOODS, PAYMENT_TYPES,
    STATUS_LABELS, STATUSES_BY_TYPE,
)
from .public_leads import request_photo_response


def create_dealer_blueprint(get_db, access_required, client_choices, resolve_client,
                            events_panel=None, forget_events=None, create_profile=None,
                            create_tuning_order=None, tuning_order_url=None, low_stock_check=None,
                            receipts=None, build_supply_pdf=None):
    """client_choices(db) -> clients for the picker; resolve_client(db,
    client_id, client_name, phone) -> client id (finds or creates the client
    in the shared client base) — both injected from app.py. events_panel(db,
    order_id) -> the «События» panel data of an order, forget_events(db,
    order_id) drops them with a deleted order (both optional).
    create_profile(db, kind, name, brand) -> (error, profile_id, created)
    finds or creates a model of the common catalog. create_tuning_order(db,
    order, items, admin_id) -> id of a tuning-center order made for the
    equipment of the order (None when there is none), tuning_order_url(id)
    -> its page. low_stock_check(db, product_id) is called after a product
    was written off the warehouse by a shipment (raises the supply request when
    the stock runs low; optional). receipts: the cash desk (ModulKassa) —
    .configured(), .fiscalize(db, order, payment_id, amount, payment_type,
    correction_date), .check(db, receipt_row) and .pdf_response(db, order_id,
    payment_id) -> a Flask response or (text, status); None = no receipts."""
    blueprint = Blueprint("dealer", __name__)

    def option_photos_directory():
        return current_app.config.get("DEALER_OPTION_PHOTO_DIR") or os.path.join(current_app.static_folder, "dealer_options")

    @blueprint.route("/dealer/options/photos/<filename>")
    def option_photo(filename):
        # Product catalog photos are public assets, addressed by random filenames.
        if not options.valid_photo_name(filename):
            abort(404)
        response = send_from_directory(option_photos_directory(), filename, mimetype="image/jpeg")
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @blueprint.route("/dealer/options", methods=["GET", "POST"])
    @blueprint.route("/dealer/options/<int:option_id>", methods=["GET", "POST"])
    @blueprint.route("/dealer/prices/options", methods=["GET", "POST"])
    @blueprint.route("/dealer/prices/options/<int:option_id>", methods=["GET", "POST"])
    @access_required
    def boat_options(option_id=None):
        db = get_db()
        rows = options.catalog(db)
        selected = next((o for o in rows if o["id"] == option_id), None)
        if option_id is not None and selected is None:
            abort(404)
        error = None
        if request.method == "POST":
            error = options.save(db, request.form, request.files.get("photo"), option_photos_directory(), option_id)
            if error is None:
                notice("success", "Доп. опция сохранена.")
                return redirect(url_for("dealer.boat_options"))
        selected_ids = selected["profile_ids"] if selected else []
        scope = "selected" if selected_ids else "all"
        if error:
            selected_ids = request.form.getlist("profile_ids[]") if request.form.get("compatibility_scope") == "selected" or "profile_ids[]" in request.form else [request.form.get("profile_id", "")]
            scope = request.form.get("compatibility_scope") or ("selected" if any(selected_ids) else "all")
        return render_template(
            "dealer/options.html", active_page="dealer", sub_page="prices", price_tab="options", options=rows,
            boats=[dict(p) for p in repository.catalog_positions(db) if p["equipment_type"] == "boat"],
            selected=selected, values=request.form if error else (selected or {}), error=error,
            selected_profile_ids=[str(i) for i in selected_ids], compatibility_scope=scope,
            notice=session.pop("dealer_notice", None),
        ), 400 if error else 200

    @blueprint.route("/dealer/options/<int:option_id>/active", methods=["POST"])
    @blueprint.route("/dealer/prices/options/<int:option_id>/active", methods=["POST"])
    @access_required
    def option_active(option_id):
        db = get_db()
        db.execute("UPDATE dealer_boat_options SET active = ?, updated_at = ? WHERE id = ?",
                   (1 if request.form.get("active") == "1" else 0, services.now_text(), option_id))
        db.commit()
        notice("success", "Доступность доп. опции изменена. Сохранённые заказы не изменились.")
        return redirect(url_for("dealer.boat_options"))

    def catalog_maps(db):
        positions = repository.catalog_positions(db)
        return positions, {row["id"]: row["equipment_type"] for row in positions}

    def goods_units(db):
        """{product_id: unit} of the warehouse catalog."""
        return {
            row["id"]: row["cost_unit"] if row["cost_unit"] in GOODS_UNITS else "piece"
            for row in repository.catalog_goods(db)
        }

    def list_url(order_type):
        return url_for("dealer.goods" if order_type == ORDER_TYPE_GOODS else "dealer.orders")

    def filtered_list_url(order_type):
        query = request.form.get("return_q", "").strip()[:120]
        status = request.form.get("return_status", "").strip()
        filters = {"q": query} if query else {}
        if status in {item["value"] for item in STATUSES_BY_TYPE[order_type]}:
            filters["status"] = status
        endpoint = "dealer.goods" if order_type == ORDER_TYPE_GOODS else "dealer.orders"
        return url_for(endpoint, **filters)

    def notice(kind, text):
        session["dealer_notice"] = {"type": kind, "message": text}

    @blueprint.route("/dealer")
    @access_required
    def index():
        return redirect(url_for("dealer.orders"))

    # ---- orders list

    @blueprint.route("/dealer/orders")
    @access_required
    def orders():
        return render_list(get_db(), ORDER_TYPE_EQUIPMENT)

    @blueprint.route("/dealer/goods")
    @access_required
    def goods():
        return render_list(get_db(), ORDER_TYPE_GOODS)

    def render_list(db, order_type):
        query = request.args.get("q", "").strip()[:120]
        status = request.args.get("status", "").strip()
        if status not in {item["value"] for item in STATUSES_BY_TYPE[order_type]}:
            status = ""
        words = query.casefold().split()
        shown = []
        for order in repository.list_orders(db, order_type, status):
            if words:
                haystack = " ".join(
                    str(order.get(field) or "") for field in ("id", "client_name", "phone", "items_text")
                ).casefold()
                if not all(word in haystack for word in words):
                    continue
            order["remaining"] = max(0.0, round(order["total"] - order["paid"], 2))
            order["status_label"] = STATUS_LABELS.get(order["status"], order["status"])
            shown.append(order)
        # A cancelled order stays in the list but is left out of the totals.
        counted = [o for o in shown if o["status"] != "cancelled"]
        return render_template(
            "dealer/orders.html", active_page="dealer",
            sub_page="goods" if order_type == ORDER_TYPE_GOODS else "orders", order_type=order_type,
            orders=shown, statuses=STATUSES_BY_TYPE[order_type], selected_status=status, search_query=query,
            total_sum=sum(o["total"] for o in counted),
            paid_sum=sum(o["paid"] for o in counted),
            remaining_sum=sum(o["remaining"] for o in counted),
            counted=len(counted), notice=session.pop("dealer_notice", None),
        )

    # ---- one order

    def render_form(db, order, items, form_state=None, error=None, order_type=ORDER_TYPE_EQUIPMENT):
        if order is not None:
            order_type = order.get("order_type") or ORDER_TYPE_EQUIPMENT
        positions, known = catalog_maps(db)
        boat_names = repository.boat_profile_names(positions)
        payments = paid = None
        if order is not None:
            payments = repository.list_payments_with_receipts(db, order["id"])
            paid = repository.paid_amount(db, order["id"])
            saved_items = repository.list_items(db, order["id"]) if form_state else items
            saved_by_id = {str(i["id"]): i for i in saved_items}
            for item in items:
                previous = saved_by_id.get(str(item.get("id", "")))
                if previous:
                    if form_state:
                        item["options"] = previous["options"]
                    if previous["kind"] == "delivery" and not previous["delivery_city_id"]:
                        item["legacy_delivery_name"] = previous["name"]
        for item in items:
            if item["kind"] == "boat":
                item["profile_id"] = repository.resolve_boat_profile(
                    item["profile_id"], item["name"], known, boat_names,
                )
        return render_template(
            "dealer/form.html", active_page="dealer",
            sub_page="goods" if order_type == ORDER_TYPE_GOODS else "orders",
            order_type=order_type, is_goods=order_type == ORDER_TYPE_GOODS, list_url=list_url(order_type),
            can_make_supply_contract=bool(order and build_supply_pdf and order_type == ORDER_TYPE_EQUIPMENT
                                          and any(item["kind"] == "boat" for item in saved_items)),
            has_supply_contract=bool(order and build_supply_pdf and order_type == ORDER_TYPE_EQUIPMENT
                                     and db.execute("SELECT 1 FROM dealer_supply_contracts WHERE order_id=? LIMIT 1",
                                                    (order["id"],)).fetchone()),
            goods_catalog=[
                {"id": g["id"], "name": g["name"], "sku": g["sku"] or "", "price": g["sale_price"],
                 "unit": g["cost_unit"] if g["cost_unit"] in GOODS_UNITS else "piece"}
                for g in repository.catalog_goods(db)
            ] if order_type == ORDER_TYPE_GOODS else [],
            goods_units=GOODS_UNITS,
            order=order, items=items, form_state=form_state, error=error,
            client_total_kzt=(
                currency_rates.amount_in_currency(order["total"], "KZT", order["rub_per_kzt"])
                if order and order["currency"] == "KZT" and not form_state else None
            ),
            request_photo_name=repository.request_photo_name(db, order["id"]) if order else None,
            catalog=[
                {"id": p["id"], "kind": p["equipment_type"], "name": p["model_name"],
                 "brand": p["brand"] or "", "price": p["price"]}
                for p in positions
            ],
            item_kinds=ORDER_ITEM_KINDS, client_choices=client_choices(db),
            delivery_cities=cities.choices(db) if order_type == ORDER_TYPE_EQUIPMENT else [],
            boat_options=options.catalog(db) if order_type == ORDER_TYPE_EQUIPMENT else [],
            statuses=STATUSES_BY_TYPE[order_type], status_label=STATUS_LABELS.get(order["status"]) if order else None,
            payments=payments, paid=paid,
            remaining=max(0.0, round((order["total"] - paid), 2)) if order is not None else None,
            payment_types=PAYMENT_TYPES, today=dt.date.today().isoformat(),
            receipts_configured=bool(receipts and receipts.configured()),
            events_panel=events_panel(db, order["id"]) if order is not None and events_panel else None,
            tuning_orders=[
                {**dict(row), "url": tuning_order_url(row["id"])}
                for row in repository.list_tuning_orders(db, order["id"])
            ] if order is not None and tuning_order_url else [],
            can_make_tuning_order=order is not None and order_type == ORDER_TYPE_EQUIPMENT
            and bool(create_tuning_order) and any(
                item["kind"] in ITEM_KINDS for item in saved_items
            ),
            notice=session.pop("dealer_notice", None),
        )

    def state_from_form(form):
        items = []
        names = form.getlist("item_name[]")
        for index, name in enumerate(names):
            def at(key, default=""):
                values = form.getlist(key)
                return values[index] if index < len(values) else default
            items.append({
                "kind": at("item_kind[]", "boat"), "profile_id": at("item_profile_id[]"), "name": name,
                "product_id": at("item_product_id[]"), "unit": at("item_unit[]", "piece"),
                "serial_number": at("item_serial[]"), "quantity": at("item_quantity[]", "1"),
                "price": at("item_price[]"),
                "discount_type": at("item_discount_type[]", "percent"),
                "discount_value": at("item_discount_value[]"),
                "option_discounts_raw": at("item_option_discounts[]", "{}"),
                "cost_price": at("item_cost_price[]"), "multiplier": at("item_multiplier[]", "1"),
                "delivery_city_id": at("item_delivery_city_id[]"),
                "id": at("item_id[]"), "option_ids_raw": at("item_option_ids[]", "[]"),
            })
        return {key: form.get(key, "") for key in (
            "client_name", "client_id", "phone", "order_date", "deadline_date",
            "discount_type", "discount_value", "comment", "currency",
        )}, items

    def save_from_request(db, order_id, order_type, existing=None):
        positions, known = catalog_maps(db)
        existing_items = {i["id"]: i for i in repository.list_items(db, order_id)} if order_id else {}
        error, data = services.parse_order_form(
            request.form, known, order_type, goods_units(db) if order_type == ORDER_TYPE_GOODS else None,
            boat_names=repository.boat_profile_names(positions),
            known_options={o["id"]: o for o in options.catalog(db)},
            delivery_names=cities.selected_names(db, request.form.getlist("item_delivery_city_id[]")),
            existing_items=existing_items,
            allow_empty_equipment=bool(order_id and not existing_items and repository.is_site_lead(db, order_id)),
        )
        if error:
            return error, None
        currency = request.form.get("currency", existing["currency"] if existing else "RUB")
        if currency not in ("RUB", "KZT"):
            return "Выберите рубли или тенге.", None
        rate = date = None
        if currency == "KZT":
            if existing and existing["currency"] == "KZT":
                rate, date = existing["rub_per_kzt"], existing["exchange_rate_date"]
            else:
                try:
                    quote, date = currency_rates.get_kzt_rate()
                except currency_rates.RateUnavailable as problem:
                    return str(problem), None
                rate = format(quote, "f")
        data.update(currency=currency, rub_per_kzt=rate, exchange_rate_date=date)
        client_id = resolve_client(db, data["client_id"], data["client_name"], data["phone"])
        contact = db.execute("SELECT client_name, phone FROM clients WHERE id = ?", (client_id,)).fetchone()
        if contact is not None:
            data["client_name"] = contact["client_name"] or data["client_name"]
            data["phone"] = contact["phone"] or ""
        try:
            return None, services.save_order(
                db, order_id, data, client_id, actor=session.get("admin_name"), after_writeoff=low_stock_check
            )
        except services.ShipmentError as problem:
            return str(problem), None

    def create_order(order_type):
        db = get_db()
        if request.method == "POST":
            error, order_id = save_from_request(db, None, order_type)
            if error is None:
                notice("success", "Заказ создан.")
                return redirect(url_for("dealer.order", order_id=order_id))
            state, items = state_from_form(request.form)
            return render_form(db, None, items, form_state=state, error=error, order_type=order_type), 400
        return render_form(db, None, [], order_type=order_type)

    @blueprint.route("/dealer/orders/new", methods=["GET", "POST"])
    @access_required
    def new_order():
        return create_order(ORDER_TYPE_EQUIPMENT)

    @blueprint.route("/dealer/goods/new", methods=["GET", "POST"])
    @access_required
    def new_goods_order():
        return create_order(ORDER_TYPE_GOODS)

    @blueprint.route("/dealer/orders/<int:order_id>", methods=["GET", "POST"])
    @access_required
    def order(order_id):
        db = get_db()
        if request.method == "POST":
            db.execute("BEGIN IMMEDIATE")
        row = repository.get_order_with_contact(db, order_id)
        if row is None:
            return redirect(url_for("dealer.orders"))
        if request.method == "POST":
            error, _ = save_from_request(db, order_id, row["order_type"], existing=row)
            if error is None:
                notice("success", "Заказ сохранён.")
                return redirect(url_for("dealer.order", order_id=order_id))
            db.rollback()
            state, items = state_from_form(request.form)
            return render_form(db, dict(row), items, form_state=state, error=error), 400
        return render_form(db, dict(row), [dict(i) for i in repository.list_items(db, order_id)])

    @blueprint.route("/dealer/orders/<int:order_id>/request-photo")
    @access_required
    def request_photo(order_id):
        return request_photo_response(get_db(), order_id)

    @blueprint.route("/dealer/orders/<int:order_id>/supply-contract", methods=["GET", "POST"])
    @access_required
    def supply_contract_form(order_id):
        db = get_db()
        order = repository.get_order(db, order_id)
        if not build_supply_pdf or not order or order["order_type"] != ORDER_TYPE_EQUIPMENT:
            abort(404)
        items = repository.list_items(db, order_id)
        if not any(item["kind"] == "boat" for item in items):
            abort(404)
        data = supply_contract.order_data(db, order, items)
        revision = supply_contract.order_revision(data)
        values = supply_contract.form_values(data, supply_contract.last_fields(db, order_id))
        errors, status = [], 200
        if request.method == "POST":
            if request.form.get("order_revision") != revision:
                errors.append("Заказ изменился. Проверьте обновлённый состав и стоимость перед формированием PDF.")
            else:
                values, errors = supply_contract.validate(data, request.form, values)
            status = 400 if errors else 200
            if not errors:
                try:
                    pdf = build_supply_pdf(data, values)
                    supply_contract.save_pdf(db, order_id, supply_contract.saved_fields(data, values),
                                             pdf, services.now_text())
                except Exception as error:
                    db.rollback()
                    current_app.logger.error("Dealer supply contract %s: %s", order_id, type(error).__name__)
                    errors.append("Не удалось сформировать PDF договора. Проверьте поля и повторите попытку.")
                    status = 500
                else:
                    return redirect(url_for("dealer.supply_contract_form", order_id=order_id, saved=1))
        response = make_response(render_template(
            "dealer/supply_contract.html", order=order, contract=data, values=values, errors=errors,
            versions=supply_contract.versions(db, order_id), money=supply_contract.money,
            revision=revision, saved=request.args.get("saved") == "1", sub_page="orders", active_page="dealer",
        ), status)
        response.cache_control.no_store = True
        return response

    @blueprint.route("/dealer/orders/<int:order_id>/supply-contract.pdf")
    @access_required
    def supply_contract_pdf(order_id):
        db = get_db()
        version = request.args.get("version", type=int)
        if "version" in request.args and version is None:
            abort(404)
        where_version = " AND c.id=?" if version is not None else ""
        parameters = (order_id, version) if version is not None else (order_id,)
        row = db.execute(
            "SELECT c.id, c.pdf FROM dealer_supply_contracts c JOIN dealer_orders o ON o.id=c.order_id "
            "WHERE c.order_id=? AND o.order_type='equipment'" + where_version + " ORDER BY c.id DESC LIMIT 1",
            parameters,
        ).fetchone()
        if row is None:
            abort(404)
        response = send_file(io.BytesIO(row["pdf"]), mimetype="application/pdf", as_attachment=True,
                             download_name=f"Dogovor-postavki-{order_id}-{row['id']}.pdf")
        response.cache_control.no_store = True
        return response

    @blueprint.route("/dealer/orders/<int:order_id>/status", methods=["POST"])
    @access_required
    def update_status(order_id):
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            ok, message = services.set_status(
                db, order_id, request.form.get("status", ""),
                warehouse_id=request.form.get("warehouse_id", type=int),
                actor=session.get("admin_name"), after_writeoff=low_stock_check,
            )
        notice("success" if ok else "error", message)
        target = request.form.get("next", "").strip()
        if target.startswith("/") and not target.startswith("//") and "\\" not in target and len(target) <= 600:
            return redirect(target)
        return redirect(url_for("dealer.order", order_id=order_id))

    @blueprint.route("/dealer/orders/<int:order_id>/shipping")
    @access_required
    def shipping_options(order_id):
        """What the «Отгружен» dialog needs: the warehouses with what each lacks
        for the order, or the warehouse the order already went out from."""
        db = get_db()
        order = repository.get_order(db, order_id)
        if order is None or order["order_type"] != ORDER_TYPE_GOODS:
            return jsonify({"error": "Заказ не найден."}), 404
        lines = shipping.stock_lines(db, order_id)
        done = shipping.writeoffs(db, order_id)
        place = shipping.warehouse(db, order["ship_warehouse_id"]) if done else None
        return jsonify({
            "order_id": order_id,
            "lines": [{"name": line["name"], "quantity": line["quantity"]} for line in lines],
            "shipped_from": place["name"] if place is not None else ("—" if done else None),
            "warehouses": shipping.warehouse_options(db, order_id) if lines and not done else [],
        })

    @blueprint.route("/dealer/orders/<int:order_id>/payments", methods=["POST"])
    @access_required
    def add_payment(order_id):
        # "Пробить чек" ticked on the form. A form without the checkbox at all
        # (an old page still open in a tab) only records the payment, as before.
        punch = bool(request.form.get("fiscalize")) and "fiscalize_shown" in request.form
        ok, message = services.add_payment(
            get_db(), order_id, request.form.get("amount"), request.form.get("payment_type", ""),
            request.form.get("paid_date"), request.form.get("note"),
            punch_receipt=punch, is_correction=bool(request.form.get("is_correction")), receipts=receipts,
        )
        notice("success" if ok else "error", message)
        return redirect(url_for("dealer.order", order_id=order_id) + "#payments")

    @blueprint.route("/dealer/orders/<int:order_id>/payments/<int:payment_id>/delete", methods=["POST"])
    @access_required
    def delete_payment(order_id, payment_id):
        services.delete_payment(get_db(), order_id, payment_id)
        notice("success", "Платёж удалён.")
        return redirect(url_for("dealer.order", order_id=order_id) + "#payments")

    @blueprint.route("/dealer/orders/<int:order_id>/payments/<int:payment_id>/receipt/check", methods=["POST"])
    @access_required
    def check_receipt(order_id, payment_id):
        ok, message = services.check_receipt(get_db(), order_id, payment_id, receipts)
        notice("success" if ok else "error", message)
        return redirect(url_for("dealer.order", order_id=order_id) + "#payments")

    @blueprint.route("/dealer/orders/<int:order_id>/payments/<int:payment_id>/receipt/retry", methods=["POST"])
    @access_required
    def retry_receipt(order_id, payment_id):
        ok, message = services.retry_receipt(get_db(), order_id, payment_id, receipts)
        notice("success" if ok else "error", message)
        return redirect(url_for("dealer.order", order_id=order_id) + "#payments")

    @blueprint.route("/dealer/orders/<int:order_id>/payments/<int:payment_id>/receipt.pdf")
    @access_required
    def receipt_pdf(order_id, payment_id):
        if receipts is None:
            return "Чеки не подключены.", 404
        return receipts.pdf_response(get_db(), order_id, payment_id)

    @blueprint.route("/dealer/orders/<int:order_id>/delete", methods=["POST"])
    @access_required
    def delete_order(order_id):
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            order = repository.get_order(db, order_id)
            if order is not None:
                services.delete_order(db, order_id, forget_events)
        if order is None:
            notice("error", "Заказ не найден.")
            return redirect(list_url(ORDER_TYPE_EQUIPMENT))
        notice("success", "Заказ удалён.")
        return redirect(filtered_list_url(order["order_type"]))

    @blueprint.post("/dealer/orders/bulk-delete", defaults={"order_type": ORDER_TYPE_EQUIPMENT})
    @blueprint.post("/dealer/goods/bulk-delete", defaults={"order_type": ORDER_TYPE_GOODS})
    @access_required
    def bulk_delete_orders(order_type):
        target = filtered_list_url(order_type)
        values = request.form.getlist("order_id")
        if not values:
            notice("error", "Выберите хотя бы один заказ.")
            return redirect(target)
        if len(values) > 5000:
            notice("error", "За один раз можно удалить не более 5000 заказов.")
            return redirect(target)
        order_ids = set()
        for value in values:
            if not (value.isascii() and value.isdecimal() and len(value) <= 19 and 0 < int(value) <= 2**63 - 1):
                notice("error", "Список выбранных заказов повреждён. Обновите страницу.")
                return redirect(target)
            order_ids.add(int(value))
        db = get_db()
        with db:
            db.execute("BEGIN IMMEDIATE")
            for order_id in order_ids:
                order = repository.get_order(db, order_id)
                if order is None or order["order_type"] != order_type:
                    notice("error", "Некоторые выбранные заказы уже недоступны. Обновите страницу.")
                    return redirect(target)
            for order_id in order_ids:
                services.delete_order(db, order_id, forget_events)
        notice("success", f"Удалено заказов — {len(order_ids)}.")
        return redirect(target)

    @blueprint.route("/dealer/orders/<int:order_id>/tuning", methods=["POST"])
    @access_required
    def make_tuning_order(order_id):
        db = get_db()
        db.execute("BEGIN IMMEDIATE")
        row = repository.get_order_with_contact(db, order_id)
        if row is None or create_tuning_order is None or row["order_type"] != ORDER_TYPE_EQUIPMENT:
            return redirect(url_for("dealer.orders"))
        tuning_order_id = create_tuning_order(
            db, dict(row), [dict(i) for i in repository.list_items(db, order_id)], session.get("admin_id")
        )
        if tuning_order_id is None:
            notice("error", "В заказе нет лодки или мотора — заказ на тюнинг не создан.")
            return redirect(url_for("dealer.order", order_id=order_id))
        return redirect(tuning_order_url(tuning_order_id))

    # ---- price list

    @blueprint.route("/dealer/prices", methods=["GET", "POST"])
    @access_required
    def prices():
        db = get_db()
        catalog, known = catalog_maps(db)
        if request.method == "POST":
            error, saved = services.save_prices(
                db, list(zip(request.form.getlist("profile_id[]"), request.form.getlist("price[]"))), known
            )
            notice("error" if error else "success", error or "Прайс-лист сохранён.")
            return redirect(url_for("dealer.prices"))
        positions = repository.price_list_positions(db)
        listed = {row["id"] for row in positions}
        return render_template(
            "dealer/prices.html", active_page="dealer", sub_page="prices",
            positions=positions, item_kinds=ITEM_KINDS, notice=session.pop("dealer_notice", None),
            addable=[row for row in catalog if row["id"] not in listed],
        )

    @blueprint.route("/dealer/prices/add", methods=["POST"])
    @access_required
    def add_price():
        db = get_db()
        _, known = catalog_maps(db)
        error, message = services.add_to_price_list(db, request.form, known, create_profile)
        notice("error" if error else "success", error or message)
        return redirect(url_for("dealer.prices"))

    @blueprint.route("/dealer/prices/<int:profile_id>/remove", methods=["POST"])
    @access_required
    def remove_price(profile_id):
        ok, message = services.remove_from_price_list(get_db(), profile_id)
        notice("success" if ok else "error", message)
        return redirect(url_for("dealer.prices"))

    return blueprint
