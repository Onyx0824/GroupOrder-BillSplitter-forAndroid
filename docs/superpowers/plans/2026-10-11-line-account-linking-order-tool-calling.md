# LINE Account Linking 與點餐 Tool Calling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 讓已綁定的 LINE 群組能把標註 Bot 或 `/點餐` 的自然語言交給 Ollama Tool Calling，經本人確認後加入該團員的訂單草稿；同時讓團長在「我要點餐」頁查看、修改、刪除各品項訂購者明細並批次送出草稿。

**Architecture:** LINE webhook 只驗簽、最小化事件並寫入 PostgreSQL inbox，獨立 worker 負責 Account Linking、文字意圖判斷、候選確認與有限重試。純驗證與狀態規則留在 `services/`；需要 SQLAlchemy 鎖定與交易的共用流程放在新的 `application/` 層，供 LINE processor 與 HTTP routers 共用。前端只透過產生自 OpenAPI 的型別呼叫 leader-only API，使用 15 秒輪詢與重新聚焦更新資料。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy 2.0、Alembic、PostgreSQL 16、httpx、Ollama `/api/chat`、LINE Messaging API、React 19、TypeScript、MUI、TanStack Query、pytest、Vitest。

**Spec:** [2026-10-11-line-account-linking-order-tool-calling-design.md](../specs/2026-10-11-line-account-linking-order-tool-calling-design.md)

## Global Constraints

- 所有金額使用整數元；LLM 不可提供或覆寫價格，確認時一律重新讀取 `MenuItem.price_int`。
- LLM 只可產生候選，不能直接寫入 `Order`／`OrderItem`；只有相同 LINE 使用者的有效 postback 可以確認。
- 普通群聊不得送進 Ollama，也不得保存 `message_text`；完成或終止事件必須清空暫存文字、reply token、postback 與 LINE link token。
- 所有跨團資源都由後端沿 `OrderItem -> Order -> GroupMember -> Group` 重新驗證，不信任 URL、LLM 或前端送來的擁有權資料。
- `services/` 維持純 Python 規則；`application/` 才能持有 SQLAlchemy `Session` 並協調 transaction。應用函式預設只 `flush()`，最外層 use case 決定 `commit()`／`rollback()`，以保證候選確認與加單原子性。
- webhook、worker 與對外 adapter 的日誌不得包含 LINE user/group ID、access token、link token、nonce、候選 token、原始訊息或備註；只記截短雜湊 trace、錯誤碼、工具名稱、延遲與嘗試次數。
- 不新增 Redis、WebSocket、SSE 或新套件；既有 `httpx`、PostgreSQL inbox 與 polling 足以完成第一版。
- `LINE_BOT_BASIC_ID` 是產生 OA 私訊 deep link 的必要設定；`LINE_PUBLIC_BASE_URL` 必須是公開 HTTPS 位址。兩者缺少時相關啟動 API 回 503，不產生無法完成的 attempt。
- LINE candidate postback token 以 `HMAC-SHA256(line_channel_secret, "candidate:" + webhook_event_id)` 做具 domain separation 的可重現不透明值，DB 僅存 SHA-256；因此同一 inbox event 重試能重建完全相同的訊息與 retry key。
- LINE link token 可在未完成的 `LineLinkAttempt` 暫存，僅為重試相同 push body；成功、失敗、使用或逾期後立即清空，不寫日誌且不回傳 APP。
- 每一項任務維持可獨立測試與 review；若要開 PR，依下列任務／commit 邊界拆成每個不超過 400 行的 stacked PR，任何 push 或 PR 都要再次取得使用者同意。
- 實作不得手改既有 migration、`frontend/openapi.json` 或 `frontend/src/api/schema.d.ts`；前者只新增 revision，後兩者由腳本產生。
- 每完成一個 task，先跑該 task 的窄測試，再跑受影響層的回歸測試；測試未綠不得進入 commit 步驟。

## Fixed Contracts

### Persistence enums and invariants

- `LineLinkAttemptKind`: `GROUP_BINDING | MEMBER_LINK`
- `LineWebhookEventStatus`: `PENDING | PROCESSING | SUCCEEDED | IGNORED | FAILED`
- `PendingOrderActionStatus`: `PENDING | CONFIRMED | CANCELLED | EXPIRED`
- `LineGroupBinding` 的 active APP group 與 active LINE group 都由 PostgreSQL partial unique index 保證一對一。
- `LineMemberLink.group_member_id` 唯一，`(group_id, line_user_id)` 唯一；解除後保留關係並只允許同一 member／LINE user 重新啟用，避免無帳號團員遭重新指派。
- `LineWebhookEvent.webhook_event_id` 唯一；重送視為成功去重。
- `PendingOrderAction.webhook_event_id` 與 `public_token_hash` 各自唯一；候選有效五分鐘。
- 目前 migration head 是 `3ebf1ea8bdac`，新 revision 的 `down_revision` 必須指向它；動工前再次確認沒有隊友新增 head。

