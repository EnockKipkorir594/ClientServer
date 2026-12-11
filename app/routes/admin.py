from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from app.models import ROLES, Ticket
from app.services.admin_service import list_all_users, update_user_role, update_user_status
from app.services.permissions import ROLE_ADMIN, roles_required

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
    )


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
    )
    if error:
        flash(error, "error")
    else:
        state_label = "active" if target.is_active else "deactivated"
        flash(f"Account {target.email} is now {state_label}.", "success")
    return redirect(url_for("admin.users_list"))
