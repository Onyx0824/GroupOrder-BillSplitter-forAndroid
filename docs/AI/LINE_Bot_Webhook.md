---
title: "LINE Bot Webhook 與既有點餐系統整合規格書"
subtitle: "FastAPI · Docker Compose · ngrok · LINE Messaging API · Codex 分階段開發"
author: "點餐系統開發專案"
date: "2026-10-10"
lang: zh-TW
---

# LINE Bot Webhook 與既有點餐系統整合規格書

**文件版本：** v1.0（待 Codex 唯讀盤點後確認）  
**專案：** grouporder-billsplitter（依目前 Docker 容器名稱暫稱，實際 Repository 名稱待確認）  
**適用對象：** 專案負責人、Codex、自行開發／測試人員  
**開發環境：** Windows + VS Code + Docker Compose + FastAPI + ngrok  
**文件目的：** 在**不破壞既有點餐系統**的前提下，新增 LINE Webhook 接收與測試回覆能力，並建立明確的開發授權、測試及回滾流程。

> **最高優先級：修改授權與專案保護**  
> Codex **第一次執行只能唯讀盤點**。未經使用者針對**具體檔案、改動內容、執行指令**明確同意，不得新增、修改、刪除專案檔案，不得安裝套件、修改環境變數、執行資料庫遷移、重新建置或重啟 Docker，也不得提交 Git。若計畫超出已批准範圍，必須停止並再次請求同意。**本文件不構成自動授權**。

## 1. 執行摘要與目前確認狀態

### 1.1 已確認事項

| 項目 | 已知狀態 | 判定 |
|:--|:--|:--|
| Docker 後端容器 | 截圖顯示 `grouporder-billsplitter-app-1`，執行中 | 已確認容器啟動 |
| Docker Port 映射 | `0.0.0.0:8000->8000/tcp` | Windows 可透過 `localhost:8000` 存取 |
| FastAPI 文件 | 由 ngrok 存取 `GET /docs` 回應 HTTP 200 | 已確認 Web 文件可公開存取 |
| OpenAPI | `GET /openapi.json` 回應 HTTP 200 | 已確認可取得 API 規格 |
| 首頁 | `GET /` 回應 HTTP 404 | 非異常；不代表後端故障 |
| ngrok | Session online；已轉送至 `http://localhost:8000` | 已確認公開轉送有效 |
| LINE 官方帳號 | 使用者已建立 Bot | 已確認 |
| Webhook API | 尚無 `POST /api/integrations/line/webhook` | 本階段待實作 |
| 原有路由／儲存／依賴 | 尚未直接檢視 Repository | **未知，必須先盤點** |

### 1.2 網址與環境變數

- **本機後端範例：** `http://localhost:8000`
- **目前 ngrok 公開網址（觀測值，非永久設定）：** `https://cb2b-1-160-183-30.ngrok-free.app`
- **預定 Webhook 相對路由：** `POST /api/integrations/line/webhook`
- **預定 LINE Webhook URL：** `https://<目前-ngrok-host>/api/integrations/line/webhook`
- **LINE_CHANNEL_SECRET：** LINE Channel Secret，保存在後端安全環境變數。
- **LINE_CHANNEL_ACCESS_TOKEN：** LINE Channel Access Token，保存在後端安全環境變數。

**說明：** ngrok 網址可能隨設定／重新啟動而變動；不能把目前網址硬編碼進程式碼。Webhook 路由亦屬建議方案，須經專案盤點確認與負責人批准。

## 2. 專案目標、範圍與非目標

### 2.1 本階段必做（MVP）

1. 既有 FastAPI 新增受 LINE 呼叫的 HTTPS Webhook 接口（HTTPS 由 ngrok 終止）。
2. 使用**收到的原始 Request Body** 與 `X-Line-Signature` 驗證 LINE 來源。
3. 支援 LINE 以 `events: []` 驗證 Webhook URL，回覆 HTTP 200。
4. 接收私訊文字訊息；在群組中**只回應** `/點餐` 指令或真的 `@` 到 Bot 的訊息。
5. 解析 `source.type`、`userId`、`groupId`、`message.text`、`replyToken`、`webhookEventId`（若有）。
6. 經 LINE Reply API 回覆測試確認訊息；**不得變更任何點餐訂單**。
7. 添加錯誤處理、基本測試與可追溯的部署／回滾指引。
8. 對原有訂單、菜單、前端、資料持久層維持向後相容。

