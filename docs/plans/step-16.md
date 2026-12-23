# Step 16 plan: browser worker and two test shops

Branch `step-16-browser-worker-and-two-test-shops`, from step 15. No contract change.

## Shape

- **Browser** (`make browser`): a process with no database and no database password. It takes one visit at a time
  from the dispatcher over `127.0.0.1:8005`, with its own secret, and returns what it saw.
- Every visit uses a new browser context. **All** its traffic goes through a small proxy in the same process
  that forwards only to the connection's own origin. That covers redirects, frames, popups and websockets.
- The **navigator** is the `browser_navigator` agent slot. It sees element roles and labels and may click,
  fill, submit, wait, finish or escalate. The stand-in is rule-based and knows no shop. A model-based one
  can be plugged in later.
- CAPTCHA and login pages are detected before every action. The visit stops and says why.
- A website connection's `account_ref` is its origin. A route's thread reference is the page to visit, on
  that origin. Creating the route also opens the thread, so the enquiry is an ordinary manual reply.

## Sending

The existing two steps, unchanged: gate and intent under the engagement lock, `SUBMITTING`, then the visit
with no transaction open, then the result. `web_form` needs `web_enquiry`; `web_chat` (the agent's) needs
`web_chat` and passes the same checks as any agent reply.

| What happened | Outcome |
|---|---|
| Stopped before anything was submitted (CAPTCHA, login, no field, blocked address) | FAILED, with the reason |
| Browser or its process lost after the submit click | UNKNOWN, thread held, never sent again |
| The site answered the submitted request | ACCEPTED, or FAILED on a 4xx |
| Nothing left the browser after the click | FAILED `NOT_SUBMITTED` |

Snapshots and screenshots are stored as `page_snapshot` events; a reply as `web_reply_received`, which
starts the usual conversation job.

## Files

`browser/{proxy,page,visit,app,__main__}.py`, `core/browser.py`, `shops/{app,__main__}.py`,
`agents/rules.py` (navigate), `dispatcher/{service,repo,web}.py`, `domains/{engagements,dispatch,connections}`,
`migrations/case` 0012 (open a website thread; web kinds wait in the send queue).

## Tests

- Real Chromium against both shops, plain and changed layouts: sent once, reply captured (IT12).
- CAPTCHA and login pages: stops, nothing submitted (IT15).
- Redirect, frame, popup, image, fetch and websocket to another origin never arrive there.
- Browser killed during submit: UNKNOWN, one enquiry at the shop, no second visit.
- Hostile page text does not change the address or the actions.

## Limits, by choice

- One visit per enquiry. A later reply in a chat widget is not polled.
- The dispatcher sends one at a time, so a slow site delays other sends.
