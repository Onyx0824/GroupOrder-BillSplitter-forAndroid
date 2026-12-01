// 組出團員用的邀請連結（?page=join-group&invite=...），「我的點餐團」與「餐團總覽」共用
export function buildInviteUrl(inviteToken: string): string {
  const inviteUrl = new URL(window.location.href);
  inviteUrl.search = '';
  inviteUrl.hash = '';
  inviteUrl.searchParams.set('page', 'join-group');
  inviteUrl.searchParams.set('invite', inviteToken);
  return inviteUrl.toString();
}

// 複製邀請連結；瀏覽器不給複製（例如非 HTTPS、權限被拒）時改跳出視窗讓使用者手動複製
export async function copyInviteUrl(inviteToken: string, isZh: boolean): Promise<boolean> {
  const url = buildInviteUrl(inviteToken);
  try {
    await navigator.clipboard.writeText(url);
    return true;
  } catch {
    window.prompt(isZh ? '無法自動複製，請手動複製邀請連結：' : 'Copy this invite link:', url);
    return false;
  }
}
