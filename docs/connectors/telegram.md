# Telegram

**Status: NOT LIVE.** Missing: a bot token and a consenting participant.

- API: Bot API, https://core.telegram.org/bots/api. Webhook or polling.
- Permissions: a bot token from BotFather. The participant has to write to the bot first.
- Supported: receive, send, edits. No delivery or read status, no older messages. Attachments are not read.
- Limits: only private chats belong to a case. A refusal with `retry_after` is recorded as rate limited.
  No reply window.
- Setup: `secret_ref` files `<name>_token` and `<name>_webhook`; `account_ref` is the bot's username or ID.
  `check-connection <id> --webhook-url https://.../hooks/<id>` sets the webhook. Without a public address
  use `receive_mode: polling` and `python -m cybertrace.capture.poll <id>`.
