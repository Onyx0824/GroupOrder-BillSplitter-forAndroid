# Menu Vision Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add safe Ollama menu-image recognition and a one-click, backward-compatible confirm flow to the existing menu builder without changing the database schema.

**Architecture:** A leader-only multipart endpoint validates an in-memory image and delegates extraction to an Ollama adapter that returns Pydantic-validated candidates. The browser keeps those candidates local for human correction, then sends them to the existing confirm endpoint, which atomically creates or replaces the current DRAFT items and marks the menu CONFIRMED while preserving the legacy no-body call.

**Tech Stack:** FastAPI, Pydantic v2, SQLAlchemy 2.0, PostgreSQL, httpx, Pillow, pytest, React 19, TypeScript, TanStack Query, MUI, Vitest.

**Spec:** `docs/superpowers/specs/2026-10-10-menu-vision-phase1-design.md`

## Global Constraints

- Preserve the existing `POST /api/groups/{group_id}/menu/confirm` no-body behavior.
- Do not change SQLAlchemy models or create an Alembic migration.
- Keep images in request/browser memory only; do not write uploads to disk or database.
- Accept JPEG, PNG, and WebP only; default limit is 10 MB and 25,000,000 decoded pixels.
- Resize in the browser to a maximum edge of 1600 px before upload.
- Prices remain integer TWD; an uncertain recognition may return `null`, but confirmation may not.
- Flatten size-based prices into separate item names; surface add-on pricing as warnings, not executable pricing.
- Ollama defaults: `qwen3-vl:8b-instruct`, 90-second timeout, temperature 0, structured output, non-streaming.
- Ollama failure must not block manual menu creation or existing APP ordering.
- Only the group leader may recognize or confirm a menu; existing settled-group, cutoff, and order protections remain authoritative.
- Do not modify order, billing, payment, or LINE modules in this phase.
- Do not install Ollama, pull a model, rebuild containers, run migrations, or send real LINE requests without separate approval.

## Review Focus

- A file whose extension/MIME says JPEG but whose bytes are not an image must return 400 without calling Ollama; covered by Task 2 and Task 4 tests.
- A decoded image above 25,000,000 pixels must be rejected before model invocation; covered by Task 2 tests.
- An Ollama response containing extra prose or malformed structured data must become a sanitized 502, not a 500 or partial menu; covered by Task 3 and Task 4 tests.
- A failed payload-based confirm must leave the previous DRAFT items unchanged; covered by Task 5 transaction rollback tests.
- Repeated clicks or an already-CONFIRMED menu must not create duplicate menus/items or replace a published menu; covered by Task 5 and Task 8 tests.

---

## File Map

### Backend

- `backend/app/config.py`: environment-backed Ollama, upload, pixel, and timeout settings.
- `backend/app/schemas/menu.py`: recognition response and optional confirm request contracts.
- `backend/app/services/menu_vision_service.py`: image validation, provider protocol, recognition-domain exceptions, and candidate normalization.
- `backend/app/integrations/ollama_vision.py`: outbound Ollama `/api/chat` adapter only.
- `backend/app/routers/menus.py`: leader-only recognize endpoint and atomic optional-payload confirm flow.
- `backend/requirements.txt`: Pillow and explicit runtime placement of httpx.
- `backend/tests/test_config.py`: setting defaults and overrides.
- `backend/tests/test_menu_vision_service.py`: pure image/candidate validation.
- `backend/tests/test_ollama_vision.py`: mock-transport adapter behavior.
- `backend/tests/test_routers_menus.py`: endpoint authorization, status mapping, compatibility, atomicity, and ordering integration.

### Frontend

- `frontend/src/api/http.ts`: JSON/FormData-aware request transport.
- `frontend/src/api/menu.ts`: recognize call and optional confirm payload.
- `frontend/src/utils/menuImage.ts`: browser image resize and object-URL lifecycle helper.
- `frontend/src/utils/menuImage.test.ts`: image-processing unit tests with browser API mocks.
- `frontend/src/components/MenuImageImporter.tsx`: upload/camera, preview, recognition, editable candidates, warnings, and confirmation.
- `frontend/src/components/MenuImageImporter.test.tsx`: interaction and failure-retention tests.
- `frontend/src/pages/MenuBuilder.tsx`: mount importer in scan mode and update/navigate after confirmation.
- `frontend/src/pages/MenuBuilder.delete.test.tsx`: preserve existing mocks and deletion regression coverage.
- `frontend/src/style.css`: responsive importer styles.
- `frontend/openapi.json`, `frontend/src/api/schema.d.ts`: generated API artifacts.

