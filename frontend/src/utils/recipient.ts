// 代訂名稱在前後端之間怎麼對應（UX 計畫問題 8）。
//
// 後端的 order_item.recipient_name 用 null 代表「下單者自己」，
// 畫面上則顯示成「自己」。兩邊的換算集中在這裡，
// 不要在各頁面各自判斷 `=== '自己'`，免得哪天改字樣時漏掉一處。
export const SELF_LABEL = '自己';

// 畫面上的身分 → 送給後端的 recipient_name
export function toRecipientName(identity: string): string | null {
  return identity === SELF_LABEL ? null : identity;
}

// 後端的 recipient_name → 畫面上的身分
export function toIdentity(recipientName: string | null | undefined): string {
  return recipientName ?? SELF_LABEL;
}

// 列表裡接在品項後面的「（替 小明）」；自己的份不加
export function recipientSuffix(recipientName: string | null | undefined, isZh: boolean): string {
  if (!recipientName) return '';
  return isZh ? `（替 ${recipientName}）` : ` (for ${recipientName})`;
}
