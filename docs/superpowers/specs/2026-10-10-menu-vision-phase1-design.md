# Phase 1：菜單圖片辨識與確認發布設計

日期：2026-10-10
狀態：待使用者書面審閱
範圍：規格書 v1.2 的 Phase 1，採用方案 A（沿用扁平菜單模型）

## 1. 目標

在既有「菜單建立與維護」頁加入 Menu 圖片上傳與手機拍照入口，使用本機 Ollama `qwen3-vl:8b-instruct` 產生可人工校正的菜單候選。團長校正後只需按一次「確認並建立菜單」，系統便透過既有 `POST /api/groups/{group_id}/menu/confirm` 原子儲存並確認菜單，成員隨即可使用既有 APP 點餐流程下單。

本階段必須保留手動建菜單、既有訂單、截止時間、拆帳及 LINE Webhook 行為。Ollama 不可用時，人工功能仍須正常運作。

## 2. 已確認的現況

- 後端為 FastAPI、SQLAlchemy 2.0、PostgreSQL 及 Alembic。
- 每個群組只能有一份 `Menu`，狀態為 `DRAFT` 或 `CONFIRMED`。
- `MenuItem` 只有 `name` 與整數 `price_int`；現有物件設計明確採用扁平品項，不提供通用選項加價資料模型。
- `POST /api/groups/{group_id}/menu/confirm` 已存在，限該團團長使用；現況不接受 body，只確認資料庫中既有 DRAFT 菜單。
- Confirm 成功後，同一份菜單會直接供既有菜單查詢與訂單 API 使用。
- APP 已有訂單建立、修改、提交、取消、後端計價、截止鎖定與團長看板。
- LINE Webhook 已有簽章驗證及文字回覆，Phase 1 不修改。
- 目前環境找不到 `ollama` 指令；安裝與模型下載不屬於本次程式碼變更，須另行批准。

## 3. 範圍與非範圍

### 3.1 本階段包含

- 圖片上傳與手機後鏡頭拍照入口。
- 瀏覽器預覽與長邊最多 1600px 的縮圖。
- 後端圖片內容、格式、大小與像素限制。
- 可替換的 Ollama Vision Adapter。
- 結構化辨識結果、疑點與無法辨識文字。
- 團長在同頁新增、修改或刪除候選品項。
- 由既有 Confirm API 原子建立或替換 DRAFT 品項並確認菜單。
- 新舊 Confirm 呼叫的相容性與完整自動測試。

### 3.2 本階段不包含

- 不新增或修改資料庫 migration。
- 不建立 `menu_import_jobs`、背景 worker 或圖片儲存。
- 不建立分類、variant、option group 或 option value 資料表。
- 不讓 AI 自動發布菜單。
- 不修改訂單、拆帳、截止或 LINE Webhook 流程。
- 不安裝 Ollama、不下載模型、不呼叫正式 LINE API。

## 4. 方案 A 的資料模型規則

- 大／中／小等不同售價規格展開為不同 `MenuItem`，例如「珍珠奶茶（大杯）」與「珍珠奶茶（小杯）」。
- 模型辨識到「加料＋10」等資訊時，將它放入 `warnings` 或 `unresolved_texts`，不建立假的結構化加價。
- 團員可繼續使用既有 `options_note` 填寫客製化內容，但本階段不將備註納入自動加價。
- 無法確定的價格在辨識候選中使用 `null`；正式確認前必須由團長補成合法整數。
- AI 提供的文字與價格皆不可信，必須通過 Pydantic、服務層規則及人工確認。

## 5. 架構與資料流

```text
上傳圖片／手機拍照
  -> 瀏覽器縮圖至長邊最多 1600px
  -> POST /api/groups/{group_id}/menu/recognize
  -> 驗證團長權限、檔案內容、大小與像素
  -> OllamaVisionMenuExtractor 呼叫 qwen3-vl:8b-instruct
  -> 回傳前端暫存的候選品項、警告及疑點
  -> 團長人工校正
  -> 按一次「確認並建立菜單」
  -> POST /api/groups/{group_id}/menu/confirm（帶可選 payload）
  -> 同一資料庫交易中建立／替換 DRAFT 品項並設為 CONFIRMED
  -> 回傳既有 MenuRead
  -> 更新 Query cache 並導向既有點餐頁
```

AI 辨識端點不寫資料庫。圖片只存在於當次請求記憶體，請求結束即釋放。第一版使用同步辨識，不引入 job queue；逾時或模型故障回傳錯誤，且不得阻斷手動建菜單。

## 6. 後端元件

### 6.1 `OllamaVisionMenuExtractor`

位置：`backend/app/integrations/ollama_vision.py`

責任：

