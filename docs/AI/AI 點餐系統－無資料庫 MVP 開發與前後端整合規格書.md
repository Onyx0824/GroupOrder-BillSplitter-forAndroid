# AI 多通路點餐系統：無資料庫 MVP 前後端整合補充規格

版本：1.0｜2026-10-10
狀態：**設計提案，非修改授權**。本文件為先前《AI 團購點餐系統軟體開發規格書》的補充，專門定義「目前沒有資料庫時」如何讓前後端及後續 AI/LINE 流程可運作。本文件不取代先前的安全性、身分驗證及整合規則。

## 0. Codex 必須遵守的最高優先級規則

1. **先唯讀盤點既有 Git 專案**：閱讀 README、技術堆疊、前端頁面、後端路由、現存測試、Docker Compose 與 Git 工作區狀態。不得假設目前使用 React、FastAPI、Spring Boot、MySQL 或其他框架。
2. **使用者未針對具體變更明確核准前，禁止寫入或改變既有專案**：不得新增、修改、刪除、搬動檔案；不得安裝套件、啟動或重建容器、變更服務設定、覆寫 `.env`、執行 migration、產生新的資料表或執行可能更動資料的命令。
3. 先提出：①現有專案狀態；②最小可行調整方案；③逐一列出擬新增／修改的檔案與命令；④風險與可回復方案；⑤測試方式，最後**停下等待使用者同意**。
4. 使用者同意其中一階段，不代表授權其他階段。若發現超出已核准範圍的新變更，先停下再問。
5. 保留原有前端、後端、Docker、路由、資料夾命名。**不要為了符合本文示例而重建專案或改變現有技術堆疊。**

## 1. MVP 目標和範圍

**目標：** 在不部署資料庫伺服器的情況下，前端能透過實際後端 API 完成菜單瀏覽、送單、更改、取消、彙總和金額計算；為後續圖片 OCR/VLM 解析、LINE Bot Tool Calling 預留介面。

**本階段先做：**
- 使用既有前端與後端，建立可獨立測試的示範點餐團與菜單。
- 後端暫存資料，不在前端硬編輯訂單總金額。
- 以明確的 API 契約（Request/Response）傳遞資料。
- 訂單寫入由後端服務驗證，後端決定單價、總額和狀態。
- UI 可展示點餐團狀態、商品選單、個人訂單、整團彙總。

**不在此階段硬做：** 完整用戶登入、LINE Login、外部雲端 DB、訊息佇列、Redis、線上付款、必須透過真實 Qwen 或 LINE Bot 才能點餐的耦合流程。

## 2. 過渡架構

```mermaid
flowchart TD
    A[既有前端 Web App] -->|HTTP JSON| B[既有後端 API]
    L[未來 LINE Bot Webhook] -.-> B
    V[未來 Qwen3-VL Menu Parser] -.-> B
    B --> C[MenuService]
    B --> D[OrderService]
    C --> E[Storage Interface / Repository]
    D --> E
    E --> F[Phase 1: InMemoryStore]
    E -. Phase 2：替換實作 .-> G[(SQLite 單一檔案)]
    E -. Phase 3：正式部署 .-> H[(MySQL / PostgreSQL)]
```

關鍵是「**共用一套 OrderService 和資料存取介面**」，未來 APP 與 LINE 走相同的新增、修改、取消訂單邏輯。先前規格要求的「資料庫為唯一事實來源」在此過渡期改為「**後端 Store 為單一權威資料來源**」；APP 的 local state 只是畫面快取，不可作為計價或下單權威。

### 儲存選項

| 階段 | 儲存 | 優點 | 限制 |
|---|---|---|---|
| Phase 1 | 後端 In-Memory（dict/map） | 完全不用資料庫，啟動最快 | 後端重啟遺失，單進程有效，不適合正式多人使用 |
| Phase 2 | SQLite（`ordering.db`） | 不需獨立 DB Server，重啟可保留訂單 | 正式高併發應評估資料庫交易與部署方式 |
| Phase 3 | MySQL 或 PostgreSQL | 供正式部署擴充與維運 | 需要環境、migration、備份和權限管理 |