### Python application interfaces

`backend/app/application/line_accounts.py` consumes validated actors or opaque tokens and produces model/result objects:

```python
def start_group_binding(db: Session, group: Group, user: User, now: datetime) -> IssuedLinkAttempt: ...
def start_member_link(db: Session, group: Group, member: GroupMember, now: datetime) -> IssuedMemberLinkAttempt: ...
def consume_group_binding_code(db: Session, code: str, line_group_id: str, now: datetime) -> LineGroupBinding: ...
def prepare_member_link_push(db: Session, code: str, line_user_id: str, link_token: str, now: datetime) -> MemberLinkPush: ...
def build_account_link_redirect(db: Session, attempt_token: str, now: datetime) -> str: ...
def complete_member_link(db: Session, nonce: str, line_user_id: str, result: str, now: datetime) -> LineMemberLink | None: ...
def unlink_group(db: Session, group: Group, now: datetime) -> None: ...
def unlink_member(db: Session, group: Group, member: GroupMember, now: datetime) -> None: ...
```

`backend/app/application/order_drafts.py` owns DB lookup, row locks and mutation but not HTTP:

```python
def add_item_to_member_draft(db: Session, group: Group, member: GroupMember, menu_item_id: int, quantity: int, options_note: str | None, now: datetime) -> DraftItemMutation: ...
def update_member_draft_item(db: Session, group: Group, order_item_id: int, quantity: int, options_note: str | None, now: datetime) -> DraftItemMutation: ...
def delete_member_draft_item(db: Session, group: Group, order_item_id: int, now: datetime) -> None: ...
def submit_all_member_drafts(db: Session, group: Group, now: datetime) -> DraftBatchSubmitResult: ...
def get_menu_item_draft_summary(db: Session, group: Group) -> DraftSummaryResult: ...
def get_menu_item_order_details(db: Session, group: Group, menu_item_id: int, now: datetime) -> MenuItemDetailsResult: ...
```

`backend/app/integrations/ollama_order_intent.py` exposes one adapter boundary:

```python
async def infer(self, text: str, menu_items: Sequence[IntentMenuItem], current_draft: Sequence[IntentDraftItem]) -> IntentToolCall: ...
```

It can return only `propose_add_item(menu_item_id, quantity, options_note)` or `get_my_draft()`; zero, multiple, unknown or malformed tool calls raise a sanitized typed error.

### HTTP schemas

- `LineGroupBindingStartRead`: `code`, `command`, `expires_at`.
- `LineMemberLinkStartRead`: `code`, `bot_url`, `expires_at`.
- `OrderItemDraftSummaryRead`: `menu_item_id`, `draft_total_qty`, `draft_member_count`.
- `OrderDraftSummaryRead`: `items`, `draft_order_count`, `draft_item_count`, `draft_total_int`.
- `OrderItemDetailEntryRead`: `order_item_id`, `group_member_id`, `display_name`, `qty`, `options_note`, `subtotal_int`, `order_status`, `can_modify`.
- `OrderItemDetailsRead`: `menu_item_id`, `name`, `price_int`, `draft_total_qty`, `draft_member_count`, `entries`.
- `OrderItemLeaderUpdate`: `qty` (1–99), `options_note` (0–100 chars/null).
- `OrderDraftBatchSubmitRead`: `submitted_order_count`, `submitted_item_count`, `submitted_total_int`.
- `DELETE` endpoints return 204 with no body; domain conflicts return 409; wrong leader/member ownership remains indistinguishable from missing resources (404).

---

## Task 1: Freeze settings and pure LINE domain rules

**Files:**

- Modify: `backend/app/config.py`
- Modify: `backend/app/services/line_webhook_service.py`
- Create: `backend/app/services/line_binding_service.py`
- Create: `backend/app/services/line_order_service.py`
- Modify: `backend/tests/test_config.py`
- Modify: `backend/tests/test_line_webhook_service.py`
- Create: `backend/tests/test_line_binding_service.py`
- Create: `backend/tests/test_line_order_service.py`

