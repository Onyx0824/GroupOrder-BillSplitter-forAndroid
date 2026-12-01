# LINE Account Linking、點餐 Tool Calling 與團長彙總草稿設計

日期：2026-10-11
狀態：待使用者書面審閱
範圍：既有 LINE Webhook、APP 點餐閉環之上的第一版 LINE 群組自然語言點餐

## 1. 目標

讓已綁定 LINE 群組中的成員，以「@Bot 我要一杯紅茶」或「/點餐 我要一杯紅茶」提出點餐需求。後端使用本機 Ollama Qwen3-VL 8B 的原生 Tool Calling 辨識正式菜單品項，但模型只能建立待確認候選或查詢本人草稿，不能自行指定身分、價格或直接寫入訂單。

使用者在 LINE 按「確認加入」後，系統才把品項加入該成員的既有 DRAFT 訂單。團長在 APP「我要點餐」頁看到每個菜單品項的草稿總數量與訂購人數，點「查看詳細」可檢視、修改或刪除團員的草稿品項，最後由團長一次送出全部草稿。正式訂單與拆帳仍保留每一位點餐者的歸屬。

成功標準：

- LINE 群組與 APP 點餐團有可撤銷的一對一綁定。
- LINE 帳號透過 Messaging API Account Linking 安全對應既有 GroupMember。
- 未標註 Bot 的群組聊天不送入 LLM，也不保存訊息內容。
- LLM Tool Calling 只能建立候選，不可直接修改資料庫。
- LINE 確認具有到期、身分驗證與冪等保護。
- APP 與 LINE 共用現有 Order、OrderItem、Menu 與 MenuItem。
- 團長可按品項查看訂購者並管理草稿，但一般團員無法看到他人資料。
- 團長整批送出時全部成功或全部回滾，訂單與拆帳仍歸屬原團員。

## 2. 已確認的現況

- 後端使用 FastAPI、SQLAlchemy 2.0、PostgreSQL、Alembic 與 Pydantic v2。
- 前端使用 React、TypeScript、Vite、MUI 與 TanStack Query。
- POST /api/integrations/line/webhook 已存在，會驗證原始 request body 的 LINE HMAC-SHA256 簽章。
- 現有 LINE Webhook 會接受私訊文字，以及群組中的 /點餐 或自我 mention；目前只回傳回聲文字。
- LineMessagingClient 目前只支援 Reply API。
- Menu 與 MenuItem 已存於 PostgreSQL；只有 CONFIRMED 菜單可開始點餐。
- 團員以 X-Member-Token 識別，不需要註冊帳號；團長以 session cookie 登入。
- 每個 Order 屬於一個 GroupMember，OrderItem 保存 menu_item_id、數量、金額快照與 options_note。
- PUT /api/groups/{group_id}/orders/mine 會建立或整份取代本人草稿；POST /mine/submit 由本人將草稿送出。
- GET /api/groups/{group_id}/orders 提供團長訂單看板，已包含每張訂單的 display_name、品項、狀態與金額。
- 「我要點餐」頁目前只呼叫本人菜單與本人訂單 API，不取得其他團員資料。
- 現有 qwen3-vl:8b-instruct 用於菜單影像辨識；Ollama 模型頁標示該模型支援 tools，第一版文字 Tool Calling 共用同一模型。
- 工作樹已有使用者的影像辨識修改；本功能實作不得覆蓋或重寫那些變更。

## 3. 已確認的產品決策

1. 使用 Messaging API Account Linking，不導入 LINE Login。
2. 第一版只支援已綁定的 LINE 群組；Bot 私訊只用於帳號綁定，不接受點餐。
3. 群組訊息必須標註 Bot 或使用 /點餐 指令；普通聊天一律忽略。
4. 第一版只提供新增品項與查詢本人草稿；自然語言修改、刪除與取消不在第一版。
5. LLM 使用 Ollama 原生 Tool Calling。
6. LINE 使用者必須按「確認加入」後才更新草稿。
7. LINE 新增的品項屬於提出訊息的 GroupMember，不屬於團長。
8. 團長看到依菜單品項彙總的共同草稿視圖，而不是另一張共享 Order。
9. 團長可查看、修改及刪除團員的 DRAFT OrderItem。
10. 團長最後整批送出所有非空草稿；正式訂單與拆帳仍按原團員歸屬。
11. 一般團員不會取得其他團員的姓名、數量、備註或金額。
12. VISION_MODEL 與 ORDER_INTENT_MODEL 分開設定，但第一版預設都使用 qwen3-vl:8b-instruct。

## 4. 範圍與非範圍

### 4.1 第一版包含

