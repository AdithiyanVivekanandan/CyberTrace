"""The mock answer of every endpoint. Lists hold one item for each status that can occur."""

from dataclasses import dataclass
from typing import Literal, get_args

from cybertrace_contracts import names
from pydantic import JsonValue

NOW = "2026-12-21T10:30:00Z"
LATER_TIME = "2027-01-15T00:00:00Z"
SHA = "0" * 64


def uid(number: int) -> str:
    return f"{number:08x}-0000-4000-8000-000000000000"


USER, TENANT, CASE, CONNECTION, PARTICIPANT = (uid(number) for number in range(1, 6))
ENGAGEMENT, THREAD, ACCOUNT, EVENT, SNAPSHOT = (uid(number) for number in range(6, 11))


@dataclass(frozen=True)
class Example:
    method: Literal["GET", "POST"]
    path: str
    status: int
    body: JsonValue


def each(first_id: int, statuses: object, make: str, **fields: JsonValue) -> list[JsonValue]:
    """One item per status, each with its own ID. make names the ID and the status field."""
    id_field, status_field = make.split()
    return [
        {id_field: uid(first_id + number), status_field: status, **fields}
        for number, status in enumerate(get_args(statuses))
    ]


def page(items: list[JsonValue]) -> JsonValue:
    return {"items": items, "next_offset": None}


ME: JsonValue = {
    "user_id": USER,
    "tenant_id": TENANT,
    "email": "asha@example.com",
    "display_name": "Asha (simulated)",
    "role": "investigator",
}
CASE_BODY: dict[str, JsonValue] = {
    "case_id": CASE,
    "case_ref": "SIM-001",
    "title": "Simulated shop complaint",
    "category": "ecommerce",
    "workspace": "simulation",
    "status": "open",
    "background": "Invented for the mock server. கடை புகார்.",
    "created_at": NOW,
    "my_role": "lead",
}
LEAD: JsonValue = {
    "lead_id": uid(20),
    "kind": "phone",
    "value": "98765 43210",
    "platform": "whatsapp",
    "origin": "complaint",
    "source_ref": None,
    "notes": None,
    "created_by": USER,
    "created_at": NOW,
}
PARTICIPANT_BODY: dict[str, JsonValue] = {
    "participant_id": PARTICIPANT,
    "label": "Participant A",
    "consent_ref": "FORM-1",
    "consent_at": NOW,
    "revoked_at": None,
}
ENGAGEMENT_BODY: dict[str, JsonValue] = {
    "participant_id": PARTICIPANT,
    "connection_id": CONNECTION,
    "objective": "Learn which payment details the seller gives.",
    "test_persona": "A first-time buyer",
    "collect_allowed": True,
    "reply_allowed": True,
    "allowed_actions": ["auto_reply", "ask_questions"],
    "max_sends_per_hour": 20,
    "epoch": 2,
    "expires_at": LATER_TIME,
    "approved_by": USER,
    "approved_at": NOW,
}
CONNECTION_BODY: dict[str, JsonValue] = {
    "provider": "simulated",
    "label": "Simulated shop",
    "account_ref": "sim-shop",
    "environment": "simulated",
    "receive_mode": "fixture",
    "verified_live_at": None,
    "last_inbound_at": NOW,
    "last_outbound_at": None,
    "capabilities": [
        {"operation": "receive", "state": "SUPPORTED"},
        {"operation": "read_status", "state": "UNSUPPORTED"},
    ],
}
SIMULATED_CONNECTION: JsonValue = {
    "connection_id": CONNECTION,
    "auth_state": "SIMULATED",
    **CONNECTION_BODY,
}

DISPATCH_BODY: dict[str, JsonValue] = {
    "thread_id": THREAD,
    "kind": "chat_message",
    "origin": "ai",
    "content_text": "Seri sir, endha company?",
    "reconcile_note": None,
    "created_at": NOW,
}

