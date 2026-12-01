# LINE Bot Webhook Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a signed LINE Messaging API webhook that acknowledges verification requests, filters private/group text events, and sends a safe test reply without reading or changing ordering data.

**Architecture:** A FastAPI router owns HTTP concerns and verifies the raw request body before JSON parsing. Pure event and signature rules live in `line_webhook_service.py`; the outbound LINE API call lives behind `LineMessagingClient`, keeping external HTTP separate from the ordering services. Existing `httpx` is reused, and no database, migration, SDK, or frontend behavior is added.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic Settings v2, `hmac`/`hashlib`, httpx, pytest

**Spec:** `docs/AI/LINE_Bot_Webhook.md`

## Global Constraints

- Preserve every existing API request/response behavior and do not access order, menu, authentication, or database code.
- Validate `X-Line-Signature` against the exact raw request bytes before JSON parsing, using HMAC-SHA256 and constant-time comparison.
- Never log or commit the channel secret, access token, full LINE user/group ID, reply token, or full message text.
- Private text messages may reply; group text messages reply only when they begin with `/點餐` or contain `mention.mentionees[].isSelf == true`.
- Ignore non-message, non-text, missing-token, and untriggered group events while returning HTTP 200.
- Do not add a LINE SDK or any other dependency; reuse installed `httpx`.
- Do not modify data models, migrations, frontend UI, `.env`, or the untracked files under `docs/AI/`.
- Source changes do not require an image rebuild because `backend/app/` is bind-mounted; applying new environment values requires an explicitly approved app-container recreation.
- No Git commit, push, LINE Console change, ngrok change, or container recreation is authorized by this plan.

## Review Focus

- A syntactically valid signature for a different raw body must fail with HTTP 400 and no reply call.
- Validly signed malformed JSON must return HTTP 400 without exposing parser details.
- An `events` value that is absent or not a list must be handled safely rather than causing HTTP 500.
- A malformed `mention` structure must be treated as not mentioned rather than raising an exception.
- One outbound failure in a multi-event payload must be sanitized and must not prevent later eligible events from being attempted.

---

### Task 1: Pure signature and event rules

**Files:**
- Create: `backend/app/services/line_webhook_service.py`
- Create: `backend/tests/test_line_webhook_service.py`

**Interfaces:**
- Consumes: Raw webhook bytes, signature/secret strings, and JSON-decoded objects.
- Produces: `ReplyInstruction(reply_token: str, text: str, event_id: str | None)`, `verify_signature(body: bytes, signature: str, channel_secret: str) -> bool`, and `collect_reply_instructions(payload: object) -> list[ReplyInstruction]`.

- [ ] **Step 1: Write failing signature tests**

  Add tests proving that an HMAC-SHA256/Base64 signature for the exact bytes is accepted, a mutated body is rejected, malformed Base64 is rejected, and blank signature/secret values are rejected.

- [ ] **Step 2: Run the signature tests and confirm RED**

  Run: `pytest tests/test_line_webhook_service.py -k signature -v`

  Expected: collection/import failure because `app.services.line_webhook_service` does not exist.

- [ ] **Step 3: Implement `verify_signature` minimally**

  Compute the digest with `hmac.new(..., hashlib.sha256)`, Base64-encode it, and compare with `hmac.compare_digest`; return `False` for missing or malformed input.

- [ ] **Step 4: Run the signature tests and confirm GREEN**

  Run: `pytest tests/test_line_webhook_service.py -k signature -v`

  Expected: all selected tests pass.

- [ ] **Step 5: Write failing event-filter tests**

  Cover empty/missing/non-list `events`, private text, group `/點餐`, group self-mention, ordinary group text, malformed mention data, non-text events, missing/blank `replyToken`, special characters, and multiple mixed events.

- [ ] **Step 6: Run the event-filter tests and confirm RED**

  Run: `pytest tests/test_line_webhook_service.py -k instruction -v`

  Expected: failure because `ReplyInstruction` and `collect_reply_instructions` are absent.

- [ ] **Step 7: Implement the minimal event rules**

  Return instructions in input order. Prefix reply text with `點餐系統已收到：`; cap the echoed input at 1,000 Unicode characters; preserve special characters; never require `userId` or `groupId`.

- [ ] **Step 8: Run all service tests and confirm GREEN**

  Run: `pytest tests/test_line_webhook_service.py -v`

  Expected: all tests pass.

---

### Task 2: Outbound LINE Reply API adapter

**Files:**
- Create: `backend/app/integrations/__init__.py`
- Create: `backend/app/integrations/line_messaging.py`
- Modify: `backend/tests/test_routers_line_webhook.py`

**Interfaces:**
- Consumes: Channel access token, reply token, reply text, and an optional `httpx.AsyncBaseTransport` used only for deterministic tests.
- Produces: `LineMessagingClient(channel_access_token: str, transport: httpx.AsyncBaseTransport | None = None)` with `async reply_text(reply_token: str, text: str) -> None`, plus `LineReplyError(status_code: int | None)`.

- [ ] **Step 1: Write failing adapter tests**

  Using `httpx.MockTransport`, assert the exact URL, Bearer authorization header, and JSON body. Add separate 401, 429, 5xx, and network-error cases asserting only sanitized `LineReplyError` metadata—never token, reply token, or message text.

- [ ] **Step 2: Run adapter tests and confirm RED**

  Run: `pytest tests/test_routers_line_webhook.py -k messaging_client -v`

  Expected: import failure because `app.integrations.line_messaging` does not exist.