- 團長建立短效 LINE 群組綁定碼，並在目標 LINE 群組完成綁定。
- 團員從 APP 發起 Account Linking，轉到 Bot 私訊完成官方帳號連結。
- LINE webhook 事件持久化去重與背景處理。
- Ollama Tool Calling Adapter、工具白名單及嚴格參數驗證。
- 新增品項候選、LINE 確認／取消 postback 與五分鐘到期。
- 查詢本人草稿。
- LINE 確認後對現有團員 DRAFT Order 做原子新增或數量合併。
- 團長品項彙總、訂購者明細、修改與刪除 API。
- 團長在「我要點餐」頁的彙總區、詳細抽屜與批次送出操作。
- 團長批次送出全部非空草稿。
- Alembic migration、OpenAPI 與前端型別更新。
- 自動測試及經另外批准後的 LINE 測試群組人工驗收。

### 4.2 第一版不包含

- 不使用 LINE Login、LIFF 或第三方帳號系統。
- 不處理未標註 Bot 的一般群聊。
- 不在 Bot 私訊中接受點餐。
- 不支援自然語言修改品項、刪除品項、取消訂單或代他人點餐。
- 不讓 LLM 直接呼叫 HTTP 訂單 API、存取資料庫或決定價格。
- 不建立第二套菜單、共享訂單或拆帳資料。
- 不使用 WebSocket、SSE 或 Redis。
- 不自動安裝 Ollama、不自動下載模型、不修改 LINE Developers Console。
- 不向正式 LINE 群組發送測試訊息。

## 5. 整體架構

~~~text
LINE Platform
  -> POST /api/integrations/line/webhook
  -> 驗證 raw body 簽章
  -> 以 webhookEventId 寫入 line_webhook_event
  -> 快速回 200

LINE event worker
  -> 取得尚未處理事件
  -> 套用群組綁定、成員綁定與 mention/command 規則
  -> 讀取該團 CONFIRMED 菜單及本人草稿
  -> OllamaOrderIntentAgent 呼叫 qwen3-vl:8b-instruct
  -> 白名單 Tool Dispatcher 驗證 tool call
  -> 建立 pending_order_action
  -> LINE Push API 傳送候選與確認／取消按鈕

使用者 postback
  -> webhook 去重
  -> 驗證候選、來源 LINE user、群組、到期與狀態
  -> 鎖定 GroupMember 與本人有效 Order
  -> 共用訂單應用服務新增或合併 DRAFT OrderItem
  -> pending_order_action 設為 CONFIRMED
  -> LINE 回覆處理結果

APP 團長「我要點餐」
  -> 讀取每個 MenuItem 的 DRAFT 彙總
  -> 查看指定品項的團員明細
  -> 修改／刪除團員 DRAFT OrderItem
  -> 批次將全部非空 DRAFT Order 轉為 CONFIRMED
~~~

LINE 與 HTTP Router 都呼叫共用的後端應用服務，不讓 LLM 對 localhost 發 HTTP，也不模擬瀏覽器按鈕。APP 看到更新是因為它重新查詢同一份 PostgreSQL 訂單資料。

## 6. LINE 群組綁定

### 6.1 建立綁定碼

團長登入 APP 並選定未結案的點餐團後，呼叫：

~~~http
POST /api/groups/{group_id}/line/group-binding
~~~

後端驗證團長權限後產生至少 128 bit 隨機值，對外顯示適合貼到 LINE 的短效綁定碼，資料庫只保存其 SHA-256。綁定碼包含 group_id、建立者 user_id、expires_at、used_at，十分鐘後失效且只能使用一次。

### 6.2 在 LINE 群組完成綁定

團長先將 Bot 加入 LINE 群組，再輸入：

~~~text
/綁定 <一次性綁定碼>
~~~

Webhook 必須同時符合：

- 簽章有效。
- source.type 為 group。
- source.groupId 存在。
- 綁定碼有效、未過期、未使用。
- 目標 APP 團未結案。
- 目標 APP 團尚未綁定其他有效 LINE 群組。
- 該 LINE 群組尚未綁定其他有效 APP 團。

成功後建立或啟用 line_group_binding，將綁定碼標記已使用，並在 LINE 群組回覆團名、店家與截止時間。Bot 收到 leave event 時將對應綁定標為 inactive。重綁必須由 APP 中具有權限的團長先解除或產生新的重綁操作。

## 7. Messaging API Account Linking

### 7.1 APP 發起

已加入團購的成員在 APP 按「綁定我的 LINE」。前端以既有 X-Member-Token 呼叫：

~~~http
POST /api/groups/{group_id}/line/member-link
~~~

