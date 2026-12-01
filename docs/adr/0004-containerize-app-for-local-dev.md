# ADR-0004：把 App 也接進 docker-compose，本機開發改成單一指令啟動

**狀態**：已決定
**日期**：2026-09-17

---

## 決策

`docker-compose.yml` 新增 `app` service，用專案既有的 `Dockerfile` 建置，但開發模式蓋掉正式啟動指令，改用 `uvicorn --reload`，並把本機的 `app/`、`migrations/`、`alembic.ini` 用 bind mount 掛進容器。效果：

```bash
docker compose up -d
```

一行指令就能啟動「資料庫 + App」整個系統，隊友的電腦**不再需要安裝 Python、建立 venv、`pip install`**——只要有 Docker。程式碼還是放在本機用平常的編輯器改，改完存檔容器內的 uvicorn 會自動熱重載，開發手感跟原本用 venv 幾乎一樣。

原本用 venv 直接在主機跑 `uvicorn` 的方式（README 目前的 Quick Start）**仍然保留**，兩條路徑並存：想要 IDE 直接附加除錯（debugger attach）的人可以繼續用 venv；只想要「跑起來改一改」的人可以直接用 docker-compose。

---

## 為什麼

今天實際驗證 Wave 1 環境骨架時，連續在**兩層**踩到「App 直接跑在主機上」才會發生的問題：

1. `alembic.ini` 在繁體中文 Windows 上因為 locale 編碼（cp950）讀不了 UTF-8 中文註解
2. 這台機器上有一個跟本專案無關的原生 `postgres.exe` 佔用主機的 5432 port，導致連線打到錯的地方
3.（本次新增測試時又踩到第三個同類問題：先前驗證 Wave 1 用 `nohup uvicorn` 開的行程沒清乾淨，殘留佔用 8000 port，讓後續測試以為熱重載失效，實際上是連錯行程）

這三個問題的共同點是：**主機的既有狀態（locale、其他軟體、殘留行程）會滲透進開發環境**，容器化程度愈低，愈容易把主機的雜訊誤認為專案本身的 bug。這對整個團隊是實質風險——任何隊友的電腦都可能有各自的「殘留 postgres」「特殊 locale」，不容易在自己電腦上重現別人回報的問題。

把 App 也裝進容器，等於把「這個專案需要的執行環境」完整鎖進 Dockerfile／docker-compose.yml 這兩個檔案裡，跟主機狀態的耦合降到最低。

---

## 考慮過的其他做法

### A. 維持現狀（只有資料庫在 Docker，App 用 venv）

優點：本機除錯（IDE 中斷點）比較直覺；不用學 bind mount、docker-compose 多 service 的寫法。

否決理由：今天的三個問題已經證明主機環境差異是真實成本，不是假設性風險；而且新做法**沒有拿掉**用 venv 開發的選項，只是多開一條路，沒有否決 A 原本的優點。

### B. 完全捨棄 venv，只留 docker-compose 這一條路

優點：只需要維護一種開發方式，文件更單純。

否決理由：docker-compose 裡的 debug 體驗（附加除錯器到容器內的行程）比本機 venv 麻烦，對還在熟悉工具鏈的團隊來說是額外門檻；沒有證據顯示現在就需要強制大家改變習慣，先讓兩條路並存，之後真的發現 venv 這條路沒人用再收斂。

---

## 後果

- `docker-compose.yml` 新增 `app` service，`DATABASE_URL` 在容器內走 Docker 內部網路（`db:5432`），跟主機直接用 venv 時的 `localhost:5433` 不同，兩者都已在對應設定裡寫死區分，不會混淆
- README 快速開始要同時說明兩條路徑，避免有人照著 venv 那段做結果又同時開了 docker-compose 的 app service，兩邊搶 8000 port
- 團隊需要養成習慣：**測試完手動起的背景行程（`nohup`、`&` 這類）一定要確實關掉**，不然會製造出跟今天一樣的假象問題，見 `docs/06-ai-engineering/ai-log.md` 對應紀錄

---

## 待確認

- 若之後發現 bind mount 在某些隊友的機器上效能不佳（Windows 上 Docker Desktop 的檔案系統掛載效能不一定穩定），需要重新評估要不要保留這個模式
