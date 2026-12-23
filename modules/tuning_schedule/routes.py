"""Administrator routes for the tuning-center work schedule — a day-based
roster + task calendar, alongside (not instead of) the excursion schedule's
routes.py. See modules/tuning_schedule/services.py for why task creation
funnels through app.py's own tuning_item_assignments helpers rather than
reimplementing them."""

import datetime as dt

from flask import Blueprint, jsonify, redirect, render_template, request, session, url_for

from . import repository, services, zones, personal, work_allocations


def create_tuning_schedule_blueprint(
    get_db,
    access_required,
    manage_required,
    avatar_url,
    create_order_assignment,
    update_order_assignment_status,
    pay_free_task,
    assignment_status_choices,
    reassign_order_assignment=None,
    reminder_recipients=None,
    update_order_assignment_terms=None,
    revoke_order_assignment=None,
    order_status_labels=None,
):
    blueprint = Blueprint("tuning_schedule", __name__)
    assignment_status_values = {choice["value"] for choice in assignment_status_choices}

    def redirect_to_day(day):
        return redirect(url_for("tuning_schedule.index", date=day))

    def wants_json():
        """The task windows submit with fetch(): they get the verdict as JSON
        (an error is shown inside the window, so nothing typed is lost)."""
        return request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def respond(success, message, day):
        if wants_json():
            if success:
                set_notice(message, True)  # shown on the page that opens next
            return jsonify({
                "ok": bool(success), "message": message,
                "redirect": url_for("tuning_schedule.index", date=day),
            }), (200 if success else 400)
        set_notice(message, success)
        return redirect_to_day(day)

    def set_notice(message, success):
        session["schedule_notice"] = {
            "message": message,
            "type": "success" if success else "error",
        }

    @blueprint.route("/schedule/tuning")
    @access_required
    def index():
        db = get_db()
        day = services.parse_day(request.args.get("date"))
        try:
            # ghost cards of deleted order tasks go; period tasks of people who
            # are on the shift this day but have no card yet get their days
            # (both idempotent, and never block the page)
            services.drop_orphan_tasks(db)
            services.place_pending_period_tasks(db, day.isoformat())
        except Exception:
            db.rollback()
        context = services.day_view(db, day)
        for employee in context["crew"]:
            employee["avatar_url"] = avatar_url(employee["name"])
        person_id = request.args.get("employee", type=int)
        person = next((e for e in context["crew"] if e["id"] == person_id), None)
        personal_mode = "todos" if person and request.args.get("view") == "todos" else "calendar"
        if person:
            context["day_crew"] = [person]
            context["leftover_tasks"] = [t for t in context["leftover_tasks"] if t["employee_name"] == person["name"]]
        calendar = services.calendar_view(db, day, context["day_crew"])
        linkable_orders = repository.list_linkable_orders(db)
        return render_template(
            "schedule/tuning_index.html",
            **context,
            **calendar,
            active_page="schedule",
            sub_page="tuning",
            day=day,
            day_label=services.day_label(day),
            previous_day=(day - dt.timedelta(days=1)).isoformat(),
            next_day=(day + dt.timedelta(days=1)).isoformat(),
            today=dt.date.today().isoformat(),
            linkable_orders=linkable_orders,
            backlog=services.backlog_view(db, linkable_orders),
            person=person, personal_mode=personal_mode,
            day_todos=personal.list_todos(db, person["name"], day.isoformat()) if person else [],
            zone_categories=zones.categories(db),
            day_zones=zones.day_zones(db, day.isoformat()),
            order_status_labels=order_status_labels or {},
            reminder_recipients=reminder_recipients(db) if reminder_recipients else [],
            editor_employees=[
                {"name": employee["name"], "is_admin": services.ADMIN_POSITION in employee["positions"]}
                for employee in context["crew"]
            ],
            assignment_statuses=assignment_status_choices,
            notice=session.pop("schedule_notice", None),
        )

    @blueprint.route("/schedule/tuning/crew", methods=["POST"])
    @manage_required
    def add_crew_member():
        day = services.parse_day(request.form.get("work_date"))
        success, message = services.add_day_crew_members(
            get_db(), day, services.parse_employee_ids(request.form),
            request.form.get("shift_start"), request.form.get("shift_end"),
        )
        set_notice(message, success)
        return redirect_to_day(day.isoformat())

    @blueprint.route("/schedule/tuning/crew/<int:employee_id>/hours", methods=["POST"])
    @manage_required
    def set_shift_hours(employee_id):
        day = services.parse_day(request.form.get("work_date"))
        success, message = services.set_shift_hours(
            get_db(), day, employee_id,
            request.form.get("shift_start"), request.form.get("shift_end"),
        )
        set_notice(message, success)
        return redirect_to_day(day.isoformat())

    @blueprint.route("/schedule/tuning/crew/<int:employee_id>/remove", methods=["POST"])
    @manage_required
    def remove_crew_member(employee_id):
        day = services.parse_day(request.form.get("work_date"))
        success, message = services.remove_day_crew_member(get_db(), day, employee_id)
        set_notice(message, success)
        return redirect_to_day(day.isoformat())

    @blueprint.route("/schedule/tuning/orders/<int:order_id>/items")
    @manage_required
    def order_items(order_id):
        return jsonify({
            "items": [
                dict(row) for row in repository.list_order_work_items(get_db(), order_id)
            ]
        })

    def _collect_day_rows(form):
        """A single-day task submits work_date/start_time/planned_hours; a
        multi-day one submits parallel work_date[]/start_time[]/
        planned_hours[] rows, one per day the admin filled in (each day
        of a "Период выполнения" gets its own start time)."""
        dates = form.getlist("work_date[]") or (
            [form.get("work_date")] if form.get("work_date") else []
        )
        start_times = form.getlist("start_time[]") or (
            [form.get("start_time")] if form.get("start_time") else []
        )
        hours = form.getlist("planned_hours[]") or (
            [form.get("planned_hours")] if form.get("planned_hours") else []
        )
        return list(zip(dates, start_times, hours))

    @blueprint.route("/schedule/tuning/tasks", methods=["POST"])
    @manage_required
    def create_task():
        db = get_db()
        day = services.parse_day(request.form.get("return_date")).isoformat()
        employee_name = request.form.get("employee_name", "")
        rate = request.form.get("rate", "")
        comment = request.form.get("comment", "")
        day_rows = _collect_day_rows(request.form)
        order_item_id = request.form.get("order_item_id", "").strip()
        order_id = request.form.get("order_id", "").strip()

        try:
            allocation_hours = sum(float(str(h).replace(",", ".")) for _d, _s, h in day_rows)
            allocation_values = work_allocations.clean(db, request.form, int(order_id) if order_id else None, allocation_hours)
        except (ValueError, TypeError) as error:
            return respond(False, str(error), day)

        if order_item_id and order_id and not allocation_values:
            try:
                item = repository.get_order_item(db, int(order_id), int(order_item_id))
            except ValueError:
                item = None
            if item is None:
                return respond(False, "Работа не найдена в заказе.", day)
            title = request.form.get("title", "")
            success, message, _task_id = services.create_linked_task(
                db, item, employee_name, rate, comment, day_rows,
                create_order_assignment, title=title,
            )
            if success:
                # more people on the same work: each gets their own order task
                # over the same days (the way the board hands one work to several)
                for extra_name, extra_rate, extra_hours in services.collect_extra_participants(request.form):
                    own_hours = None
                    if str(extra_hours or "").strip():
                        try:
                            own_hours = float(str(extra_hours).strip().replace(",", "."))
                        except ValueError:
                            own_hours = None
                    extra_ok, extra_message, _extra_id = services.create_linked_task(
                        db, item, extra_name, extra_rate, comment,
                        services.scaled_day_rows(day_rows, own_hours),
                        create_order_assignment, title=title,
                    )
                    if not extra_ok:
                        message += f" {extra_name}: {extra_message}"
        else:
            title = request.form.get("title", "")
            try:
                project_id = int(order_id) if order_id else None
            except ValueError:
                project_id = None
            if order_id and project_id is None:
                return respond(False, "Проект не найден.", day)
            success, message, _task_id = services.create_free_task(
                db, employee_name, title, rate, comment, day_rows, project_id,
                extras=services.collect_extra_participants(request.form),
            )
        if success:
            work_allocations.save(db, _task_id, allocation_values)
            # a task placed from «Входящие» leaves the inbox
            backlog_id = request.form.get("backlog_id", "").strip()
            if backlog_id.isdigit():
                services.delete_backlog_item(db, int(backlog_id))
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/backlog", methods=["POST"])
    @manage_required
    def add_backlog():
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.add_backlog_items(
            get_db(), request.form.get("titles"), request.form.get("order_id"),
            request.form.get("employee_name"), request.form.get("est_hours"),
            request.form.get("comment"),
        )
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/backlog/<int:item_id>/update", methods=["POST"])
    @manage_required
    def update_backlog(item_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.update_backlog_item(get_db(), item_id, request.form)
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/backlog/<int:item_id>/complete", methods=["POST"])
    @manage_required
    def complete_backlog(item_id):
        db = get_db()
        cursor = db.execute(
            "UPDATE tuning_schedule_backlog SET status = 'done' WHERE id = ?", (item_id,)
        )
        db.commit()
        if not cursor.rowcount:
            return jsonify({"ok": False, "message": "Задача не найдена."}), 404
        return jsonify({"ok": True})

    @blueprint.route("/schedule/tuning/backlog/<int:item_id>/delete", methods=["POST"])
    @manage_required
    def delete_backlog(item_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.delete_backlog_item(get_db(), item_id)
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/breaks", methods=["POST"])
    @manage_required
    def add_break():
        day = services.parse_day(request.form.get("work_date"))
        success, message = services.add_breaks(
            get_db(), day, request.form.get("employee_id"),
            request.form.get("start_time"), request.form.get("end_time"),
            for_all=request.form.get("for_all") == "1", day_off=request.form.get("day_off") == "1",
        )
        return respond(success, message, day.isoformat())

    @blueprint.route("/schedule/tuning/breaks/<int:break_id>/update", methods=["POST"])
    @manage_required
    def update_break(break_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.update_break(
            get_db(), break_id, request.form.get("start_time"), request.form.get("end_time")
        )
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/breaks/<int:break_id>/delete", methods=["POST"])
    @manage_required
    def delete_break(break_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.delete_break(get_db(), break_id)
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/tasks/<int:task_id>/days", methods=["POST"])
    @manage_required
    def add_task_day(task_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.add_task_day(
            get_db(), task_id,
            request.form.get("work_date", ""), request.form.get("start_time", ""),
            request.form.get("planned_hours", ""),
        )
        set_notice(message, success)
        return redirect_to_day(day)

    @blueprint.route(
        "/schedule/tuning/tasks/<int:task_id>/days/<int:day_id>/move", methods=["POST"]
    )
    @manage_required
    def move_task_card(task_id, day_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"ok": False, "message": "Некорректный запрос."}), 400
        success, message, card = services.move_task_card(
            get_db(), task_id, day_id,
            payload.get("start_time"), payload.get("target_employee_id"),
            reassign_order_assignment or (lambda *_args: (False, "Передача недоступна.")),
            raw_source_employee=payload.get("source_employee"),
        )
        if not success:
            return jsonify({"ok": False, "message": message}), 400
        return jsonify({"ok": True, "message": message, "card": card})

    @blueprint.route(
        "/schedule/tuning/tasks/<int:task_id>/days/<int:day_id>/remove", methods=["POST"]
    )
    @manage_required
    def remove_task_day(task_id, day_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.remove_task_day(get_db(), task_id, day_id)
        set_notice(message, success)
        return redirect_to_day(day)

    @blueprint.route("/schedule/tuning/tasks/<int:task_id>/update", methods=["POST"])
    @manage_required
    def update_task(task_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        hooks = {
            "reassign": reassign_order_assignment or (lambda *_args: (False, "Передача недоступна.")),
            "terms": update_order_assignment_terms or (lambda *_args: (False, "Изменение недоступно.")),
            "update_status": update_order_assignment_status,
            "pay_free_task": pay_free_task,
            "create_assignment": create_order_assignment,
            "statuses": assignment_status_values,
        }
        db = get_db()
        task = repository.get_task(db, task_id)
        try:
            order_id = repository.get_assignment_order_id(db, task["assignment_id"]) if task and task["assignment_id"] else request.form.get("order_id")
            hours = sum(float(str(h).replace(",", ".")) for h in request.form.getlist("planned_hours[]"))
            allocations = work_allocations.clean(db, request.form, int(order_id) if order_id else None, hours)
        except (ValueError, TypeError) as error:
            return respond(False, str(error), day)
        success, message = services.update_task(db, task_id, request.form, hooks)
        if success:
            work_allocations.save(db, task_id, allocations)
        return respond(success, message, day)

    @blueprint.route("/schedule/tuning/tasks/<int:task_id>/delete", methods=["POST"])
    @manage_required
    def delete_task(task_id):
        day = services.parse_day(request.form.get("return_date")).isoformat()
        success, message = services.delete_task(
            get_db(), task_id,
            revoke_order_assignment or (lambda *_args: (False, "Удаление недоступно.")),
        )
        if wants_json():
            return jsonify({"ok": bool(success), "message": message}), (200 if success else 400)
        set_notice(message, success)
        return redirect_to_day(day)

    @blueprint.route("/schedule/tuning/tasks/<int:task_id>/status", methods=["POST"])
    @manage_required
    def set_task_status(task_id):
        # The calendar card's status picker posts JSON; the old form posts
        # a regular form and gets a redirect.
        payload = request.get_json(silent=True) if request.is_json else None
        status = str(
            (payload or {}).get("status", "") if payload is not None
            else request.form.get("status", "")
        ).strip()
        if payload is not None:
            if status not in assignment_status_values:
                return jsonify({"ok": False, "message": "Некорректный статус."}), 400
            success, message = services.set_task_status(
                get_db(), task_id, status, pay_free_task, update_order_assignment_status,
            )
            if not success:
                return jsonify({"ok": False, "message": message}), 400
            label = next(
                (choice["label"] for choice in assignment_status_choices if choice["value"] == status),
                status,
            )
            return jsonify({"ok": True, "message": message, "status": status, "label": label})
        day = services.parse_day(request.form.get("return_date")).isoformat()
        if status not in assignment_status_values:
            set_notice("Некорректный статус.", False)
            return redirect_to_day(day)
        success, message = services.set_task_status(
            get_db(), task_id, status, pay_free_task, update_order_assignment_status,
        )
        set_notice(message, success)
        return redirect_to_day(day)

    zones.register_routes(blueprint, get_db, manage_required)
    personal.register_routes(blueprint, get_db, manage_required, {
        "reassign": reassign_order_assignment or (lambda *_args: (False, "Передача недоступна.")),
        "terms": update_order_assignment_terms or (lambda *_args: (False, "Изменение недоступно.")),
        "update_status": update_order_assignment_status, "pay_free_task": pay_free_task,
        "create_assignment": create_order_assignment, "statuses": assignment_status_values,
    })
    return blueprint