不建議把共編 JSON 檔直接當正式多人訂單資料庫，因為競爭寫入可能覆蓋資料。如需可重設的測試資料，使用 `seed_menu.json` **唯讀載入**即可。

## 3. 最小資料模型（即使沒有 DB 也要有明確資料結構）

- `OrderingRound`：`id`, `restaurant_name`, `status`（`DRAFT|OPEN|CLOSED`）, `cutoff_at`, `menu_version`
- `MenuItem`：`id`, `round_id`, `name`, `unit_price`（非負整數，新臺幣元）, `available`, `options`（如適用）
- `Order`：`id`, `round_id`, `user_key`, `status`（`DRAFT|CONFIRMED|CANCELLED`）, `items`, `amount`, `version`, `source`
- `OrderItem`：`menu_item_id`, `quantity`（正整數）, `unit_price_snapshot`, `subtotal`
- `IdempotencyRecord`（後續 LINE 訊息接入時不可缺）：`message_id/event_id`, `result`, `created_at`
- `LineGroupBinding`（之後加入）：`line_group_id`, `round_id`, `active`

**計價規則：** 後端依已確認菜單 ID 取得單價，`subtotal = unit_price × quantity`，`amount = Σ subtotal`。前端傳來的價格一律不可信。訂單資料須保留 `unit_price_snapshot` 以避免後續改菜單導致歷史訂單金額跳動。

**無登入測試身分：** 可提供開發模式專用的測試使用者切換器（如 `demo-user-001`、`demo-user-002`），但這並非身分驗證。不可讓該機制在正式部署環境中保有修改任意他人訂單的權限；未來應由 LINE Login 後端驗證過的識別資訊取代。

## 4. API 契約（路由只作為示例，若既有路由已存在請沿用）

| 方法 | 範例路由 | 作用 | 回應 |
|---|---|---|---|
| GET | `/api/rounds/{round_id}` | 查詢餐廳、開放狀態、截止時間 | `OrderingRound` |
| GET | `/api/rounds/{round_id}/menu` | 查詢正式可點菜單 | `MenuItem[]` |
| POST | `/api/rounds/{round_id}/orders` | 建立訂單 | 完整伺服器計價 `Order` |
| GET | `/api/rounds/{round_id}/orders` | 查詢可存取的訂單 | `Order[]` |
| PATCH | `/api/orders/{order_id}` | 修改自己的訂單及數量 | 新版 `Order` |
| DELETE | `/api/orders/{order_id}` | 取消自己的訂單（軟刪除） | 取消結果 |
| GET | `/api/rounds/{round_id}/summary` | 統計每項數量與總價 | `item_totals`, `total_orders`, `total_amount` |
| POST | `/api/rounds/{round_id}/menu/import` | 後續菜單影像辨識，先回傳草稿，不發布 | `MenuDraft` |
| POST | `/api/rounds/{round_id}/menu/publish` | 團長校正並確認草稿後發布 | 發布菜單 |

示例 POST Request：

```json
{
  "items": [
    {"menu_item_id": "item_001", "quantity": 2},
    {"menu_item_id": "item_002", "quantity": 1}
  ],
  "idempotency_key": "unique-client-request-id"
}
```

實際使用者身分應從受驗證的 Session／Token 取得；本地 Demo 可暫用明確標示的測試身份。回應應由後端補齊 `unit_price_snapshot`, `subtotal`, `amount`、`order_id`、版本及狀態。

## 5. 前端與同步

1. 前端啟動 GET 點餐團與菜單 API，渲染卡片與數量選取元件。
2. 使用者點「送出」，POST Order API；成功後以後端回應更新畫面。
3. 團長看板呼叫 Summary API，不自行從本地推測其他員工的訂單。
4. Demo 階段先每 **3–5 秒 Polling** 取得最新摘要。不要為展示同步而強制加入 Redis/WebSocket。
5. 後續如要即時推播，可在相同 Summary 契約下改成 SSE 或 WebSocket 訊號，收到訊號後重新拉取權威摘要。
6. API 錯誤明確處理：點餐團關閉、品項不存在、缺貨、數量不合法、衝突、重複請求、網路失敗。

## 6. AI 影像辨識與 LINE Bot 的整合預留

