// 畫面多久自動跟伺服器同步一次（ADR-0013：用輪詢，不用 WebSocket／SSE）。
//
// 只有「會因為別人的動作而改變」的資料才需要輪詢：
// 團長等團員點餐、團員等團長截單或確認收款。
// 自己正在填的表單（拆帳設定、帳單核對、菜單編輯）不輪詢——
// 那些資料只有自己會改，改完 mutation 會主動 invalidate。
//
// 分頁切到背景時 TanStack Query 預設會暫停輪詢（refetchIntervalInBackground: false），
// 所以手機鎖屏或切去別的 App 不會偷跑流量；切回來時由全域的 refetchOnWindowFocus 立刻補一次。
export const LIVE_REFRESH_MS = {
  // 團長正在等很多人：訂單總覽、店家總覽、收款追蹤
  busy: 10_000,
  // 團員在等團長：我要付多少、我的訂單、點餐頁的團長彙總
  waiting: 15_000,
  // 很少變：團的狀態（截單／結案）、團清單、菜單
  rare: 30_000,
} as const;
