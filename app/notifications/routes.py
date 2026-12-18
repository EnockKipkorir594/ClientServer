from flask import Blueprint, flash, g, redirect, render_template, url_for

from app.extensions import db
from app.models import Notification
from app.models.ticket import utc_now
from app.services.permissions import login_required

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


@notifications_bp.get("")
@login_required
def list_notifications():
    items = (
        Notification.query.filter_by(user_id=g.current_user.id)
        .order_by(Notification.is_read.asc(), Notification.created_at.desc(), Notification.id.desc())
        .all()
    )
    unread_count = sum(1 for n in items if not n.is_read)
    return render_template(
        "notifications/index.html",
        notifications=items,
        unread_count=unread_count,
    )


@notifications_bp.post("/<int:notification_id>/read")
@login_required
def mark_notification_read(notification_id: int):
    notif = db.get_or_404(Notification, notification_id)
    if notif.user_id != g.current_user.id:
        flash("You cannot modify another user's notification.", "error")
        return redirect(url_for("notifications.list_notifications"))
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = utc_now()
        db.session.commit()
    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.post("/read-all")
@login_required
def mark_all_notifications_read():
    unread = Notification.query.filter_by(user_id=g.current_user.id, is_read=False).all()
    now = utc_now()
    for notif in unread:
        notif.is_read = True
        notif.read_at = now
    if unread:
        db.session.commit()
    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications.list_notifications"))
