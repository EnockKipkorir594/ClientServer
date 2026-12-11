
from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.auth.services import (
    authenticate_user,
    create_server_session,
    register_requester,
    revoke_server_session,
    validate_server_session,
)




auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


@auth_bp.before_app_request
def load_authenticated_user():
    """Resolve the current user from the server-side session."""

    g.current_user = None

    token = session.get("server_session_token")

    if not token:
        return

    user = validate_server_session(token)

    if user is None:
        session.clear()
        return

    g.current_user = user


@auth_bp.get("/register")
def register():
    return render_template("auth/register.html")


@auth_bp.post("/register")
def register_post():
    user, error = register_requester(
        full_name=request.form.get("full_name", ""),
        email=request.form.get("email", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
    )

    if error:
        flash(error, "error")
        return redirect(url_for("auth.register"))

    flash("Account created. Please log in.", "success")
    return redirect(url_for("auth.login"))


@auth_bp.get("/login")
def login():
    return render_template("auth/login.html")


@auth_bp.post("/login")
def login_post():
    user, error = authenticate_user(
        email=request.form.get("email", ""),
        password=request.form.get("password", ""),
    )

    if error:
        flash(error, "error")
        return redirect(url_for("auth.login"))

    token = create_server_session(user)

    # Preserve the CSRF token before clearing the old session.
    csrf_token = session.get("csrf_token")

    # Clear previous browser session data.
    session.clear()

    # Restore the CSRF token in the new session.
    if csrf_token:
        session["csrf_token"] = csrf_token

    # Establish the new authenticated session.
    session["server_session_token"] = token
    session.permanent = True

    flash(f"Welcome back, {user.full_name}.", "success")

    # Temporary destination until the dashboard module is implemented.
    return redirect(url_for("auth.login"))


@auth_bp.post("/logout")
def logout():
    token = session.get("server_session_token")

    if token:
        revoke_server_session(token, reason="LOGOUT")

    session.clear()

    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