- 呼叫 `${OLLAMA_BASE_URL}/api/chat`。
- 使用 `VISION_MODEL`，預設候選為 `qwen3-vl:8b-instruct`。
- 以 `messages[].images` 傳入 base64 圖片。
- 使用受控 system prompt 與 JSON Schema structured output。
- 設定 `stream: false`、`temperature: 0` 及有限逾時。
- 將連線、逾時、模型不存在與無效回應轉成不含敏感內容的領域錯誤。

Adapter 不存取資料庫、不判斷 HTTP 狀態，也不直接發布菜單。

### 6.2 `menu_vision_service`

位置：`backend/app/services/menu_vision_service.py`

責任：

- 驗證實際圖片內容為 JPEG、PNG 或 WebP。
- 限制檔案大小與解碼後像素數，防止惡意或異常圖片。
- 驗證模型結構化輸出。
- 清理品項名稱、保留缺價、展開尺寸價格並偵測重複候選。
- 將無法安全映射的加料或模糊文字放入警告，不猜測價格。

### 6.3 菜單 Router

位置：`backend/app/routers/menus.py`

- 新增 `POST /api/groups/{group_id}/menu/recognize`。
- 使用現有 `LeaderGroup` 依賴，限未結案群組的團長使用。
- 擴充既有 Confirm，接受可選 `MenuConfirmRequest`。
- 無 body 時保持現有確認 DRAFT 的行為。
- 有 body 時在同一交易內驗證、建立或替換 DRAFT 品項並確認。
- 已有 `CONFIRMED` 菜單時不得覆蓋；團長須先走既有 reopen 流程。
- 任一步驟失敗都 rollback，不留下部分品項。

## 7. API 契約

### 7.1 圖片辨識

```http
POST /api/groups/{group_id}/menu/recognize
Content-Type: multipart/form-data

image=<JPEG|PNG|WebP>
```

成功回應：

```json
{
  "items": [
    {
      "name": "珍珠奶茶（大杯）",
      "price_int": 70,
      "source_text": "珍珠奶茶 大杯 70"
    },
    {
      "name": "雞腿便當",
      "price_int": null,
      "source_text": "雞腿便當 價格模糊"
    }
  ],
  "warnings": [
    "雞腿便當的價格無法確認",
    "加料珍珠 +10 尚未套用結構化加價，請人工確認"
  ],
  "unresolved_texts": ["加料珍珠 +10"]
}
```

錯誤行為：

- `400`：不是支援圖片、損壞、超過大小或像素限制。
- `401/404`：未登入或沒有該團管理權限，沿用現有安全語意。
- `422`：圖片可讀，但沒有任何可用候選。
- `502`：Ollama 回應不符合指定 schema。
- `503`：Ollama 無法連線、模型不存在或逾時。

### 7.2 確認菜單

既有無 body 呼叫保持不變：

```http
POST /api/groups/{group_id}/menu/confirm
```

AI 流程可帶入：

```json
{
  "source": "PHOTO",
  "items": [
    {"name": "珍珠奶茶（大杯）", "price_int": 70},
    {"name": "雞腿便當", "price_int": 120}
  ]
}
```

處理規則：

1. 檢查團長權限及群組狀態。
2. 驗證至少一項、名稱、重複項目及整數價格。
3. 沒有菜單時建立 `PHOTO / DRAFT` 菜單。
4. 已有 DRAFT 時原子替換其品項。
5. 將狀態設為 `CONFIRMED` 後 commit。
6. 回傳既有 `MenuRead`。

已有正式菜單時拒絕覆蓋。前端停用連點，後端的一團一菜單限制與交易邏輯保證不會因重送產生重複菜單。

## 8. 前端設計

新增 `MenuImageImporter` 元件並接入既有 `MenuBuilder` 的「拍照辨識」頁籤。

### 8.1 輸入與預覽

- 「上傳 Menu 圖片」使用一般圖片 input。
- 「拍照辨識」使用 `accept="image/*" capture="environment"`。
- 兩者共用圖片預覽、縮圖、上傳、辨識結果與確認功能。
- 選圖後不立即呼叫 AI；由使用者按「開始 AI 辨識」。
- 換圖或元件卸載時釋放 Object URL。

### 8.2 草稿校正

- 每列可編輯名稱及價格、刪除或新增品項。
- 缺價及不合法欄位明確標示，未修正前停用確認。
- 警告與無法辨識文字在草稿下方顯示。
- 按一次「確認並建立菜單」送出帶 payload 的既有 Confirm API。
- 成功後更新菜單 cache 並導向點餐頁。

### 8.3 錯誤與可用性