後端確認該 member 屬於網址上的 group，建立十分鐘有效、一次性的 line_link_attempt，回傳適合顯示的短效碼與 Bot 私訊 deep link。APP 開啟 Bot 私訊並預填：

~~~text
綁定 <短效碼>
~~~

使用者仍需親自按送出，不能由網頁替他傳訊息。

Account Linking 前，APP 必須引導使用者將 LINE 官方帳號加為好友；未加好友時不進入後續連結流程。

### 7.2 Bot 發出官方 Account Linking URL

私訊 webhook 提供 source.userId。後端驗證短效碼後：

1. 將該 LINE user ID 暫存於 line_link_attempt。
2. 呼叫 POST /v2/bot/user/{userId}/linkToken 取得 LINE 一次性 linkToken。
3. 以 private push message 傳送「確認綁定」URI action。
4. URI 指向本系統的短效 redirect endpoint，只帶不可預測的 attempt token 與 LINE linkToken。
5. Redirect endpoint 產生 128 bit 以上 nonce，資料庫保存 nonce SHA-256，然後導向 LINE accountLink endpoint。

LINE linkToken 為單次使用且有效十分鐘。後端不將 linkToken 寫入一般日誌，也不長期保存。

### 7.3 Account link webhook

LINE 驗證完成後送出 accountLink webhook。後端必須檢查：

- result 為 ok。
- nonce 存在、未過期、未使用。
- source.userId 與最初送出短效碼的 LINE user 相同。
- GroupMember 仍屬於該團。
- 同一個 GroupMember 尚未綁定其他 LINE user。
- 同一個 LINE user 在同一團尚未綁定其他 GroupMember。

成功後建立 line_member_link 並消耗 attempt／nonce。失敗、重放或逾期事件不建立連結。APP 必須提供團員解除自己 LINE 綁定的功能；團長不得任意把某個 LINE user 指派給另一名團員。

## 8. 資料模型

新增模型名稱可依現有命名慣例微調，但責任與唯一性不可改變。

### 8.1 LineGroupBinding

- id
- group_id FK
- line_group_id
- active
- bound_by_user_id FK
- bound_at
- unbound_at

約束：

- 以 active=true 的 PostgreSQL partial unique index 保證一個 active APP group 只能對應一個 LINE group。
- 以 active=true 的 PostgreSQL partial unique index 保證一個 active LINE group 只能對應一個 APP group。
- LINE group ID 是平台識別碼，不是憑證；可為 push message 保存，但不得寫入一般日誌或前端回應。

### 8.2 LineMemberLink

- id
- group_id FK
- group_member_id FK，唯一
- line_user_id
- linked_at
- unlinked_at

約束：

- 同一 LINE user 可參與不同 APP group。
- 以 group_id、line_user_id 建立唯一約束；同一 group 內，同一 LINE user 只能對應一個 GroupMember。
- group_member_id 所屬 group 必須與 group_id 相同，由 service 在寫入交易內驗證。
- 查詢必須先由 LineGroupBinding 確定 group，再以 group 與 line_user_id 找成員。

### 8.3 LineLinkAttempt

- id
- kind：GROUP_BINDING 或 MEMBER_LINK
- token_hash
- group_id
- group_member_id，可空
- created_by_user_id，可空
- expected_line_user_id，可空
- nonce_hash，可空
- expires_at
- used_at
- result

GROUP_BINDING 與 MEMBER_LINK 的欄位驗證由 schema 與 service 保證，過期資料由 worker 定期清理。

### 8.4 LineWebhookEvent

- id
- webhook_event_id，唯一
- event_type
- source_type
- line_group_id，可空
- line_user_id，可空
- reply_token，可空
- message_text，可空
- postback_data，可空
- occurred_at
- is_redelivery
- status：PENDING、PROCESSING、SUCCEEDED、IGNORED、FAILED
- attempt_count
- next_attempt_at
- processing_started_at，可空
- last_error_code，可空
- created_at
- processed_at，可空

只保存背景處理必需欄位。message_text、reply_token 與 postback_data 在進入終態後清空；已完成事件保留 webhookEventId 與非敏感狀態七天供去重和稽核，worker 以批次清理過期資料。未標註 Bot 的群組文字在收件階段直接標記 IGNORED，不保存全文。

### 8.5 PendingOrderAction

- id
- public_token_hash，唯一
- webhook_event_id FK，唯一
- group_id FK
- group_member_id FK
- menu_item_id FK
- quantity
- options_note，可空
- unit_price_snapshot
- status：PENDING、CONFIRMED、CANCELLED、EXPIRED
- expires_at
- confirmed_at，可空
- created_at