**Interfaces:** Add settings `line_bot_basic_id: str | None`, `line_public_base_url: str | None`, `order_intent_model: str = "qwen3-vl:8b-instruct"`, `order_intent_timeout_seconds: float = 45.0`, `line_worker_poll_seconds: float = 1.0`, and `line_event_retention_days: int = 7`. Pure services produce/validate random codes, SHA-256 hashes, nonces, deterministic candidate tokens, retry UUIDs, trigger classification, tool arguments, option normalization and candidate state transitions.

- [ ] Write failing tests for safe defaults, invalid non-positive timeouts/retention, 128-bit-or-stronger link codes, hash-only comparisons, expiry boundaries and wrong attempt kind.
- [ ] Add failing parametrized trigger tests for group self-mention, `/點餐`, `/綁定`, ordinary group text, room text, private binding, private ordering, non-text, missing `source.userId` and malformed mention metadata.
- [ ] Add failing tool/candidate tests for valid add/get draft, unknown tool, zero/multiple calls, bool-as-int, quantity 0/100, menu item outside the supplied menu, note trimming/length, same-note comparison and invalid/expired transitions.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_config.py tests/test_line_webhook_service.py tests/test_line_binding_service.py tests/test_line_order_service.py -v`; expect failures for missing settings and modules.
- [ ] Implement only the pure enums, dataclasses and validators needed by those tests. Keep user-facing messages centralized as stable error codes plus Traditional Chinese rendering, so worker decisions do not branch on message text.
- [ ] Re-run the same pytest command; expect all tests to pass.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m ruff check app/services app/config.py tests/test_config.py tests/test_line_webhook_service.py tests/test_line_binding_service.py tests/test_line_order_service.py`.
- [ ] Commit: `feat(line): 加入綁定與點餐純規則`

## Task 2: Add LINE persistence models and migration

**Files:**

- Create: `backend/app/models/line.py`
- Modify: `backend/app/models/__init__.py`
- Create: `backend/migrations/versions/<revision>_add_line_ordering_tables.py`
- Create: `backend/tests/test_models_line.py`
- Modify: `backend/tests/factories.py`

**Interfaces:** Implement `LineGroupBinding`, `LineMemberLink`, `LineLinkAttempt`, `LineWebhookEvent`, and `PendingOrderAction` with the fixed enums/invariants. `LineLinkAttempt.line_link_token` is nullable transient retry state and must be cleared on terminal/expiry. Use timezone-aware datetimes, named constraints and PostgreSQL partial unique indexes.

- [ ] Before generating the revision, run `cd backend; alembic heads` and verify the sole head is still `3ebf1ea8bdac`; if another head exists, stop and point only the new revision's `down_revision` at the latest agreed head.
- [ ] Write failing model/database tests covering active group one-to-one constraints, member/link uniqueness, event de-duplication, pending action uniqueness, quantity check, nullable transient fields and foreign-key ownership fixtures.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_models_line.py -v`; expect import/table failures.
- [ ] Add SQLAlchemy 2.0 `Mapped` models and import them from `models/__init__.py`.
- [ ] Create one Alembic revision with `down_revision = "3ebf1ea8bdac"`; include every table, enum check constraint, index and downgrade in reverse dependency order. Do not edit previous revisions.
- [ ] Re-run the model tests against migration-created schema; expect pass.
- [ ] Against a disposable test database only, run `cd backend; alembic downgrade 3ebf1ea8bdac; alembic upgrade head; alembic check`, then rerun `tests/test_models_line.py` to prove both directions and metadata parity. Never downgrade the developer's normal database.
- [ ] Commit: `feat(line): 建立綁定事件與候選資料表`

## Task 3: Extend the LINE Messaging API adapter

**Files:**

- Modify: `backend/app/integrations/line_messaging.py`
- Create: `backend/tests/test_line_messaging.py`

**Interfaces:** Replace the reply-specific error with sanitized `LineMessagingError(operation: str, status_code: int | None, retryable: bool)`. Preserve `reply_text()`, and add `issue_link_token(line_user_id: str) -> str`, `push_messages(to: str, messages: list[dict[str, object]], retry_key: UUID) -> None`. Treat push HTTP 409 with the same retry key as accepted; 408/429/5xx/network failures are retryable, other 4xx permanent.

- [ ] Write failing `httpx.MockTransport` tests for link-token URL, bearer auth, parsed `linkToken`, push recipient/messages, UUID `X-Line-Retry-Key`, 2xx, accepted 409, 400, 429, 503, network failure and malformed success JSON.
- [ ] Assert exception strings never contain channel access token, recipient, reply token, message text, link token or upstream response body.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_line_messaging.py -v`; expect missing-method failures.
- [ ] Implement one internal request helper that maps LINE responses into the sanitized exception and leaves retry policy to the worker.
- [ ] Re-run the focused tests; expect pass.
- [ ] Commit: `feat(line): 擴充連結與推播介面`

