# AGENTS.md

本檔案是**給 AI 助理讀的專案規則**。動手寫任何程式或文件之前，先讀這一份。

> 這份檔案進版控，而且刻意跟程式碼放在一起。
> 它是課程文件 (g) 的證物之一——我們把 context 當作程式碼在管理，會 review、會版控。

---

## 1. 專案是什麼

**GroupOrder-BillSplitter** — 多人團購點餐與自動拆帳系統。

核心流程：

```
建團 → 建菜單 → 收單 → 截單 → 對帳 → 拆帳 → 收款 → 結案
```

完整需求、痛點、範圍界線見 `docs/02-requirements/01_問題定義.md`。
**不要憑想像補充需求**，有疑問先問，不要自己決定。

---

## 2. 技術棧（不要自作主張更換）

| 層 | 用什麼 | 不要用 |
|---|---|---|
| 後端 | Python 3.12+ ＋ FastAPI | Flask、Django |
| ORM | SQLAlchemy 2.0（新式 `Mapped` 寫法） | 舊式 declarative、raw SQL |
| Migration | Alembic | 手改資料表 |
| 資料庫 | PostgreSQL 16 | MySQL、MongoDB |
| 前端 | React ＋ TypeScript ＋ Vite（放在 `frontend/`） | Next.js（與 FastAPI 後端功能重疊）、純 JavaScript |
| 前端 UI | MUI (Material UI) | 自己從零刻 RWD |
| 前端狀態 | TanStack Query（伺服器狀態） | Redux／Zustand（13 個畫面用不到，過度設計） |
| 後端輸出 | **純 JSON API** | 後端不再產生 HTML；Jinja2／HTMX 已停用（見 ADR-0006） |
| 驗證 | Pydantic v2 | dataclass、手寫驗證 |
| 測試 | pytest ＋ hypothesis | unittest |

---

⚠️ **技術棧變更紀錄**：2026-09-17 由 Jinja2＋HTMX 改為 React 前後端分離，理由與風險緩解見 `docs/adr/0006-adopt-react-frontend.md`（取代 ADR-0005）。

---

## 2.1 專案目錄結構（2026-09-23 起）

```
GroupOrder-BillSplitter/
├── backend/          ← Python 全部在這裡，指令都要在這個目錄下跑
│   ├── app/
│   │   ├── models/     SQLAlchemy 資料表定義
│   │   ├── schemas/    Pydantic 的 API 輸入輸出型別
│   │   ├── services/   商業邏輯（純函式，不碰資料庫與 HTTP）
│   │   ├── routers/    HTTP 端點（只做驗證與呼叫）
│   │   ├── dependencies.py  共用的身分與授權判斷
│   │   └── main.py
│   ├── tests/
│   ├── migrations/     Alembic
│   ├── scripts/        維護腳本（輸出 OpenAPI 規格）
│   ├── alembic.ini  pyproject.toml  requirements.txt  Dockerfile
├── frontend/         ← React 全部在這裡
│   └── src/
│       ├── api/      http.ts（共用底層）＋ 一個功能一個檔案
│       ├── pages/    各個畫面
│       └── test/
├── docs/             ← 七份課程文件 ＋ ADR
├── docker-compose.yml
└── AGENTS.md  CONTRIBUTING.md  README.md
```

⚠️ **後端指令一律先 `cd backend`**：`pytest`、`ruff`、`mypy`、`alembic`
都靠 `pyproject.toml` 與 `alembic.ini` 的相對路徑運作，在 repo 根目錄跑會找不到設定。

⚠️ **前端型別檢查用 `npm run build` 或 `npx tsc -b`，不要用 `npx tsc --noEmit`**。
`frontend/tsconfig.json` 本身是 `"files": []`、只指向另外兩份設定，不加 `-b` 的話
**一個檔案都不會檢查，然後回報沒有錯誤**。2026-09-27 就因此漏掉兩個型別錯誤，
到 CI 才爆（CI 用的是 `npm run build`）。前端測試同理要在 `frontend/` 底下跑，
否則讀不到 `vite.config.ts`（時區設定、測試初始化都在裡面）。

### 為什麼是「按層分」而不是「按功能分資料夾」