候選有效五分鐘。public token 只放在 LINE postback data，資料庫保存雜湊。價格快照只用於顯示；真正確認時重新從正式菜單讀取價格並計算 OrderItem.subtotal_int。

## 9. Webhook 與背景 Worker

### 9.1 收件端

POST /api/integrations/line/webhook 的責任限制為：

1. 讀取 raw body。
2. 使用現有 channel secret 驗證 X-Line-Signature。
3. 安全解析 JSON。
4. 對每個 event 擷取最小必要欄位。
5. 以 webhookEventId 唯一約束插入 inbox。
6. 將普通未觸發群聊標為 IGNORED。
7. commit 後快速回 {"status": "ok"}。

已存在的 webhookEventId 視為成功去重，仍回 HTTP 200。不得在請求執行緒中等待 Ollama。

### 9.2 Worker

新增 line worker，使用同一 Python image 與 PostgreSQL，不引入 Redis。worker 以短間隔輪詢 PENDING 事件，使用 SELECT FOR UPDATE SKIP LOCKED 取得工作，避免多 worker 重複執行。

處理規則：

- 4xx、無綁定、無身分、非支援 intent 等永久結果進入 IGNORED 或 FAILED，不重試。
- Ollama timeout、LINE 5xx、網路失敗等暫時錯誤使用有限次數指數退避。
- LINE Push API 從第一次請求起就帶固定 X-Line-Retry-Key；相同訊息重試沿用同一 UUID，避免逾時後重送兩次。
- 2xx 或同 retry key 的 409 視為已接受。
- 超過重試上限後標記 FAILED，日誌只記 event trace、錯誤碼與次數。

worker 作為 docker-compose 中獨立 service 啟動，command 只執行事件處理，不執行 Web server。app 與 worker 共用 backend image、程式碼、環境變數及 database service。是否重建或啟動容器仍須在實作階段另行取得操作批准。

## 10. 文字 LLM 與 Tool Calling

### 10.1 設定

新增：

~~~dotenv
ORDER_INTENT_MODEL=qwen3-vl:8b-instruct
ORDER_INTENT_TIMEOUT_SECONDS=45
LINE_PUBLIC_BASE_URL=https://example.invalid
~~~

LINE_PUBLIC_BASE_URL 在實際環境必須設為外部可達的 HTTPS 網址；範例值不可用於正式綁定。VISION_MODEL 與 ORDER_INTENT_MODEL 分開，讓日後可只替換文字模型。

### 10.2 模型輸入

模型只取得：

- 使用者觸發指令的文字，移除 @Bot 或 /點餐 前綴後的內容。
- 該 group 的 CONFIRMED MenuItem：id、name、price_int。
- 該 GroupMember 的有效訂單摘要。
- 允許工具的 JSON Schema。
- 固定規則：target 只能是 SELF、不可猜測模糊品項、不可輸出價格作為可信輸入。

不得提供其他團員姓名、其他人的訂單、LINE token、member token、channel secret 或任意群聊歷史。

### 10.3 工具白名單

第一版只有：

~~~text
propose_add_item(menu_item_id: int, quantity: int, options_note: str | null)
get_my_draft()
~~~

propose_add_item 只建立 PendingOrderAction，不修改 Order 或 OrderItem。

get_my_draft 是唯讀工具，回傳目前本人有效訂單的品項、數量、備註、狀態與總金額。其結果經後端轉成 LINE 訊息，不讓模型查詢任意 member_id。

### 10.4 Dispatcher 防線

- 工具名稱必須完全符合白名單。
- 每個 ordering event 最多接受一個最終 mutation tool call。
- menu_item_id 必須屬於綁定 group 的 CONFIRMED 菜單。
- quantity 必須為 1 至 99。
- options_note 經既有 validate_options_note 驗證。
- group_id、group_member_id、價格及總金額由不可被模型覆寫的 server context 注入。
- 未呼叫工具、呼叫多個衝突工具、參數型別錯誤或未知工具均不建立候選。
- 多個菜單名稱可能匹配時要求使用者重新輸入完整名稱，不由模型猜一個。

## 11. LINE 候選與確認

### 11.1 候選訊息

propose_add_item 驗證成功後建立五分鐘候選，透過 group push message 顯示：

~~~text
小明想加入：
紅茶 × 1
備註：微糖、少冰
金額：30 元

[確認加入] [取消]
~~~

LINE 群組中的其他人可能看見訊息與按鈕，但 postback 必須以 source.userId 再次驗證；只有建立候選的已綁定團員能確認或取消。

### 11.2 候選狀態機

