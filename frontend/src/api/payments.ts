import type { components } from './schema';
import { request } from './http';

type PaymentAccountUpdate = components['schemas']['PaymentAccountUpdate'];
type PaymentReport = components['schemas']['PaymentReport'];
export type PaymentBoardRead = components['schemas']['PaymentBoardRead'];
export type MyPaymentRead = components['schemas']['MyPaymentRead'];

export function getPaymentBoard(groupId: number): Promise<PaymentBoardRead> {
  return request(`/api/groups/${groupId}/payments`);
}

export function updatePaymentAccount(
  groupId: number,
  payload: PaymentAccountUpdate,
): Promise<PaymentBoardRead> {
  return request(`/api/groups/${groupId}/payment-account`, {
    method: 'PUT',
    body: payload,
  });
}

export function markPaymentPaid(
  groupId: number,
  paymentId: number,
): Promise<PaymentBoardRead> {
  return request(`/api/groups/${groupId}/payments/${paymentId}/paid`, {
    method: 'POST',
  });
}

export function markPaymentUnpaid(
  groupId: number,
  paymentId: number,
): Promise<PaymentBoardRead> {
  return request(`/api/groups/${groupId}/payments/${paymentId}/unpaid`, {
    method: 'POST',
  });
}

export function reportTransfer(
  groupId: number,
  payload: PaymentReport,
  memberToken?: string,
): Promise<MyPaymentRead> {
  return request(`/api/groups/${groupId}/payments/mine/report`, {
    method: 'POST',
    body: payload,
    memberToken,
  });
}