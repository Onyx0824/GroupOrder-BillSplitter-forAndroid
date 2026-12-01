const MEMBER_TOKEN_KEY = 'grouporder.member-token.';

export function getActiveGroupId(): number | undefined {
  const value = localStorage.getItem('active_group_id');
  if (value === null) return undefined;
  const groupId = Number(value);
  return Number.isSafeInteger(groupId) && groupId > 0 ? groupId : undefined;
}

export function setActiveGroupId(groupId: number): void {
  localStorage.setItem('active_group_id', String(groupId));
}

export function saveMemberToken(groupId: number, token: string): void {
  localStorage.setItem(`${MEMBER_TOKEN_KEY}${groupId}`, token);
}

export function getMemberToken(groupId: number): string | undefined {
  return localStorage.getItem(`${MEMBER_TOKEN_KEY}${groupId}`) ?? undefined;
}

export function removeMemberToken(groupId: number): void {
  localStorage.removeItem(`${MEMBER_TOKEN_KEY}${groupId}`);
}