## Task 4: Persist and de-duplicate webhook inbox events

**Files:**

- Modify: `backend/app/services/line_webhook_service.py`
- Modify: `backend/app/routers/line_webhook.py`
- Modify: `backend/tests/test_routers_line_webhook.py`

**Interfaces:** `extract_inbox_events(payload: object) -> list[InboxEventInput]` returns only minimal supported fields for message, postback, accountLink and leave events. `receive_webhook` gains `db: DbSession`, verifies exact raw bytes, inserts with `webhook_event_id` uniqueness, marks ordinary group text `IGNORED` with `message_text=None`, commits, and always returns `{"status": "ok"}` for duplicate valid events. It no longer calls LINE or Ollama inline.

- [ ] Rewrite the existing echo tests first: signed eligible events create `PENDING` rows, empty events remain 200, malformed/signed JSON remains 400, duplicate IDs create one row, and no outbound client is instantiated.
- [ ] Add tests for accountLink fields, postback data, leave group ID, `deliveryContext.isRedelivery`, timestamp conversion, missing event ID, missing source IDs and ordinary group messages that persist no body text.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_routers_line_webhook.py tests/test_line_webhook_service.py -v`; expect old echo expectations/new inbox expectations to fail.
- [ ] Implement extraction and the thin DB ingestion route. Catch only the expected uniqueness race; do not swallow database failures as 200.
- [ ] Re-run the focused tests and `python -m ruff check app/routers/line_webhook.py app/services/line_webhook_service.py tests/test_routers_line_webhook.py`.
- [ ] Commit: `refactor(line): 將 webhook 改為事件收件匣`

## Task 5: Implement group binding and Messaging API Account Linking

**Files:**

- Create: `backend/app/application/__init__.py`
- Create: `backend/app/application/line_accounts.py`
- Create: `backend/app/schemas/line.py`
- Create: `backend/app/routers/line_accounts.py`
- Modify: `backend/app/main.py`
- Create: `backend/tests/test_line_accounts.py`
- Create: `backend/tests/test_routers_line_accounts.py`

**Interfaces:** Add the `line_accounts.py` application functions from Fixed Contracts and these routes: `POST/DELETE /api/groups/{group_id}/line/group-binding`, `POST/DELETE /api/groups/{group_id}/line/member-link`, and `GET /api/integrations/line/account-link?attempt_token=...`. POST creates ten-minute attempts; the public callback carries only the opaque attempt handle, retrieves LINE's link token from server-side state, stores only the nonce hash, then returns 307 to LINE's account-link endpoint.

- [ ] Write failing application tests for code hashing, expiration boundary, one-time use, wrong kind, inactive/settled group, active group conflicts, expected LINE user mismatch, failed accountLink result, nonce replay, member/group mismatch, duplicate member, duplicate group user and unlink/relink of the same identity.
- [ ] Write failing router tests for the complete permission matrix: correct leader, another leader, anonymous user, correct member token, another group's token, and a logged-in user whose member token must not override the stronger USER actor.
- [ ] Test missing `LINE_PUBLIC_BASE_URL`/`LINE_BOT_BASIC_ID` as 503, proper percent-encoded `https://line.me/R/oaMessage/{basicId}/?text=...`, no LINE IDs in JSON, 204 deletes and 307 redirect query contents.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_line_accounts.py tests/test_routers_line_accounts.py -v`; expect missing-module failures.
- [ ] Implement the application transactions and thin router. Use `require_unsettled_group_leader` for group binding and `require_membership` plus the URL group for member linking.
- [ ] Re-run focused tests, then `python -m mypy app` and targeted ruff.
- [ ] Commit: `feat(line): 完成群組與帳號綁定流程`

## Task 6: Add the Ollama native Tool Calling adapter

**Files:**

- Create: `backend/app/integrations/ollama_order_intent.py`
- Create: `backend/tests/test_ollama_order_intent.py`

**Interfaces:** Define `IntentMenuItem`, `IntentDraftItem`, `IntentToolCall`, `OrderIntentUnavailable`, and `OrderIntentInvalidResponse`. POST `{model, stream:false, options:{temperature:0}, messages, tools}` to `/api/chat`; tools contain only `propose_add_item` and `get_my_draft`. The adapter returns exactly one parsed call and never executes it.