### Configuration and documentation

- `.env.example`: names and safe example values only.
- `docker-compose.yml`: pass Ollama configuration to the app container.
- `README.md`: local setup, degraded manual behavior, and validation commands.

---

### Task 1: Backend Configuration and API Contracts

**Files:**
- Modify: `backend/app/config.py`
- Modify: `backend/app/schemas/menu.py`
- Modify: `backend/requirements.txt`
- Modify: `backend/tests/test_config.py`
- Test: `backend/tests/test_menu_service.py`

**Interfaces:**
- Produces: `Settings.ollama_base_url: str`, `vision_model: str`, `menu_import_max_mb: int`, `menu_import_max_pixels: int`, `vision_timeout_seconds: float`.
- Produces: `RecognizedMenuItem`, `MenuRecognitionRead`, and `MenuConfirmRequest` Pydantic models.
- `MenuConfirmRequest.items` reuses `MenuItemCreate`; `source` only accepts `MenuSource.PHOTO` for this phase.

- [ ] **Step 1: Write failing settings tests**

Add tests asserting defaults exactly equal:

```python
assert settings.ollama_base_url == "http://127.0.0.1:11434"
assert settings.vision_model == "qwen3-vl:8b-instruct"
assert settings.menu_import_max_mb == 10
assert settings.menu_import_max_pixels == 25_000_000
assert settings.vision_timeout_seconds == 90.0
```

Add an environment override test for all five values.

- [ ] **Step 2: Run the settings tests and verify failure**

Run: `cd backend; python -m pytest tests/test_config.py -v`

Expected: FAIL because the new settings do not exist.

- [ ] **Step 3: Add settings and schema declarations**

Implement:

```python
class RecognizedMenuItem(BaseModel):
    name: str
    price_int: int | None
    source_text: str

class MenuRecognitionRead(BaseModel):
    items: list[RecognizedMenuItem]
    warnings: list[str]
    unresolved_texts: list[str]

class MenuConfirmRequest(BaseModel):
    source: Literal[MenuSource.PHOTO]
    items: list[MenuItemCreate] = Field(min_length=1)
```

Use the existing menu name and price limits for recognized non-null values. Add Pillow to runtime dependencies and list httpx with runtime integrations rather than only under the test heading.

- [ ] **Step 4: Add schema validation tests**

Test that recognition accepts `price_int=None`, confirm rejects null/negative prices and an empty item list, and confirm accepts integer prices including zero because the current backend contract permits zero.

- [ ] **Step 5: Run focused tests**

Run: `cd backend; python -m pytest tests/test_config.py tests/test_menu_service.py -v`

Expected: PASS.

- [ ] **Step 6: Review and commit Task 1**

Run `git diff --check`, inspect only Task 1 paths, then—under the approved execution plan—commit:

```powershell
git add backend/app/config.py backend/app/schemas/menu.py backend/requirements.txt backend/tests/test_config.py backend/tests/test_menu_service.py
git commit -m "feat(menu): define vision configuration and contracts"
```

### Task 2: Pure Image and Candidate Validation

**Files:**
- Create: `backend/app/services/menu_vision_service.py`
- Create: `backend/tests/test_menu_vision_service.py`

**Interfaces:**
- Produces: `VisionMenuExtractor` protocol with `async extract(image_bytes: bytes, mime_type: str) -> MenuRecognitionRead`.
- Produces: `InvalidMenuImage`, `EmptyMenuRecognition`, `VisionModelUnavailable`, and `VisionModelInvalidResponse` exceptions.
- Produces: `validate_menu_image(image_bytes: bytes, declared_content_type: str | None, max_bytes: int, max_pixels: int) -> str`, returning normalized MIME.
- Produces: `normalize_menu_recognition(result: MenuRecognitionRead) -> MenuRecognitionRead`.

- [ ] **Step 1: Write failing image-validation tests**

Use Pillow-generated in-memory fixtures and assert:

- valid JPEG, PNG, and WebP return normalized MIME;
- fake JPEG bytes raise `InvalidMenuImage`;
- unsupported GIF raises `InvalidMenuImage`;
- `len(bytes) > max_bytes` raises before decode;
- width × height above `max_pixels` raises;
- a declared MIME that disagrees with decoded format raises.

- [ ] **Step 2: Run tests and verify failure**

Run: `cd backend; python -m pytest tests/test_menu_vision_service.py -v`