### 2.2 本階段明確不做

- 不串接 LLM、Qwen3-VL 或其他影像辨識模型。
- 不執行 `createOrder`、`updateOrder`、`cancelOrder` 或修改訂單資料。
- 不新增 MySQL、PostgreSQL、SQLite 或更動現有資料結構。
- 不實作 LINE Login 身分綁定、群組／點餐團綁定、付款流程。
- 不改造前端畫面、現有核心 API、登入機制與部署架構（除非另案獲批）。
- 不擅自調整 ngrok 的對外服務範圍、關閉 Swagger、設定 WAF 或切換網域（可提出建議）。

### 2.3 非功能要求

| 面向 | 要求 |
|:--|:--|
| 安全性 | 嚴格驗證簽章；Secret／Token 不得進入 Git、程式碼、截圖或日誌 |
| 相容性 | 不改變原有端點的 Request／Response 行為 |
| 可測試性 | 有自動化單元／整合測試與 LINE 真實群組手動驗證 |
| 穩定性 | 僅回覆允許的事件；Webhook 回應處理需簡短，避免外部 API 延遲 |
| 可維護性 | LINE 邏輯與訂單業務邏輯分層，不把全部處理塞入主程式 |
| 隱私 | 不長期記錄完整使用者訊息、Access Token 或明文 LINE User ID |

## 3. 系統架構與資料流

```mermaid
flowchart TD
    A[LINE 私訊或群組] -->|Webhook HTTPS POST| B[ngrok 公開網址]
    B -->|localhost:8000| C[既有 Docker FastAPI]
    C --> D{驗證 X-Line-Signature}
    D -->|失敗| X[400 拒絕處理]
    D -->|成功| E{事件與觸發條件}
    E -->|空 events| Y[HTTP 200]
    E -->|非文字或群組未觸發| Y
    E -->|有效文字| F[LINE Webhook Service]
    F -->|Reply Token| G[LINE Reply API]
    G --> H[LINE 顯示測試回覆]
    F --> Y
```

**本階段資料流不會接觸原有訂單儲存層。** 後續若導入 LLM，必須再經審批，才可讓解析結果呼叫現有訂單 Service；不可讓 LLM 直接存取資料庫。

### 3.1 建議模組責任（非強制目錄）

| 模組 | 責任 | 實際位置 |
|:--|:--|:--|
| FastAPI Router | 定義 `POST /api/integrations/line/webhook` | 由 Codex 盤點後提案 |
| LINE Signature Validator | 對 raw bytes 做 HMAC-SHA256 比對 | 可使用已存在的 SDK／工具 |
| LINE Event Filter | 篩選文字、群組觸發、replyToken | 新增或共用既有服務 |
| LINE Reply Client | 呼叫 `POST https://api.line.me/v2/bot/message/reply` | 封裝於服務層 |
| Configuration | 安全取得 LINE Channel Secret／Token | 須依既有設定慣例 |
| Tests | 模擬事件、簽章、錯誤、回覆 | 使用既有測試框架 |

## 4. Codex 兩階段工作流程與授權門檻

### 4.1 Phase 0 — 唯讀專案盤點（**不得實作**）

Codex 只可讀取檔案、查看專案樹、路由定義、Docker Compose、Dockerfile、依賴及既有測試。不得安裝套件、執行可能改變狀態的測試、重啟服務、修改配置、寫檔、提交或推送 Git。

**Codex 應提交的盤點報告：**

1. 實際 Repository 根目錄與 Git 分支／工作樹狀態（只讀）。
2. FastAPI App 入口、Router 註冊位置、API prefix、現有 LINE 相關代碼。
3. `docker compose ps` 與 Port 暴露方式；容器是否有 source code bind mount。
4. 依賴管理（requirements／Poetry／uv 等）、測試框架、環境變數如何載入。
5. 需要新增／修改的**精確檔案路徑**及每一項更動原因。
6. 是否需要新增第三方 SDK；優先使用專案既有套件。
7. 執行與部署指令（區分需 rebuild 與只需 restart 的情況）。
8. 對現有功能可能造成的影響與回滾操作。
9. 驗收測試清單與驗收指標。
10. 尚需使用者提供的資訊（只要名稱或狀態，不要求傳送 Secret 原文）。