現在的結構**已經是一個功能一個檔案**（`routers/menus.py`、`services/menu_service.py`…），
四個人做不同功能本來就不會碰到彼此的檔案。改成 `features/menu/{router,service}.py`
不會減少衝突，反而會弱化第 3.4 節的分層鐵律——那條規定靠「它們在不同資料夾」
這個視覺提醒在執行。

### 平行開發時真正會衝突的地方

| 位置 | 衝突程度 | 怎麼處理 |
|---|---|---|
| `backend/app/main.py` | 低 | 每人加一行 `include_router`，好解 |
| `backend/app/models/__init__.py` | 低 | 每人加一行 import |
| `frontend/src/App.tsx` | 低 | 每人加一條路由 |
| `frontend/src/api/` | 低 | **每個功能一個檔案**（`auth.ts`／`groups.ts`／`menu.ts`…）。加新端點時開新檔案，只在 `client.ts` 加一行匯出——不要把函式塞進既有檔案 |
| `backend/migrations/versions/` | ⚠️ **高** | 見下方 |

⚠️ **Alembic 是最容易出事的地方**：兩個人同時產生 migration，兩份都會寫
`down_revision = "同一個版本"`，變成兩個 head，`alembic upgrade head` 會直接報錯。
這不是文字衝突（git 合得起來），但資料庫跑不動。
**處理方式**：merge 進 main 之後，後一個人把自己 migration 的 `down_revision`
改成對方那份的 revision id，再重跑驗證。動工前先問一句「有人在改資料表嗎」可以完全避開。

---

## 3. 硬規則

### 3.1 不要自己發明欄位名

先讀 `backend/app/models/`。那裡沒有的欄位，**先問，不要猜**。

模型憑想像補出來的欄位是本專案最常見的錯誤來源——實作時才發現跟資料表對不上。

### 3.2 金額一律用整數

以「元」為單位的 `int`。**禁止使用 `float` 表示金額。**

理由：`0.1 + 0.2 != 0.3`。本系統有一條不變式——
「所有成員應付金額總和 ≡ 實際支付總額」——用浮點數會讓它隨機失敗，
而且誤差小到不會馬上被發現。

### 3.3 AI 產出一律先進草稿

自然語言解析、菜單辨識、發票辨識的結果，一律先寫入草稿狀態，
**未經使用者確認不得成為正式資料**。

這不只是 UI 規範，要在資料庫層以狀態機約束。

### 3.4 商業邏輯放 Service 層

- `backend/app/routers/` 只做參數驗證與呼叫，不寫商業邏輯
- `backend/app/services/` 放狀態轉換、拆帳計算、比對演算法
- 理由：Service 是純 Python，可直接單元測試，不必啟動 web server

### 3.5 前後端型別必須自動同步

前端的 API 型別**一律從後端的 OpenAPI schema 自動產生**（`openapi-typescript`），不要手寫一份 interface 放在前端。

理由：手寫的型別會悄悄過期——後端改了欄位名稱，前端沒人發現，要等使用者點開網頁才爆炸。自動產生 + CI 檢查，才能讓「改壞了當場知道」這件事跨過前後端邊界。這是採用分離架構時最容易被忽略、但最致命的一個環節（見 ADR-0006）。

### 3.6 前端一律手機優先（兩端都要完整）

**所有**畫面——團長端也一樣——先在 **375px 寬度**下把功能做完整，再往上加寬（NFR-02a、ADR-0010）。

⚠️ 不要照「桌機版做好再塞進手機」的順序做。從窄做到寬是加東西，從寬做到窄是砍東西，而砍的時候往往會砍掉手機使用者真正需要的功能。

三條硬性限制：

- ❌ **多欄資料不要用 `<table>` 或 MUI `<Table>`**。訂單看板、拆帳明細、未付款清單在窄螢幕要改成一筆一張卡片，用 `useMediaQuery` 切換排版。NFR-02a 明文禁止橫向捲動
- 📷 **拍照要 `<input type="file" accept="image/*" capture="environment">`**（手機直接開後鏡頭），而且**上傳前一定要用 `<canvas>` 縮到長邊約 1600px**——手機原圖 3~12 MB，不縮圖會讓上傳等十幾秒並讓 AI 的圖片費用暴增
- 👆 可點擊元素至少 44×44 px；金額欄位加 `inputMode="numeric"`