- [ ] **Step 3: Implement the adapter minimally**

  POST to `https://api.line.me/v2/bot/message/reply` with a five-second timeout. Treat every non-2xx response and `httpx.RequestError` as `LineReplyError` containing only the HTTP status when available.

- [ ] **Step 4: Run adapter tests and confirm GREEN**

  Run: `pytest tests/test_routers_line_webhook.py -k messaging_client -v`

  Expected: all selected tests pass.

---

### Task 3: Configuration and FastAPI webhook endpoint

**Files:**
- Create: `backend/app/routers/line_webhook.py`
- Modify: `backend/app/config.py`
- Modify: `backend/app/main.py`
- Modify: `backend/tests/test_routers_line_webhook.py`

**Interfaces:**
- Consumes: `Settings.line_channel_secret`, `Settings.line_channel_access_token`, the raw request body, and the Task 1/2 interfaces.
- Produces: `POST /api/integrations/line/webhook`; success body `{"status": "ok"}`; HTTP 400 for missing/invalid signatures or malformed JSON; HTTP 503 when the channel secret is absent, or when a reply is required but the access token is absent.

- [ ] **Step 1: Write failing verification and rejection tests**

  Test valid signed `events: []`, missing channel secret, missing signature, wrong signature, mutated raw bytes, signed malformed JSON, missing/non-list events, and confirm no outbound client call in every ignored/rejected case.

- [ ] **Step 2: Run endpoint verification tests and confirm RED**

  Run: `pytest tests/test_routers_line_webhook.py -k 'verify or signature or malformed or events' -v`

  Expected: HTTP 404 because the route is not registered.

- [ ] **Step 3: Add optional settings and register the router**

  Add `line_channel_secret: str | None = None` and `line_channel_access_token: str | None = None` to `Settings`. Register the new router in `app.main` without changing existing routers.

- [ ] **Step 4: Implement raw-body verification and safe JSON parsing**

  Read `await request.body()` exactly once, verify before calling `json.loads`, and return the specified 400/200 responses without including sensitive details.

- [ ] **Step 5: Run endpoint verification tests and confirm GREEN**

  Run: `pytest tests/test_routers_line_webhook.py -k 'verify or signature or malformed or events' -v`

  Expected: all selected tests pass.

- [ ] **Step 6: Write failing reply-orchestration tests**

  Cover private text, `/點餐`, self-mention, ordinary group chat, non-text input, missing reply token, missing access token only when a reply is required, multiple events, and an outbound failure followed by a successful eligible event.

- [ ] **Step 7: Run orchestration tests and confirm RED**

  Run: `pytest tests/test_routers_line_webhook.py -k webhook_reply -v`

  Expected: failures because outbound instructions are not yet executed.

- [ ] **Step 8: Implement reply orchestration and sanitized logging**

  Process instructions sequentially with one `LineMessagingClient`. Catch `LineReplyError` per event, log only status and a shortened/hashed event identifier, continue the batch, and return HTTP 200.

- [ ] **Step 9: Run all webhook tests and confirm GREEN**

  Run: `pytest tests/test_line_webhook_service.py tests/test_routers_line_webhook.py -v`

  Expected: all tests pass with no warnings.

---

### Task 4: Safe environment wiring

**Files:**
- Modify: `.env.example`
- Modify: `docker-compose.yml`

**Interfaces:**
- Consumes: Host `LINE_CHANNEL_SECRET` and `LINE_CHANNEL_ACCESS_TOKEN` values supplied outside Git.
- Produces: The same environment names inside the `app` container, defaulting to empty values when absent.

- [ ] **Step 1: Document variable names without values**

  Add commented placeholders and instructions that real secrets belong only in `.env` or deployment secret storage.

- [ ] **Step 2: Pass variables through Compose**

  Add `${LINE_CHANNEL_SECRET:-}` and `${LINE_CHANNEL_ACCESS_TOKEN:-}` to the existing `app.environment` mapping; do not alter ports, volumes, dependencies, command, or database configuration.

- [ ] **Step 3: Validate the Compose model without starting services**

  Run: `docker compose config --quiet`

  Expected: exit code 0 and no services created, restarted, or rebuilt.

---

### Task 5: Generated API artifacts and complete verification

**Files:**
- Modify: `frontend/openapi.json` (generated)
- Modify: `frontend/src/api/schema.d.ts` (generated)

**Interfaces:**
- Consumes: The registered FastAPI route from Task 3.
- Produces: Generated OpenAPI and TypeScript schemas matching the backend.

- [ ] **Step 1: Generate OpenAPI and TypeScript types**

  Run from `backend/`: `python scripts/export_openapi.py`

  Run from `frontend/`: `npm run gen:api`

  Expected: only the two approved generated files change.

- [ ] **Step 2: Run backend quality checks**

  Run from `backend/`:

  - `ruff check .`
  - `ruff format --check .`
  - `mypy app`
  - `pytest`

  Expected: every command exits 0. Database-dependent tests may use the already-running local PostgreSQL; report any skip or failure by test name.

- [ ] **Step 3: Run frontend regression checks**

  Run from `frontend/`:

  - `npm run build`
  - `npm test`

  Expected: both commands exit 0; no frontend behavior changes.

- [ ] **Step 4: Audit the final diff**

  Verify that only approved paths changed, no secret-like value is present, no database/frontend behavior was added, and the new route does not import order, menu, model, database, or authentication modules.

- [ ] **Step 5: Report deferred manual operations**

  Report—but do not perform—the app-container recreation, LINE Developers Verify, private/group message checks, and ngrok validation. Note that durable `webhookEventId` deduplication is intentionally deferred until a later phase can persist data.