**Phase 0 通過條件：** Codex 已回傳具體可審核的計畫；使用者尚未授權修改前不得進入下一階段。

### 4.2 變更授權表（Codex 必須先填寫）

| 項目 | 必須列出 |
|:--|:--|
| 變更檔案 | 新增／修改／刪除的完整相對路徑 |
| 更動摘要 | 具體功能與原有程式之關係 |
| 修改必要性 | 為何不能完全獨立新增模組 |
| 相容性影響 | 是否影響既有 API、Docker、資料或使用者流程 |
| 執行命令 | 安裝、測試、build、restart、migration 等命令及副作用 |
| 驗證步驟 | 自動化測試與人工操作 |
| 回滾方式 | 如何只撤回此階段變更 |
| 核准紀錄 | 使用者明確批准的項目與範圍 |

**需要重新核准的情況：** 發現額外檔案需更動；新增依賴；更動 Docker Compose／Dockerfile；要接觸訂單 API、資料庫、前端、正式環境；需修改外部 LINE／ngrok 設定；有任何超出已核准清單的新操作。

### 4.3 Phase 1 — Webhook 最小功能實作（**需取得明確批准**）

僅能實作核准範圍：新增 LINE Webhook Router、簽章驗證、事件篩選、LINE Reply Client、必要環境變數讀取與測試。不能把「已審閱計畫」視為同意所有修改；以**使用者實際核准的檔案和命令**為準。

**Phase 1 完工報告：** 提供 diff 摘要、變更清單、單元測試結果、LINE Verify 結果、群組回覆結果、部署／回滾步驟及未完成風險。任何未通過項目標記為待處理，不得宣稱全部完成。

## 5. Webhook API 契約

### 5.1 Endpoint

| 欄位 | 值 |
|:--|:--|
| Method | `POST` |
| Path（建議） | `/api/integrations/line/webhook` |
| Content-Type | `application/json` |
| 必要 Header | `X-Line-Signature` |
| 驗證成功且已受理 | HTTP `200` |
| 缺簽章／簽章錯誤 | HTTP `400`（依既有例外慣例可調整，須清楚記錄） |
| 未預期伺服器錯誤 | 遵循原專案 5xx 處理方式，不回傳敏感資訊 |

**安全規則：** 必須在 JSON parse 前，先以 `await request.body()` 原始 bytes 做 HMAC-SHA256 驗證，透過 constant-time comparison 比對簽章。不要透過來源 IP 白名單取代簽章驗證。

### 5.2 LINE Verify（空事件）

```json
{
  "destination": "U_EXAMPLE_BOT",
  "events": []
}
```

簽章有效時，回應 HTTP `200`；**不得**假設 events 一定有元素，更不得因 `events: []` 而回覆 LINE 文字訊息。

### 5.3 訊息事件範例（匿名示意，不可當真實憑證）

```json
{
  "destination": "U_EXAMPLE_BOT",
  "events": [{
    "type": "message",
    "webhookEventId": "01EXAMPLE_EVENT",
    "replyToken": "EXAMPLE_REPLY_TOKEN",
    "source": {
      "type": "group",
      "groupId": "C_EXAMPLE_GROUP",
      "userId": "U_EXAMPLE_USER"
    },
    "message": {
      "type": "text",
      "text": "/點餐 我要兩個雞腿便當"
    }
  }]
}
```

實際生產環境的識別碼與事件屬性請以 LINE 當次 Webhook 為準；部分事件可能沒有 `userId` 或 `replyToken`，不得無條件直接取值。

### 5.4 事件處理規則

