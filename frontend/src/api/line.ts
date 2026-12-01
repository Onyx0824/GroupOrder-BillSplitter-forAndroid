import type { components } from './schema';
import { request } from './http';

export type LineGroupBindingStart = components['schemas']['LineGroupBindingStartRead'];
export type LineMemberLinkStart = components['schemas']['LineMemberLinkStartRead'];

export function startLineGroupBinding(groupId: number): Promise<LineGroupBindingStart> {
  return request(`/api/groups/${groupId}/line/group-binding`, { method: 'POST' });
}

export function unlinkLineGroup(groupId: number): Promise<void> {
  return request(`/api/groups/${groupId}/line/group-binding`, { method: 'DELETE' });
}

export function startLineMemberLink(
  groupId: number,
  memberToken: string,
): Promise<LineMemberLinkStart> {
  return request(`/api/groups/${groupId}/line/member-link`, {
    method: 'POST',
    memberToken,
  });
}

export function unlinkLineMember(
  groupId: number,
  memberToken: string,
): Promise<void> {
  return request(`/api/groups/${groupId}/line/member-link`, {
    method: 'DELETE',
    memberToken,
  });
}
