import type { components } from './schema';
import { request } from './http';

type OrderUpsert = components['schemas']['OrderUpsert'];
export type OrderRead = components['schemas']['OrderRead'];
export type OrderBoardRead = components['schemas']['OrderBoardRead'];

export function saveMyOrder(
  groupId: number,
  payload: OrderUpsert,
  memberToken?: string,
): Promise<OrderRead> {
  return request(`/api/groups/${groupId}/orders/mine`, {
    method: 'PUT',
    body: payload,
    memberToken,
  });
}

export function getMyOrder(
  groupId: number,
  memberToken?: string,
): Promise<OrderRead> {
  return request(`/api/groups/${groupId}/orders/mine`, { memberToken });
}

export function submitMyOrder(
  groupId: number,
  memberToken?: string,
): Promise<OrderRead> {
  return request(`/api/groups/${groupId}/orders/mine/submit`, {
    method: 'POST',
    memberToken,
  });
}

export function cancelMyOrder(
  groupId: number,
  memberToken?: string,
): Promise<OrderRead> {
  return request(`/api/groups/${groupId}/orders/mine/cancel`, {
    method: 'POST',
    memberToken,
  });
}

export function getOrderBoard(groupId: number): Promise<OrderBoardRead> {
  return request(`/api/groups/${groupId}/orders`);
}