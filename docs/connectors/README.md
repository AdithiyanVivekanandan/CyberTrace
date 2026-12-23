# Connectors

One file for each platform: API, permissions, limits, setup and status. The facts were read from the
official documentation on 2026-12-23, and each file says what could not be read.

| Platform | Status |
| --- | --- |
| [Telegram](telegram.md) | NOT LIVE: no bot yet |
| [WhatsApp](whatsapp.md) | NOT LIVE: no Meta app or number |
| [Messenger](messenger.md) | NOT LIVE: no Meta app or Page |
| [Instagram](instagram.md) | NOT LIVE: no Meta app or professional account |
| [X](x.md) | NOT LIVE: no developer account |

A connection is live only after a recorded round trip with the real platform.

## The same for all of them

- Secrets are files in `CYBERTRACE_SECRETS_DIR`, named after the connection's `secret_ref`:
  `<name>_token`, `<name>_webhook`, and for Meta `<name>_verify`. The database holds only the name.
- The webhook address is `https://<public host>/hooks/<connection_id>`, served by `make capture`.
- `python -m cybertrace.admin check-connection <connection_id>` proves the secret and the account.
- `python -m cybertrace.admin verify-live <connection_id>` sets `verified_live_at`. It needs the platform's
  own address, a working credential, and on one thread a participant's message followed by a reply that
  the platform accepted. Run it where the dispatcher runs, with the same settings.
- `GET /v1/connections/{connection_id}` shows the state, the supported functions and the latest checks.
