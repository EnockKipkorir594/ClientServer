from functools import wraps
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from app.services.auth_service import authenticate_user, register_requester

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "warning")
            return redirect(url_for("auth.login", next=request.path))
        return view_func(*args, **kwargs)

    return wrapped


def roles_required(*allowed_roles):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user or not user.is_active or user.role not in allowed_roles:
                flash("You are not authorized to access this resource.", "error")
                return redirect(url_for("main.dashboard"))
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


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

    preserved_csrf = session.get("csrf_token")
    session.clear()
    if preserved_csrf:
        session["csrf_token"] = preserved_csrf
    session["user_id"] = user.id
    session["user_name"] = user.full_name
    session["user_role"] = user.role
    session.permanent = True

    flash(f"Welcome back, {user.full_name}.", "success")
    return redirect(url_for("main.dashboard"))


@auth_bp.post("/logout")
def logout():
    preserved_csrf = session.get("csrf_token")
    session.clear()
    if preserved_csrf:
        session["csrf_token"] = preserved_csrf
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
