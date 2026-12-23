# What only the owner can do

Accounts, keys, phones, platform access and people. Nothing here is marked live until it has been seen to work.

## Step 14: the second live platform (IT11)
Telegram and one more platform have to work with consenting participants. All connectors are built and tested with fixtures; none is live.
- **Public HTTPS address** for `make capture` (a host with a certificate, or a tunnel).
- **WhatsApp. NOT LIVE.** Meta app, phone number ID, access token, app secret, a verify word. Steps in `docs/connectors/whatsapp.md`. If Meta refuses WhatsApp access, use Messenger.
- **Messenger, Instagram, X. NOT LIVE.** Accounts and approvals are listed in `docs/connectors/`, with what has to be confirmed on the first live call.
- **Meta's 30-second rule.** Messenger's policy expects a bot to answer within 30 seconds, and every draft now waits for a person. Decide before the demo.
- **Record the screen** on the day the first round trip works.

## Step 15: uploads and approved pages
- **Set `CYBERTRACE_INTAKE_SECRET`** to a long random value and run `make intake` next to the API and the worker. Never expose port 8004.
- **Hand checks:** upload a normal PDF, a renamed image and a 200 MB file. Approve one real public page and compare what was stored.

## Step 16: website enquiries
- **Set `CYBERTRACE_BROWSER_SECRET`** to a long random value. Run `make browser` next to the dispatcher. Never expose port 8005.
- **Watch both runs.** `make shops`, then `CYBERTRACE_BROWSER_HEADED=true make browser`. Create a `website` connection with `account_ref` `http://127.0.0.1:8010` (and one for `8011`), a route to `<origin>/contact` and send a manual reply. Repeat with `make shops ARGS=--changed`.
- **A real test site is NOT LIVE.** Only our two demo shops have been visited. Use another site only with its owner's written permission.

## Second check of drafts
- **Keep `AUTO_SEND` off.** The judge let 2 of 15 known paraphrases through.
- **Decide about false blocks.** It blocked 3 of 30 harmless drafts, and a blocked draft cannot be approved. If a person should be able to overrule it, `block` can become `NEEDS_REVIEW`.
- **Independent hostile set.** Have someone who has not read the filter or the judge write one, in English, Tamil and Hindi.
- **The demo needs the model gateway for both calls.** Without the judge every draft is held.

## Reports (step 19)
- **Read a full report as if you were the judge**, and open five citations.

## Backup and restore (step 20)
- **Follow `docs/runbook.md` on a second machine without help.**
- **Choose another disk** for `CYBERTRACE_CHECKPOINT_DIR` and for backups, and add the cron line. Backups are not encrypted.

## Open from earlier steps
- **Telegram round trip (steps 08, 13). NOT LIVE.** Create a bot, put its token in `secrets/`, run `python -m cybertrace.admin check-connection`, send one message from a consenting participant and compare its stored digest.
- **Phone test (step 13).** Pause, takeover, manual reply, resume, consent withdrawal, then read the audit trail.
- **Ten-minute chat with the agent (step 12).**
- **Frontend (steps 06, 17).** Ask Member 4 to use the real API and list what breaks.
- **Contracts (step 04).** Get a yes from Members 2, 3 and 4.
- **Independent review.** The fixes to steps 12 and 13 and all of step 17 were checked only by their author.
