from functools import wraps

from flask import flash, g, jsonify, redirect, request, url_for

ROLE_USER = "USER"
ROLE_TECHNICIAN = "TECHNICIAN"
ROLE_ADMIN = "ADMIN"
VALID_ROLES = (ROLE_USER, ROLE_TECHNICIAN, ROLE_ADMIN)


def get_current_user():
    """Return the validated, active user bound to the current request, or None."""

    user = getattr(g, "current_user", None)
    if user is None or not getattr(user, "is_active", False):
        return None
    return user


def has_role(user, *allowed_roles):
    """Check whether a user is active and holds one of the allowed roles."""

    if user is None or not getattr(user, "is_active", False):
        return False
    normalized_roles = {role.upper() for role in allowed_roles if role}
    return getattr(user, "role", None) in normalized_roles


def is_admin(user):
    return has_role(user, ROLE_ADMIN)


def is_technician(user):
    return has_role(user, ROLE_TECHNICIAN)


def is_requester(user):
    return has_role(user, ROLE_USER)


def _get_ticket_owner_id(ticket):
    if hasattr(ticket, "created_by"):
        return getattr(ticket, "created_by", None)
    return getattr(ticket, "requester_id", None)


def _get_ticket_assignee_id(ticket):
    if hasattr(ticket, "assigned_to"):
        return getattr(ticket, "assigned_to", None)
    return getattr(ticket, "assigned_to_id", None)


def _is_access_revoked(user_id, ticket_id) -> bool:
    if not user_id or not ticket_id:
        return False

    from app.models import TicketAccessRevocation

    return (
        TicketAccessRevocation.query
        .filter_by(ticket_id=ticket_id, user_id=user_id)
        .first()
        is not None
    )


def can_view_ticket(user, ticket, *, retained_technician_ids=None):
    """Determine ticket access from current assignment and retained history."""

    current = user if user is not None else get_current_user()

    if (
        current is None
        or not getattr(current, "is_active", False)
        or ticket is None
    ):
        return False

    if current.role == ROLE_ADMIN:
        return True

    if current.role == ROLE_USER:
        return _get_ticket_owner_id(ticket) == current.id

    if current.role != ROLE_TECHNICIAN:
        return False

    assignee_id = _get_ticket_assignee_id(ticket)

    # A current assignment always grants access, even if an older
    # retained-access revocation exists.
    if assignee_id == current.id:
        return True

    if assignee_id is None and getattr(ticket, "status", None) == "OPEN":
        return True

    ticket_id = getattr(ticket, "id", None)

    if ticket_id is None:
        return current.id in set(retained_technician_ids or ())

    # Revocation only blocks retained access, not current assignment.
    if _is_access_revoked(current.id, ticket_id):
        return False

    from app.models import AssignmentHistory

    previously_assigned = (
        AssignmentHistory.query
        .filter_by(
            ticket_id=ticket_id,
            from_technician_id=current.id,
        )
        .first()
        is not None
    )

    if previously_assigned:
        return True

    # Preserve compatibility with callers that explicitly provide
    # retained technician IDs.
    return current.id in set(retained_technician_ids or ())


def can_manage_users(user):
    return is_admin(user)


def can_manage_categories(user):
    return is_admin(user)


def _wants_json_response():
    return (
        request.path.startswith("/api/")
        or request.accept_mimetypes.best_match(["application/json", "text/html"])
        == "application/json"
    )


def _unauthorized_response(message="You are not authorized to access this resource."):
    if _wants_json_response():
        return jsonify({"error": message}), 403
    flash(message, "error")
    if "main.dashboard" in current_app_endpoint_map():
        return redirect(url_for("main.dashboard"))
    return redirect(url_for("auth.login"))


def current_app_endpoint_map():
    from flask import current_app

    return current_app.view_functions


def login_required(view_func):
    """Require a valid, active authenticated user on the request."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        user = get_current_user()
        if user is None:
            if _wants_json_response():
                return jsonify({"error": "Authentication required."}), 401
            flash("Please log in to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


login_required_session = login_required


def roles_required(*allowed_roles):
    """Enforce server-side role and active-account checks for protected views."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not has_role(user, *allowed_roles):
                return _unauthorized_response()
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def require_permission(predicate, message="You are not authorized to perform this action."):
    """Enforce an arbitrary server-side authorization predicate on the current user."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            user = get_current_user()
            if not predicate(user):
                return _unauthorized_response(message)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