~~~text
PENDING -> CONFIRMED
PENDING -> CANCELLED
PENDING -> EXPIRED
~~~

CONFIRMED、CANCELLED、EXPIRED 都是終態。相同 postback 重送時不重複修改訂單，回覆「此操作已處理」或「此操作已失效」。

### 11.3 確認交易

確認時重新驗證：

- candidate status 與 expires_at。
- source LINE user 對應 candidate 的 GroupMember。
- group binding 仍 active。
- group 未結案、未截單。
- Menu 仍 CONFIRMED，MenuItem 仍存在且屬於該 Menu。
- 現行單價與數量規則。

交易先鎖定 GroupMember，再查詢其最新非 CANCELLED Order，避免同時建立兩張有效訂單。

- 沒有有效訂單：建立 DRAFT Order。
- 已有 DRAFT：保留既有品項。
- 已有 CONFIRMED 且尚未截單：依現有改單語意退回 DRAFT，保留既有品項，再新增本次品項。團長頁必須顯示該訂單重新待送出。
- 已是 LOCKED 或 CANCELLED：拒絕。
- 同 menu_item_id 且正規化後 options_note 相同：累加 quantity。
- 同 menu_item_id 但 options_note 不同：第一版拒絕，不新增第二列，也不覆蓋既有備註；引導使用者到 APP 處理。

寫入 subtotal_int 時使用確認當下 MenuItem.price_int 重新計算。OrderItem 寫入成功後，candidate 才轉為 CONFIRMED；任一步驟失敗全部 rollback。

## 12. 共用訂單應用服務

現有 routers/orders.py 含有大量資料庫寫入邏輯。實作時抽出可被 HTTP Router、LINE confirmation 與團長管理 API 共用的應用服務，但保留 order_service.py 的純狀態／計價規則。

應用服務至少提供：

- add_item_to_member_draft(...)
- update_member_draft_item(...)
- delete_member_draft_item(...)
- submit_all_member_drafts(...)
- get_menu_item_draft_summary(...)
- get_menu_item_order_details(...)

這些函式接受已由後端驗證的 Group、GroupMember 或 ID，不接受模型自報 user_id、價格或權限旗標。

### 12.1 團長修改與刪除

團長只能修改屬於該 group、狀態為 DRAFT 且尚未截單的 OrderItem。修改數量和備註時重新計算小計；刪除最後一個品項時，同一交易刪除空的 DRAFT Order，避免看板出現零品項草稿。

### 12.2 團長批次送出

POST /api/groups/{group_id}/orders/drafts/submit：

1. 驗證呼叫者是該團團長。
2. 取得並鎖定該團所有非空 DRAFT Order。
3. 重新檢查菜單、截止與每個品項。
4. 對每張訂單執行 DRAFT -> CONFIRMED。
5. 在同一交易 commit。

沒有草稿時回 409。任一訂單不合法時整批 rollback，回傳不含其他團員敏感資料的可讀錯誤。批次送出不等於提前截單；只要 group 仍開放，後續新增或改單可能重新產生 DRAFT，團長需再次送出。

## 13. HTTP API 契約

精確 Pydantic 欄位名稱在實作計畫固定，語意如下。

### 13.1 LINE 綁定

~~~text
POST   /api/groups/{group_id}/line/group-binding
DELETE /api/groups/{group_id}/line/group-binding
POST   /api/groups/{group_id}/line/member-link
DELETE /api/groups/{group_id}/line/member-link
GET    /api/integrations/line/account-link
POST   /api/integrations/line/webhook
~~~

- group-binding 的 POST／DELETE 只允許團長。
- member-link 的 POST／DELETE 只允許該 GroupMember 本人。
- account-link 是短效 redirect endpoint，不回傳內部 member 或 LINE ID。
- webhook 維持現有 {"status": "ok"} 契約。

### 13.2 團長品項彙總

~~~http
GET /api/groups/{group_id}/orders/item-summary
~~~

一次回傳該菜單所有品項的草稿彙總：

~~~json
{
  "items": [
    {
      "menu_item_id": 12,
      "draft_total_qty": 5,
      "draft_member_count": 3
    }
  ],
  "draft_order_count": 8,
  "draft_item_count": 12,
  "draft_total_int": 860
}
~~~

### 13.3 品項訂購者明細

~~~http
GET /api/groups/{group_id}/orders/items/{menu_item_id}/details
~~~

成功回應：