TEXT = "Sir 😀 indha number ku call pannunga 98765 43210"
THREAD_BODY: dict[str, JsonValue] = {
    "engagement_id": ENGAGEMENT,
    "connection_id": CONNECTION,
    "environment": "simulated",
    "timeline_version": 3,
    "automation_hold": False,
    "hold_reason": None,
}
TURN: JsonValue = {
    "turn_id": uid(30),
    "seq": 1,
    "event_id": EVENT,
    "event_revision": 1,
    "direction": "inbound",
    "origin": "simulation",
    "text": TEXT,
    "supersedes_turn_id": None,
    "captured_at": NOW,
    "event_kind": "message_received",
    "dispatch_status": None,
    "integrity_ok": True,
}
PROPOSAL_BODY: dict[str, JsonValue] = {
    "thread_id": THREAD,
    "action": "draft",
    "reason_code": "ASK_DETAILS",
    "draft_text": "Seri sir, endha company?",
    "draft_sha256": SHA,
    "reasons": ["NOT_ALLOWED_AUTO_REPLY"],
    "created_at": NOW,
    "epoch": 2,
    "expires_at": LATER_TIME,
}
OBSERVATION_BODY: dict[str, JsonValue] = {
    "obs_type": "phone",
    "raw_value": "98765 43210",
    "normalized_value": "+919876543210",
    "claim_type": "claimed",
    "polarity": "affirmed",
    "speaker_role": "participant",
    "account_id": ACCOUNT,
    "environment": "simulated",
    "origin": "extracted",
    "supersedes_id": None,
    "source_deleted_at": None,
}
LINK_BODY: dict[str, JsonValue] = {
    "revision": 1,
    "account_a": ACCOUNT,
    "account_b": uid(31),
    "relation_type": "shared_payment_identifier",
    "strength": "exact",
    "explanation": "Both accounts gave the same UPI ID.",
    "observation_ids": [uid(200)],
}
JOB_BODY: dict[str, JsonValue] = {
    "job_type": "extraction",
    "attempts": 1,
    "max_attempts": 5,
    "last_error_code": None,
    "created_at": NOW,
}
REVIEW: JsonValue = {"review_id": uid(32), "decision": "accept", "at": NOW}
REPORT: JsonValue = {
    "report_id": uid(33),
    "snapshot_id": SNAPSHOT,
    "version": 1,
    "kind": "final",
    "released_at": None,
    "exports": [{"export_id": uid(42), "format": "pdf", "sha256": SHA, "byte_length": 3}],
}
SNAPSHOT_STATUS = Literal["BUILDING", "READY", "RELEASED", "STALE"]
JOB_ACCEPTED: JsonValue = {"job_id": uid(34)}
SPAN: JsonValue = {
    "event_id": EVENT,
    "event_revision": 1,
    "text_sha256": SHA,
    "source_kind": "message",
    "page": None,
    "start": 36,
    "end": 47,
    "excerpt": "98765 43210",
}
APPROVAL: JsonValue = {"review_id": uid(32), "decision": "approve", "at": NOW}
SOURCE: dict[str, JsonValue] = {
    "source_id": uid(40),
    "url": "https://shop.example/",
    "source_ref": None,
    "scope": "page",
    "requested_by": USER,
    "requested_at": NOW,
    "approved_at": None,
    "revoked_at": None,
}