Expected: FAIL because the service module does not exist.

- [ ] **Step 3: Implement image validation**

Use `BytesIO` and Pillow `Image.open`, dimension checks, and `verify()`. Catch Pillow identification/decompression errors and raise the domain exception with user-safe messages. Do not change global Pillow pixel limits.

- [ ] **Step 4: Write failing recognition-normalization tests**

Assert whitespace trimming, stable first-occurrence de-duplication by normalized `(name, price_int)`, preservation of `price_int=None`, rejection of an empty result, and preservation of add-on text in warnings/unresolved lists.

- [ ] **Step 5: Implement normalization and protocol**

Keep normalization deterministic and free of HTTP/database access. Do not invent a missing price or calculate add-on pricing.

- [ ] **Step 6: Run focused tests**

Run: `cd backend; python -m pytest tests/test_menu_vision_service.py -v`

Expected: PASS.

- [ ] **Step 7: Review and commit Task 2**

```powershell
git add backend/app/services/menu_vision_service.py backend/tests/test_menu_vision_service.py
git commit -m "feat(menu): validate menu images and candidates"
```

### Task 3: Ollama Vision Adapter

**Files:**
- Create: `backend/app/integrations/ollama_vision.py`
- Create: `backend/tests/test_ollama_vision.py`

**Interfaces:**
- Consumes: `MenuRecognitionRead`, `VisionModelUnavailable`, and `VisionModelInvalidResponse` from Tasks 1–2.
- Produces: `OllamaVisionMenuExtractor(base_url: str, model: str, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None)`.
- Implements: `async extract(image_bytes: bytes, mime_type: str) -> MenuRecognitionRead`.

- [ ] **Step 1: Write the successful mock-transport test**

Capture the outbound request and assert:

- path is `/api/chat`;
- `model == "qwen3-vl:8b-instruct"`;
- `stream is False`;
- `options.temperature == 0`;
- the image is base64 in `messages[0].images`;
- `format` contains the JSON schema;
- the response becomes `MenuRecognitionRead`.

- [ ] **Step 2: Run the test and verify failure**

Run: `cd backend; python -m pytest tests/test_ollama_vision.py -v`

Expected: FAIL because the adapter does not exist.

- [ ] **Step 3: Implement the adapter**

Use an `httpx.AsyncClient` with the configured timeout and optional test transport. Treat connection/timeout errors, HTTP 404 model errors, and HTTP 5xx as `VisionModelUnavailable`. Parse Ollama's `message.content` as JSON and Pydantic-validate it.

- [ ] **Step 4: Add failure tests**

Assert timeout, connection error, missing model, non-2xx response, extra prose, invalid JSON, and schema-invalid JSON map to the correct sanitized domain exception without exposing response bodies or base64 image data.

- [ ] **Step 5: Run focused tests**

Run: `cd backend; python -m pytest tests/test_ollama_vision.py -v`

Expected: PASS.

- [ ] **Step 6: Review and commit Task 3**

```powershell
git add backend/app/integrations/ollama_vision.py backend/tests/test_ollama_vision.py
git commit -m "feat(menu): add Ollama vision adapter"
```

### Task 4: Leader-Only Recognition Endpoint

**Files:**
- Modify: `backend/app/routers/menus.py`
- Modify: `backend/tests/test_routers_menus.py`

**Interfaces:**
- Consumes: Tasks 1–3 contracts.
- Produces: `get_vision_extractor(settings: Settings = Depends(get_settings)) -> VisionMenuExtractor` for FastAPI dependency overrides.
- Produces: `POST /api/groups/{group_id}/menu/recognize` returning `MenuRecognitionRead`.

- [ ] **Step 1: Write failing endpoint tests with a fake extractor**

Override `get_vision_extractor` and assert a valid leader upload returns 200 and the normalized candidate response. Assert the fake receives the exact validated bytes and normalized MIME.

- [ ] **Step 2: Add authorization and input failure tests**

Assert anonymous users are rejected, another leader cannot access the group, member-token users cannot recognize, fake MIME/bytes and over-limit input return 400, and invalid input never calls the extractor.

- [ ] **Step 3: Run the endpoint tests and verify failure**

Run: `cd backend; python -m pytest tests/test_routers_menus.py -k recognize -v`

Expected: FAIL with route not found.

- [ ] **Step 4: Implement the dependency and endpoint**

