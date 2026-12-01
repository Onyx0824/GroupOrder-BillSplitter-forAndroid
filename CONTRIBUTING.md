# 開發規範 CONTRIBUTING

這份是**給組員看的**。給 AI 助理的版本在 [AGENTS.md](AGENTS.md)——兩份規則一致，只是讀者不同。

---

## 1. 環境設定（第一次）

```bash
git clone https://github.com/<帳號>/GroupOrder-BillSplitter.git
```

```bash
python -m venv .venv
```

```bash
.\.venv\Scripts\Activate.ps1
```

⚠️ 若出現「無法載入檔案，因為這個系統上已停用指令碼執行」，是 Windows 預設的安全限制，執行一次這行即可：

```bash
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

`-Scope CurrentUser` 表示只影響你的帳號，不動到整台機器。

⚠️ **後端指令一律要先切到 `backend/`**——`pyproject.toml`、`alembic.ini`
都在那裡，它們用相對路徑運作，在根目錄跑會找不到設定。

```bash
cd backend
```

```bash
pip install -r requirements.txt
```

> 💡 `.venv` 建在 repo 根目錄、指令在 `backend/` 跑，兩者不衝突——
> `Activate.ps1` 啟動之後，不管切到哪個資料夾都是同一份虛擬環境。

複製 `.env.example` 成 `.env` 並填入真值。**`.env` 絕對不要 commit。**

---

## 2. 每天的工作循環

```
① git switch main ; git pull       開工前先拉最新，避免從舊版本長出分支
② git switch -c feat/<簡述>        開分支（不必先開 issue，見第 3 節）
③ 寫 code ＋ 測試 → git commit
④ git push -u origin feat/<簡述>
⑤ GitHub 開 PR → 隊友 review → CI 綠燈 → merge
⑥ git switch main ; git pull       ← 收尾第一步
⑦ git branch -d feat/<簡述>        ← 收尾第二步，刪掉本機分支
```

⚠️ **⑥⑦ 是最常被漏掉的兩步。** 只做到 ⑤ 的話，GitHub 上是乾淨的
（repo 已設定 Automatically delete head branches，merge 後遠端分支會自動消失），
但你本機會一直累積死掉的分支，久了就分不出哪條還活著。

`git branch -d` 用小寫 `-d`：**分支若還沒 merge，git 會拒絕刪並警告你**。
大寫 `-D` 是強制刪除、不檢查，⚠️ 那個不要用——沒 merge 的 commit 刪掉就沒有任何
分支指著它們，救回來很麻煩。

想知道現在有哪些分支、各自跟遠端差多少：

```bash
git branch -vv
```

### 什麼時候可以安全刪掉分支？

看 GitHub 的 Branches 頁面（repo 首頁 → Branches），每條分支都有 **Ahead / Behind**：

| 欄位 | 意思 |
|---|---|
| **Ahead** | 這條分支上有幾個 commit 是 `main` **沒有**的 |
| **Behind** | `main` 上有幾個 commit 是這條分支沒有的 |

**`Ahead = 0` 就代表它的內容 main 全都有了，刪掉不會少任何一行程式碼。**
分支只是一張貼在某個 commit 上的便利貼，撕掉便利貼不會刪掉 commit。

⚠️ 反過來說，**`Ahead` 不是 0 就不要刪**——那些 commit 只有這張便利貼指著。

### 常用指令

每天開工前，先把主線拉到最新：

```bash
git switch main; git pull
```

開一條新分支（`-c` 是 create）：

```bash
git switch -c feat/menu-parser
```

提交（`commit` 只存在你自己電腦，還沒上傳）：

```bash
git add .
```

```bash
git commit -m "feat(menu): 加入菜單文字解析"
```

推上 GitHub（同一條分支第一次要加 `-u`）：

```bash
git push -u origin feat/menu-parser
```

---

## 3. 分支命名

| 類型 | 格式 | 例 |
|---|---|---|
| 新功能 | `feat/<簡述>` | `feat/menu-parser` |
| 修 bug | `fix/<簡述>` | `fix/rounding-error` |
| 只改文件 | `docs/<簡述>` | `docs/update-srs` |
| 雜項 | `chore/<簡述>` | `chore/bump-python` |

直接在本機開就好，不必先去 GitHub 開 issue：

```bash
git switch main          # 先回到 main
git pull                 # 拉最新的，避免從舊版本長出分支
git switch -c feat/menu-parser   # -c = create，建立並切過去
```

**為什麼不強制用 issue 編號**：issue 的價值在「陌生人協作、長期追蹤待辦」，我們是面對面就能分工的小組，強制開 issue 只會讓大家嫌麻煩然後偷偷不照做——規則寫了沒人遵守，比沒寫更糟。專案管理的交付證據由 `docs/01-project-management/01_專案路線圖.md` 負責，不靠 issue 列表。

真的需要 issue 的時機只有一種：**現在不做、但不想忘記**的事（發現一個 bug 但手上有別的工作）。那種情況就去開 issue 當備忘，分支名可以寫成 `fix/12-rounding-error` 把編號帶上，但這是選用不是規定。

⚠️ **分支壽命上限 3 天。** 開太久會跟 main 差太多，合併時衝突會爆炸。

---

## 4. Commit 訊息

格式：`類型(範圍): 說明`（類型用英文，**說明寫中文**）

```
feat(settlement): 加入尾差歸屬規則
fix(auth): 修正團員 token 可存取他團訂單的漏洞
docs(srs): 補上 UC-03 的替代流程
test(settlement): 補拆帳總額不變式的 property test
refactor(menu): 把草稿校正邏輯抽成獨立服務
chore(ci): 加入 mypy 型別檢查
```

**為什麼要規範**：期末要報告「期中之後做了哪些改進」，照類型撈就有現成答案：

```bash
git log --grep="^refactor" --oneline
```

---

## 5. Pull Request 規則

- 一個 PR **不要超過 400 行改動**——超過就沒人 review 得動，review 會變成蓋章
- PR 描述照模板填，**AI 使用紀錄那一欄不可留空**（那是文件 (g) 的素材，事後補等於編造）
- 至少一位隊友 approve
- CI 綠燈
- merge 後刪掉分支

⚠️ **push 完要去 GitHub 的 Actions 分頁看一眼**。2026-09-17 發生過 CI 紅了好幾個 commit 都沒人注意到——因為本機是綠的，大家就沒去看。本機綠燈不代表 CI 綠燈（環境、Python 版本、指令呼叫方式都可能不同）。

### Code review 看什麼

| 看 | 不看 |
|---|---|
| 商業邏輯對不對 | 縮排、空白（ruff 會管） |
| 有沒有測試、測得夠不夠 | 個人風格偏好 |
| 邊界與例外有沒有處理 | 變數名稱好不好聽（除非真的會誤解） |
| 有沒有違反 AGENTS.md 的硬規則 | |

---

## 6. ⚠️ 危險指令與救援

| 情況 | 指令 | 危險度 |
|---|---|---|
| 還沒 commit，想丟掉某檔案的修改 | `git restore <檔案>` | ⚠️ 修改救不回來 |
| 已 `git add`，想退回未暫存 | `git restore --staged <檔案>` | 安全 |
| 已 commit 且 push，想撤銷 | `git revert <commit-id>` | **安全**，產生反向 commit，歷史保留 |
| 丟掉所有未 commit 的修改 | `git reset --hard` | ⚠️⚠️ **救不回來** |
| 覆蓋遠端歷史 | `git push --force` | ⚠️⚠️⚠️ **隊友的 commit 會消失。全組禁用** |

**合併衝突不可怕。** 它只是兩個人改了同一行，git 不知道要留哪個，所以把兩個版本都標出來請你決定。打開檔案會看到 `<<<<<<<` 和 `>>>>>>>`，刪掉不要的那段和標記，存檔，`git add` 之後 `git commit` 即可。

**⚠️ 誤把密碼 commit 上去了**：只要 push 出去就當作**已經外洩**。第一件事是去把那組金鑰作廢重發，不是想辦法清歷史——從 git 歷史徹底移除很麻煩而且不保證乾淨。

---

## 7. 分工原則

**按垂直功能切，不按技術層切。** 每人負責一條完整的 use case，從資料表做到畫面。

按技術層切（A 做前端、B 做後端、C 做資料庫）會導致互相等待，而且需求一改三個人都要改。

前提：**共用地基必須先有一個人做完**（資料表、驗證管線、頁面樣板），其他人才平行開工。

### 兩個兼任角色

| 角色 | 職責 |
|---|---|
| 整合負責人 | 管 `main` 分支、CI、開發環境、merge 順序 |
| 文件負責人 | 確保七份文件格式一致、版本同步；不是他一個人寫，是他負責 review |

**測試不是某個人的事——誰寫功能誰寫測試。**

### 平行開發時會撞在一起的地方

目錄是按層分的（`models/`、`schemas/`、`services/`、`routers/`），
而**每一層裡面是一個功能一個檔案**，所以四個人做不同功能本來就不會碰到彼此的檔案。

真正會撞的只有這幾處：

| 位置 | 程度 | 怎麼處理 |
|---|---|---|
| `backend/app/main.py` | 低 | 每人加一行 `include_router`，衝突好解 |
| `backend/app/models/__init__.py` | 低 | 每人加一行 import |
| `frontend/src/App.tsx` | 低 | 每人加一條路由 |
| `frontend/src/api/` | 低 | **一個功能一個檔案**，不要全部塞進 `client.ts` |
| `backend/migrations/versions/` | ⚠️ **高** | 見下方 |

#### ⚠️ Alembic 是最容易出事的地方

兩個人同時產生 migration，兩份都會寫 `down_revision = "同一個版本"`，
資料庫的版本歷史就分岔成**兩個 head**，`alembic upgrade head` 會直接報錯
說不知道要走哪一條。

**這不是文字衝突**——git 完全合得起來，CI 上才會爆，而且錯誤訊息不會說
「有人跟你同時改了資料表」。

怎麼處理：

1. **動工前先在群組問一句「有人在改資料表嗎」**，能完全避開
2. 真的撞到了：等對方先 merge，然後把自己那份 migration 的
   `down_revision` 改成對方的 revision id，重跑 `alembic upgrade head`
   與 `alembic downgrade -1` 驗證一次
3. ⚠️ 不要兩份都留著不管——那會讓所有隊友的資料庫都升不上去

---

## 8. 文件規則

- 文件用 Markdown 寫在 `docs/` 裡，交件前才轉 Word 或 PDF
- **文件改動與程式改動放在同一個 PR**
- 圖用 Mermaid 寫進 Markdown（GitHub 與 Obsidian 都能直接渲染）
- ⚠️ **不要用 `檔名_v2.md`、`檔名.bak` 這種方式做版本管理**——git 的歷史就是版本，多留一份反而不知道哪份是最新的

---

## 9. 開發環境分層

專案裡有兩種開發方式，挑一種，**不要兩種同時開著**（會搶 8000 port）：

| 方式 | 怎麼跑 | 適合誰 |
|---|---|---|
| **方法一：全部用 Docker（推薦）** | `docker compose up -d`，一行指令啟動資料庫＋App | 不想裝 Python、只想跑起來改程式的人 |
| **方法二：App 用本機 `.venv`** | `docker compose up -d db`（只開資料庫）＋本機 venv 跑 `uvicorn` | 想用 IDE 附加除錯器（斷點）的人 |

兩種方式的差異與為什麼保留兩條路，見 `docs/adr/0004-containerize-app-for-local-dev.md`。除此之外還有 `uv`（BMAD 技能用）這一層：

| 環境 | 用途 | 什麼時候要處理 |
|---|---|---|
| `uv`（BMAD 技能用） | 只給 `.agents/skills/bmad*` 這些 BMAD 工具腳本用，跟你寫的 App 程式碼無關 | 想用 BMAD 的技能（例如叫 Winston 討論架構）才需要 |

⚠️ **測試完手動起的背景行程（`uvicorn`、`nohup` 這類）收工前一定要關乾淨**——今天就實際發生過：Wave 1 驗證時開的一個測試用行程沒關掉，之後改程式碼一直看起來「沒生效」，其實是連到那個殘留的舊行程，白白排查了一輪。關掉的方法：`Ctrl+C`，或關掉開它的終端機視窗。

**BMAD 不用另外幫它建虛擬環境。** 它的腳本自己宣告需要的 Python 版本，`uv run` 執行時會自動生一個一次性的隔離環境，用完即丟，不用 `activate` 任何東西。

**想用 BMAD 但電腦還沒裝 `uv`**：

```bash
winget install --id=astral-sh.uv -e
```

這跟 `.venv` 是分開的兩件事——裝了 `uv` 不代表 App 的套件裝好了，還是要照第 1 節建 `.venv`。

**用 Cursor、Copilot 等非 Claude Code 的工具，理論上也能用 BMAD 這些技能**——`.agents/skills/` 是跨工具通用格式，`git pull` 下來就有，在自己電腦上對這個 repo 跑一次 `npx skills add bmad-code-org/BMAD-METHOD`，理論上會偵測你用的工具並生出對應的轉接資料夾。⚠️ 這件事目前還沒實際拿別的工具驗證過，如果你試了發現不是這樣，跟大家說一聲再一起調整。