- [ ] Write failing transport tests that assert the model name, complete current confirmed menu, current member draft, user text, two exact tool schemas, `stream:false`, timeout and no raw identifiers beyond supplied menu item IDs.
- [ ] Add response tests for one valid call, JSON-string/object arguments, no call, two calls, unknown call, missing fields, invalid JSON, 400, 404, 429, 5xx and network timeout. Verify errors are sanitized and expose `retryable` separately from user text.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_ollama_order_intent.py -v`; expect module-not-found.
- [ ] Implement the adapter with strict structural parsing; pass its output through Task 1's pure whitelist validator before any application call.
- [ ] Re-run the focused tests and targeted ruff/mypy.
- [ ] Commit: `feat(line): 加入 Ollama 點餐工具判斷`

## Task 7: Build the shared transactional order-draft application service

**Files:**

- Create: `backend/app/application/order_drafts.py`
- Create: `backend/tests/test_order_drafts_application.py`
- Modify: `backend/app/routers/orders.py`
- Modify: `backend/tests/test_routers_orders.py`

**Interfaces:** Implement every `order_drafts.py` function in Fixed Contracts. Lock `GroupMember` before finding/creating its active order so concurrent confirmations cannot create two active orders. Same menu item plus normalized same note merges quantity; different note raises a stable conflict. A CONFIRMED order returns to DRAFT before addition; LOCKED/CANCELLED/cutoff/settled/unconfirmed-menu writes are rejected.

- [ ] Add characterization tests around existing `/orders/mine` and board behavior before extracting any reusable query helper; confirm whole-order PUT still replaces items and existing status semantics do not change.
- [ ] Write failing application tests for new draft, same-note merge, whitespace-equivalent notes, different-note conflict, cross-menu item, qty overflow after merge, price refresh at confirmation time, CONFIRMED-to-DRAFT, LOCKED/CANCELLED, cutoff, settlement and concurrent member-row locking.
- [ ] Add failing summary/details tests for all confirmed-menu items including zero counts, distinct member count, draft totals, active CONFIRMED/LOCKED read-only entries, cancelled exclusion and cross-group isolation.
- [ ] Add failing update/delete tests for subtotal recalculation, note validation, non-DRAFT rejection, cross-group `order_item_id`, cutoff/settled group, and deleting the final line removing the empty Order.
- [ ] Add failing batch tests for zero drafts (409-domain error), all non-empty DRAFT orders transitioning together, counts/totals, other-group isolation and full rollback when any locked row is invalid.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_order_drafts_application.py tests/test_routers_orders.py -v`; expect new tests to fail while characterization tests pass.
- [ ] Implement the smallest shared application layer. Reuse pure `order_service` rules; do not move authorization or HTTP exceptions into it.
- [ ] Re-run focused tests, then all existing order/service/invoice/split tests because submitted status and totals feed downstream billing.
- [ ] Commit: `feat(order): 加入共用草稿交易服務`

## Task 8: Expose leader summary, details, edit, delete and batch-submit APIs

**Files:**

- Modify: `backend/app/schemas/order.py`
- Modify: `backend/app/routers/orders.py`
- Modify: `backend/tests/test_routers_orders.py`
- Modify: `frontend/openapi.json` (generated)
- Modify: `frontend/src/api/schema.d.ts` (generated)

**Interfaces:** Add exactly: `GET /item-summary`, `GET /items/{menu_item_id}/details`, `PATCH /items/{order_item_id}`, `DELETE /items/{order_item_id}`, and `POST /drafts/submit` under the existing group orders router. All use `require_group_leader`; writes additionally reject settled/cutoff state inside the transaction. Map application result dataclasses to the fixed Pydantic schemas.

