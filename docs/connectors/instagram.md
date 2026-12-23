# Instagram

**Status: NOT LIVE.** Missing: a Meta app, an Instagram professional account, its token, a public HTTPS
address and a participant who has written first.

- API: Instagram API with Instagram Login, `graph.instagram.com` v27.0.
  Docs: https://developers.facebook.com/docs/instagram-platform/instagram-api-with-instagram-login/messaging-api
  and the Instagram Platform webhook pages (setup, fields, examples).
- Permissions: `instagram_business_basic`, `instagram_business_manage_messages`. Accounts we do not own need
  Advanced Access, business verification and a live app.
- Supported: receive, send, deletions. Edits are listed but their shape was not read.
- Limits: 24 hours after the participant's last message. 1,000 bytes of text, checked before sending.
  No group chats. Meta repeats a failed delivery for up to 36 hours.
- Setup:
  1. `<name>_token`, `<name>_webhook` (app secret), `<name>_verify`.
  2. Connection: `account_ref` = the Instagram account ID.
  3. Subscribe: `POST /<IG_ID>/subscribed_apps?subscribed_fields=messages`.
- To confirm on the first live call:
  - No literal sample of a message delivery was read. The parser follows the field descriptions.
    Accounts set up through Unified Login deliver a different shape, which is refused.
  - The signature is taken to be the same as Messenger's over the exact bytes.
  - `check-connection` reads `GET /<IG_ID>?fields=id`, which the pages read do not describe.
