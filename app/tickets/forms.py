CATEGORIES = (
    "Hardware",
    "Software",
    "Network and Connectivity",
    "Accounts and Access",
    "Email and Collaboration",
    "Printers and Peripherals",
    "Security and Malware",
    "Other",
)

PRIORITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

STATUSES = ("OPEN", "IN_PROGRESS", "RESOLVED", "REOPENED", "CLOSED")


def validate_ticket_creation_payload(
    title: str | None,
    description: str | None,
    category: str | None,
    priority: str | None,
):
    """Validate and normalize ticket creation fields."""

    clean_title = (title or "").strip()
    clean_description = (description or "").strip()
    clean_category = (category or "").strip()
    clean_priority = (priority or "").strip().upper()

    if len(clean_title) < 4:
        return None, "Ticket title must be at least 4 characters long."
    if len(clean_title) > 200:
        return None, "Ticket title must be 200 characters or fewer."
    if len(clean_description) < 10:
        return None, "Ticket description must be at least 10 characters long."
    if clean_category not in CATEGORIES:
        return None, "Invalid ticket category selected."
    if clean_priority not in PRIORITIES:
        return None, "Invalid ticket priority selected."

    return {
        "title": clean_title,
        "description": clean_description,
        "category": clean_category,
        "priority": clean_priority,
    }, None


def normalize_ticket_filters(
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    query_text: str | None = None,
):
    """Normalize optional ticket list query filters."""

    clean_status = (status or "").strip().upper().replace(" ", "_")
    if clean_status not in STATUSES:
        clean_status = None

    clean_priority = (priority or "").strip().upper()
    if clean_priority not in PRIORITIES:
        clean_priority = None

    clean_category = (category or "").strip()
    if clean_category not in CATEGORIES:
        clean_category = None

    clean_q = (query_text or "").strip() or None

    return {
        "status": clean_status,
        "priority": clean_priority,
        "category": clean_category,
        "q": clean_q,
    }
