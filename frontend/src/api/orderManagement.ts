import type { components } from './schema';
import { request } from './http';

export type OrderDraftSummary = components['schemas']['OrderDraftSummaryRead'];
export type OrderItemDetails = components['schemas']['OrderItemDetailsRead'];
export type OrderItemDetailEntry = components['schemas']['OrderItemDetailEntryRead'];
export type OrderItemLeaderUpdate = components['schemas']['OrderItemLeaderUpdate'];
export type OrderDraftBatchSubmit = components['schemas']['OrderDraftBatchSubmitRead'];

export function getOrderItemDraftSummary(groupId: number): Promise<OrderDraftSummary> {
  return request(`/api/groups/${groupId}/orders/item-summary`);
}

export function getOrderItemDetails(groupId: number, menuItemId: number): Promise<OrderItemDetails> {
  return request(`/api/groups/${groupId}/orders/items/${menuItemId}/details`);
}

export function updateDraftOrderItem(
  groupId: number,
  orderItemId: number,
  payload: OrderItemLeaderUpdate,
): Promise<OrderItemDetailEntry> {
  return request(`/api/groups/${groupId}/orders/items/${orderItemId}`, {
    method: 'PATCH',
    body: payload,
  });
}

export function deleteDraftOrderItem(groupId: number, orderItemId: number): Promise<void> {
  return request(`/api/groups/${groupId}/orders/items/${orderItemId}`, { method: 'DELETE' });
}

export function submitAllDraftOrders(groupId: number): Promise<OrderDraftBatchSubmit> {
  return request(`/api/groups/${groupId}/orders/drafts/submit`, { method: 'POST' });
}
