from datetime import datetime, time, timezone
from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)
from app.models import AuditLog, ROLES, Ticket, User
from app.extensions import db
from app.services.admin_service import (
    list_all_users,
    provision_staff_user,
    update_user_role,
    update_user_status,
)
from app.services.category_service import (
    create_category,
    deactivate_category,
    list_categories,
    rename_category,
)
from app.services.audit_service import list_audit_events
from app.services.permissions import ROLE_ADMIN, roles_required
from app.services.admin_session_service import (
    list_user_active_sessions,
    revoke_user_session,
)
from app.services.technician_service import (
    list_technician_workloads,
    list_retained_technicians_for_ticket,
    revoke_retained_technician_access,
)

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.get("/users")
@roles_required(ROLE_ADMIN)
def users_list():
    users = list_all_users()
    stats = {
        "total_users": len(users),
        "total_tickets": Ticket.query.count(),
        "open_tickets": Ticket.query.filter_by(status="OPEN").count(),
        "resolved_tickets": Ticket.query.filter_by(status="RESOLVED").count(),
    }
    return render_template(
        "admin/users.html",
        users=users,
        roles=ROLES,
        stats=stats,
        user=g.current_user,
        categories=list_categories(),
    )


@admin_bp.get("/technicians")
@roles_required(ROLE_ADMIN)
def technician_workloads():
    workloads, error = list_technician_workloads(
        admin=g.current_user
    )

    if error:
        flash(error, "error")
        return redirect(url_for("admin.users_list"))

    return render_template(
        "admin/technicians.html",
        workloads=workloads,
    )


@admin_bp.post("/tickets/<int:ticket_id>/technicians/<int:technician_id>/revoke")
@roles_required(ROLE_ADMIN)
def revoke_retained_technician_post(ticket_id, technician_id):
    revocation, error = revoke_retained_technician_access(
        admin=g.current_user,
        ticket_id=ticket_id,
        technician_id=technician_id,
        reason=request.form.get("reason", ""),
    )

    if error:
        flash(error, "error")
    else:
        flash(
            "Retained technician access revoked successfully.",
            "success",
        )

    return redirect(url_for("tickets.ticket_detail", ticket_id=ticket_id))


@admin_bp.post("/users/staff")
@roles_required(ROLE_ADMIN)
def provision_staff_post():
    staff, error = provision_staff_user(
        admin=g.current_user,
        full_name=request.form.get("full_name", ""),
        email=request.form.get("email", ""),
        password=request.form.get("password", ""),
        role=request.form.get("role", ""),
    )

    if error:
        flash(error, "error")
    else:
        flash(
            f"Staff account created for {staff.email} ({staff.role}).",
            "success",
        )

    return redirect(url_for("admin.users_list"))


@admin_bp.post("/users/<int:user_id>/role")
@roles_required(ROLE_ADMIN)
def update_role_post(user_id: int):
    target, error, _ = update_user_role(
        admin=g.current_user,
        target_user_id=user_id,
        new_role=request.form.get("role", ""),
    )
    if error:
        flash(error, "error")
    else:
        flash(f"Updated {target.email} role to {target.role}.", "success")
    return redirect(url_for("admin.users_list"))


@admin_bp.post("/users/<int:user_id>/status")
@roles_required(ROLE_ADMIN)
def update_status_post(user_id: int):
    raw_active = request.form.get("is_active", "").strip().lower()
    desired_active = raw_active in ("1", "true", "active", "yes")

    target, error, _ = update_user_status(
        admin=g.current_user,
        target_user_id=user_id,
        is_active=desired_active,
        reason=request.form.get("reason", ""),
    )

    if error:
        flash(error, "error")
    else:
        state_label = "active" if target.is_active else "deactivated"
        flash(f"Account {target.email} is now {state_label}.", "success")

    return redirect(url_for("admin.users_list"))


@admin_bp.post("/categories")
@roles_required(ROLE_ADMIN)
def create_category_post():
    category, error, _ = create_category(
        admin=g.current_user,
        name=request.form.get("name", ""),
    )

    if error:
        flash(error, "error")
    else:
        flash(f"Category '{category.name}' created.", "success")

    return redirect(url_for("admin.users_list"))


@admin_bp.post("/categories/<int:category_id>/rename")
@roles_required(ROLE_ADMIN)
def rename_category_post(category_id: int):
    category, error, _ = rename_category(
        admin=g.current_user,
        category_id=category_id,
        name=request.form.get("name", ""),
    )

    if error:
        flash(error, "error")
    else:
        flash(f"Category renamed to '{category.name}'.", "success")

    return redirect(url_for("admin.users_list"))


