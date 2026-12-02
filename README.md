# GroupOrder-BillSplitter

多人團購點餐與自動拆帳系統

> **狀態：開發中（手動團購主流程已實作，仍有需求缺口）**
> 國立中央大學資訊管理研究所｜軟體工程 IM 6003, 2026 Fall｜期末專案

---

## 這個系統解決什麼問題

> 團長要用人腦，在一串會被洗掉的聊天訊息上，維護一份會變動的訂單；
> 然後在拿到發票後，做一次沒人說得清楚規則的分帳；
> 最後靠記憶追誰還沒付錢。

系統把這三件事接成一條線：

```
非結構化輸入 → AI 結構化 → 訂單狀態機 → 規則式拆帳 → 收款追蹤
```

完整的問題定義、痛點分析與範圍界線見 [docs/02-requirements/01_問題定義.md](docs/02-requirements/01_問題定義.md)。

---

## 核心設計原則

| 原則 | 意思 |
|---|---|
| **AI 提建議，人做決定** | 所有 AI 產出先進「草稿」狀態，未經人確認不得成為正式資料 |
| **每個依賴 AI 的功能都有保底路徑** | AI 或外部服務失效時，系統仍可完整運作 |
| **金額一律用整數** | 以「元」為單位的整數，禁止 float——浮點誤差會讓拆帳的總額不變式隨機失敗 |

---

## 系統架構

Docker Compose 一次啟動 6 個服務：

| Service | 映像 | 對外 port | 用途 |
|---|---|---|---|
| `frontend` | `node:24-alpine` | 5173（可用 `FRONTEND_PORT` 改） | React + Vite dev server，`/api` 代理到 `app` |
| `app` | 專案自建 image | 8000（可用 `APP_PORT` 改） | FastAPI 後端；啟動時先執行 `alembic upgrade head` |
| `db` | `postgres:16` | 5433（容器內 5432） | PostgreSQL |
| `ollama` | `ollama/ollama:latest` | 無（只在 Compose 內部網路，以 `http://ollama:11434` 連線） | 本地模型：菜單照片辨識、LINE 自然語言點餐；需要 NVIDIA GPU，模型存在 `ollama_data` volume |
| `cloudflared` | `cloudflare/cloudflared` | 無 | Cloudflare Quick Tunnel（`--url http://app:8000`），產生臨時公開 HTTPS 網址，讓 LINE 平台連到本機後端 |
| `line_worker` | 與 `app` 相同的後端 Dockerfile | 無 | 處理 LINE 事件 inbox（`python -m app.workers.line_events`） |

```mermaid
flowchart LR
    Browser["瀏覽器"] -->|":5173"| FE["frontend<br/>Vite dev server"]
    FE -->|"/api 代理"| APP["app<br/>FastAPI :8000"]
    APP --> DB[("db<br/>PostgreSQL 16")]
    APP -->|"菜單照片辨識"| OLLAMA["ollama<br/>Qwen3-VL"]
    LINE["LINE Platform"] -->|"HTTPS webhook"| CF["cloudflared<br/>Quick Tunnel"]
    CF --> APP
    WORKER["line_worker"] -->|"讀寫 inbox"| DB
    WORKER -->|"自然語言點餐"| OLLAMA
    WORKER -->|"回覆訊息"| LINE
```

三條主要資料流：

1. **網頁操作**：瀏覽器 → `frontend` → `app` → `db`。前端一律呼叫同源 `/api`，由 Vite 代理到 `app:8000`。
2. **菜單照片辨識**：`app` 呼叫 `ollama` 產生草稿，團長確認後才寫入 `db`。
3. **LINE 點餐**：LINE → `cloudflared` → `app`（webhook 只寫入 inbox）→ `line_worker` 取出事件並呼叫 `ollama` 解析意圖 → 回覆 LINE 候選；使用者按「確認加入」後才寫入訂單。

LINE 相關服務（`cloudflared`、`line_worker`）沒有設定時，不影響 APP 的人工點餐主流程。

**注意事項**

