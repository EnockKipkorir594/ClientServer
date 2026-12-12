from app.extensions import db

from app.models.access_revocation import TicketAccessRevocation
from app.models.assignment import AssignmentHistory
from app.models.attachment import Attachment
from app.models.audit_log import AuditLog
from app.models.category import Category
from app.models.comment import Comment
from app.models.notification import Notification
from app.models.resolution import Resolution, ResolutionResponse
from app.models.server_session import ServerSession
from app.models.status_history import StatusHistory
from app.models.ticket import Ticket
from app.models.ticket_history import TicketHistory
from app.models.user import User

ROLES = ("USER", "TECHNICIAN", "ADMIN")


__all__ = [
    "db",
    "ROLES",
    "User",
    "ServerSession",
    "Category",
    "Ticket",
    "TicketHistory",
    "StatusHistory",
    "AssignmentHistory",
    "Attachment",
    "Resolution",
    "ResolutionResponse",
    "Comment",
    "Notification",
    "AuditLog",
    "TicketAccessRevocation",
]