| 情境 | 行為 |
|:--|:--|
| 空 `events` | 回 HTTP 200，不傳訊息 |
| 私訊文字 | 回覆 `點餐系統已收到：{測試文字}` |
| 群組文字以 `/點餐` 起頭 | 回覆測試確認 |
| 群組文字含 `mention.mentionees[].isSelf == true` | 回覆測試確認 |
| 群組一般聊天、未 @ Bot | 忽略，不回覆 |
| 非 `message` 類事件或非文字內容 | 本階段忽略，不拋例外 |
| 無有效 `replyToken` | 不呼叫 Reply API；可記錄去識別化狀態 |
| 簽章不符 | 拒絕請求；不可解析／執行事件 |
| LINE Reply API 失敗 | 記錄代碼、分類告警，不泄漏 token／訊息內容 |
| LINE 事件重送 | 不得在後續擴充中重複建立訂單；本階段需提出去重策略 |

正式群組通知會被全部群組成員看到，所以測試回覆請勿包含使用者敏感資訊；限制回覆長度並妥善處理特殊字元。

### 5.5 回覆契約

透過：`POST https://api.line.me/v2/bot/message/reply`

```json
{
  "replyToken": "EXAMPLE_REPLY_TOKEN",
  "messages": [
    {
      "type": "text",
      "text": "點餐系統已收到：/點餐 我要兩個雞腿便當"
    }
  ]
}
```

LINE `replyToken` 僅可使用一次，且通常需在收到 Webhook 後一分鐘內使用；應避免把耗時 LLM 處理塞入此階段的同步回覆流程。此階段不需要呼叫任何點餐 API。

## 6. 設定、部署與管理員操作

### 6.1 本機 Docker／FastAPI 核對

在 VS Code 終端機，於包含 Compose 檔案的目錄執行：

```powershell
docker compose ps
```

確認後端 host port 為 8000，再以**原專案既有路由**測試：

```powershell
curl.exe -i http://localhost:8000/docs
```

若 `GET /docs` 回 HTTP 200，表示 Swagger 可存取；`GET /` 回 404 並不必然代表故障。

### 6.2 公開後端（開發測試）

```powershell
ngrok http 8000
```

看到 Session `online` 及 `Forwarding https://... -> http://localhost:8000` 後，以：

```text
https://<ngrok-host>/docs
```

確認能從公開網址進入。**勿把 ngrok 位址視為永久網址；不要把 Token 直接貼進對話。** 由於 ngrok 會對外暴露該 Port 上的其他 API，請先確認這是測試環境；測試結束應停止公開服務，正式環境應採最小暴露與存取控制。

### 6.3 LINE Developers 設定

1. 打開 `https://developers.line.biz/console/`，選擇已建立的 Messaging API Channel。
2. 至 Basic settings 確認 Channel Secret；至 Messaging API 取得 Channel Access Token；憑證僅存放受保護的後端設定。
3. 確保現有後端已經**部署可用**的 Webhook Endpoint，再填：`https://<ngrok-host>/api/integrations/line/webhook`。
4. 點選 **Verify**；應回報 Success。
5. 啟用 **Use webhook**。
6. 在 LINE Official Account Manager 關閉衝突的預設自動回應；是否關閉歡迎訊息可依需求決定。
7. 欲測試群組訊息時，在 Messaging API 設定中開啟 **Allow bot to join group chats**，並由成員邀請 Bot 加入測試群組。

**重點：** `Verify` 成功只代表 LINE 可以呼叫 Webhook URL；仍須用私訊／群組訊息驗證 Reply API 的實際回覆。

### 6.4 環境變數與容器注意事項

```dotenv
LINE_CHANNEL_SECRET=<只放在本機或安全的部署環境>
LINE_CHANNEL_ACCESS_TOKEN=<只放在本機或安全的部署環境>
```

- 優先依照現有專案的 Config／Secrets 模式整合，不要求無故覆蓋 `.env`。
- 更新環境變數可能需要重建／重啟容器；Codex 必須先說明專案實際 Compose 設定並取得批准。
- 不得將 `.env`、Token、Secret 加入 Git。必要時檢查 `.gitignore`，但**修改 `.gitignore` 也需要使用者批准**。
- 不得要求使用者直接將 Secret 內容貼到 Codex 對話或終端輸出。

## 7. 測試計畫與驗收標準

### 7.1 自動化測試案例

