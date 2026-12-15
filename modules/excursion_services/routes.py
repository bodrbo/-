"""Administrator routes for the excursion services catalog."""

from flask import Blueprint, redirect, render_template, request, session, url_for

from . import repository, services
from .constants import ACTIVITY_TYPES, SERVICE_TYPES


def create_blueprint(get_db, access_required, is_manager_view, boats, tuning_access_required):
    blueprint = Blueprint("excursion_services", __name__)

    @blueprint.route("/services/tuning")
    @tuning_access_required
    def tuning():
        return render_template(
            "excursion_services/index.html", active_page="services",
            service_workspace="tuning", manager_view=False,
        )

    def request_boats(db):
        return boats(db) if callable(boats) else boats

    def redirect_with_notice(message, success, section="group", anchor=None):
        session["excursion_services_notice"] = {
            "message": message,
            "type": "success" if success else "error",
        }
        location = url_for("excursion_services.index", section=section)
        if anchor:
            location += f"#{anchor}"
        return redirect(location)

    @blueprint.route("/services")
    @access_required
    def index():
        section = request.args.get("section", "group")
        if section not in SERVICE_TYPES and section != "goods":
            section = "group"
        db = get_db()
        catalog = repository.list_services(db)
        return render_template(
            "excursion_services/index.html",
            service_workspace="excursions",
            services=[
                service for service in catalog
                if service["service_type"] == section
            ],
            service_counts={
                service_type: sum(
                    service["service_type"] == service_type
                    for service in catalog
                )
                for service_type in SERVICE_TYPES
            },
            service_types=SERVICE_TYPES,
            activity_types=ACTIVITY_TYPES,
            section=section,
            boats=request_boats(db),
            notice=session.pop("excursion_services_notice", None),
            create_values=session.pop("excursion_services_create_values", {}),
            active_page="services",
            manager_view=is_manager_view(),
            addon_products=repository.list_addon_products(db),
            addon_services=catalog,
            addon_create_values=session.pop("excursion_addon_create_values", {}),
        )

    @blueprint.route("/services", methods=["POST"])
    @access_required
    def create_service():
        section = request.form.get("service_type", "group")
        db = get_db()
        submitted_form = request.form
        if session.get("demo_tenant_id"):
            submitted_form = request.form.copy()
            submitted_form.pop("tripster_id", None)
        success, message, result = services.create_service(
            db, submitted_form, request_boats(db)
        )
        if not success:
            session["excursion_services_create_values"] = result or {}
        return redirect_with_notice(
            message, success, section,
            f"service-{result}" if success else "new-service",
        )

    @blueprint.route("/services/<int:service_id>", methods=["POST"])
    @access_required
    def update_service(service_id):
        db = get_db()
        existing = repository.get_service(db, service_id)
        section = (
            existing["service_type"] if existing is not None else "group"
        )
        submitted_form = request.form
        if session.get("demo_tenant_id"):
            submitted_form = request.form.copy()
            submitted_form["tripster_id"] = (
                existing["tripster_id"] if existing is not None else ""
            ) or ""
        success, message, data = services.update_service(
            db, service_id, submitted_form, request_boats(db)
        )
        if success and data is not None:
            section = data["service_type"]
        return redirect_with_notice(
            message, success, section, f"service-{service_id}"
        )

    @blueprint.route("/services/goods", methods=["POST"])
    @access_required
    def create_addon_product():
        success, message, result = services.create_addon_product(
            get_db(), request.form
        )
        if not success:
            session["excursion_addon_create_values"] = result or {}
        return redirect_with_notice(
            message, success, "goods",
            f"product-{result}" if success else "new-product",
        )

    @blueprint.route("/services/goods/<int:product_id>", methods=["POST"])
    @access_required
    def update_addon_product(product_id):
        success, message, _data = services.update_addon_product(
            get_db(), product_id, request.form
        )
        return redirect_with_notice(
            message, success, "goods", f"product-{product_id}"
        )

    return blueprint
