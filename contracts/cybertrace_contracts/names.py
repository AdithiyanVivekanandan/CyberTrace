"""Every fixed name shared with the database. A backend test compares them with its CHECK lists."""

from typing import Literal

Environment = Literal["authorized_test", "simulated"]
Provider = Literal[
    "telegram", "whatsapp", "messenger", "instagram", "x", "website", "simulated", "upload"
]
EventKind = Literal[
    "message_received",
    "message_edited",
    "message_deleted",
    "delivery_status",
    "page_snapshot",
    "web_reply_received",
    "outbound_intent",
    "outbound_result",
    "document_uploaded",
]
Direction = Literal["inbound", "outbound", "none"]
Origin = Literal["participant", "bot", "investigator", "system", "simulation"]
SourceKind = Literal["message", "document", "web_page"]

ObservationType = Literal[
    "name",
    "alias",
    "phone",
    "email",
    "handle",
    "profile_url",
    "telegram_id",
    "whatsapp_id",
    "upi_id",
    "bank_account",
    "crypto_address",
    "url",
    "domain",
    "location",
    "organization",
    "related_person",
    "product",
    "scheme",
    "other",
]
ClaimType = Literal["observed", "claimed", "inferred"]
Polarity = Literal["affirmed", "negated", "hypothetical", "example"]
SpeakerRole = Literal["participant", "bot", "investigator", "quoted_third_party", "unknown"]
RelationType = Literal[
    "shared_contact_claim",
    "shared_payment_identifier",
    "shared_infrastructure",
    "shared_mention",
    "similar_identifier",
    "similar_narrative",
    "contradiction",
]
Strength = Literal["exact", "contextual", "weak"]
FraudCategory = Literal[
    "investment_trading",
    "recruitment",
    "task_based",
    "ecommerce",
    "customer_care_impersonation",
    "loan_financial",
    "other_financial",
    "undetermined",
]

ProposalAction = Literal["draft", "wait", "escalate", "propose_close"]
ProposalStatus = Literal[
    "DRAFT", "NEEDS_REVIEW", "ALLOWED", "REJECTED", "STALE", "EXPIRED", "BLOCKED"
]
EngagementMode = Literal[
    "PENDING", "ACTIVE", "PAUSING", "PAUSED", "MANUAL", "TERMINATED", "EXPIRED"
]
DispatchStatus = Literal[
    "QUEUED",
    "PREPARED",
    "SUBMITTING",
    "ACCEPTED",
    "DELIVERED",
    "READ",
    "FAILED",
    "UNKNOWN",
    "CANCELED",
]
JobStatus = Literal[
    "QUEUED", "LEASED", "RUNNING", "RETRY_WAIT", "COMPLETE", "FAILED", "DEAD_LETTER"
]
ReviewState = Literal["PENDING", "ACCEPTED", "REJECTED", "DEFERRED", "SUPERSEDED"]
ConnectionState = Literal[
    "MISSING_CREDENTIALS",
    "PENDING_APPROVAL",
    "RESTRICTED",
    "CONNECTED",
    "ERROR",
    "DISCONNECTED",
    "SIMULATED",
]

ErrorCode = Literal[
    "BAD_REQUEST",
    "VALIDATION_FAILED",
    "NOT_AUTHENTICATED",
    "LOGIN_FAILED",
    "TOO_MANY_ATTEMPTS",
    "FORBIDDEN",
    "NOT_A_MEMBER",
    "ORIGIN_REFUSED",
    "NOT_FOUND",
    "METHOD_NOT_ALLOWED",
    "CONFLICT",
    "EPOCH_CONFLICT",
    "STALE_PROPOSAL",
    "LEASE_LOST",
    "IDEMPOTENCY_KEY_REQUIRED",
    "IDEMPOTENCY_MISMATCH",
    "BODY_TOO_LARGE",
    "INVALID_TRANSITION",
    "COVERAGE_INCOMPLETE",
    "INVALID_SOURCE_SPAN",
    "INTERNAL_ERROR",
    "UNAVAILABLE",
]