Read at most `max_bytes + 1` bytes from `UploadFile`; validate before provider invocation. Map `InvalidMenuImage` to 400, `EmptyMenuRecognition` to 422, `VisionModelInvalidResponse` to 502, and `VisionModelUnavailable` to 503. Use short, non-sensitive `detail` strings consistent with the existing API client.

- [ ] **Step 5: Add provider failure mapping tests**

Assert fake extractor exceptions map to 422/502/503 and do not create or modify a menu row.

- [ ] **Step 6: Run focused tests**

Run: `cd backend; python -m pytest tests/test_routers_menus.py -k recognize -v`

Expected: PASS.

- [ ] **Step 7: Review and commit Task 4**

```powershell
git add backend/app/routers/menus.py backend/tests/test_routers_menus.py
git commit -m "feat(menu): expose leader-only recognition endpoint"
```

### Task 5: Atomic Optional-Payload Confirm

**Files:**
- Modify: `backend/app/routers/menus.py`
- Modify: `backend/app/services/menu_service.py`
- Modify: `backend/tests/test_menu_service.py`
- Modify: `backend/tests/test_routers_menus.py`

**Interfaces:**
- Consumes: `MenuConfirmRequest` from Task 1.
- Preserves: `confirm_menu(db, group)` HTTP behavior when the request body is absent.
- Produces: duplicate-name validation via `validate_unique_menu_items(items: Sequence[tuple[str, int]]) -> None`.

- [ ] **Step 1: Write failing pure duplicate-validation tests**

Assert exact duplicates and whitespace/case-normalized duplicates are rejected, while the same base product with distinct flattened size names is allowed.

- [ ] **Step 2: Implement duplicate validation and run service tests**

Run: `cd backend; python -m pytest tests/test_menu_service.py -v`

Expected: PASS.

- [ ] **Step 3: Write failing confirm compatibility and creation tests**

Assert:

- legacy no-body confirm still confirms an existing DRAFT;
- payload confirm creates a PHOTO menu when none exists;
- payload confirm replaces items of an existing DRAFT;
- response remains the existing `MenuRead` shape and status `CONFIRMED`;
- another member can immediately GET the confirmed menu and PUT an order using one returned item id.

- [ ] **Step 4: Write failure and rollback tests**

Assert empty/null/duplicate/invalid items fail before mutation, an already-CONFIRMED menu is unchanged, repeated payload confirm creates no duplicates, and a forced flush/commit failure leaves the previous DRAFT items intact after rollback.

- [ ] **Step 5: Run tests and verify failure**

Run: `cd backend; python -m pytest tests/test_routers_menus.py -k "confirm or recognition_menu_order" -v`

Expected: new payload tests FAIL while legacy tests remain PASS.

- [ ] **Step 6: Implement atomic confirm**

Declare the request as `payload: MenuConfirmRequest | None = Body(default=None)`. For a payload, validate all candidates first, then create a new DRAFT or replace an existing DRAFT's items in the same SQLAlchemy transaction; set CONFIRMED and commit once. On `SQLAlchemyError`, rollback and return a sanitized server error. Do not alter the existing reopen/order protections.

- [ ] **Step 7: Run all menu and order router tests**

Run: `cd backend; python -m pytest tests/test_routers_menus.py tests/test_routers_orders.py -v`

Expected: PASS.

- [ ] **Step 8: Review and commit Task 5**

```powershell
git add backend/app/routers/menus.py backend/app/services/menu_service.py backend/tests/test_menu_service.py backend/tests/test_routers_menus.py
git commit -m "feat(menu): confirm recognized drafts atomically"
```

### Task 6: OpenAPI, Multipart Transport, and Menu Client

**Files:**
- Modify: `frontend/src/api/http.ts`
- Modify: `frontend/src/api/menu.ts`
- Modify: `frontend/openapi.json` (generated)
- Modify: `frontend/src/api/schema.d.ts` (generated)
- Create: `frontend/src/api/http.test.ts`
- Create: `frontend/src/api/menu.test.ts`

**Interfaces:**
- Produces: `request<T>` support for `FormData` without manually setting multipart `Content-Type`.
- Produces: `recognizeMenu(groupId: number, image: File): Promise<MenuRecognitionRead>`.
- Changes: `confirmMenu(groupId: number, payload?: MenuConfirmRequest): Promise<MenuRead>`.

- [ ] **Step 1: Export the changed OpenAPI document**

Run: `cd backend; python scripts/export_openapi.py`

Expected: `frontend/openapi.json` contains `/menu/recognize` and optional confirm request body.

- [ ] **Step 2: Regenerate TypeScript API types**