團長有一半的操作發生在移動中（拍紙本菜單、站在櫃台前輸入發票金額、看銀行 App 對帳）。
⚠️ 這些事情桌機**做得到**（上傳一張從手機傳過來的照片），但**要繞路**——
而繞路的實際後果是有些人就不做了，那個功能對他們等於不存在。

### 3.7 新增功能必須附測試

功能與測試同一個 PR 交。不接受「之後再補測試」。

---

## 4. 命名慣例

| 對象 | 規則 | 例 |
|---|---|---|
| 資料表、欄位 | snake_case，英文 | `order_item`, `final_amount` |
| Python 類別 | PascalCase | `MenuItemDraft` |
| Python 函式、變數 | snake_case | `recognize_menu` |
| 測試檔 | `backend/tests/test_<模組名>.py` | `backend/tests/test_split_service.py` |
| 分支 | `<類型>/<簡述>` | `feat/menu-parser` |

分支類型只有四種：`feat/`（新功能）、`fix/`（修 bug）、`docs/`（只改文件）、`chore/`（雜項）。
**不需要先開 GitHub issue**，直接 `git switch -c feat/<簡述>` 即可。

### 4.1 Commit 訊息格式（中文，不是英文 conventional commits）

格式：`類型(範圍): 中文說明`

```
feat(split): 加入尾差歸屬規則
fix(auth): 修正團員 token 可存取他團訂單的漏洞
docs(srs): 補上 UC-03 的替代流程
test(split): 補拆帳總額不變式的 property test
refactor(menu): 把草稿校正邏輯抽成獨立服務
chore(ci): 加入 mypy 型別檢查
```

類型固定是 `feat` / `fix` / `docs` / `test` / `refactor` / `chore` 六種，**說明一律寫中文**。
期末報告要用 `git log --grep="^refactor" --oneline` 撈「期中之後做了哪些改進」，
寫成英文或改用別的類型名稱，會讓那次查詢漏掉這筆紀錄。

### 4.2 PR 流程與分支保護

`main` **已啟用 GitHub 分支保護**，實際限制：

- 不能直接 push 到 `main`，一律走 PR
- PR 必須 CI 綠燈才能 merge
- 一個 PR 不超過 400 行改動（超過請拆）
- PR 描述的「AI 使用紀錄」欄不可留空——那是交付文件 (g) 的素材，佔總分 30%

⚠️ 因此**不要建議使用者用 `git push --force`**（全組禁用，會讓隊友的 commit 消失），
也不要建議「直接 commit 到 main 比較快」——那在這個 repo 做不到，只會浪費時間。

### 4.3 對外動作一律先問過人（給 AI 助理）

`git commit`、`git switch`、`git merge`、`git branch -d` 這些**只影響本機**的操作，
可以直接做，但一次一個指令，做完把「現在在哪條分支、跟遠端差幾個 commit」講清楚。

以下動作**會影響到隊友，執行前必須先說明並取得同意**：

| 動作 | 為什麼要先問 |
|---|---|
| `git push` | 推出去隊友就看得到，也可能觸發 CI |
| 開 Pull Request | 會通知到人，進入 review 流程 |
| `git push origin --delete <分支>` | 刪掉別人可能還在用的分支 |

以下動作**不要主動提議**，真的需要時先解釋替代方案：

- `git rebase`——會改寫 commit ID。分支已經 push 出去之後 rebase，
  會讓隊友的本機跟遠端對不上。多數情況用 `git merge main` 就能達到同樣目的
- `git reset --hard`、`git push --force`——後者全組禁用

理由：團隊成員多數是 git 初學者。一次跑完多個指令之後若結果不如預期，
會難以判斷是哪一步出錯；而推出去的東西是團隊共享狀態，影響範圍超出一個人的電腦。

---

## 5. 絕對不要做的事

