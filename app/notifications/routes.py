from flask import (
    Blueprint,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.notifications.services import (
    get_unread_count,
    list_notifications_for_user,
    mark_all_notifications_read as mark_all_notifications_read_service,
    mark_notification_read as mark_notification_read_service,
)
from app.services.permissions import (
    _wants_json_response,
    get_current_user,
    login_required,
)

notifications_bp = Blueprint("notifications", __name__, url_prefix="/notifications")


def _serialize_notification(notification) -> dict:
    return {
        "id": notification.id,
        "ticket_id": notification.ticket_id,
        "ticket_reference": (
            notification.ticket.ticket_reference if notification.ticket else None
        ),
        "notification_type": notification.notification_type,
        "message": notification.message,
        "is_read": notification.is_read,
        "created_at": notification.created_at.isoformat() if notification.created_at else None,
        "read_at": notification.read_at.isoformat() if notification.read_at else None,
    }


@notifications_bp.get("")
@login_required
def list_notifications():
    raw_filter = (request.args.get("filter") or "all").strip().lower()
    active_filter = "unread" if raw_filter == "unread" else "all"
    page = request.args.get("page", default=1, type=int)

    result = list_notifications_for_user(
        user=g.current_user,
        unread_only=(active_filter == "unread"),
        page=page,
    )

    if _wants_json_response():
        return (
            jsonify(
                {
                    "notifications": [
                        _serialize_notification(item) for item in result["items"]
                    ],
                    "unread_count": result["unread_count"],
                    "filter": active_filter,
                    "page": result["page"],
                    "per_page": result["per_page"],
                    "total": result["total"],
                    "pages": result["pages"],
                }
            ),
            200,
        )

    return render_template(
        "notifications/index.html",
        notifications=result["items"],
        unread_count=result["unread_count"],
        active_filter=active_filter,
        pagination=result,
    )


@notifications_bp.get("/unread-count")
def unread_count_json():
    user = get_current_user()
    if user is None:
        return jsonify({"error": "Authentication required."}), 401
    return jsonify({"unread_count": get_unread_count(user)}), 200


@notifications_bp.post("/<int:notification_id>/read")
@login_required
def mark_notification_read(notification_id: int):
    notification, error_code, error_message = mark_notification_read_service(
        user=g.current_user,
        notification_id=notification_id,
    )

    if error_code is not None:
        if _wants_json_response():
            status_map = {
                "UNAUTHORIZED": 401,
                "NOT_FOUND": 404,
                "FORBIDDEN": 403,
            }
            return jsonify({"error": error_message}), status_map.get(error_code, 400)

        if error_code == "NOT_FOUND":
            return error_message, 404

        flash(error_message, "error")
        return redirect(url_for("notifications.list_notifications"))

    if _wants_json_response():
        return (
            jsonify(
                {
                    "notification": _serialize_notification(notification),
                    "unread_count": get_unread_count(g.current_user),
                }
            ),
            200,
        )

    return redirect(url_for("notifications.list_notifications"))


@notifications_bp.post("/read-all")
@login_required
def mark_all_notifications_read():
    updated_count, error = mark_all_notifications_read_service(g.current_user)
    if error:
        if _wants_json_response():
            return jsonify({"error": error}), 401
        flash(error, "error")
        return redirect(url_for("auth.login"))

    if _wants_json_response():
        return jsonify({"updated_count": updated_count, "unread_count": 0}), 200

    flash("All notifications marked as read.", "success")
    return redirect(url_for("notifications.list_notifications"))