- [ ] Write failing HTTP tests for the documented JSON examples, zero-summary rows, query ownership, edit/delete response behavior, batch result counts/totals and cache-relevant updated values.
- [ ] Add a complete auth matrix proving member tokens and another leader receive 404 and no names/details leak; include cross-group menu and order item probes.
- [ ] Add mutation race tests where cutoff/settlement changes after page load but before PATCH/DELETE/submit; backend must reject regardless of UI state.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_routers_orders.py -k "item_summary or item_details or leader_item or submit_all_drafts" -v`; expect 404/missing schema failures.
- [ ] Implement thin endpoints that call Task 7 and commit exactly once; rollback and translate domain errors to 409 without exposing another member's details.
- [ ] Re-run all `tests/test_routers_orders.py` plus targeted ruff/mypy.
- [ ] Export OpenAPI with `docker compose run --rm --no-deps -v "${PWD}:/repo" -w /repo/backend app python scripts/export_openapi.py`, then generate TypeScript declarations with `docker compose run --rm --no-deps frontend npm run gen:api`; verify the fixed schemas and paths exist before frontend work starts.
- [ ] Commit: `feat(order): 開放團長草稿彙總與管理 API`

## Task 9: Process LINE binding, ordering and candidate events

**Files:**

- Create: `backend/app/application/line_events.py`
- Create: `backend/tests/test_line_events_application.py`

**Interfaces:** `async process_line_event(db: Session, event: LineWebhookEvent, settings: Settings, line_client: LineMessagingClient, intent_client: OllamaOrderIntentClient, now: datetime) -> EventOutcome` handles: group `/綁定`, private `綁定`, accountLink, leave, triggered group order text, `get_my_draft`, candidate confirm and cancel. `EventOutcome` carries terminal status or sanitized retry code; it never contains raw message/LINE identifiers.

- [ ] Write failing end-to-end application tests for successful group binding, a success reply containing group name/store/cutoff, and group leave deactivation.
- [ ] Test private member code -> issue/reuse link token -> stable private push URI, accountLink success/failure/replay/user mismatch, and clearing the transient link token.
- [ ] Test unbound group, unlinked user, missing user ID, unconfirmed menu, cutoff/settled group, unsupported intent, ambiguous menu and Ollama invalid/unavailable outcomes; none may create `PendingOrderAction` or mutate orders.
- [ ] Test valid `propose_add_item` creates one five-minute candidate without touching `Order`; the group message shows requester, official menu item, quantity, normalized note, price snapshot, `確認加入`／`取消` postbacks, and its token/retry key/body remain identical when the same event is processed after a simulated timeout.
- [ ] Test `get_my_draft` returns only the requesting member's items and total, with no other member names.
- [ ] Test confirm/cancel/expire/wrong LINE user/wrong group/replayed postback. Successful confirm must lock candidate and member, call Task 7, set `CONFIRMED` in the same transaction and retain attribution to the original GroupMember.
- [ ] Add a two-session concurrency test proving two candidates for one member serialize into one active Order and do not lose quantities.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_line_events_application.py -v`; expect module-not-found.
- [ ] Implement event dispatch as small handlers keyed by normalized event kind. Never branch on LLM prose; dispatch only validated tool names.
- [ ] Re-run focused tests and targeted ruff/mypy.
- [ ] Commit: `feat(line): 串接綁定候選與確認事件`

## Task 10: Add reliable worker claiming, retries and retention cleanup

**Files:**

- Create: `backend/app/workers/__init__.py`
- Create: `backend/app/workers/line_events.py`
- Create: `backend/tests/test_line_event_worker.py`
- Modify: `docker-compose.yml`
- Modify: `.env.example`

**Interfaces:** Expose testable `claim_next_event(db, now)`, `recover_stale_events(db, now)`, `finish_event(db, event, outcome, now)`, `expire_pending_actions(db, now)`, `cleanup_link_attempts(db, now)`, `cleanup_line_events(db, before)`, `async run_once(...) -> bool`, and `async main()`. Claim uses `SELECT ... FOR UPDATE SKIP LOCKED`; retry attempts use bounded exponential delays and the stable retry key from Task 1.

- [ ] Write failing tests for two workers not claiming the same event, success/ignore/permanent failure, retryable failure delay progression, max attempts, stale PROCESSING recovery, terminal sensitive-field cleanup, five-minute candidate expiration, expired link-attempt/link-token cleanup and seven-day event retention that never deletes pending/processing rows.
- [ ] Test a worker restart between claim and finish; the event becomes eligible only after the stale-processing threshold and retains the same outbound retry identity.
- [ ] Run `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest tests/test_line_event_worker.py -v`; expect missing worker functions.
- [ ] Implement the polling loop with interruptible one-second waits, one session per claim/process/finalize boundary, sanitized structured logging and graceful `KeyboardInterrupt`/cancellation.
- [ ] Add `line_worker` to compose using the same backend build, source/migration mounts and environment as `app`, command `python -m app.workers.line_events`, and database health dependency. Do not run Alembic in the worker.
- [ ] Add documented placeholders/defaults for `LINE_BOT_BASIC_ID`, `LINE_PUBLIC_BASE_URL`, `ORDER_INTENT_MODEL`, `ORDER_INTENT_TIMEOUT_SECONDS`, `LINE_WORKER_POLL_SECONDS`, and `LINE_EVENT_RETENTION_DAYS`; do not add real secrets.
- [ ] Re-run worker tests; run `docker compose config` only (do not start/rebuild services without separate approval).
- [ ] Commit: `feat(line): 加入事件 worker 與可靠重試`