@admin_bp.post("/categories/<int:category_id>/deactivate")
@roles_required(ROLE_ADMIN)
def deactivate_category_post(category_id: int):
    category, error, _ = deactivate_category(
        admin=g.current_user,
        category_id=category_id,
    )

    if error:
        flash(error, "error")
    else:
        flash(f"Category '{category.name}' deactivated.", "success")

    return redirect(url_for("admin.users_list"))

@admin_bp.get("/audit")
@roles_required(ROLE_ADMIN)
def audit_list():
    action = request.args.get("action", "").strip()
    actor_filter = request.args.get("actor", "").strip()
    target_type = request.args.get("target_type", "").strip()
    target_id_raw = request.args.get("target_id", "").strip()
    date_from_raw = request.args.get("date_from", "").strip()
    date_to_raw = request.args.get("date_to", "").strip()

    actor_id = None
    actor_type = None
    target_id = None
    date_from = None
    date_to = None

    if actor_filter == "SYSTEM":
        actor_type = "SYSTEM"
    elif actor_filter:
        try:
            actor_id = int(actor_filter)
        except ValueError:
            flash("Invalid actor filter.", "error")

    if target_id_raw:
        try:
            target_id = int(target_id_raw)
        except ValueError:
            flash("Invalid target ID filter.", "error")

    try:
        if date_from_raw:
            parsed = datetime.strptime(date_from_raw, "%Y-%m-%d").date()
            date_from = datetime.combine(
                parsed, time.min, tzinfo=timezone.utc
            )

        if date_to_raw:
            parsed = datetime.strptime(date_to_raw, "%Y-%m-%d").date()
            date_to = datetime.combine(
                parsed, time.max, tzinfo=timezone.utc
            )

        if date_from and date_to and date_from > date_to:
            raise ValueError

    except ValueError:
        flash("Invalid date range. Check the dates and try again.", "error")
        date_from = None
        date_to = None

    try:
        page = max(1, int(request.args.get("page", 1)))
    except (TypeError, ValueError):
        page = 1

    pagination, error = list_audit_events(
        admin=g.current_user,
        action=action or None,
        actor_id=actor_id,
        actor_type=actor_type,
        target_type=target_type or None,
        target_id=target_id,
        date_from=date_from,
        date_to=date_to,
        page=page,
    )

    if error:
        flash(error, "error")
        return redirect(url_for("admin.users_list"))

    users = User.query.order_by(User.full_name.asc()).all()
    actor_names = {
        user.id: f"{user.full_name} ({user.email})"
        for user in users
    }

    actions = [
        row[0]
        for row in db.session.query(AuditLog.action)
        .distinct()
        .order_by(AuditLog.action.asc())
        .all()
    ]

    target_types = [
        row[0]
        for row in db.session.query(AuditLog.target_type)
        .filter(AuditLog.target_type.isnot(None))
        .distinct()
        .order_by(AuditLog.target_type.asc())
        .all()
    ]

    return render_template(
        "admin/audit.html",
        pagination=pagination,
        actor_names=actor_names,
        users=users,
        actions=actions,
        target_types=target_types,
        filters={
            "action": action,
            "actor": actor_filter,
            "target_type": target_type,
            "target_id": target_id_raw,
            "date_from": date_from_raw,
            "date_to": date_to_raw,
        },
    )


@admin_bp.get("/users/<int:user_id>/sessions")
@roles_required(ROLE_ADMIN)
def user_sessions(user_id: int):
    sessions, error, status = list_user_active_sessions(
        admin=g.current_user,
        target_user_id=user_id,
    )

    if error:
        flash(error, "error")
        return redirect(url_for("admin.users_list"))

    target = db.session.get(User, user_id)

    return render_template(
        "admin/sessions.html",
        target=target,
        sessions=sessions,
    )


@admin_bp.post("/users/<int:user_id>/sessions/<int:session_id>/revoke")
@roles_required(ROLE_ADMIN)
def revoke_user_session_post(user_id: int, session_id: int):
    session_record, error, status = revoke_user_session(
        admin=g.current_user,
        target_user_id=user_id,
        session_id=session_id,
        reason=request.form.get("reason", ""),
    )

    if error:
        flash(error, "error")
    else:
        flash(
            f"Session {session_record.id} revoked successfully.",
            "success",
        )

    return redirect(
        url_for("admin.user_sessions", user_id=user_id)
    )