BUILT = [
    Example("GET", "/health", 200, {"status": "ok"}),
    Example("GET", "/ready", 200, {"status": "ok"}),
    Example("POST", "/v1/auth/login", 204, None),
    Example("POST", "/v1/auth/logout", 204, None),
    Example("GET", "/v1/me", 200, ME),
    Example("GET", "/v1/cases", 200, page([CASE_BODY])),
    Example("POST", "/v1/cases", 201, CASE_BODY),
    Example("GET", "/v1/cases/{case_id}", 200, CASE_BODY),
    Example(
        "POST",
        "/v1/cases/{case_id}/members",
        201,
        {
            "user_id": uid(21),
            "email": "ravi@example.com",
            "display_name": "Ravi (simulated)",
            "role": "member",
        },
    ),
    Example("GET", "/v1/cases/{case_id}/leads", 200, page([LEAD])),
    Example("POST", "/v1/cases/{case_id}/leads", 201, LEAD),
    Example(
        "GET",
        "/v1/cases/{case_id}/participants",
        200,
        page([PARTICIPANT_BODY, {**PARTICIPANT_BODY, "revoked_at": NOW}]),
    ),
    Example("POST", "/v1/cases/{case_id}/participants", 201, PARTICIPANT_BODY),
    Example(
        "POST",
        "/v1/cases/{case_id}/participants/{participant_id}/consent-revocations",
        200,
        {
            "participant_id": PARTICIPANT,
            "ended_engagements": [{"engagement_id": ENGAGEMENT, "mode": "TERMINATED", "epoch": 3}],
        },
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/engagements",
        200,
        page(each(100, names.EngagementMode, "engagement_id mode", **ENGAGEMENT_BODY)),
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/engagements",
        201,
        {"engagement_id": ENGAGEMENT, "mode": "PENDING", **ENGAGEMENT_BODY},
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/engagements/{engagement_id}/commands",
        200,
        {"engagement_id": ENGAGEMENT, "mode": "PAUSING", "epoch": 3},
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/engagements/{engagement_id}/routes",
        201,
        {
            "route_id": uid(22),
            "engagement_id": ENGAGEMENT,
            "connection_id": CONNECTION,
            "provider_thread_ref": "thread-a",
            "status": "active",
        },
    ),
    Example(
        "GET",
        "/v1/connections",
        200,
        page(each(120, names.ConnectionState, "connection_id auth_state", **CONNECTION_BODY)),
    ),
    Example(
        "GET",
        "/v1/connections/{connection_id}",
        200,
        {
            "connection_id": CONNECTION,
            "auth_state": "SIMULATED",
            **CONNECTION_BODY,
            "checks": [{"kind": "identity", "result": "pass", "detail": None, "run_at": NOW}],
        },
    ),
    Example("POST", "/v1/connections", 201, SIMULATED_CONNECTION),
    Example("POST", "/v1/connections/{connection_id}/verify", 200, SIMULATED_CONNECTION),
    Example("POST", "/v1/connections/{connection_id}/disconnect", 200, SIMULATED_CONNECTION),
    Example(
        "POST",
        "/v1/cases/{case_id}/threads/{thread_id}/manual-replies",
        202,
        {"dispatch_id": uid(35), "status": "QUEUED", **DISPATCH_BODY, "origin": "investigator"},
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/dispatches",
        200,
        page(each(180, names.DispatchStatus, "dispatch_id status", **DISPATCH_BODY)),
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/dispatches/{dispatch_id}/reconcile",
        200,
        {"dispatch_id": uid(36), "status": "ACCEPTED", **DISPATCH_BODY},
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/threads",
        200,
        page(
            each(
                140,
                Literal["ACTIVE", "PAUSED", "COMPLETED", "FAILED"],
                "thread_id status",
                **THREAD_BODY,
            )
        ),
    ),
    Example("GET", "/v1/cases/{case_id}/threads/{thread_id}/turns", 200, page([TURN])),
    Example(
        "GET",
        "/v1/cases/{case_id}/proposals",
        200,
        page(each(160, names.ProposalStatus, "proposal_id status", **PROPOSAL_BODY)),
    ),
    Example("POST", "/v1/cases/{case_id}/proposals/{proposal_id}/reviews", 201, APPROVAL),
    Example(
        "GET",
        "/v1/cases/{case_id}/observations",
        200,
        page(each(200, names.ReviewState, "observation_id review_state", **OBSERVATION_BODY)),
    ),
    Example("GET", "/v1/cases/{case_id}/observations/{observation_id}/source", 200, [SPAN]),
    Example("POST", "/v1/cases/{case_id}/observations/{observation_id}/reviews", 201, REVIEW),
    Example(
        "GET",
        "/v1/cases/{case_id}/observations/{observation_id}/cross-case-matches",
        200,
        [
            {
                "other_case_id": uid(37),
                "other_case_ref": "SIM-002",
                "other_observation_id": uid(38),
                "obs_type": "phone",
                "normalized_value": "+919876543210",
                "strength": "exact",
            }
        ],
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/links",
        200,
        page(each(220, names.ReviewState, "link_id status", **LINK_BODY)),
    ),
    Example("POST", "/v1/cases/{case_id}/links/{link_id}/reviews", 201, REVIEW),
    Example(
        "GET",
        "/v1/cases/{case_id}/assessments",
        200,
        page(
            each(
                240,
                names.ReviewState,
                "assessment_id review_state",
                category="ecommerce",
                rationale="Asks for payment before delivery.",
                account_id=ACCOUNT,
                observation_ids=[uid(200)],
            )
        ),
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/accounts/{account_id}/profile",
        200,
        {
            "account_id": ACCOUNT,
            "version": 1,
            "review_state": "PENDING",
            "stale": False,
            "assertions": [
                {
                    "section": "payment",
                    "statement": "Gave a UPI ID for payment.",
                    "observation_ids": [uid(200)],
                    "link_ids": [],
                }
            ],
        },
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/events/{event_id}",
        200,
        {
            "event_id": EVENT,
            "revision": 1,
            "text": TEXT,
            "text_sha256": SHA,
            "captured_at": NOW,
            "integrity_ok": True,
            "receipt_id": uid(40),
        },
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/jobs",
        200,
        page(each(260, names.JobStatus, "job_id status", **JOB_BODY)),
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/audit",
        200,
        page(
            [
                {
                    "entry_id": 1,
                    "actor_kind": "user",
                    "actor_id": USER,
                    "action": "case.create",
                    "target_kind": "case",
                    "target_id": CASE,
                    "at": NOW,
                }
            ]
        ),
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/remarks",
        201,
        {
            "remark_id": uid(39),
            "target_kind": "case",
            "target_id": CASE,
            "body": "Simulated remark",
            "is_follow_up": False,
            "at": NOW,
            "author_id": USER,
        },
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/remarks",
        200,
        page(
            [
                {
                    "remark_id": uid(39),
                    "target_kind": "case",
                    "target_id": CASE,
                    "body": "Simulated remark",
                    "is_follow_up": False,
                    "at": NOW,
                    "author_id": USER,
                }
            ]
        ),
    ),
    Example(
        "POST",
        "/v1/cases/{case_id}/uploads",
        202,
        {"event_id": EVENT, "text_event_id": uid(41), "pages": 2, "sha256": SHA},
    ),
    Example("GET", "/v1/cases/{case_id}/sources", 200, page([SOURCE])),
    Example("POST", "/v1/cases/{case_id}/sources", 201, SOURCE),
    Example(
        "POST",
        "/v1/cases/{case_id}/sources/{source_id}/approve",
        200,
        {**SOURCE, "approved_at": NOW},
    ),
    Example(
        "POST", "/v1/cases/{case_id}/sources/{source_id}/revoke", 200, {**SOURCE, "revoked_at": NOW}
    ),
    Example("POST", "/v1/cases/{case_id}/snapshots", 202, JOB_ACCEPTED),
    Example(
        "GET",
        "/v1/cases/{case_id}/snapshots",
        200,
        page(
            each(280, SNAPSHOT_STATUS, "snapshot_id status", coverage_complete=True, created_at=NOW)
        ),
    ),
    Example(
        "GET",
        "/v1/cases/{case_id}/snapshots/{snapshot_id}",
        200,
        {
            "snapshot_id": SNAPSHOT,
            "status": "READY",
            "coverage_complete": True,
            "created_at": NOW,
        },
    ),
    Example("POST", "/v1/cases/{case_id}/snapshots/{snapshot_id}/reports", 202, JOB_ACCEPTED),
    Example("POST", "/v1/cases/{case_id}/reports/{report_id}/release", 200, REPORT),
    Example("GET", "/v1/cases/{case_id}/reports", 200, page([REPORT])),
]
