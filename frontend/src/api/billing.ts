import type { components } from './schema';
import { request } from './http';

type InvoiceUpsert = components['schemas']['InvoiceUpsert'];
export type InvoiceRead = components['schemas']['InvoiceRead'];
export type SplitBoardRead = components['schemas']['SplitBoardRead'];
export type MySplitRead = components['schemas']['MySplitRead'];

export function saveInvoice(
  groupId: number,
  payload: InvoiceUpsert,
): Promise<InvoiceRead> {
  return request(`/api/groups/${groupId}/invoice`, {
    method: 'PUT',
    body: payload,
  });
}

export function getInvoice(groupId: number): Promise<InvoiceRead> {
  return request(`/api/groups/${groupId}/invoice`);
}

export function calculateSplit(groupId: number): Promise<SplitBoardRead> {
  return request(`/api/groups/${groupId}/split`, { method: 'POST' });
}

export function getSplitBoard(groupId: number): Promise<SplitBoardRead> {
  return request(`/api/groups/${groupId}/split`);
}

export function getMySplit(
  groupId: number,
  memberToken?: string,
): Promise<MySplitRead> {
  return request(`/api/groups/${groupId}/split/mine`, { memberToken });
}