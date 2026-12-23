# WhatsApp

**Status: NOT LIVE.** Missing: a Meta app with WhatsApp, a phone number ID, an access token, a public
HTTPS address and a participant who has opted in.

- API: Cloud API, Graph API v27.0.
  Docs: https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint
  and `.../webhooks/reference/messages`, `.../webhooks/reference/messages/status`, `.../messages/send-messages`,
  `.../support/error-codes`.
- Permissions: an access token with messaging access to the number. The pages read do not name the permission.
- Supported: receive, send, delivery and read status. Edits and deletions are not documented there.
  Attachments: only captions are kept.
- Limits:
  - Free text only within 24 hours of the participant's last message. Later the send is canceled with
    `REPLY_WINDOW_CLOSED`. Templates are not sent.
  - 4,096 characters. Codes 4, 80007, 130429 and 131056 are rate limits.
  - A delivery holds up to 1,000 updates and 3 MB. Meta repeats a failed delivery for up to 7 days.
  - The address needs a certificate from a real authority; self-signed ones are refused.
  - Meta posts every number of an app to one address. Only the connection's own number is accepted, so use
    one app for each connection.
- Setup:
  1. `<name>_token` (access token), `<name>_webhook` (app secret), `<name>_verify` (a word you choose).
  2. Create the connection with `account_ref` = the phone number ID, `receive_mode: webhook`.
  3. In the app dashboard set the callback address and verify token, and subscribe to `messages`.
  4. `check-connection`, add a route for the participant's number (digits only, with country code),
     then one round trip and `verify-live`.
- A participant who hides their number is identified by a business-scoped ID; route that instead.