~~~json
{
  "menu_item_id": 12,
  "name": "紅茶",
  "price_int": 30,
  "draft_total_qty": 5,
  "draft_member_count": 3,
  "entries": [
    {
      "order_item_id": 91,
      "group_member_id": 7,
      "display_name": "小明",
      "qty": 1,
      "options_note": "微糖、少冰",
      "subtotal_int": 30,
      "order_status": "DRAFT",
      "can_modify": true
    }
  ]
}
~~~

只有團長可讀。第一版回傳 active、非 CANCELLED 訂單中的該品項；DRAFT 可修改，CONFIRMED／LOCKED 只讀。

### 13.4 團長管理草稿品項

~~~text
PATCH  /api/groups/{group_id}/orders/items/{order_item_id}
DELETE /api/groups/{group_id}/orders/items/{order_item_id}
POST   /api/groups/{group_id}/orders/drafts/submit
~~~

PATCH body：

~~~json
{
  "qty": 2,
  "options_note": "無糖、少冰"
}
~~~

PATCH 與 DELETE 必須重新確認 order_item 經 Order -> GroupMember 屬於 group_id，不能只以 order_item_id 存在就放行。

## 14. 前端設計

### 14.1 角色與資料取得

一般團員維持現有 getMenu 與 getMyOrder。團長在同一「我要點餐」頁額外取得 item-summary；未具團長權限時前端不呼叫明細 API，後端仍以 require_group_leader 作最終防線。

item-summary 每 15 秒更新一次，並在頁面重新取得焦點、LINE 操作返回 APP、團長修改／刪除／批次送出成功後立即 invalidate。第一版不使用 WebSocket 或 SSE。

### 14.2 品項卡片

團長看到：

~~~text
紅茶                              $30
自己的數量：  - 0 +
備註：________________________

草稿共 5 杯／3 人              [查看詳細]
~~~

- 小區塊位於現有品項卡片底部。
- 無草稿時顯示「尚無團員訂購」。
- 只有團長看到人數、總數量與查看詳細按鈕。
- 一般團員不收到也不渲染其他人的彙總或姓名。

### 14.3 詳細抽屜

手機版使用底部抽屜，桌面版可維持相同窄版內容：

~~~text
紅茶訂購明細

小明
數量：- 1 +
備註：微糖、少冰
小計：30 元                 [儲存] [刪除]
~~~

規則：

- 每列顯示點餐者、數量、備註、小計與訂單狀態。
- 儲存前驗證 1 至 99 與備註長度。
- 刪除前顯示包含點餐者及品項名稱的確認訊息。
- 數量降到零不隱性刪除，必須明確按刪除。
- DRAFT 且未截單才可編輯。
- CONFIRMED、LOCKED、已截單資料仍可查看，但控制項停用並說明原因。
- 主要觸控目標至少 44px，抽屜可用鍵盤關閉並正確管理焦點。

### 14.4 批次送出

團長頁底部增加「確認並送出全部草稿」。按下後顯示：

~~~text
準備送出：
8 位團員
12 個品項
總金額 860 元

[返回檢查] [確認送出]
~~~

成功後更新 item-summary、order-board、store-summary 及相關訂單 query cache。失敗時保留頁面與抽屜編輯狀態，顯示後端可讀錯誤。

## 15. 錯誤與使用者訊息

- 群組未綁定：請團長先到 APP 取得綁定碼。
- LINE 帳號未綁定：請使用者到 APP 按「綁定我的 LINE」。
- source.userId 缺少：不能識別點餐者，不建立候選。
- 找不到品項：提示使用正式菜單名稱。
- 多個可能品項：列出最多數個候選名稱與價格，要求重新輸入完整名稱。
- Ollama timeout／無法連線／無效 tool call：不建立候選，提示改用 APP。
- 菜單未確認：提示團長先完成菜單。
- 已截單／結案：拒絕新增、確認、修改、刪除與批次送出。
- 候選過期：提示重新輸入點餐訊息。
- 非建立者按確認：拒絕且不揭露候選所屬 member。
- 同品項不同備註：提示使用 APP 調整，不自動覆蓋。
- LINE push 永久失敗：event 標為 FAILED，不把未顯示的候選當作已被使用者確認。

所有對外錯誤不包含 channel secret、access token、member token、linkToken、nonce、LINE ID、完整 webhook payload 或模型原始思考內容。

## 16. 安全與隱私

