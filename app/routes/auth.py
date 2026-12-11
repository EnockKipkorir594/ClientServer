from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from app.services.auth_service import authenticate_user, register_requester
from app.services.permissions import login_required, roles_required

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")

__all__ = ["auth_bp", "login_required", "roles_required"]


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
