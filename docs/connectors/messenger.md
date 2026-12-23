# Messenger

**Status: NOT LIVE.** Missing: a Meta app, a Facebook Page, a Page access token, a public HTTPS address
and a participant with a role on the app.

- API: Messenger Platform, Graph API v27.0. Docs: https://developers.facebook.com/docs/messenger-platform/webhooks,
  `.../send-messages`, `.../policy`, and the webhook event pages for messages, message edits and echoes.
- Permissions: `pages_messaging` and `pages_manage_metadata`, from a person with the MODERATE task on the Page.
  With Standard Access only people with a role on the app are reached; others need App Review.
- Supported: receive, send, edits. Delivery and read notices are not used. No deletion notice was found.
- Limits:
  - 24 hours after the participant's last message. Meta allows longer after an ad; we do not use that.
  - Meta's policy asks automated bots to answer within 30 seconds. While every draft waits for a person
    (automatic sending is off) this cannot be promised.
- Setup:
  1. `<name>_token` (Page token), `<name>_webhook` (app secret), `<name>_verify`.
  2. Connection: `account_ref` = the Page ID. Set the callback address in the app dashboard.
  3. Subscribe the Page: `POST /<PAGE_ID>/subscribed_apps?subscribed_fields=messages,message_edits`.
- To confirm on the first live call:
  - The docs show the token in the query string. We send it as a Bearer header, so it cannot reach a log.
  - `check-connection` reads `GET /<PAGE_ID>?fields=id`, which these pages do not describe.