## Task 11: Add APP controls for LINE group/member linking

**Files:**

- Create: `frontend/src/api/line.ts`
- Modify: `frontend/src/api/client.ts`
- Modify: `frontend/src/pages/MyOrderingGroup.tsx`
- Create: `frontend/src/pages/MyOrderingGroup.line-linking.test.tsx`
- Modify: `frontend/src/pages/MyOrderingGroup.share.test.tsx`

**Interfaces:** `startLineGroupBinding(groupId)`, `unlinkLineGroup(groupId)`, `startLineMemberLink(groupId, memberToken)`, and `unlinkLineMember(groupId, memberToken)` consume generated OpenAPI component types. Leader cards show copyable `/綁定 CODE` plus expiry and an explicit unlink action; member current-group view opens the returned Bot deep link and provides explicit unlink. No LINE IDs are displayed.

- [ ] Write failing component tests for leader code creation/copy, expiry/error display, group unlink confirmation, member token propagation, the instruction to add the official account as a friend before sending the code, `window.open(bot_url, "_blank", "noopener,noreferrer")`, member unlink, loading/disabled states and missing active group.
- [ ] Prove member UI never invokes group-binding endpoints and leader UI never passes a member token for group binding.
- [ ] Run `docker compose run --rm --no-deps frontend npm test -- src/pages/MyOrderingGroup.line-linking.test.tsx src/pages/MyOrderingGroup.share.test.tsx`; expect missing API/control failures.
- [ ] Add the typed API module and mobile-first controls with at least 44px targets, `role=status` for success and `role=alert` for errors. Keep existing invite sharing behavior unchanged.
- [ ] Re-run focused tests and `docker compose run --rm --no-deps frontend npm run build`; use only Task 8's generated types and do not add hand-written duplicate interfaces.
- [ ] Commit: `feat(line): 加入 APP 綁定與解除介面`

## Task 12: Add leader item summaries, detail drawer and batch submit UI

**Files:**

- Create: `frontend/src/api/orderManagement.ts`
- Modify: `frontend/src/api/client.ts`
- Create: `frontend/src/components/OrderItemDetailsDrawer.tsx`
- Create: `frontend/src/components/OrderItemDetailsDrawer.test.tsx`
- Modify: `frontend/src/pages/OrderEntry.tsx`
- Create: `frontend/src/pages/OrderEntry.leader-details.test.tsx`
- Modify: `frontend/src/pages/OrderEntry.notes.test.tsx`
- Modify: `frontend/src/style.css`

**Interfaces:** Add typed API functions `getOrderItemDraftSummary`, `getOrderItemDetails`, `updateDraftOrderItem`, `deleteDraftOrderItem`, and `submitAllDraftOrders`. `OrderEntry` fetches `getCurrentActor`; only `kind === "USER"` enables summary/details. Summary query uses `refetchInterval: 15_000` and `refetchOnWindowFocus: true`.

- [ ] Write failing `OrderEntry` tests proving ordinary members see no totals/names/details/batch action and never call leader endpoints.
- [ ] Add failing leader tests for each menu card: zero state, `5 杯／3 人`, 15-second query configuration behavior, refocus refresh, loading/error/closed/settled states and opening the correct menu item's drawer.
- [ ] Write failing drawer tests for display name, quantity, note, subtotal, status, 1–99 validation, 100-char note, explicit delete confirmation containing member and item, editable DRAFT, read-only CONFIRMED/LOCKED and Escape/focus restoration.
- [ ] Write failing mutation tests for save/delete success invalidating `item-summary`, item details, `order-board`, `store-summary` and own order where relevant; failures retain local drawer edits and show `role=alert`.
- [ ] Write failing batch tests for the 8-person/12-item/860-dollar confirmation summary, return-to-review, success invalidation/navigation-neutral behavior, zero-draft disabled state and server failure preserving page state.
- [ ] Render at 375px in jsdom assertions: no horizontal table, drawer width fits viewport, interactive controls have 44px minimum sizing and long names/notes wrap.
- [ ] Run `docker compose run --rm --no-deps frontend npm test -- src/components/OrderItemDetailsDrawer.test.tsx src/pages/OrderEntry.leader-details.test.tsx src/pages/OrderEntry.notes.test.tsx`; expect failures.
- [ ] Implement the typed API module, MUI bottom drawer and minimal OrderEntry additions. Keep the existing own-order quantity/note behavior unchanged.
- [ ] Re-run focused tests and the full frontend test suite.
- [ ] Commit: `feat(order): 加入團長品項明細與批次送出`