- 辨識或 Confirm 失敗時保留圖片預覽與已編輯候選。
- 重新選圖前，若已有修改，顯示確認提示。
- 辨識期間停用重複提交。
- 已有正式菜單時不得直接以 AI 結果覆蓋。
- 手動菜單功能不依賴 Ollama。
- 375px 寬度可完整操作，主要觸控範圍至少 44px。
- 進度使用 `role="status"`，錯誤使用 `role="alert"`。

## 9. 設定與依賴

新增設定名稱，不提交真實 Secret：

```dotenv
OLLAMA_BASE_URL=http://127.0.0.1:11434
VISION_MODEL=qwen3-vl:8b-instruct
MENU_IMPORT_MAX_MB=10
MENU_IMPORT_MAX_PIXELS=25000000
VISION_TIMEOUT_SECONDS=90
```

Docker Desktop 中的 app 容器預設透過 `http://host.docker.internal:11434` 連到 Windows Ollama。實際連線須在使用者另行批准安裝／啟動 Ollama 後驗證。

後端加入 Pillow 作圖片解碼與安全驗證。`httpx` 已被 LINE 整合使用，將明確列於執行期依賴區。

## 10. 預計檔案變更

新增：

- `backend/app/integrations/ollama_vision.py`
- `backend/app/services/menu_vision_service.py`
- `backend/tests/test_ollama_vision.py`
- `backend/tests/test_menu_vision_service.py`
- `frontend/src/components/MenuImageImporter.tsx`
- `frontend/src/components/MenuImageImporter.test.tsx`
- `frontend/src/utils/menuImage.ts`
- `frontend/src/utils/menuImage.test.ts`

修改：

- `backend/app/config.py`
- `backend/app/schemas/menu.py`
- `backend/app/routers/menus.py`
- `backend/requirements.txt`
- `backend/tests/test_config.py`
- `backend/tests/test_routers_menus.py`
- `.env.example`
- `docker-compose.yml`
- `frontend/src/api/http.ts`
- `frontend/src/api/menu.ts`
- `frontend/src/pages/MenuBuilder.tsx`
- `frontend/src/pages/MenuBuilder.delete.test.tsx`
- `frontend/src/style.css`
- `frontend/openapi.json`（由工具產生）
- `frontend/src/api/schema.d.ts`（由工具產生）
- `README.md`

明確不修改 models、migrations、orders、billing、payments 或 LINE 模組。

## 11. 測試策略

### 11.1 後端

- 圖片格式、內容、大小及像素限制。
- 偽造 MIME、損壞圖片與解壓縮炸彈防護。
- Ollama 成功、timeout、連線失敗、模型錯誤及無效 JSON。
- 尺寸價格展開、缺價、重複品項及加料警告。
- 非團長不能辨識。
- Confirm 無 body 的完整回歸。
- 帶 payload Confirm 的建立、替換、驗證、rollback 與正式菜單衝突。
- 重送不會建立第二份菜單或重複品項。
- 確認後成員可讀取並使用既有訂單 API 下單。

### 11.2 前端

- 上傳與相機入口共用流程。
- 圖片縮圖、預覽與 URL 清理。
- 重複點擊防護。
- 缺價時不能確認。
- 辨識與 Confirm 失敗保留編輯結果。
- 單次確認成功並導向既有點餐頁。
- 原本手動新增、編輯、刪除及確認行為不退步。

### 11.3 品質命令

```powershell
cd backend
python -m pytest
python -m ruff check .
python -m mypy app
python scripts/export_openapi.py

cd ../frontend
npm run gen:api
npm test
npm run build
```

依賴安裝、Docker image 重建、容器啟動及 `ollama pull qwen3-vl:8b-instruct` 會改變環境，須另行列出並取得使用者批准後執行。

## 12. 風險與降級

- `qwen3-vl:8b-instruct` 可能超出本機 RAM／VRAM；程式碼測試可 mock，但正式驗收必須以目標電腦真圖測試。
- 同步辨識可能持續數十秒；以逾時、明確進度與可重試處理，不引入未批准的 queue。
- 模型可能漏字、誤價或受圖片文字干擾；所有輸出必須人工確認，且模型不能呼叫工具或寫資料庫。
- 方案 A 不提供結構化加價；UI 必須明示警告，不能讓使用者誤以為已計價。
- Confirm 是既有核心路由；以可選 body 維持舊契約，並用完整回歸測試保護。

## 13. 回滾

- 本階段沒有 DB migration 或資料清除。
- 可反向套用 Phase 1 程式差異，回到原本純手動菜單流程。
- 移除新增環境變數後，既有人工菜單、APP 點餐與 LINE Webhook 仍可運作。
- Ollama 不可用時只停用圖片辨識，不影響其他功能。
- 不納入或覆蓋使用者目前尚未提交的 v1.2 規格書替換異動。