| 編號 | 測試案例 | 預期結果 |
|:--|:--|:--|
| T01 | LINE Verify：合法簽章、`events: []` | HTTP 200，無 Reply API 呼叫 |
| T02 | 無 `X-Line-Signature` | 拒絕請求 |
| T03 | 錯誤簽章 | 拒絕請求，無任何業務操作 |
| T04 | 驗證前變更 raw body | 應無法通過簽章驗證 |
| T05 | 私訊普通文字 | 呼叫 Reply API 一次 |
| T06 | 群組 `/點餐 ...` | 呼叫 Reply API 一次 |
| T07 | 群組 @Bot（`isSelf: true`） | 呼叫 Reply API 一次 |
| T08 | 群組一般聊天、未 @ | 不回覆 |
| T09 | 非文字訊息（圖片／貼圖） | 安全忽略，回 HTTP 200 |
| T10 | 無 `replyToken` | 不呼叫 Reply API |
| T11 | LINE Reply API 401／429／5xx | 錯誤可觀測，不洩漏金鑰 |
| T12 | 同批多個事件 | 各事件獨立判斷，不漏處理 |
| T13 | 事件重送 | 明確記錄當前去重能力及後續方案 |
| T14 | 原有點餐 API 回歸測試 | 原有行為不變 |
| T15 | 未配置必要環境變數 | 明確報錯，不印出 Secrets |

### 7.2 手動端到端驗收

- [ ] `docker compose ps` 確認後端仍為 Up。
- [ ] `GET /docs`、`GET /openapi.json` 均能正常回應。
- [ ] ngrok Session online，且公開 `/docs` 可以到達後端。
- [ ] LINE Developers Verify Success。
- [ ] LINE 私訊 `測試`，Bot 回覆 `點餐系統已收到：測試`。
- [ ] LINE 群組一般聊天不造成 Bot 洗版。
- [ ] LINE 群組 `/點餐 我要一份雞腿便當` 或 @Bot 時能收到測試回覆。
- [ ] 簽章錯誤時無法觸發任何回覆。
- [ ] 原有 APP 點餐、菜單與既有 API 功能不受影響。
- [ ] 測試完成後可安全停用 ngrok；回滾方案已文件化。

**驗收定義：** 全部必要案例通過，且使用者確認變更範圍符合核准內容，才可標記為 Phase 1 完成。

## 8. 常見錯誤與故障排除

| 現象 | 可能原因 | 建議先查 |
|:--|:--|:--|
| ngrok `offline` | ngrok 未啟動／網路異常 | `ngrok http 8000` 執行畫面 |
| `502` | ngrok 連不到後端 | Docker Up、Port 映射、本機 API |
| `404`（Webhook URL） | 後端尚無該路由／URL path 錯誤 | Swagger Router、API prefix |
| `405` | Router 只接受其他 HTTP 方法 | `POST` 定義 |
| `400` 簽章錯誤 | Secret 不符或 raw body 被變更 | 簽章驗證與環境變數 |
| Verify Success，但 Bot 不回覆 | Use webhook 關閉／Token 無效／事件被過濾／Reply API 失敗 | LINE Console、後端日誌、回覆結果 |
| 群組訊息全部都回覆 | 事件過濾未實作 | `/點餐` 與 `isSelf` 判斷 |
| Bot 重複回覆 | 預設自動回應未關閉／事件重送 | 官方帳號回應設定、去重策略 |
| `GET /` 為 404 | 根路由不存在 | 先用 `/docs` 或健康檢查判斷 |

## 9. 安全、隱私、擴充與回滾

### 9.1 安全要求

- `X-Line-Signature` 不可省略；依官方文件以 HMAC-SHA256 驗證 raw body。
- 不對外提供可修改點餐資料的未授權測試 API。
- ngrok 開發隧道可能公開 `/docs`、原有 API 與其他服務；不得在含真實敏感資料的正式系統上隨意開啟。
- 記錄錯誤時優先採事件類型、時間、HTTP 狀態、去識別化追蹤 ID，勿輸出完整 Token、Secret、User ID、訂單內容。
- 未來 LINE 訂單事件需使用 `webhookEventId` 或相等事件識別進行冪等處理；單純 in-memory 去重不適合多副本正式系統。
- 正式環境應評估監控、重送機制、限流、金鑰輪換、群組綁定授權及帳號身份對應。

### 9.2 回滾原則

