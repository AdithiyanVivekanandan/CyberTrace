# X

**Status: NOT LIVE.** Missing: a developer account with access to direct messages, an app, a user token,
a public HTTPS address without a port, and a participant.

- API: X Activity API (`dm.received`) and `POST /2/dm_conversations/with/{participant_id}/messages`.
  The older Account Activity API is being retired and is not used.
  Docs: https://docs.x.com/x-api/webhooks/introduction, `.../webhooks/quickstart`, `.../activity/introduction`,
  `.../activity/event-payloads`, `.../direct-messages/send-a-new-message-to-a-user`.
- Permissions: a user token with `dm.write`, `tweet.read` and `users.read`. Access tier and price for
  direct messages were not found.
- Supported: receive, send. Encrypted chats are a separate event type and are not read.
- Limits: no reply window was found. A recipient may refuse messages; that send is recorded as failed.
  The token is not refreshed: replace the file when it expires.
- Setup:
  1. `<name>_token` (user token), `<name>_webhook` (OAuth 2.0 client secret).
  2. Connection: `account_ref` = our numeric user ID, `receive_mode: webhook`.
  3. Register the address (`POST /2/webhooks`) and subscribe to `dm.received`
     (`POST /2/activity/subscriptions`). X checks the address with a `crc_token`, also later.
- To confirm on the first live call:
  - The shape of a direct message event was read only as a summary.
  - `check-connection` reads `GET /2/users/me`, which the pages read do not describe.