### Vision 流程

`上傳菜單圖片 → VisionAdapter(Qwen3-VL/Ollama) → 結構化 MenuDraft → 後端欄位驗證 → 團長人工校正 → 發布菜單`。

第一階段可以先用固定的 `MenuDraft` 測試資料接通 UI，不應讓「模型未安裝」阻斷人工選單／前後端串接。日後替換為 Qwen3-VL 時，保留相同 DTO 和 API 回應格式。

### LINE 流程

`LINE Webhook(驗簽) → groupId 找點餐團 → userId 找使用者 → LLM 意圖解析 → 查正式菜單 → 待確認候選訂單 → 後端 OrderService → Store → APP 摘要更新`。

- **嚴禁模型直接更動資料**：Tool Calling 只能請求後端受控的 `create/update/cancel/get` 工具。
- 同一個 LINE 群組 MVP 限制至多一個 OPEN 點餐團。
- 訊息去重與請求冪等性必須在後端執行；僅 In-Memory 去重不能跨重啟保證，真正串接 LINE 多人點餐之前建議先用 SQLite 實作持久化。
- LINE Login 與 Messaging API Channel 應規劃在同一 Provider，並完成合法驗證與身份綁定。
- 群組訊息僅處理 @Bot 或明確指令，避免把閒聊誤認為訂單。

## 7. 程式設計介面（套用至現有語言與框架）

```text
MenuController / OrderController
        ↓
MenuService / OrderService
        ↓
OrderingRepository (interface)
    ├── InMemoryOrderingRepository   ← 第一階段
    ├── SQLiteOrderingRepository     ← 第二階段
    └── SQLOrderingRepository        ← 正式部署
```

儲存介面建議涵蓋：`getRound()`, `listMenuItems()`, `saveMenuDraft()`, `publishMenu()`, `createOrder()`, `getOrder()`, `updateOrder()`, `cancelOrder()`, `getSummary()`, `recordIdempotencyKey()`，以及後續 `bindLineGroup()`。保留既有 Repository/Service 慣例，如已有相當介面則不重複新增。

**In-Memory 明確限制：** 單進程、單 worker；資料存於進程內。若使用開發熱重載／容器重建，資料可能重置。多個 worker/容器不能共用同一份記憶體，並發修改至少需配合適當鎖／版本檢查；本方案只限教學與流程展示，不視為可靠交易儲存。

## 8. 最低驗收標準

- [ ] 不安裝、不啟動 MySQL/PostgreSQL 亦能啟動前後端。
- [ ] 前端以真實後端 API 顯示至少 1 個點餐團和 3 個商品。
- [ ] 兩名不同測試使用者可分別送單，團長彙總正確。
- [ ] 不合法商品、0 或負數數量、關閉團購、非法修改他人訂單均被後端拒絕。
- [ ] 前端偽造金額不影響最終總價。
- [ ] 修改、取消訂單後，摘要重新計算正確。
- [ ] 同一 `idempotency_key` 重試不產生額外訂單（同進程測試）。
- [ ] 前端重新整理後，仍可從**未重新啟動的後端**取得先前訂單。
- [ ] 後端重新啟動後，In-Memory 資料重置：文件清楚說明預期行為。
- [ ] OCR／LLM 離線或失敗時，人工點餐依然可用。
- [ ] 未經使用者批准，沒有對既有 Git 專案進行任何寫入。

## 9. 交給 Codex 的建議首輪指令（先唯讀）

> 請先閱讀既有專案與《AI_點餐系統_無資料庫MVP_Codex補充規格.md》，進行唯讀盤點。我目前沒有資料庫，希望**第一階段優先讓既有前後端使用真實 API 跑完整點餐流程**，並以 In-Memory Repository 暫時儲存資料。若現有專案技術更適合單檔 SQLite，請將其列為替代方案，但不要自行選定或安裝。請先列出：現有技術、可沿用的頁面／路由／服務、最小修改檔案與指令清單、API 契約、風險、測試與回滾方式。**不可新增、修改、刪除任何既有專案檔案，也不得執行有副作用的指令，除非我針對該批具體變更明確同意。請先停下等待授權。**
