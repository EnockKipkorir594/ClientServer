# IT Help Desk Ticketing System

A Flask-based, browser-accessible IT Help Desk Ticketing System developed for **BIT 408 — Client-Server Computing**. The project demonstrates the HTTP client-server request-response lifecycle while providing a structured workflow for submitting, assigning, discussing, resolving, confirming, and preserving IT support tickets.

> **Project baseline:** This README consolidates the architectural and workflow decisions approved through Phase 3.10 and the SRS Version 1.1 working baseline. It describes the agreed design; it does not claim that implementation is complete.  
> **Document status:** SRS Version 1.1 is pending formal project developer and supervisor/evaluator sign-off. SRS Version 1.0 remains the historical baseline.

---

## Contents

- [1. System overview](#1-system-overview)
- [2. Core capabilities](#2-core-capabilities)
- [3. User roles and permissions](#3-user-roles-and-permissions)
- [4. Technology stack](#4-technology-stack)
- [5. Approved architecture](#5-approved-architecture)
- [6. Application structure](#6-application-structure)
- [7. Ticket lifecycle](#7-ticket-lifecycle)
- [8. Assignment and technician workload](#8-assignment-and-technician-workload)
- [9. Communication and notifications](#9-communication-and-notifications)
- [10. Security and session management](#10-security-and-session-management)
- [11. Attachment handling](#11-attachment-handling)
- [12. Database design](#12-database-design)
- [13. Entity Relationship Diagram](#13-entity-relationship-diagram)
- [14. Request-response sequence diagrams](#14-request-response-sequence-diagrams)
- [15. Transaction boundaries and data integrity](#15-transaction-boundaries-and-data-integrity)
- [16. Historical preservation and deletion policy](#16-historical-preservation-and-deletion-policy)
- [17. Testing strategy](#17-testing-strategy)
- [18. Development setup](#18-development-setup)
- [19. Decisions still open](#19-decisions-still-open)
- [20. Project decision history](#20-project-decision-history)

---

## 1. System overview

The IT Help Desk Ticketing System centralizes IT support requests that might otherwise be handled informally through conversations, calls, or scattered messages.

A requester creates an account, signs in, and submits a ticket describing an IT problem. The system records the requester as the ticket owner, assigns a unique reference, and places the ticket in the unassigned queue. A technician can claim an unassigned ticket, or an administrator can assign it to an active technician. The assigned technician investigates the issue and records a resolution. The requester then accepts or rejects that resolution. Acceptance closes the ticket; rejection reopens it for further work.

The system also provides public ticket comments, staff-only internal notes, in-application notifications, attachments, technician workload visibility, administrative controls, and a durable history of important ticket events.

### Main goals

1. Demonstrate how a browser sends an HTTP request to a Flask server and receives an HTTP response.
2. Enforce authenticated ownership of every submitted ticket.
3. Separate requester, technician, and administrator responsibilities.
4. Maintain a traceable assignment and ticket-status history.
5. Protect internal staff communication and uploaded files.
6. Preserve resolutions, responses, comments, and audit events instead of overwriting history.
7. Use database transactions to keep related changes consistent.

### What the system is not

The approved scope does not include AI ticket classification, automated repair, live chat, mobile-native applications, payment processing, external enterprise IT integrations, email/SMS notifications, microservices, Redis, Celery, or WebSocket infrastructure.

---

## 2. Core capabilities

| Area | System capability |
|---|---|
| Accounts | Requester self-registration; staff accounts provisioned by administrators |
| Authentication | Login, logout, server-verifiable sessions, inactivity expiry and failed-login throttling |
| Tickets | Create, view, filter, track and manage tickets according to role |
| Categories | Administrator-managed categories with case-insensitive unique names |
| Priority | `LOW`, `MEDIUM`, `HIGH`, `URGENT`; new tickets default to `MEDIUM`; administrator-controlled |
| Assignment | Technician self-claim, administrator assignment and reassignment |
| Workload | Active `IN_PROGRESS` workload count plus a separate resolved-awaiting-response metric |
| Attachments | Up to five files per ticket, 10 MB maximum per file, PDF/JPG/JPEG/PNG |
| Communication | Public comments and restricted internal notes |
| Notifications | In-system notifications with read/unread state |
| Resolution | Separate immutable resolution record for each resolution attempt |
| Requester response | One response per resolution: `ACCEPTED` or `REJECTED` |
| Archiving | Administrator-only archive and restoration of closed tickets |
| Audit | Historical records for status, assignment, archive, restoration, and administrative actions |

---

## 3. User roles and permissions

### Requester (`USER`)

- Can register through the public registration process.
- Can sign in and manage their own account.
- Can submit tickets; the server derives the requester identity from the authenticated session.
- Can view only tickets they own.
- Can add public comments to their own tickets while the ticket is `OPEN`, `IN_PROGRESS`, or `RESOLVED`.
- Can view public discussion and resolution information for their own tickets.
- Can accept or reject a resolution while the ticket is `RESOLVED`.
- Must provide an explanation when rejecting a resolution.
- Cannot set ticket priority, assign technicians, create internal notes, or directly change ticket status.

### Technician (`TECHNICIAN`)

- Accounts are provisioned by administrators; public registration creates requester accounts only.
- Can view unassigned tickets and tickets currently assigned to them.
- Can atomically claim an eligible unassigned ticket.
- Can work on tickets assigned to them.
- A previous technician retains access to the ticket's history and discussion after reassignment unless an administrator revokes that access.
- Current and retained previous technicians can add public comments and internal notes when permitted by the ticket state and access rules.
- Cannot comment on an unassigned ticket before claiming it.
- Can submit a resolution for work they are authorized to perform.
- Cannot close tickets independently or administer user accounts.
- Cannot claim a ticket that is already assigned to another technician.

### Administrator (`ADMIN`)

- Staff account provisioned through controlled procedures.
- Can view all tickets and users.
- Can create/provision staff accounts and manage roles and account activation.
- Can manage categories and ticket priority.
- Can assign and reassign tickets, but only to active technicians.
- Must provide a reason when reassigning a ticket.
- Can view each technician's active `IN_PROGRESS` workload.
- Can revoke a previous technician's retained access with a mandatory reason.
- Can perform exceptional ticket-status intervention with a reason and audit record.
- Can exceptionally reopen a `CLOSED` ticket with a reason.
- Can archive only `CLOSED` tickets and restore an incorrectly archived ticket with a reason.
- Can add public comments and internal notes where ticket-state rules permit.
- Cannot permanently delete tickets or historical records through normal application operations.

**Authorization rule:** Authentication is not authorization. Every protected request must be checked on the server for role, ownership, assignment/access history, account activity, and ticket state. A user interface restriction is never a substitute for a server-side permission check.

---

## 4. Technology stack

| Layer / concern | Approved technology |
|---|---|
| Programming language | Python 3 |
| Web framework | Flask |
| ORM | SQLAlchemy |
| Database | SQLite |
| Forms and CSRF protection | Flask-WTF |
| Login integration | Flask-Login, supplemented by server-side session verification and revocation |
| Password/security utilities | Werkzeug security utilities |
| Schema migrations | Flask-Migrate / Alembic |
| Frontend | HTML, CSS, Bootstrap |
| Client-server protocol | HTTP |
| Development environment | Ubuntu Linux |
| Version control | Git |
| Automated testing | Pytest |

SQLite is retained for this academic project. Its write-concurrency limitations must be documented and handled. PostgreSQL is a possible future option, not part of the current approved implementation.

---

## 5. Approved architecture

The system uses a **three-tier modular monolithic architecture**.

```mermaid
flowchart TB
    B["Presentation tier<br/>Web browser<br/>HTML • CSS • Bootstrap"]
    A["Application tier<br/>Flask application"]
    A1["Routes / Controllers"]
    A2["Authentication and Authorization"]
    A3["Services and Business Rules"]
    A4["Validation and Error Handling"]
    A5["SQLAlchemy ORM"]
    D["Data tier<br/>SQLite database"]
    F["Protected server-side<br/>attachment storage"]

    B <-->|"HTTP request / response"| A
    A --> A1
    A --> A2
    A --> A3
    A --> A4
    A --> A5
    A5 <-->|"SQL / ORM operations"| D
    A3 -->|"Authorized file operations"| F
```

### Presentation tier

The browser renders the user interface and submits HTTP requests. It never connects directly to SQLite.

### Application tier

Flask handles:

- URL routing and request handling.
- Authentication and server-side authorization.
- Input validation and CSRF protection.
- Ticket lifecycle and assignment rules.
- Comment visibility and notification routing.
- Database transactions through SQLAlchemy.
- Protected attachment upload and download operations.
- Error handling and HTTP responses.

### Data tier

SQLite stores relational application data. SQLAlchemy provides ORM access. SQLite foreign-key enforcement must be enabled for every database connection.

### Attachment storage

Attachment metadata is stored in SQLite, while actual file contents are stored outside the database in a protected server-side directory, proposed as:

```text
instance/uploads/ticket_attachments/
```

Files must not be exposed through a public static directory. Downloads pass through an authenticated Flask route that checks the user's access to the ticket.

### Notification delivery

Notifications are stored in SQLite and shown in the application interface through page loads or controlled polling. Notification creation is part of the triggering database transaction. No separate notification service is included.

---

## 6. Application structure

The approved organization is a modular monolith. The following is the agreed structural direction; filenames and module boundaries can be refined during implementation without changing the architecture.

```text
helpdesk/
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── extensions.py
│   ├── models/
│   ├── auth/
│   ├── tickets/
│   ├── assignments/
│   ├── communications/
│   ├── notifications/
│   ├── administration/
│   ├── services/
│   ├── templates/
│   └── static/
├── migrations/
├── tests/
├── instance/
│   └── uploads/
│       └── ticket_attachments/
├── requirements.txt
├── .gitignore
└── run.py
```

| Module | Responsibility |
|---|---|
| `models/` | SQLAlchemy models and database relationships |
| `auth/` | Registration, login, logout, session checks and account access |
| `tickets/` | Ticket creation, listing, detail views and lifecycle entry points |
| `assignments/` | Self-claim, administrator assignment, reassignment and retained access |
| `communications/` | Public comments and internal notes |
| `notifications/` | Notification creation, display and read state |
| `administration/` | User, role, category, priority, archive and administrative controls |
| `services/` | Shared business operations and transaction coordination |
| `templates/` | Server-rendered HTML templates |
| `static/` | CSS, JavaScript and static interface assets |
| `migrations/` | Versioned database schema changes |
| `tests/` | Unit, integration, authorization and workflow tests |

---

## 7. Ticket lifecycle

The lifecycle has four statuses:

- `OPEN`
- `IN_PROGRESS`
- `RESOLVED`
- `CLOSED`

Archiving is **not** a ticket status. It is a separate record-management state that applies only to a closed ticket.

```mermaid
stateDiagram-v2
    [*] --> OPEN: Ticket submitted
    OPEN --> IN_PROGRESS: Technician claims / admin assigns
    IN_PROGRESS --> RESOLVED: Authorized technician records resolution
    RESOLVED --> CLOSED: Requester accepts resolution
    RESOLVED --> OPEN: Requester rejects with explanation
    CLOSED --> OPEN: Exceptional admin reopening with reason

    note right of OPEN
      Unassigned and available
      for assignment
    end note

    note right of IN_PROGRESS
      One current technician
    end note

    note right of RESOLVED
      Awaiting requester response
      No automatic closure
    end note

    note right of CLOSED
      History remains readable
      No new comments
    end note
```

### Lifecycle rules

1. A newly submitted ticket is `OPEN`, unassigned, and has `MEDIUM` priority.
2. A successful technician claim or administrator assignment changes an eligible `OPEN` ticket to `IN_PROGRESS`.
3. Only an authorized technician can submit a resolution for work they are permitted to handle.
4. Each resolution attempt creates a separate immutable `Resolution` record.
5. The ticket remains `RESOLVED` until the requester responds. It is never automatically closed due to inactivity.
6. Requester acceptance changes the ticket to `CLOSED`.
7. Requester rejection requires an explanation, records a response, changes the ticket to `OPEN`, clears the current assignment, and returns it to the assignment queue.
8. An administrator may exceptionally reopen a `CLOSED` ticket with a mandatory reason and audit record.
9. Every status transition is recorded in status history.
10. A closed ticket retains readable history but accepts no new comments or internal notes until reopened.
11. An archived ticket remains `CLOSED` and is read-only.

---

## 8. Assignment and technician workload

### Assignment rules

- Technicians may claim unassigned tickets.
- Claiming must be atomic: if two technicians attempt to claim the same ticket concurrently, only one succeeds.
- Administrators may assign or reassign tickets only to active technician accounts.
- Assigning an `OPEN` ticket changes it to `IN_PROGRESS`.
- Reassigning an `IN_PROGRESS` ticket changes the current assignee but keeps the status `IN_PROGRESS`.
- Administrator reassignment requires a mandatory reason.
- The system records the previous technician, new technician, actor, method, timestamp, and reason where required.
- Previous technicians retain access to historical ticket information and approved discussion capabilities until an administrator revokes that access.
- Revocation must not delete or rewrite assignment history.
- There is no approved hard workload cap; workload is a decision aid.

### Workload calculations

**Active workload** counts tickets satisfying all of these conditions:

```text
current_assignee_id = technician_id
AND status = IN_PROGRESS
AND is_archived = FALSE
```

`OPEN`, `RESOLVED`, unassigned, and archived tickets are excluded from this count.

**Resolved-awaiting-response workload** is displayed separately. It is not included in the active `IN_PROGRESS` count.

---

## 9. Communication and notifications

### Public comments

Public comments are visible to the requester and authorized staff. They can be created by:

- The requester who owns the ticket.
- The current assigned technician.
- A previous technician who still has retained access.
- An administrator.

Requesters may comment on their own tickets in `OPEN`, `IN_PROGRESS`, and `RESOLVED` states. Authorized technicians may comment on tickets they are assigned to or have retained access to. Technicians cannot comment on unassigned tickets before claiming them.

### Internal notes

Internal notes are visible only to administrators and authorized technicians. They must never be exposed to requesters through:

- Ticket pages or API-style responses.
- Notification messages or previews.
- Attachment or comment retrieval.
- Any other requester-facing response.

### Communication history

- Every comment records its ticket, author, timestamp and visibility.
- Comments and internal notes are append-only.
- Corrections are added as new entries; ordinary editing and permanent deletion are not permitted.
- Closed tickets preserve readable communication history but do not accept new communication until reopened.
- Archived tickets are read-only.

### Notification routing

| Event | Notification recipients |
|---|---|
| Requester posts a public comment | Current technician and administrators |
| Current technician posts a public comment | Requester and administrators |
| Previous technician posts a public comment | Requester, current technician and administrators |
| Administrator posts a public comment | Requester and relevant technician(s) |
| Internal note is posted | Administrators and authorized technicians only |

Notifications include an appropriate ticket link/reference. Users may mark their own notifications as read; the read timestamp is retained.

---

## 10. Security and session management

Security decisions are enforced on the server, not merely through interface controls.

### Authentication and accounts

- Requesters self-register.
- Public registration creates `USER` accounts only.
- Technicians and administrators are provisioned through controlled staff-account procedures.
- Passwords are stored as secure hashes, never plaintext.
- Inactive accounts cannot authenticate or continue using existing sessions.
- Repeated failed login attempts trigger temporary throttling.

### Session controls

| Control | Approved rule |
|---|---|
| Session model | Server-verifiable session state |
| Inactivity timeout | 30 minutes |
| Role change | Invalidate existing sessions; require login again |
| Account deactivation | Block access and invalidate all active sessions |
| Stored token | Store a hash, not the raw session token |
| Cookie settings | HttpOnly, appropriate SameSite; Secure under HTTPS |
| CSRF | Required for state-changing browser requests |
| Session retention | Retain expired/revoked session records for 90 days, then eligible for controlled cleanup |

### Authorization

Every protected operation checks the applicable combination of:

- Authenticated identity.
- Active account state.
- Role.
- Ticket ownership.
- Current assignment or retained previous-technician access.
- Ticket status and archive state.
- Requested operation and visibility level.

A foreign key proves that a referenced user exists; it does not prove that the user has the required role. Role and cross-record authorization rules therefore require explicit server-side enforcement and appropriate database safeguards.

---

## 11. Attachment handling

Approved attachment limits:

| Rule | Approved value |
|---|---|
| Maximum attachments per ticket | 5 |
| Maximum individual file size | 10 MB |
| Allowed formats | PDF, JPG, JPEG, PNG |
| Metadata storage | SQLite |
| File-content storage | Protected server-side filesystem |

Security requirements:

- Validate actual file content/signature as well as the filename extension.
- Do not trust browser-provided MIME type as the sole validation.
- Generate safe storage filenames.
- Prevent path traversal and executable uploads.
- Do not expose uploaded files through public static paths.
- Require authentication and ticket-level authorization for downloads.
- Use staging and cleanup/recovery because filesystem writes cannot participate in a SQLite transaction.

The **maximum combined attachment size per ticket is not yet decided**. Do not assume that five 10 MB files means a permitted combined total of 50 MB.

---

## 12. Database design

The approved logical database design contains **13 principal tables**.

| Table | Purpose |
|---|---|
| `users` | Requester, technician and administrator accounts |
| `server_sessions` | Server-verifiable sessions, expiry and revocation |
| `categories` | Ticket categories and active/inactive state |
| `tickets` | Ticket details, owner, category, priority, status, current assignee and archive metadata |
| `attachments` | Attachment metadata and protected storage references |
| `assignment_history` | Assignment, claim, reassignment and assignment-clear history |
| `status_history` | Ticket lifecycle events and status transitions |
| `resolutions` | Immutable record for each technician resolution attempt |
| `resolution_responses` | Requester acceptance or rejection of a resolution |
| `comments` | Public comments and staff-only internal notes |
| `notifications` | In-system notifications and read state |
| `audit_logs` | Administrative and system audit events |
| `ticket_access_revocations` | Dedicated records revoking a previous technician's retained ticket access |

### Important relationships

- A user can create many tickets as requester.
- A user can be the current assignee of many tickets.
- A ticket has one requester and at most one current technician assignee.
- A category can be associated with many tickets.
- A ticket can have many attachments, comments, assignment-history events, status-history events, resolutions and notifications.
- A resolution can have zero or one requester response.
- A ticket can have many previous-technician access revocation records.
- A user can have many server sessions.

### Approved enumerated values

| Field | Values |
|---|---|
| `users.role` | `USER`, `TECHNICIAN`, `ADMIN` |
| `tickets.priority` | `LOW`, `MEDIUM`, `HIGH`, `URGENT` |
| `tickets.status` | `OPEN`, `IN_PROGRESS`, `RESOLVED`, `CLOSED` |
| `comments.visibility` | `PUBLIC`, `INTERNAL` |
| `resolution_responses.decision` | `ACCEPTED`, `REJECTED` |

### Data integrity principles

- SQLite foreign-key enforcement is enabled for every connection.
- Related business records are committed or rolled back together.
- Historical records are not cascade-deleted.
- Users and categories referenced by historical data are deactivated rather than deleted.
- Tickets are archived rather than permanently deleted.
- Historical assignment, status, resolution, response, comment and audit records are append-only at the application level.
- Case-insensitive uniqueness applies to user email and category name.
- One requester response is allowed per resolution.
- `audit_logs` uses a polymorphic target (`target_type`, `target_id`); this cannot be enforced with one ordinary foreign key and must be validated by the application or redesigned if stronger relational enforcement is required.

See the [ERD](#13-entity-relationship-diagram) below for the logical relationships.

---

## 13. Entity Relationship Diagram

The following Mermaid ER diagram shows the approved 13-table logical model. It is a conceptual relationship diagram; final SQLAlchemy field declarations, exact constraint syntax, and migration details belong to the implementation schema.

```mermaid
erDiagram
    USERS {
        int id PK
        string full_name
        string email UK
        string password_hash
        string role
        boolean is_active
        int failed_login_count
        datetime login_throttled_until
        datetime created_at
        datetime updated_at
    }

    SERVER_SESSIONS {
        int id PK
        int user_id FK
        string session_token_hash UK
        datetime created_at
        datetime last_activity_at
        datetime expires_at
        datetime revoked_at
        string revoke_reason
    }

    CATEGORIES {
        int id PK
        string name UK
        string description
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    TICKETS {
        int id PK
        string ticket_reference UK
        string subject
        string description
        int requester_id FK
        int category_id FK
        string priority
        string status
        int current_assignee_id FK
        boolean is_archived
        datetime archived_at
        int archived_by FK
        datetime created_at
        datetime updated_at
    }

    ATTACHMENTS {
        int id PK
        int ticket_id FK
        int uploaded_by FK
        string original_filename
        string storage_filename UK
        string mime_type
        int size_bytes
        datetime created_at
    }

    ASSIGNMENT_HISTORY {
        int id PK
        int ticket_id FK
        int previous_technician_id FK
        int new_technician_id FK
        int changed_by_id FK
        string assignment_method
        string reason
        datetime created_at
    }

    STATUS_HISTORY {
        int id PK
        int ticket_id FK
        int changed_by_id FK
        int resolution_id FK
        int resolution_response_id FK
        string event_type
        string old_status
        string new_status
        string reason
        datetime created_at
    }

    RESOLUTIONS {
        int id PK
        int ticket_id FK
        int technician_id FK
        string work_performed
        string outcome
        string requester_guidance
        datetime created_at
    }

    RESOLUTION_RESPONSES {
        int id PK
        int resolution_id FK,UK
        int requester_id FK
        string decision
        string explanation
        datetime created_at
    }

    COMMENTS {
        int id PK
        int ticket_id FK
        int author_id FK
        string visibility
        string body
        datetime created_at
    }

    NOTIFICATIONS {
        int id PK
        int recipient_id FK
        int ticket_id FK
        string notification_type
        string message
        boolean is_read
        datetime created_at
        datetime read_at
    }

    AUDIT_LOGS {
        int id PK
        int actor_id FK
        string event_type
        string target_type
        int target_id
        string old_value
        string new_value
        string reason
        datetime created_at
    }

    TICKET_ACCESS_REVOCATIONS {
        int id PK
        int ticket_id FK
        int technician_id FK
        int revoked_by_id FK
        string reason
        datetime created_at
    }

    USERS ||--o{ SERVER_SESSIONS : has
    USERS ||--o{ TICKETS : requests
    USERS o|--o{ TICKETS : currently_assigned
    USERS ||--o{ ATTACHMENTS : uploads
    USERS ||--o{ ASSIGNMENT_HISTORY : acts_in
    USERS ||--o{ STATUS_HISTORY : changes
    USERS ||--o{ RESOLUTIONS : performs
    USERS ||--o{ RESOLUTION_RESPONSES : submits
    USERS ||--o{ COMMENTS : writes
    USERS ||--o{ NOTIFICATIONS : receives
    USERS o|--o{ AUDIT_LOGS : performs
    USERS ||--o{ TICKET_ACCESS_REVOCATIONS : is_revoked_for
    USERS ||--o{ TICKET_ACCESS_REVOCATIONS : revokes

    CATEGORIES ||--o{ TICKETS : classifies

    TICKETS ||--o{ ATTACHMENTS : contains
    TICKETS ||--o{ ASSIGNMENT_HISTORY : records
    TICKETS ||--o{ STATUS_HISTORY : records
    TICKETS ||--o{ RESOLUTIONS : has
    TICKETS ||--o{ COMMENTS : contains
    TICKETS ||--o{ NOTIFICATIONS : relates_to
    TICKETS ||--o{ TICKET_ACCESS_REVOCATIONS : controls_access

    RESOLUTIONS ||--o| RESOLUTION_RESPONSES : receives
    RESOLUTIONS o|--o{ STATUS_HISTORY : referenced_by
    RESOLUTION_RESPONSES o|--o{ STATUS_HISTORY : referenced_by
```

**ERD interpretation notes**

- `tickets.requester_id` references the owning requester.
- `tickets.current_assignee_id` is nullable and represents only the current technician. Historical assignments are stored in `assignment_history`.
- `resolution_responses.resolution_id` is unique, enforcing at most one response per resolution.
- `status_history` may reference the resolution and/or response associated with a lifecycle event.
- `audit_logs.target_type` and `target_id` form a polymorphic reference and do not constitute a conventional foreign-key relationship.
- Role checks (for example, ensuring an assignee is a `TECHNICIAN`) require application-level enforcement and possibly additional database safeguards.
- The diagram does not imply cascading deletion. Historical preservation takes precedence.

---

## 14. Request-response sequence diagrams

These diagrams describe the expected HTTP and database interactions. They are design-level sequences, not implementation code.

### 14.1 Requester registration and login

```mermaid
sequenceDiagram
    autonumber
    actor User as Requester
    participant Browser
    participant Flask as Flask Application
    participant Auth as Auth / Session Services
    participant DB as SQLite

    User->>Browser: Submit registration form
    Browser->>Flask: POST /auth/register + CSRF token
    Flask->>Auth: Validate registration data
    Auth->>DB: Check case-insensitive email uniqueness
    DB-->>Auth: Email availability
    Auth->>Auth: Hash password
    Auth->>DB: Insert active USER account
    DB-->>Auth: Account created
    Auth-->>Flask: Registration result
    Flask-->>Browser: HTTP redirect / success response

    User->>Browser: Submit login credentials
    Browser->>Flask: POST /auth/login + CSRF token
    Flask->>Auth: Verify credentials and account state
    Auth->>DB: Read user and throttling state
    DB-->>Auth: User record
    Auth->>Auth: Check password and throttle rules
    Auth->>DB: Store server-side session token hash
    DB-->>Auth: Session created
    Auth-->>Flask: Authenticated session
    Flask-->>Browser: Set protected cookie + redirect
```

### 14.2 Ticket submission with attachments

```mermaid
sequenceDiagram
    autonumber
    actor Requester
    participant Browser
    participant Flask as Flask Application
    participant Auth as Authentication / Authorization
    participant Files as Protected File Storage
    participant DB as SQLite

    Requester->>Browser: Submit subject, description, category and files
    Browser->>Flask: POST /tickets + session cookie + CSRF
    Flask->>Auth: Verify session, active account and USER role
    Auth->>DB: Validate server-side session
    DB-->>Auth: Valid requester identity
    Auth-->>Flask: Authenticated requester ID
    Flask->>Flask: Validate fields, category and attachment count/size/type
    Flask->>Files: Stage validated attachment files
    Flask->>DB: Begin transaction
    Flask->>DB: Insert OPEN / MEDIUM / unassigned ticket
    Flask->>DB: Insert attachment metadata
    Flask->>DB: Insert initial status-history event
    Flask->>DB: Insert applicable notifications
    Flask->>DB: Commit transaction
    DB-->>Flask: Commit successful
    Flask->>Files: Finalize staged files
    Flask-->>Browser: Redirect / ticket reference
    Browser-->>Requester: Display created ticket
```

Implementation must include cleanup/recovery for staged files if the database transaction or file finalization fails. Filesystem operations and SQLite commits cannot form one native atomic transaction.

### 14.3 Technician self-claim

```mermaid
sequenceDiagram
    autonumber
    actor Technician
    participant Browser
    participant Flask as Flask Application
    participant Assignment as Assignment Service
    participant DB as SQLite

    Technician->>Browser: Select an unassigned ticket and claim
    Browser->>Flask: POST /tickets/{id}/claim + CSRF
    Flask->>Assignment: Verify technician, session and ticket eligibility
    Assignment->>DB: Begin short transaction
    Assignment->>DB: Conditional update only if ticket is OPEN and unassigned
    alt Conditional update affects one row
        Assignment->>DB: Insert assignment-history event
        Assignment->>DB: Insert status-history event
        Assignment->>DB: Insert notifications
        Assignment->>DB: Commit
        DB-->>Assignment: Claim successful
        Assignment-->>Flask: Assigned to current technician
        Flask-->>Browser: Success response / redirect
    else Ticket already claimed or no longer eligible
        Assignment->>DB: Roll back / no conflicting update
        DB-->>Assignment: No row claimed
        Assignment-->>Flask: Conflict
        Flask-->>Browser: HTTP 409 or conflict message
    end
```

The database update must be conditional/atomic. A separate read followed by an unconditional update is not sufficient to prevent two technicians from claiming the same ticket.

### 14.4 Administrator reassignment

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Administrator
    participant Browser
    participant Flask as Flask Application
    participant Assignment as Assignment Service
    participant DB as SQLite

    Admin->>Browser: Select ticket, active technician and reason
    Browser->>Flask: POST reassignment form + CSRF
    Flask->>Assignment: Authorize ADMIN and validate reason
    Assignment->>DB: Verify target is an active TECHNICIAN
    DB-->>Assignment: Target technician valid
    Assignment->>DB: Begin transaction
    Assignment->>DB: Update current assignee
    Assignment->>DB: Insert assignment-history event
    Assignment->>DB: Preserve IN_PROGRESS status
    Assignment->>DB: Insert notifications
    Assignment->>DB: Commit
    DB-->>Assignment: Commit successful
    Assignment-->>Flask: Reassignment complete
    Flask-->>Browser: Success response / redirect
    Note over DB: Previous technician history remains.<br/>Retained access remains until separately revoked.
```

### 14.5 Technician resolution and requester response

```mermaid
sequenceDiagram
    autonumber
    actor Technician
    actor Requester
    participant Browser
    participant Flask as Flask Application
    participant Service as Ticket / Resolution Service
    participant DB as SQLite

    Technician->>Browser: Submit work, outcome and requester guidance
    Browser->>Flask: POST resolution + session + CSRF
    Flask->>Service: Authorize technician and ticket state
    Service->>DB: Begin transaction
    Service->>DB: Insert immutable resolution record
    Service->>DB: Change ticket to RESOLVED
    Service->>DB: Insert status-history event
    Service->>DB: Insert requester notification
    Service->>DB: Commit
    DB-->>Service: Commit successful
    Flask-->>Browser: Resolution recorded

    Requester->>Browser: Accept or reject resolution
    Browser->>Flask: POST response + decision + explanation if rejected
    Flask->>Service: Verify owner, RESOLVED state and no prior response
    Service->>DB: Begin transaction
    Service->>DB: Insert one response for this resolution
    alt ACCEPTED
        Service->>DB: Change ticket to CLOSED
    else REJECTED with explanation
        Service->>DB: Change ticket to OPEN and clear current assignee
        Service->>DB: Insert assignment-clear history
    end
    Service->>DB: Insert status history and notifications
    Service->>DB: Commit
    DB-->>Service: Commit successful
    Flask-->>Browser: Updated ticket status
```

### 14.6 Public comment and internal note

```mermaid
sequenceDiagram
    autonumber
    actor Author as Requester / Technician / Admin
    participant Browser
    participant Flask as Flask Application
    participant Communication as Communication Service
    participant DB as SQLite

    Author->>Browser: Submit comment or internal note
    Browser->>Flask: POST comment + visibility + CSRF
    Flask->>Communication: Verify identity, role, ticket access and state
    Communication->>Communication: Enforce PUBLIC / INTERNAL permissions
    Communication->>DB: Begin transaction
    Communication->>DB: Insert append-only comment
    alt PUBLIC
        Communication->>DB: Insert notifications for approved recipients
    else INTERNAL
        Communication->>DB: Insert notifications for staff only
        Note over Communication,DB: Internal-note content must not enter<br/>requester-facing notification text or previews.
    end
    Communication->>DB: Commit
    DB-->>Communication: Commit successful
    Flask-->>Browser: Comment saved
```

### 14.7 Archive or restore a closed ticket

```mermaid
sequenceDiagram
    autonumber
    actor Admin as Administrator
    participant Browser
    participant Flask as Flask Application
    participant AdminService as Administration Service
    participant DB as SQLite

    Admin->>Browser: Request archive or restore with reason
    Browser->>Flask: POST archive/restore + CSRF
    Flask->>AdminService: Verify ADMIN and operation eligibility
    AdminService->>DB: Begin transaction
    alt Archive
        AdminService->>DB: Verify ticket status is CLOSED
        AdminService->>DB: Set archive flag and archive metadata
        AdminService->>DB: Insert archive audit event
    else Restore
        AdminService->>DB: Verify ticket is archived
        AdminService->>DB: Clear current archive state
        AdminService->>DB: Insert restoration audit event
    end
    AdminService->>DB: Commit
    DB-->>AdminService: Commit successful
    Flask-->>Browser: Updated archive state
    Note over DB: Ticket lifecycle status remains CLOSED.
```

---

## 15. Transaction boundaries and data integrity

Related database changes must commit or roll back together.

| Operation | Records included in the database transaction |
|---|---|
| Ticket submission | Ticket, attachment metadata, initial status history and applicable notifications |
| Technician claim | Ticket, assignment history, status history and notifications |
| Administrator assignment/reassignment | Ticket, assignment history, relevant status history and notifications |
| Resolution | Resolution, ticket status, status history and notifications |
| Requester response | Resolution response, ticket status, status history and notifications |
| Comment/internal note | Comment and notifications |
| Archive/restore | Ticket archive state and audit event |
| Account deactivation | Account active state, session revocations and required audit records; active-ticket reassignment is a coordinated administrative workflow |

### Database safeguards

- Enable SQLite foreign keys for every connection.
- Use short transactions.
- Use database constraints for enumerated values, uniqueness, nullability and valid numeric ranges where practical.
- Use conditional database updates for concurrent ticket claims.
- Handle SQLite busy/locked errors explicitly.
- Avoid cascading deletion of historical records.
- Use migrations for schema evolution.
- Validate cross-table role and ownership rules in application services, with database safeguards where appropriate.

---

## 16. Historical preservation and deletion policy

The system is designed to preserve operational history.

| Record | Policy |
|---|---|
| User accounts | Deactivate rather than delete when referenced by history |
| Categories | Deactivate rather than delete when referenced by tickets |
| Tickets | Archive rather than permanently delete |
| Assignment history | Append-only |
| Status history | Append-only |
| Resolutions | Immutable; each attempt is a separate record |
| Resolution responses | Historical; one response per resolution |
| Comments/internal notes | Append-only |
| Audit logs | Historical and protected from ordinary modification/deletion |
| Access revocations | Historical; do not erase assignment history |
| Notifications | Read state may change; creation history is retained according to the eventual retention policy |
| Sessions | Expire/revoke and retain for 90 days before eligible cleanup |
| Attachments | Metadata and files preserved; detailed retention policy remains open |

Archived tickets remain historically `CLOSED`. Restoring a ticket does not change its lifecycle status. Every archive and restoration event is recorded in `audit_logs`, including repeated archive/restore cycles.

---

## 17. Testing strategy

Pytest is the approved testing framework.

### Unit tests

Test isolated validation, model constraints, service methods, permission checks, status transitions, workload calculations and notification-recipient rules.

### Integration tests

Test complete workflows:

- Requester registration and login.
- Ticket submission and attachment validation.
- Technician self-claim and administrator assignment.
- Reassignment and previous-technician access.
- Public comments and internal notes.
- Resolution and requester acceptance/rejection.
- Archive and restoration.
- Session expiry, role change and account deactivation.
- Notification creation and read state.

### Security tests

Verify that:

- Unauthenticated users cannot submit tickets.
- A requester cannot access another requester's ticket.
- A requester cannot forge the ticket owner or priority.
- A technician cannot claim an already assigned ticket.
- A technician cannot access another technician's ticket without retained access.
- Revoked previous-technician access is denied.
- Internal notes cannot be retrieved by requesters, including through notifications.
- Unauthorized attachment downloads are blocked.
- Expired/revoked sessions and inactive accounts are rejected.
- State-changing requests enforce CSRF protection.

### Concurrency tests

Simulate competing technician claims and verify that only one succeeds. A read-then-write implementation without a conditional atomic update is not acceptable.

### Migration and recovery tests

Verify schema migrations, database backup/restore, and consistency between attachment metadata and stored files.

---

## 18. Development setup

The project is intended to be developed on Ubuntu with Python 3.

### Prerequisites

- Ubuntu Linux or a compatible development environment.
- Python 3 and `pip`.
- Git.
- A code editor.
- A modern web browser.

### Planned local setup

The following commands describe the expected setup once the project repository and implementation files have been created. They are not evidence that the application is already implemented.

```bash
# Clone the project repository
git clone <repository-url>
cd helpdesk

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install project dependencies after requirements.txt is prepared
pip install -r requirements.txt

# Apply database migrations after the Flask application is configured
flask db upgrade

# Run the development server after the application entry point is configured
flask run
```

The actual environment variables, Flask application-discovery setting, migration initialization command, and test configuration must be documented when implementation is established. Do not commit secrets, runtime databases, session secrets, or uploaded user files to Git.

---

## 19. Decisions still open

The following details were not fully settled in the approved reviews. They must be resolved when needed, without reopening unrelated approved architecture or workflow decisions.

1. **Combined attachment limit:** maximum total upload size across all attachments on one ticket.
2. **Attachment validation depth:** exact MIME/signature validation implementation and whether additional malware scanning is required/available.
3. **Session cleanup mechanism:** exact scheduled/manual cleanup process for records after the 90-day retention period.
4. **Access restoration:** whether a previously revoked technician's access can later be restored, and how that is audited.
5. **Revocation uniqueness:** exact database rule for repeated revocation events for the same ticket/technician pair.
6. **Status event taxonomy:** final allowed `event_type` values and precise event naming.
7. **Assignment event semantics:** exact method/actor representation for deactivation-driven reassignment and administrator reopening of a closed ticket.
8. **Category rename history:** whether previous category names need a dedicated history record or whether current category data plus audit records is sufficient.
9. **Notification retention:** how long notification records are retained.
10. **Attachment retention:** file-retention, orphan detection and cleanup policy.
11. **Backup and recovery:** backup frequency, retention period and recovery objectives.
12. **Cross-table enforcement allocation:** exact division between SQLite constraints/triggers and application-service validation for role, ownership and related cross-table rules.

These are implementation-level specification details. The approved architecture, user roles, lifecycle, communication policy, security baseline, attachment count/individual size/formats, session retention period, and 13-table conceptual model remain the established project decisions.

---

## 20. Project decision history

| Phase | Outcome |
|---|---|
| Phase 3.6 | Approved security and access-control baseline: 30-minute inactivity timeout, session invalidation on role change/deactivation, and temporary failed-login throttling |
| Phase 3.7.1 | Approved requester, technician and administrator roles and permissions |
| Phase 3.7.2.1 | Approved ticket creation and submission workflow |
| Phase 3.7.2.2 | Approved assignment, reassignment, atomic claim, workload visibility and previous-technician access |
| Phase 3.7.2.3 | Approved ticket lifecycle and status management |
| Phase 3.7.2.4 | Approved public comments, internal notes and notification rules |
| Phase 3.7.2.5 | Approved resolution and requester confirmation/rejection workflow |
| Phase 3.7.2.6 | Approved reopening, archive and restoration rules |
| Phase 3.8 | Approved three-tier modular monolithic architecture, technology stack, supporting dependencies, database, session, attachment and notification architecture |
| Phase 3.9 | Approved conceptual database design and relationships, including `ResolutionResponse` |
| Phase 3.10 | Approved schema decisions: 5 attachments per ticket, 10 MB per file, PDF/JPG/JPEG/PNG, 90-day session retention, dedicated access-revocation records, one response per resolution, case-insensitive category uniqueness, archive history in audit logs, separate resolved workload metric, and technical safeguards |

### Source of truth

The controlled project references are:

1. **SRS Version 1.1** — consolidated requirements and architecture baseline, pending formal sign-off.
2. **Approved Phase 3.6–3.10 decisions** — the decision history summarized above.
3. **Current implementation and migrations** — once implementation begins, these must conform to the approved SRS or be changed through documented change control.

SRS Version 1.0 is retained as the historical baseline and must not be silently overwritten.

---

## Change control

Do not change an approved architectural or workflow decision informally. A proposed change must identify the affected requirement/section, explain the reason, assess functional/security/database/testing impact, receive the required approval, and be reflected in the SRS and this README.

**Implementation status:** This README documents the approved design baseline. It does not claim that the application, database schema, routes, templates, or tests have already been implemented.
