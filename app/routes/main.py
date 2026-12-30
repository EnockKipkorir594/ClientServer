from flask import (
    Blueprint,
    flash,
    g,
    redirect,
    render_template,
    session,
    url_for,
)

from app.auth.services import revoke_server_session
from app.services.permissions import (
    ROLE_ADMIN,
    ROLE_TECHNICIAN,
    ROLE_USER,
    login_required,
    roles_required,
)
from app.tickets.services import list_tickets_for_actor

main_bp = Blueprint("main", __name__)


@main_bp.get("/")
def index():
    return render_template("index.html")


@main_bp.get("/dashboard")
@login_required
def dashboard():
    """Redirect authenticated users to the dashboard for their role."""

    endpoint_by_role = {
        ROLE_USER: "main.requester_dashboard",
        ROLE_TECHNICIAN: "main.technician_dashboard",
        ROLE_ADMIN: "main.admin_dashboard",
    }

    endpoint = endpoint_by_role.get(g.current_user.role)

    if endpoint is None:
        token = session.get("server_session_token")

        if token:
            revoke_server_session(token, reason="INVALID_ROLE")

        session.clear()

        flash(
            "Your account has an invalid role. Please contact an administrator.",
            "error",
        )
        return redirect(url_for("auth.login"))

    return redirect(url_for(endpoint))


@main_bp.get("/dashboard/requester")
@roles_required(ROLE_USER)
def requester_dashboard():
    tickets = list_tickets_for_actor(actor=g.current_user)

    return render_template(
        "dashboard.html",
        user=g.current_user,
        dashboard_type="requester",
        tickets=tickets,
    )


@main_bp.get("/dashboard/technician")
@roles_required(ROLE_TECHNICIAN)
def technician_dashboard():
    tickets = list_tickets_for_actor(actor=g.current_user)
    unassigned_tickets = list_tickets_for_actor(
        actor=g.current_user,
        only_unassigned=True,
    )

    return render_template(
        "dashboard.html",
        user=g.current_user,
        dashboard_type="technician",
        tickets=tickets,
        unassigned_tickets=unassigned_tickets,
    )


@main_bp.get("/dashboard/admin")
@roles_required(ROLE_ADMIN)
def admin_dashboard():
    return render_template(
        "dashboard.html",
        user=g.current_user,
        dashboard_type="admin",
    )