- **GPU**：`ollama` service 在 `docker-compose.yml` 預留了 NVIDIA GPU（`count: all`）。電腦沒有 NVIDIA GPU（或 Docker 沒有 GPU 支援）時，`docker compose up` 會在這個 service 失敗。兩種作法：① 刪掉 `ollama` 的 `deploy:` 區塊，改用 CPU（8B 視覺模型會很慢）；② 改用主機上的 Ollama：在 `.env` 設 `OLLAMA_BASE_URL=http://host.docker.internal:11434`，並只啟動其他服務：`docker compose up -d app frontend line_worker`。
- **模型與資料**：模型在 `ollama_data` volume、資料庫在 `pgdata` volume。`docker compose down` 不會刪除它們；加上 `-v` 才會連資料庫資料與已下載的模型一起清掉。
- **公開網址**：`cloudflared` 使用 Quick Tunnel，網址是隨機的 `https://<隨機字串>.trycloudflare.com`，**每次重啟都會改變**，而且指向整個後端 API。不需要 LINE 時，可以只啟動其餘服務：`docker compose up -d app frontend ollama`。

---

## 快速開始

> 以下功能已接上現有後端 API；目前工作樹尚未完成真實瀏覽器端到端走查（2026-10-01）：
>
> | 功能 | 串接狀態 | 尚缺 |
> |---|---|---|---|
> | 註冊、登入、登出、建團與團長團列表 | 前後端 API 已接 | 瀏覽器驗證待做 |
> | 團員邀請預覽、加入與 token 身分 | 前後端 API 已接 | 團員歷史團列表 API 尚無 |
> | 手動菜單、點餐、改單、取消與訂單看板 | 前後端 API 已接 | 自然語言點餐 API 尚無 |
> | 菜單照片辨識、人工修正與確認 | 前後端 API 已接 | 需另外啟動 Ollama 並下載 Vision 模型 |
> | 截單、帳單總額、拆帳與個人應付 | 前後端 API 已接 | 發票品項明細／比對 API 尚無 |
> | 收款資訊、末五碼回報、標記已收、結案 | 前後端 API 已接 | 不串接金流；不會自動驗證入帳 |
>
> ⚠️ 自然語言點餐、發票品項比對、忘記密碼與會員歷史查詢尚未實作。照片辨識失敗時，仍可改用手動菜單流程。

### 前後端位址與環境變數

前端一律呼叫同源 `/api`；Vite dev server 會代理到後端。Docker Compose 自動將 `VITE_BACKEND_URL` 設為 `http://app:8000`；在主機直接執行 `npm run dev` 時，Vite 預設使用 `http://localhost:8000`。一般使用者不需要另設前端 API URL，也不得把後端金鑰放進 `VITE_*` 變數。

`DATABASE_URL` 用於本機後端連線（Docker app service 會使用 compose 內的資料庫位址）；`APP_PORT`／`FRONTEND_PORT` 用於避開主機 port 衝突；`CORS_ORIGINS` 只在需要跨來源部署時調整。`AI_API_KEY`、`AI_MODEL`、`AI_CACHE_ENABLED` 目前是其他 AI 功能的預留設定，手動主流程不需要填寫。

第一次設定時，repo 不會自動附上含密鑰的 `.env`；請在 repo 根目錄由範例建立自己的檔案：

```powershell
Copy-Item .env.example .env
```

### 菜單照片辨識（本機 Ollama）

照片辨識由後端呼叫 Ollama，預設模型為 `qwen3-vl:8b-instruct`。Docker Compose 已內建 `ollama` service，但模型檔很大，**不會自動下載**；第一次啟動後請拉取一次：

```powershell
docker compose exec ollama ollama pull qwen3-vl:8b-instruct
```

（`ollama` service 需要 NVIDIA GPU，沒有 GPU 的作法見「系統架構」的注意事項。）

使用 Docker Compose 時，後端預設連線 `http://ollama:11434`（Compose 內部網路）。若想改用主機上已安裝的 Ollama，在 `.env` 設 `OLLAMA_BASE_URL=http://host.docker.internal:11434`。方法二（後端直接跑在主機）預設則是 `http://127.0.0.1:11434`，需自行安裝主機版 Ollama 並執行 `ollama pull qwen3-vl:8b-instruct`。
可在 `.env` 覆寫：

```dotenv
OLLAMA_BASE_URL=http://127.0.0.1:11434
VISION_MODEL=qwen3-vl:8b-instruct
MENU_IMPORT_MAX_MB=10
MENU_IMPORT_MAX_PIXELS=25000000
VISION_TIMEOUT_SECONDS=300
```

團長可在菜單頁選擇「掃描照片」，上傳 JPEG、PNG 或 WebP。瀏覽器會先縮圖並轉成 JPEG，再送往後端；後端仍會檢查檔案大小、格式與總像素數。原始圖片只在請求期間於記憶體中處理，不會保存到資料庫或檔案系統。