- 延用 exact raw body 的 HMAC-SHA256 簽章驗證。
- webhookEventId 唯一約束提供收件冪等。
- Account Linking code、nonce 與 candidate public token 使用安全隨機值，資料庫只存 SHA-256。
- LINE user ID 與 group ID 僅作 provider identifier，不當作授權憑證；每次操作仍查綁定、角色、group 與訂單歸屬。
- 模型 context 不包含其他團員資料或秘密。
- 普通未觸發聊天不送 LLM、不保存全文。
- 背景處理完成後清除 message text、reply token 與 postback data。
- 一般日誌只記 HMAC／SHA-256 截短 trace、狀態碼、工具名稱、延遲與重試次數。
- 團長明細 API 後端強制 require_group_leader。
- 所有修改在交易內再次檢查截止／結案與資料歸屬，不能依賴前端按鈕是否停用。
- Account Linking 與解除綁定頁面要告知用途及可隨時解除。

## 17. 測試策略

### 17.1 純 service 測試

- 綁定碼與 nonce 的建立、雜湊、到期、單次使用與錯誤 kind。
- LINE 事件觸發規則：mention、/點餐、普通聊天、私訊點餐拒絕。
- Tool schema、白名單、型別、quantity、menu ownership 與未知工具拒絕。
- 相同品項／相同備註累加。
- 不同備註拒絕。
- candidate 狀態機與五分鐘到期。
- item summary、details、價格與人數彙總。
- 團長修改、刪除最後品項並移除空草稿。
- 批次送出全部成功與任一錯誤全部 rollback。

### 17.2 Router 與資料庫測試

- group binding 與 member link 的完整權限矩陣。
- accountLink success、failed、nonce 錯誤、LINE user 不一致與重放。
- webhook 簽章、空 events、malformed payload、重送與 transient payload 清除。
- 一般群聊不寫 message_text、不呼叫模型。
- 未綁定 group、未綁定 member、缺少 source.userId。
- candidate confirm／cancel／expire／非本人 postback。
- 截止、結案、菜單狀態與跨團 menu_item／order_item 攻擊。
- 同團同 LINE user 重複連結與一個 member 綁兩個 LINE user。
- 同時確認兩個 candidate 不建立兩張有效 Order。
- 團長 API 一般團員不可讀、不可改。
- batch submit 不會改到其他 group。

### 17.3 Integration Adapter 測試

使用 httpx.MockTransport 測試：

- issue link token endpoint、Authorization 與錯誤消毒。
- push message recipient、postback payload、X-Line-Retry-Key。
- LINE 2xx、409 accepted retry、429、5xx 與 network timeout。
- Ollama /api/chat 的 model、messages、tools、stream:false 與 timeout。
- 單一合法 tool call、無 tool call、多個衝突 tool、未知 tool、無效 arguments。

### 17.4 Worker 測試

- FOR UPDATE SKIP LOCKED 不重複取得事件。
- 成功、忽略、永久失敗、暫時失敗與退避。
- worker 重啟後可繼續 PENDING／到期 PROCESSING 事件。
- 重試使用相同 LINE retry key 與相同 message body。
- 終態清除敏感暫存欄位。
- 七天去重資料清理不刪除仍待處理事件。

### 17.5 前端測試

- 團員看不到彙總、查看詳細與批次送出。
- 團長看到每張品項卡片的總杯數、人數與查看詳細。
- 無草稿、loading、error、closed 與 settled 狀態。
- 詳細抽屜顯示姓名、數量、備註、小計、狀態。
- 團長修改、儲存、刪除確認與 cache invalidation。
- 已送出／已鎖定項目只讀。
- 批次送出摘要、返回檢查、成功與失敗。
- 375px 寬度、鍵盤操作、焦點與 role=status／role=alert。

### 17.6 完整驗收

~~~text
團長綁定 LINE 群組
-> 小明從 APP 發起並完成 Account Linking
-> 小明輸入「@Bot 我要一杯紅茶」
-> Bot 顯示紅茶候選與確認／取消
-> 小明確認
-> APP 紅茶卡片在更新週期內顯示「1 杯／1 人」
-> 團長查看詳細並看到小明、數量與備註
-> 團長修改或刪除，再由小明重新加入
-> 團長確認並批次送出全部草稿
-> 小明的 Order 成為 CONFIRMED
-> 訂單看板、店家總表與拆帳仍將金額歸於小明
~~~

## 18. 預計檔案變更

以下是規格層級的檔案邊界；實作計畫會在讀取最新工作樹後固定精確檔名與任務順序。

新增：

- backend/app/models/line.py
- backend/app/schemas/line.py
- backend/app/integrations/ollama_order_intent.py
- backend/app/services/line_binding_service.py
- backend/app/services/line_order_service.py
- backend/app/workers/__init__.py
- backend/app/workers/line_events.py
- backend/tests/test_line_binding_service.py
- backend/tests/test_line_order_service.py
- backend/tests/test_ollama_order_intent.py
- backend/tests/test_line_event_worker.py
- backend/migrations/versions/（新增一份 add_line_ordering_tables Alembic revision）
- frontend/src/components/OrderItemDetailsDrawer.tsx
- frontend/src/components/OrderItemDetailsDrawer.test.tsx
- frontend/src/pages/OrderEntry.leader-details.test.tsx

