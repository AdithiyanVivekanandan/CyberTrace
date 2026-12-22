# Decisions

Newest first. One entry per decision: date, choice, reason, how to reverse it.

- 2026-12-22: Cross-case matches are shown only to case members and to supervisors.
- 2026-12-22: One login user per process per database, each in exactly one `ct_*` role. This settles a wording difference between the two design documents.
- 2026-12-22: PostgreSQL 16 in Docker Compose, one server with two databases. SQLAlchemy Core, psycopg 3, server-side cookie sessions.
- 2026-12-21: Architecture frozen. Targeted fixes only.
- 2026-12-21: External AI models are off for live cases. Consent revocation ends the participant's engagements. A wider scope needs a new engagement.

Open
- Reuse the existing FastAPI and Qwen code, or start clean. This kit assumes clean.
- Which machine and GPU runs Qwen at the demo. Sets the model gateway limits.