- ❌ 不要 commit `.env`、任何金鑰或密碼
- ❌ 不要修改已經產生的 Alembic migration 檔——要改就新增一個
- ❌ 不要在程式碼裡寫死金額、稅率、分攤比例、尾差規則——那些是**設定**
- ❌ 不要直接 push 到 `main`
- ❌ 不要在沒有測試的情況下改動 `backend/app/services/` 裡的計算邏輯
- ❌ **不要在 `alembic.ini` 裡寫任何非 ASCII 字元**（中文、破折號、彎引號都算）——Alembic 用作業系統的 locale 編碼讀取 `.ini` 檔，繁體中文 Windows 的 locale 是 cp950，遇到 UTF-8 多位元組字元會直接 `UnicodeDecodeError`。需要說明就寫在 `backend/migrations/env.py`（Python 檔案，import 時一律用 UTF-8，不受此限）

---

## 6. 回答問題時的要求

- 不確定的地方**直接說不確定**，不要編造
- 引用專案內容時，指出是哪個檔案的哪一段
- 涉及外部套件的用法時，說明依據；有疑慮就建議去查官方文件
- 提出架構層級的建議時，同時說明**被否決的替代方案與否決理由**（要寫進 ADR）

---

## 7. 文件對應

| 目錄 | 對應課程文件 |
|---|---|
| `docs/01-project-management/` | (a) 軟體專案管理規劃 |
| `docs/02-requirements/` | (b) 軟體需求分析 |
| `docs/03-architecture/` | (c) 軟體設計（架構設計） |
| `docs/04-object-design/` | (d) 物件設計 |
| `docs/05-testing/` | (e) 測試計畫、(f) 測試個案與報告 |
| `docs/06-ai-engineering/` | (g) AI 使用說明 |
| `docs/adr/` | 架構決策紀錄 |

文件改動與程式改動**放在同一個 PR**，避免兩邊說法不一致。

---

## 8. 開發環境分層（給 AI 助理與團隊共用）

本專案同時存在三層彼此獨立的執行環境，操作前先判斷屬於哪一層，不要混用：

| 環境 | 用途 | 由誰／何時建立 |
|---|---|---|
| `.venv`（Python 虛擬環境） | 執行 `backend/app/` 的實際程式碼（FastAPI、SQLAlchemy 等，見第 2 節技術棧）——**方法二**，想用 IDE 附加除錯器的人用 | 依 README 快速開始，開始寫 App 程式碼時才需要 |
| Docker `db` service（PostgreSQL） | 提供本機資料庫，對應 `docs/adr/0001-deployment-strategy.md`，兩種方法都需要 | 需要連資料庫測試時才啟動，是長時間跑的背景服務 |
| Docker `app` service | 把整個 App 也用容器跑，bind mount 本機 `backend/app/` 並 `--reload`，**方法一（推薦）**，不用裝 Python | 對應 `docs/adr/0004-containerize-app-for-local-dev.md`，`docker compose up -d` 就會一起啟動 |
| `uv run`（BMAD skill 的執行環境） | 只給 `.agents/skills/bmad*`、`_bmad/scripts/` 這些 BMAD 工具腳本用，跟專案本身的程式碼無關 | 呼叫 BMAD 技能時自動建立、用完即丟，任何人都不需要手動管理 |

規則：

- 不要把 `uv`／BMAD 的執行環境跟專案的 `.venv` 混為一談，裝了 `uv` 不代表不用建 `.venv`，兩者服務對象完全不同
- **不要同時用方法一（Docker app service）跟方法二（本機 venv）跑 App**——兩者都想佔 8000 port，會衝突
- **安裝新的全域工具、啟動長時間跑的背景服務（例如 Docker 容器）前，一律先說明要跑什麼指令、會裝在哪、要不要繼續，取得使用者確認後才執行**——不要當成理所當然的前置動作直接做
- **手動用 `nohup`／`&` 這類方式在背景起的行程，用完一定要確認真的關掉了**——沒關乾淨的殭屍行程會佔著 port，讓後續測試連到舊行程、誤判成「程式改了沒生效」（見 `docs/06-ai-engineering/ai-log.md` 2026-09-17 的實際案例），下次啟動同 port 的服務前，先用 `Get-NetTCPConnection -LocalPort <port>` 確認沒有殘留
- 每個人的環境狀態是本機的，不會透過 git 同步；不要假設在別台機器、別位隊友身上也已經裝好同樣的工具
- README 的快速開始步驟是「不靠 AI 也能重現環境」的保底說明，AI 助理協助建環境時，動作要跟那份文件對得上，不要讓兩邊分岔