Run: `cd frontend; npm run gen:api`

Expected: generated types include `MenuRecognitionRead` and `MenuConfirmRequest`; no manual edits to generated files.

- [ ] **Step 3: Write failing transport and client tests**

Mock `fetch` and assert JSON bodies still set `Content-Type: application/json`, FormData bodies are passed unchanged without setting `Content-Type`, recognize posts field name `image`, and confirm omits the body when payload is undefined.

- [ ] **Step 4: Run tests and verify failure**

Run: `cd frontend; npm test -- src/api/http.test.ts src/api/menu.test.ts`

Expected: FormData/client tests FAIL.

- [ ] **Step 5: Implement transport and client calls**

Use generated `components['schemas']` types. Detect `body instanceof FormData`; let the browser supply its boundary. Preserve all existing JSON behavior and error parsing.

- [ ] **Step 6: Run focused tests and type build**

Run: `cd frontend; npm test -- src/api/http.test.ts src/api/menu.test.ts; npm run build`

Expected: PASS.

- [ ] **Step 7: Review and commit Task 6**

```powershell
git add frontend/src/api/http.ts frontend/src/api/menu.ts frontend/src/api/http.test.ts frontend/src/api/menu.test.ts frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "feat(menu): add image recognition API client"
```

### Task 7: Browser Image Preparation

**Files:**
- Create: `frontend/src/utils/menuImage.ts`
- Create: `frontend/src/utils/menuImage.test.ts`

**Interfaces:**
- Produces: `prepareMenuImage(file: File, maxEdge?: number, quality?: number) -> Promise<File>` with defaults `1600` and `0.85`.
- Produces: `replaceObjectUrl(previousUrl: string | null, file: Blob) -> string` that revokes the previous URL before creating another.

- [ ] **Step 1: Write failing resize tests**

Mock image loading, canvas, `toBlob`, and URL APIs. Assert a 3200×1600 input renders to 1600×800, a portrait image keeps its aspect ratio, output is JPEG, canvas failure rejects with a user-readable error, and the previous preview URL is revoked on replacement.

- [ ] **Step 2: Run tests and verify failure**

Run: `cd frontend; npm test -- src/utils/menuImage.test.ts`

Expected: FAIL because the utility does not exist.

- [ ] **Step 3: Implement image preparation**

Load through an `HTMLImageElement`, calculate dimensions without upscaling, draw once to canvas, and convert with `canvas.toBlob('image/jpeg', quality)`. Always revoke temporary loading URLs in `finally`.

- [ ] **Step 4: Run focused tests**

Run: `cd frontend; npm test -- src/utils/menuImage.test.ts`

Expected: PASS.

- [ ] **Step 5: Review and commit Task 7**

```powershell
git add frontend/src/utils/menuImage.ts frontend/src/utils/menuImage.test.ts
git commit -m "feat(menu): prepare menu images in browser"
```

### Task 8: Menu Image Importer and MenuBuilder Integration

**Files:**
- Create: `frontend/src/components/MenuImageImporter.tsx`
- Create: `frontend/src/components/MenuImageImporter.test.tsx`
- Modify: `frontend/src/pages/MenuBuilder.tsx`
- Modify: `frontend/src/pages/MenuBuilder.delete.test.tsx`
- Modify: `frontend/src/style.css`

**Interfaces:**
- Consumes: `prepareMenuImage`, `recognizeMenu`, and payload-aware `confirmMenu`.
- Produces: `MenuImageImporterProps` with `groupId: number`, `isZh: boolean`, and `onConfirmed(menu: MenuRead): void`.
- The component owns selected image, preview URL, recognition state, editable candidates, warnings, and unresolved text.

- [ ] **Step 1: Write failing input and recognition tests**

Assert both labeled controls exist, camera input has `capture="environment"`, selecting either path uses the same preview/start flow, recognition is not called until the start button is pressed, and a pending request disables repeat submission.

- [ ] **Step 2: Write failing candidate editing tests**

Assert returned items are editable/removable, a row can be added, `price_int=null` displays an error and disables confirmation, warnings/unresolved text remain visible, and flattened size names are shown as separate rows.

- [ ] **Step 3: Write failing confirmation and retention tests**

Assert one click sends `{source: 'PHOTO', items: ...}` to confirm, successful confirmation calls `onConfirmed`, recognition/confirm errors use `role="alert"`, and both failures preserve the preview and edited candidates. Assert double click while pending produces one request.

- [ ] **Step 4: Run tests and verify failure**

