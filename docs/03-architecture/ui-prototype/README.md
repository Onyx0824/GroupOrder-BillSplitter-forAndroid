# UI 原型（Figma 設計匯出）

組員以 Figma 設計、匯出成靜態 HTML／CSS／JS 的**可點擊原型**，2026-09-28 放進專案。

⚠️ **這不是正式程式碼**。正式前端在 `frontend/`（React ＋ MUI）。這個資料夾的角色是**設計圖**：
正式前端的外觀照這份原型做，但資料、流程、規則一律以需求文件為準。

## 怎麼看

直接用瀏覽器打開 `index.html` 即可，不需要啟動任何服務。
左下角的月亮圖示切換深色模式，右下角「中文」切換語言。

📌 所有資料都是 `mockData.js` 的假資料，存在瀏覽器的 localStorage，**沒有連後端**。
頁面切換靠 `window.location`，所以點到沒有連結的按鈕不會有反應，那是正常的。

## 跟正式前端的對應

| 需求畫面（問題定義 5.3） | 原型頁面 | 正式前端 |
|---|---|---|
| 1. 註冊／登入 | `index.html`、`signup.html` | `LoginPage` |
| 2. 我的點餐團 | `my-group.html` | `GroupsPage` |
| 3. 建立點餐團 | `create-group.html` | `GroupsPage`（建團表單） |
| 4. 菜單建立與維護 | `menu-builder.html` | `MenuPage` |
| 5. 訂單總覽 | `order-board.html`、`store-summary.html` | `OrderBoardPage` |
| 6. 發票明細與比對 | `invoice-match.html` | `BillingPage` ① |
| 7. 拆帳設定與結果 | `split-settings.html` | `BillingPage` ② |
| 8. 收款追蹤 | `payment-tracking.html` | （D 階段，尚未實作） |
| 9. 加入點餐團 | `join-group.html` | `JoinPage` |
| 10. 點餐入口 | `order-entry.html` | `OrderPage` |
| 11. 訂單草稿 | `order-draft.html` | `OrderPage`（編輯模式） |
| 12. 我的訂單 | `my-orders.html` | `OrderPage` |
| 13. 我要付多少 | `my-payment.html` | `OrderPage`（應付金額卡片） |

## 採用了什麼

- **視覺風格**：毛玻璃卡片、青綠色底、大圓角、深色模式 → 做成 MUI 主題（`frontend/src/theme.ts`），全站一次套用
- **底部導覽列**、**中英切換**、**QR Code 邀請**、**看板倒數計時**、**下單總表**（`store-summary.html`）→ 陸續實作

## ⚠️ 刻意沒有照做的地方

原型是設計時隨手填假資料做的，以下幾處與需求規格或無障礙規範不同。**實作一律以規格為準，原型不用改**。

| 原型裡的做法 | 正式前端怎麼做 | 依據 |
|---|---|---|
| `<meta viewport>` 加了 `user-scalable=no, maximum-scale=1.0`（禁止手勢縮放） | **不禁止縮放** | 視力不好的使用者需要放大文字（WCAG 1.4.4） |
| 固定 414px 寬，加一個模擬手機瀏海的 `.notch` | 手機優先，但桌機也要完整；不畫瀏海 | NFR-02a、ADR-0010 |
| 次要文字色 `#556b6f` | 調深，讓毛玻璃卡片上的小字對比度達標 | WCAG AA 對比 4.5:1（實測見 `theme.ts` 註解） |
| 拆帳規則可選「按比例／均分」，每項費用各自選 | v1 只有**平均分** | TBD-02（2026-09-17 訪談定案） |
| 飲料的「大小／冰量／甜度」是固定欄位 | 影響價格的差異（大杯／中杯）是**不同品項**；不影響價格的寫在備註 | 物件設計 v0.2 |
| 團員有跨團的「歷史訂單」 | 團員沒有帳號，系統無法知道他參加過哪些團 | NFR-01、ADR-0007 |
| 登入頁有「忘記密碼」 | 不做（需要寄信服務，需求沒有） | — |
| 金額用 `$` | 統一用「元」 | `frontend/src/lib/money.ts` |
