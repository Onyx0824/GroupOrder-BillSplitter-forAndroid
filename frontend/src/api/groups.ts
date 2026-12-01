import type { components } from './schema';
import { request } from './http';

type GroupCreate = components['schemas']['GroupCreate'];
type GroupJoin = components['schemas']['GroupJoin'];
type SettleRequest = components['schemas']['SettleRequest'];
export type GroupRead = components['schemas']['GroupRead'];
export type GroupPreview = components['schemas']['GroupPreview'];
export type MemberCredential = components['schemas']['MemberCredential'];

export function listMyGroups(): Promise<GroupRead[]> {
  return request('/api/groups');
}

export function createGroup(payload: GroupCreate): Promise<GroupRead> {
  return request('/api/groups', { method: 'POST', body: payload });
}

export function previewGroup(inviteToken: string): Promise<GroupPreview> {
  return request(`/api/groups/invite/${encodeURIComponent(inviteToken)}`);
}

export function joinGroup(
  inviteToken: string,
  payload: GroupJoin,
): Promise<MemberCredential> {
  return request(`/api/groups/invite/${encodeURIComponent(inviteToken)}/join`, {
    method: 'POST',
    body: payload,
  });
}

export function closeGroup(groupId: number): Promise<GroupRead> {
  return request(`/api/groups/${groupId}/close`, { method: 'POST' });
}

export function getGroupSummary(
  groupId: number,
  memberToken?: string,
): Promise<GroupPreview> {
  return request(`/api/groups/${groupId}/summary`, { memberToken });
}

export function settleGroup(
  groupId: number,
  force = false,
): Promise<GroupRead> {
  const body: SettleRequest = { force };
  return request(`/api/groups/${groupId}/settle`, { method: 'POST', body });
}