辨識結果只是草稿，必須由團長逐項檢查、補齊無法辨識的價格並確認後，才會取代菜單。像「加珍珠 +10」這類加料價在第一階段只會列為警告，不會自動建立成可點品項。若 Ollama 未啟動、逾時或辨識失敗，既有草稿與預覽會保留，仍可回到手動輸入完成菜單。

有兩條路，挑一條就好，**不要兩條同時開著**（會搶同一個 port）：

### 方法一：全部用 Docker（推薦，不用裝 Python 也不用裝 Node）

```bash
docker compose up -d
```

這行會啟動 [系統架構](#系統架構) 中的 6 個服務（資料庫、後端 8000、前端 5173、ollama、cloudflared、line_worker）。後端用 `--reload`、前端是 Vite dev server，兩邊改程式碼都會自動更新，不用重建 image。打開 <http://localhost:5173> 就能用。詳見 `docs/adr/0004-containerize-app-for-local-dev.md`。

**資料表不用自己建**：`app` 容器的啟動指令是
`alembic upgrade head && uvicorn ...`，每次啟動都會先把資料表建好或補上最新的
migration。所以第一次 `docker compose up -d` 之後直接註冊就能用。

⚠️ **如果註冊時出現 500，訊息裡有 `relation "user_" does not exist`**，
代表 migration 沒跑成功。先看它為什麼失敗：

```powershell
docker compose logs app --tail 30
```

確認 migration 的部分有沒有出現 `Running upgrade ...`。沒有的話手動補一次：

```powershell
docker compose exec app alembic upgrade head
```

📌 ⚠️ **這個專案沒有「自動建表」的機制**（程式裡沒有 `Base.metadata.create_all`），
資料表一律來自 Alembic migration。所以「重啟容器讓它自己建表」是無效的做法——
重啟一百次也不會長出表。刻意不用 `create_all` 的理由寫在 `backend/tests/conftest.py`
的開頭：它只會建出 model 定義的東西，不會套用只存在於 migration 裡的約束，
兩者長期會漂移，而漂移的方向正好是「本機測試過了、正式環境卻壞掉」。

⚠️ **改了 `requirements.txt` 之後要重建 image**（`docker compose build app`），否則新套件不會進到容器裡——症狀是容器啟動失敗並說 `ModuleNotFoundError`。掛載進容器的只有原始碼，不含已安裝的套件。

### ⚠️ 改了前端程式碼但畫面沒變？

**先不要急著清瀏覽器快取。** 這個症狀多半不是快取，而是 Vite 沒偵測到檔案變更。

怎麼分辨：

```powershell
docker compose logs frontend --tail 5
```

改完檔案之後，log 裡應該出現 `[vite] (client) hmr update /src/...`。
**沒出現就代表 Vite 根本不知道你改了東西**，再怎麼重新整理都沒用。

原因：Vite 靠作業系統的 inotify 事件知道「檔案改了」，而 Windows／macOS
主機的檔案事件**傳不進 Linux 容器**——檔案內容會同步，但那個「通知」不會。

`frontend/vite.config.ts` 已經設了 `server.watch.usePolling: true` 解決這件事
（改成主動定時去問，不依賴事件）。如果你還是遇到，先確認容器有讀到新設定：

```powershell
docker compose exec frontend grep usePolling /app/vite.config.ts
docker compose restart frontend
```

📌 後端沒這個問題，因為 uvicorn 的 watchfiles 自己有輪詢後備機制。

### ⚠️ Windows：8000 port 綁不上去怎麼辦

症狀是 `docker compose up` 失敗，訊息大意是「An attempt was made to access a socket in a way forbidden by its access permissions」（本機直接跑 uvicorn 則是 `WinError 10013`）。

原因不是有別的程式佔用，而是 **Hyper-V／WSL／Docker Desktop 把一整段 port「保留」起來了**，8000 常常落在裡面。查自己的機器保留了哪些範圍：

```powershell
netsh interface ipv4 show excludedportrange protocol=tcp
```

撞到的話，在 `.env` 裡挑一個不在任何範圍內的號碼：

```
APP_PORT=8200
```

容器內部的 port 不變，只有你在瀏覽器看到的號碼會變。前端撞到的話同理，設 `FRONTEND_PORT`。

### 方法二：App 用本機 venv 跑（想用 IDE 附加除錯器的人）

啟動資料庫（只啟動這個 service，不會一併啟動 app）：

```bash
docker compose up -d db
```

建立虛擬環境並安裝套件（Windows PowerShell，在 **repo 根目錄**執行）：

```bash
python -m venv .venv
```

```bash
.\.venv\Scripts\Activate.ps1
```

⚠️ **接下來的後端指令一律要先切到 `backend/`**，因為 `pyproject.toml`、
`alembic.ini` 都在那裡，它們用的是相對路徑，在根目錄跑會找不到設定。

```bash
cd backend
```

```bash
pip install -r requirements.txt
```

建立資料表：

```bash
alembic upgrade head
```

跑測試：

```bash
pytest --cov=app --cov-report=term-missing
```

啟動服務：

```bash
uvicorn app.main:app --reload
```

> 💡 `.venv` 建在 repo 根目錄、指令在 `backend/` 跑，兩者不衝突——
> `Activate.ps1` 啟動之後，不管切到哪個資料夾都是用同一份虛擬環境。

⚠️ 資料庫對外開在 **5433**（不是 Postgres 預設的 5432），因為開發機上常常已經有別的 Postgres 佔用 5432（例如其他課程的專案）。如果 `alembic upgrade head` 出現「password authentication failed」，先確認自己電腦上是不是也有東西佔著 5432：`Get-NetTCPConnection -LocalPort 5432`，跟本專案無關，不用理它——本專案一律走 5433。

⚠️ 測試完手動用 `uvicorn`／背景指令起的行程，**收工前一定要確實關掉**（`Ctrl+C` 或關掉終端機），殘留的行程會佔著 port，讓你以為程式改了沒生效，其實是連到舊的殭屍行程。

---

## 專案結構

```
backend/                  後端（FastAPI，純 JSON API）
├── app/
│   ├── models/           SQLAlchemy 資料表定義
│   ├── schemas/          Pydantic 的 API 輸入輸出型別
│   ├── services/         商業邏輯（純函式，不碰資料庫與 HTTP）
│   ├── routers/          HTTP 端點（只做驗證與呼叫）
│   ├── workers/          背景 worker（LINE 事件 inbox：line_events）
│   └── dependencies.py   共用的身分與授權判斷
├── tests/
├── migrations/           Alembic 資料庫版本
├── scripts/              維護腳本（輸出 OpenAPI 規格）
└── alembic.ini  pyproject.toml  requirements.txt  Dockerfile

frontend/                 前端（React + TypeScript + Vite + MUI）
├── src/api/
│   ├── http.ts           發請求、解讀錯誤、保管團員 token（共用底層）
│   ├── auth.ts  groups.ts  menu.ts    一個功能一個檔案
│   ├── client.ts         彙總出口（加新端點時只加一行匯出）
│   └── schema.d.ts       自動產生，不要手改
├── src/pages/            各個畫面
└── package.json  vite.config.ts

docs/
├── 01-project-management/   (a) 軟體專案管理規劃
├── 02-requirements/         (b) 軟體需求分析
├── 03-architecture/         (c) 軟體設計（架構設計）
├── 04-object-design/        (d) 物件設計
├── 05-testing/              (e) 測試計畫 (f) 測試個案與報告
├── 06-ai-engineering/       (g) AI 使用說明
└── adr/                     架構決策紀錄

prompts/          版本化的 prompt 模板
uploads/          使用者上傳的圖片（不進版控）

.github/          GitHub Actions（CI）
.agents/          AI 輔助開發設定（不影響執行）
_bmad/            BMAD 方法的 agent／workflow 設定（AI 輔助開發，不影響執行）
skills-lock.json  AI agent skills 的版本鎖定
structure.txt     專案目錄結構快照
docker-compose.yml  六個服務的編排（見「系統架構」）
.env.example      環境變數範本（複製成 .env；.env 不進版控）
AGENTS.md  CONTRIBUTING.md
```

⚠️ **後端指令一律先 `cd backend`**——`pyproject.toml` 與 `alembic.ini` 都在那裡，
它們用相對路徑運作，在根目錄跑 `pytest` 或 `alembic` 會找不到設定。

📌 2026-09-23 之前後端散在根目錄（`app/`、`tests/`、`alembic.ini`…），
讀起來像「一個 Python 專案順便加了前端」。搬進 `backend/` 之後前後端對稱，
新人一眼看得出哪邊是哪邊。

`docs/` 的編號直接對應課程要求的七份文件。

---

## 技術棧

| 層 | 選擇 |
|---|---|
| 後端 | Python 3.12+ ＋ FastAPI |
| ORM / Migration | SQLAlchemy 2.0 ＋ Alembic |
| 資料庫 | PostgreSQL 16（Docker） |
| 前端 | React ＋ TypeScript ＋ Vite ＋ MUI |
| 前後端型別同步 | 由 FastAPI 的 OpenAPI schema 自動產生（`openapi-typescript`） |
| 測試 | pytest ＋ hypothesis ＋ coverage |
| 程式碼品質 | ruff ＋ mypy |
| CI | GitHub Actions |
| 本地 AI | Ollama（Qwen3-VL）：菜單照片辨識、LINE 自然語言點餐（Tool Calling）；發票辨識規劃中 |
| 容器編排 | Docker Compose（6 個服務；前端容器使用 `node:24-alpine`） |
| 對外連線 | Cloudflare Quick Tunnel（`cloudflared`，開發用） |
| 訊息整合 | LINE Messaging API ＋ Account Linking，DB inbox ＋ worker（ADR-0012） |

選型理由與被否決的替代方案記錄在 [docs/adr/](docs/adr/)。

---

## 開發須知

- 開發規範：[CONTRIBUTING.md](CONTRIBUTING.md)
- 給 AI 助理的專案規則：[AGENTS.md](AGENTS.md)

`main` 分支受保護，不可直接 push。所有變更走 Pull Request，需一位隊友 approve 且 CI 通過。

### ⚠️ 改了後端的 API 欄位，要重新產生前端型別

前端的 API 型別**不是手寫的**，是從後端的 OpenAPI 規格自動產生的（AGENTS.md 3.5）：

```
backend/app/schemas/*.py    你改這裡
      ↓  cd backend && python scripts/export_openapi.py
frontend/openapi.json       產生的，不要手改
      ↓  cd frontend && npm run gen:api
frontend/src/api/schema.d.ts 產生的，不要手改
      ↓  npm run build（tsc）
前端用到被改掉的欄位 → 當場編譯失敗
```

所以改完後端的 schema，要跑這兩行再一起 commit：

```bash
cd backend && python scripts/export_openapi.py
cd ../frontend && npm run gen:api
```

忘了跑的話 CI 的 `type-sync` job 會紅燈並告訴你要跑什麼。

**為什麼要這麼麻煩**：這是前後端分離架構最容易被忽略、但最致命的一環（ADR-0006）。手寫的前端型別會悄悄過期——後端把欄位改名，前端沒人發現，要等使用者點開網頁才爆炸。自動產生 ＋ CI 檢查，才能讓「改壞了當場知道」這件事跨過前後端的邊界。

---

## 團隊

| 成員 | 負責模組 | 兼任角色 |
|---|---|---|
| 陳毓欣 | 發想 前端 串接 市調 併入ollama與cloudflare | 整合負責人 |
| 張壬郁 | 後端 DB 架構設計 | 文件負責人 |
| 柳炫州 | ollama ngrok | |
| 李軒毅 | ollama ngrok | |

---

## LINE 群組點餐部署與操作

LINE 自然語言點餐沿用 APP 的點餐團、菜單、訂單與團員歸屬。只有已完成 LINE 群組綁定的群組會接受 `@Bot` 或 `/點餐` 指令；未綁定群組、Bot 私訊點餐及一般未標註聊天都不會進入模型點餐流程。

### LINE Developers 設定

1. 在 LINE Developers 建立或選擇 Messaging API channel，將 webhook URL 設為：

   ```text
   https://<public-host>/api/integrations/line/webhook
   ```

2. 啟用 webhook，並把 channel secret 與長效 channel access token 只放在部署環境的 secret store。不要提交真實值到 `.env` 或版本庫。
3. 將官方帳號 Basic ID（含開頭 `@`）設為 `LINE_BOT_BASIC_ID`。團員 APP 會用它開啟官方帳號對話；若官方帳號要求先加好友，必須先完成加好友才能傳送預填綁定訊息。
4. `LINE_PUBLIC_BASE_URL` 必須是 LINE 可連線且具有效 TLS 憑證的 HTTPS origin，不含尾端路徑，例如 `https://<public-host>`。本機開發時，Compose 內的 `cloudflared` 會用 Quick Tunnel 把 `app:8000` 暴露成臨時 HTTPS 網址：啟動後執行 `docker compose logs cloudflared`，找到 `https://<隨機字串>.trycloudflare.com`，填入 `.env` 的 `LINE_PUBLIC_BASE_URL`，再重新執行 `docker compose up -d` 讓 `app` 與 `line_worker` 套用，並到 LINE Developers 更新 webhook URL。這個網址每次重啟 `cloudflared` 都會改變，需要重新設定。Account Linking 的短效 redirect 會使用：

   ```text
   https://<public-host>/api/integrations/line/account-link
   ```

   這個 endpoint 的公開 URL 只帶後端簽發的短效 `attempt_token`；LINE `linkToken` 留在後端短效狀態中，直到 307 導向 LINE 官方網域時才使用。Compose 已用 `--no-access-log` 關閉 Uvicorn request-target 日誌。正式環境的反向代理也必須關閉這個 callback 的 query-string access log，或把 `$request_uri` 改為不含 query 的 `$uri`；不要記錄 attempt token、LINE linkToken、nonce 或 member token。

### 環境設定

```dotenv
LINE_CHANNEL_SECRET=
LINE_CHANNEL_ACCESS_TOKEN=
LINE_BOT_BASIC_ID=@your-bot
LINE_PUBLIC_BASE_URL=https://example.invalid

OLLAMA_BASE_URL=http://ollama:11434
VISION_MODEL=qwen3-vl:8b-instruct
ORDER_INTENT_MODEL=qwen3-vl:8b-instruct
VISION_TIMEOUT_SECONDS=300
ORDER_INTENT_TIMEOUT_SECONDS=45

LINE_WORKER_POLL_SECONDS=1
LINE_EVENT_RETENTION_DAYS=7
```

`VISION_MODEL` 用於菜單影像辨識，`ORDER_INTENT_MODEL` 用於文字 Tool Calling；兩者可以分開升級或降級。未設定 LINE secret/token 時，既有 APP 人工點餐仍可使用，LINE endpoints 會回傳可讀的未設定狀態。

### Migration 與 Worker

先由 app 啟動命令或獨立 deployment job 執行 migration：

```bash
docker compose run --rm app alembic upgrade head
```

再啟動 API 與 worker。Compose 中的 worker 命令是：

```bash
python -m app.workers.line_events
```

`line_worker` **不執行 migration**；Compose 會等 app 完成 migration 並通過 healthcheck 後才啟動 worker，worker 自身也會在暫時性資料庫錯誤時做有上限的退避重試。Worker 會處理 inbox claim、有限次重試、stale recovery、短效綁定資料清理，以及「處理完成後」超過 `LINE_EVENT_RETENTION_DAYS` 的終態事件。清理不會刪除未完成事件或仍為 PENDING 的候選。

### 人工 smoke flow

1. 團長登入 APP，建立點餐團與 CONFIRMED 菜單，並在「我的訂餐團」建立 `/綁定 CODE`。
2. 將 Bot 加入目標 LINE 群組，在十分鐘內貼上該指令；確認只有這個已綁定群組能點餐。
3. 團員從 APP 邀請連結加入團，再按「綁定我的 LINE」，加官方帳號為好友、傳送預填訊息並完成 Account Linking。
4. 團員在已綁定群組輸入 `@Bot 我要一杯紅茶`（或 `/點餐 我要一杯紅茶`），確認 Bot 回傳候選而非立即寫入訂單。
5. 團員按「確認加入」；重複按鈕或 webhook 重送不得重複加單。
6. 返回 APP。團長應在 15 秒內或視窗重新取得焦點後看到紅茶草稿彙總，開啟明細後能看到原團員、數量、備註與小計。
7. 團長修改或刪除該 DRAFT 品項；再由同一團員加入一次，確認錯誤時本地編輯仍保留。
8. 團長檢查人數、品項數與總額後批次送出全部草稿。確認訂單看板、店家總覽與拆帳仍歸屬原團員，而不是團長。
9. 檢查終態資料：事件的 message body、reply token、postback data 與 link token 已清空，candidate public token 只保存 SHA-256，普通未標註聊天不保存全文。

架構決策與被拒絕方案見 [ADR-0012](docs/adr/0012-adopt-line-account-linking-and-db-inbox-worker.md)。