修改：

- backend/app/config.py
- backend/app/models/__init__.py
- backend/app/integrations/line_messaging.py
- backend/app/services/line_webhook_service.py
- backend/app/services/order_service.py
- backend/app/routers/line_webhook.py
- backend/app/routers/orders.py
- backend/app/schemas/order.py
- backend/tests/test_config.py
- backend/tests/test_line_webhook_service.py
- backend/tests/test_routers_line_webhook.py
- backend/tests/test_routers_orders.py
- backend/tests/factories.py
- .env.example
- docker-compose.yml
- frontend/src/api/orders.ts
- frontend/src/pages/OrderEntry.tsx
- frontend/src/pages/OrderEntry.notes.test.tsx
- frontend/src/style.css
- frontend/openapi.json（工具產生）
- frontend/src/api/schema.d.ts（工具產生）
- README.md

是否拆分過長檔案由實作計畫依最新程式碼決定；不得順便重構與本功能無關的模組。

## 19. 設定、部署與資料遷移

新增環境名稱，不提交真實值：

~~~dotenv
ORDER_INTENT_MODEL=qwen3-vl:8b-instruct
ORDER_INTENT_TIMEOUT_SECONDS=45
LINE_PUBLIC_BASE_URL=
LINE_WORKER_POLL_SECONDS=1
LINE_EVENT_RETENTION_DAYS=7
~~~

沿用：

~~~dotenv
OLLAMA_BASE_URL=
LINE_CHANNEL_SECRET=
LINE_CHANNEL_ACCESS_TOKEN=
~~~

Alembic migration 只新增 LINE 綁定、inbox 與 candidate 相關表／索引，不改寫既有 GroupMember、Order、OrderItem、Menu 或 MenuItem 資料。升級前後必須以 alembic current／heads 檢查單一 revision head；不得覆蓋其他尚未合併 migration。

Docker Compose 新增 line_worker service，但不自動執行資料清除或模型下載。app 與 worker 都必須能在未設定 LINE／Ollama 時啟動；相關功能回傳可讀的未設定狀態，既有人工 APP 點餐不得受影響。

## 20. 風險與降級

- Qwen3-VL 8B 的文字 Tool Calling 可能延遲或準確率不足；以 ORDER_INTENT_MODEL 可替換，且所有輸出仍由 dispatcher 驗證。
- 背景 worker 或 Ollama 停止時，事件留在 PostgreSQL inbox，恢復後可續跑；人工 APP 點餐維持可用。
- LINE push message 會消耗官方帳號訊息額度；只對觸發訊息、綁定結果與確認結果送訊息，不對普通聊天回覆。
- group push 的候選會被群組成員看到；內容只包含顯示名稱、品項、數量、備註與金額，不包含內部 ID 或 token。
- 同品項不同備註第一版拒絕自動新增，功能較保守但避免現有 APP 以 menu_item_id 索引時覆蓋資料。
- 團長可修改其他人的草稿是明確授權能力；第一版以結構化安全日誌記錄內部 actor user ID、group ID、order item ID、動作與時間，不記姓名、備註或 LINE ID。
- batch submit 不會關閉點餐團；後續新增會重新產生草稿，團長頁必須持續顯示待送出數量。

降級順序：

1. Ollama 不可用時停用 LINE 自然語言點餐，保留 Account Linking、群組綁定與人工 APP。
2. worker 不可用時 webhook 仍能驗簽、去重並快速回 200，待 worker 恢復後續跑。
3. LINE 不可用時 APP 菜單、本人草稿、團長明細與批次送出仍可運作。
4. 回滾程式時先停止 line_worker，再回滾 app；新增資料表先保留，確認沒有待處理事件後才另行批准 downgrade，避免遺失未處理候選。

## 21. 官方參考

- LINE User Account Linking：https://developers.line.biz/en/docs/messaging-api/linking-accounts/
- LINE webhook 與重送：https://developers.line.biz/en/docs/messaging-api/receiving-messages/
- LINE group chats：https://developers.line.biz/en/docs/messaging-api/group-chats/
- LINE retry key：https://developers.line.biz/en/docs/messaging-api/retrying-api-request
- Ollama Tool Calling：https://docs.ollama.com/capabilities/tool-calling
- Qwen3-VL 8B：https://ollama.com/library/qwen3-vl:8b-instruct