Codex 在實作前須提供可逆變更方案。若驗收失敗，應依已核准方式撤回 LINE Router 註冊、相關新檔與配置，恢復原有服務並執行回歸測試。**不可直接 `git reset --hard`、`git clean -fd` 或清除資料／容器，除非使用者額外明確批准且已盤點影響。**

### 9.3 下一階段（獨立立案，不含此次核准）

| 階段 | 功能 | 前置條件 |
|:--|:--|:--|
| Phase 2 | LLM 將文字解析成品項、數量、意圖的結構化資料 | Phase 1 Webhook 與 Reply API 驗收完成 |
| Phase 3 | LLM Tool Calling 呼叫原有訂單服務 | 已建立菜單對照、確認／改單規則與權限 |
| Phase 4 | LINE 群組與點餐團綁定、LINE Login 身分對應 | 已設計群組關聯及使用者身分模型 |
| Phase 5 | APP 即時同步、持久化、併發與冪等 | 有可靠儲存方案、交易控制與驗收案例 |

以上階段需重新提出規格、變更範圍及用戶授權，不自動連續執行。

## 10. 可直接貼給 Codex 的工作指令

### 10.1 指令 A — 第一次僅唯讀盤點

> 請先以「唯讀」方式盤點我目前已可在 Docker Compose 運行的點餐系統。Docker 後端 host port 為 8000，FastAPI `/docs` 與 `/openapi.json` 已可經 ngrok 正常存取；LINE 官方帳號已建立，但尚無 `POST /api/integrations/line/webhook`。目標是未來接收 LINE 訊息並回覆測試文字。本次**不得**新增、修改、刪除專案檔案，不得安裝套件、執行資料遷移、重新建置或重啟 Docker、修改 LINE/ngrok 設定、進行 Git commit/push。請列出真實 Router 架構、依賴／環境變數方式、需要變更的精確檔案路徑、變更理由、風險、測試、回滾與執行命令。所有寫入或有副作用的操作必須先單獨取得我明確同意。本次只提交提案並等待我的核准。

### 10.2 指令 B — **核准清單後**才可實作

> 我已審核你提出的 Phase 1 方案。你**只能**針對我明確核准的檔案及命令實作 LINE Webhook MVP：新增 `POST /api/integrations/line/webhook`、驗證原始 body 的 `X-Line-Signature`、處理空事件、接收私訊與群組指令／@Bot 文字、透過 LINE Reply API 回覆測試文字、增加必要測試及部署說明。不得接入 LLM、不得建立或修改訂單、不得變更資料庫或既有前端／API 行為。任何額外依賴、修改路徑、Docker 設定、重啟或其他超出核准清單的操作，請停止並重新徵得同意。完成後請提供 diff 摘要、實際測試結果、完整 Webhook 路由、部署命令與回滾方法。

### 10.3 使用者核准範本

```text
我批准本次 Phase 1 的以下更動：
- 可新增／修改檔案：<逐一列出具體相對路徑>
- 可執行命令：<逐一列出，包括測試、build 或 restart>
- 不批准項目：<列出>
請只執行以上範圍；若需要額外更動，先停止並再次詢問。
```

**注意：**「我同意你開始」若未明確對應檔案與命令，Codex 應再次確認範圍，不能自行擴大授權。

## 11. 官方技術參考資料

1. [LINE Messaging API：Receive messages (webhook)](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)
2. [LINE Messaging API：Verify webhook signature](https://developers.line.biz/en/docs/messaging-api/verify-webhook-signature/)
3. [LINE Messaging API：Verify webhook URL](https://developers.line.biz/en/docs/messaging-api/verify-webhook-url/)
4. [LINE Messaging API：Group chats](https://developers.line.biz/en/docs/messaging-api/group-chats/)
5. [LINE Messaging API：Send messages](https://developers.line.biz/en/docs/messaging-api/sending-messages/)
6. [LINE Messaging API：API reference](https://developers.line.biz/en/reference/messaging-api/)
7. [LINE Developers Console](https://developers.line.biz/console/)
8. [ngrok 官方文件](https://ngrok.com/docs)

---

**文件狀態：待批准。** 此文件是實作規格與授權流程，**不是**修改既有專案的執行命令。Codex 必須先完成 Phase 0 唯讀盤點，再由專案負責人決定是否批准 Phase 1。