## Task 13: Regenerate contracts and document operations/ADR

**Files:**

- Create: `docs/adr/0012-adopt-line-account-linking-and-db-inbox-worker.md`
- Modify: `README.md`
- Verify: `frontend/openapi.json` (generated in Task 8)
- Verify: `frontend/src/api/schema.d.ts` (generated in Task 8)

**Interfaces:** ADR records accepted architecture plus rejected alternatives: LINE Login, in-webhook Ollama calls, direct LLM HTTP mutation, Redis queue, WebSocket/SSE and per-item visible member labels. README documents LINE Developers callback/account-link setup, Bot Basic ID, public HTTPS base URL, separate Ollama models, worker command, retention and a manual smoke flow.

- [ ] Write the ADR and README changes without secrets or environment-specific URLs; explicitly state the worker does not run migrations and only bound LINE groups accept ordering.
- [ ] Re-export OpenAPI from repo root with `docker compose run --rm --no-deps -v "${PWD}:/repo" -w /repo/backend app python scripts/export_openapi.py` and regenerate declarations with `docker compose run --rm --no-deps frontend npm run gen:api`; `git diff` must show no new generated-contract drift beyond Task 8's committed result.
- [ ] Run `git diff --check` and inspect that no hand-written duplicate API type or unrelated schema churn was introduced.
- [ ] Run `docker compose run --rm --no-deps frontend npm run build` and the focused tests from Tasks 11–12.
- [ ] Commit: `docs(line): 補上部署決策與操作說明`

## Task 14: Full verification and manual acceptance gate

**Files:**

- Verify only; modify the owning task's files if a failure is found.

**Interfaces:** No new interfaces. This task proves the composed system still honors authentication, cutoff, billing and generated-contract boundaries.

- [ ] Run the complete backend suite: `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m pytest`.
- [ ] Run backend static checks: `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m ruff check --ignore EXE002 app tests` and `docker compose run --rm --no-deps -v "${PWD}\backend:/workspace" -w /workspace app python -m mypy app`.
- [ ] Run the complete frontend suite and build: `docker compose run --rm --no-deps frontend npm test` then `docker compose run --rm --no-deps frontend npm run build`.
- [ ] Run migration verification from an upgraded DB: `cd backend; alembic current; alembic heads; alembic check`; confirm exactly one head.
- [ ] Run `docker compose config` and verify `app` plus `line_worker` receive the same non-secret LINE/Ollama settings.
- [ ] With explicit approval before starting/rebuilding services, execute the spec's manual path: bind group -> bind member -> order red tea -> candidate confirm -> APP summary -> leader detail edit/delete -> add again -> batch submit -> verify original member attribution and downstream order board/store summary.
- [ ] Inspect DB after terminal events: event bodies/reply/postback/link tokens are null, candidate tokens are hashed, ordinary chat has no text, and seven-day cleanup preserves unfinished work.
- [ ] Record exact commands and outputs in the PR description's AI usage section. Do not push or open a PR without separate approval.
- [ ] Final commit only if verification required fixes: `fix(line): 修正整合驗收問題`

## Review Focus

The five input classes/failure modes most likely to be missed are assigned to owning tasks and must not be deferred to the final smoke test:

1. **Duplicate/concurrent delivery:** duplicate webhook IDs, two workers, two candidates for one member and postback replay — Tasks 2, 4, 9 and 10.
2. **Cross-scope authorization:** another group’s member token, menu item, order item, LINE group or LINE user — Tasks 5, 7, 8 and 9.
3. **Boundary-time state changes:** attempt/candidate expiry at the exact timestamp, cutoff/settlement after UI load, and stale PROCESSING recovery — Tasks 1, 5, 7, 8 and 10.
4. **External partial failures:** Ollama invalid tool calls/timeouts and LINE accepted-but-timed-out push retries with stable body/retry key — Tasks 3, 6, 9 and 10.
5. **Sensitive-data lifetime:** ordinary chat filtering, sanitized exceptions/logs and clearing message/reply/postback/link-token fields at terminal/retention boundaries — Tasks 1, 3, 4, 9, 10 and 14.
