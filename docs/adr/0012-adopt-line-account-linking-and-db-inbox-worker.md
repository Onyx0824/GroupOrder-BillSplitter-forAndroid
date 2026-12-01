# ADR-0012：採用 LINE Account Linking 與資料庫 Inbox Worker

**狀態**：接受
**日期**：2026-10-11

## 背景

系統既有的團員身分由點餐團邀請連結及 `X-Member-Token` 建立，團員不需要註冊帳號；訂單、菜單、截單與拆帳的權威資料都在 PostgreSQL。新功能要讓 LINE 群組成員以 `@Bot` 或 `/點餐` 提出自然語言點餐，同時必須維持下列邊界：

- LINE 使用者必須可撤銷地連結到既有 GroupMember，不能建立第二套會員或訂單模型。
- Webhook 必須快速驗簽、去重並回應，不可被 Ollama 延遲或 LINE 重送拖住。
- 模型不能自行決定身分、價格或直接寫入訂單；使用者確認後才可修改草稿。
- 一般團員不得取得其他團員的姓名、數量、備註或金額。
- 系統可以只用既有 PostgreSQL 與定期查詢完成第一版，不增加新的常駐基礎設施。

## 決策

1. 使用 LINE Messaging API Account Linking，把 LINE user 連結到既有 GroupMember；不導入 LINE Login。群組與成員綁定都使用短效、單次、只保存 SHA-256 的公開 token，並提供 APP 解除功能。LINE `linkToken` 只暫存在伺服器端，不放入本站 callback URL；API access log 關閉，反向代理必須省略 callback query string。
2. Webhook 只做簽章驗證、事件正規化、去重與最小化持久化，之後立即回應。只有已綁定的 LINE 群組能進入自然語言點餐流程；私訊只處理帳號綁定。
3. 使用 PostgreSQL inbox (`line_webhook_event`) 與獨立 `line_worker`。Worker 以 `FOR UPDATE SKIP LOCKED` claim、有限次重試、stale recovery 與從 `processed_at` 起算的七天終態保留完成可靠處理。`line_worker` 不執行 Alembic migration；部署時由 `app` 或獨立 migration job 先升級 schema，worker 等 schema-ready healthcheck 並對暫時性 DB 失敗做有上限的退避。
4. Ollama 僅回傳白名單 tool call。後端重新驗證群組、成員、正式菜單、數量與到期時間，只建立待確認候選；LINE postback 確認後才在交易中更新原 GroupMember 的 DRAFT Order。
5. APP 團長頁每 15 秒及視窗重新取得焦點時讀取品項草稿彙總。姓名與備註只在團長主動開啟的品項明細 drawer 中載入；一般團員不呼叫 leader endpoints。

## 結果

### 正面影響

- 沿用既有身分、菜單、Order、OrderItem 與拆帳歸屬，LINE 只是一個輸入通道。
- Webhook 延遲與 Ollama/LINE 暫時失敗解耦，事件能在程序重啟後續跑。
- PostgreSQL unique constraints、row locks 與 inbox 狀態機提供去重、冪等和交易一致性。
- 模型輸出不具權限，所有 mutation 都經過後端 authorization、狀態與 ownership 驗證。
- 不需要 Redis、WebSocket 或 SSE，部署與本機開發維持單純。

### 代價與風險

- APP 彙總最多約有 15 秒延遲；使用者返回 APP、修改、刪除與批次送出後會立即 invalidate。
- Worker 是必要的獨立程序，營運必須監控 failed/stale events 與重試狀態。
- LINE push/reply 可能發生「平台已接受但 client timeout」，因此重試必須重用穩定 body 與 retry key。
- 終態事件只保留非敏感去重資訊七天；問題調查不能依賴長期保存原始聊天內容。

## 被拒絕的方案

### LINE Login

既有團員不需要帳號，導入 LINE Login 會建立第二套登入/session 與 account merge 問題。Messaging API Account Linking 能把平台身分安全地連到既有 GroupMember，範圍較小。

### 在 Webhook 內同步呼叫 Ollama

模型推論可能超時或暫時不可用，同步處理會拖慢 webhook 回應並放大 LINE 重送。Inbox worker 可以快速回 200、可靠重試並恢復 stale work。

### 讓 LLM 直接呼叫 HTTP mutation API

模型不可成為身分或授權來源，也不可猜測價格與 member ID。白名單 tool call 只產生候選，由 deterministic application service 驗證並等待使用者 postback 確認。

### Redis queue

第一版事件量不需要另一套 durable infrastructure。PostgreSQL 已是必要依賴，能同時提供 unique dedupe、transaction、row locking 與稽核狀態；若未來吞吐量超出資料庫 worker 能力再重新評估。

### WebSocket 或 SSE

團長頁只需要最終一致的草稿彙總。15 秒 polling、window focus refetch 與 mutation 後 invalidation 已符合需求，避免增加連線管理與部署複雜度。

### 在每個菜單品項直接顯示團員姓名

名稱、備註與個別金額屬於 leader-only 細節。品項卡片只顯示總數量與人數，團長主動開啟 drawer 才讀取明細；一般團員完全不取得這些資料。

## 後續檢查

- 監控 inbox 的 `FAILED`、重試次數與 stale recovery 數量。
- 定期確認終態事件的 message/reply/postback/link token 已清空，candidate 對外 token 僅保存雜湊。
- 若 polling 或 DB claim 成為明確瓶頸，再以量測結果提出新的 ADR。