Run: `cd frontend; npm test -- src/components/MenuImageImporter.test.tsx`

Expected: FAIL because the component does not exist.

- [ ] **Step 5: Implement the importer component**

Use semantic labels, `role="status"` for progress, `role="alert"` for errors, and buttons/inputs with at least 44px touch targets. Revoke preview URLs on replacement and unmount. Confirm only validated safe-integer prices.

- [ ] **Step 6: Integrate with MenuBuilder**

Replace the scan placeholder with `MenuImageImporter` only when the menu is not CONFIRMED. On success, write the returned menu into the existing query cache and navigate to `order-entry`. Preserve manual and paste-mode behavior and the existing confirmed-menu/reopen UI.

- [ ] **Step 7: Add integration regression assertions**

Update existing module mocks and assert manual deletion tests still pass. Add a MenuBuilder test proving a confirmed menu does not expose an overwrite importer until the existing reopen action succeeds.

- [ ] **Step 8: Add responsive styles and run frontend suite**

Run: `cd frontend; npm test; npm run build`

Expected: all tests and TypeScript/Vite build PASS.

- [ ] **Step 9: Review and commit Task 8**

```powershell
git add frontend/src/components/MenuImageImporter.tsx frontend/src/components/MenuImageImporter.test.tsx frontend/src/pages/MenuBuilder.tsx frontend/src/pages/MenuBuilder.delete.test.tsx frontend/src/style.css
git commit -m "feat(menu): add editable image import workflow"
```

### Task 9: Environment Documentation and Full Verification

**Files:**
- Modify: `.env.example`
- Modify: `docker-compose.yml`
- Modify: `README.md`

**Interfaces:**
- Documents: host backend default `http://127.0.0.1:11434` and Docker app default `http://host.docker.internal:11434`.
- Documents: manual fallback, supported formats/limits, model name, and separate approval requirement for Ollama installation/model download.

- [ ] **Step 1: Add safe configuration examples**

Add only these non-secret values/names:

```dotenv
OLLAMA_BASE_URL=http://127.0.0.1:11434
VISION_MODEL=qwen3-vl:8b-instruct
MENU_IMPORT_MAX_MB=10
MENU_IMPORT_MAX_PIXELS=25000000
VISION_TIMEOUT_SECONDS=90
```

Pass the same settings through Compose, with the container base URL defaulting to `http://host.docker.internal:11434`.

- [ ] **Step 2: Document operation and degradation**

Explain that Ollama/model installation is separate, images are not persisted, AI output needs human review, add-on pricing is warning-only in Phase 1, and manual menu/ordering remains available when Vision fails.

- [ ] **Step 3: Run the full backend verification**

Run:

```powershell
cd backend
python -m pytest
python -m ruff check .
python -m mypy app
python scripts/export_openapi.py
```

Expected: tests PASS; ruff and mypy report no errors; exporting OpenAPI causes no uncommitted generated drift beyond the intended artifacts.

- [ ] **Step 4: Run the full frontend verification**

Run:

```powershell
cd frontend
npm run gen:api
npm test
npm run build
```

Expected: generated schema has no subsequent drift; all tests and build PASS.

- [ ] **Step 5: Inspect the complete diff and user-owned changes**

Run `git status --short`, `git diff --check`, and `git diff --stat`. Confirm the user-owned replacement of the AI v1.2 specification remains untouched and is not staged by implementation commits.

- [ ] **Step 6: Review and commit Task 9**

```powershell
git add .env.example docker-compose.yml README.md frontend/openapi.json frontend/src/api/schema.d.ts
git commit -m "docs(menu): document local vision configuration"
```

- [ ] **Step 7: Request separate runtime approval**

Before any live Vision acceptance test, present exact commands and impact for whichever actions remain necessary: installing Ollama, pulling `qwen3-vl:8b-instruct`, rebuilding the app image, restarting services, and sending designated non-sensitive test images. Do not execute them under the code-change approval alone.

## Completion Criteria

- All nine task commits contain only their listed paths and reviewed generated artifacts.
- Backend pytest, ruff, and mypy pass.
- Frontend Vitest and production build pass.
- Legacy manual menu and no-body confirm behavior pass unchanged.
- Recognition never stores images and never writes a menu before explicit confirmation.
- One UI confirmation atomically produces a CONFIRMED menu usable by the existing APP order endpoint.
- The full implementation diff excludes the user's uncommitted v1.2 specification replacement.
- Live Ollama validation is reported as pending unless separately approved and actually executed.
