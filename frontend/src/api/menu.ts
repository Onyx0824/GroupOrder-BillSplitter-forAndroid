import type { components } from './schema';
import { request } from './http';

type MenuCreate = components['schemas']['MenuCreate'];
export type MenuConfirmRequest = components['schemas']['MenuConfirmRequest'];
type MenuItemCreate = components['schemas']['MenuItemCreate'];
export type MenuRead = components['schemas']['MenuRead'];
export type MenuRecognitionRead = components['schemas']['MenuRecognitionRead'];

export function createMenu(
  groupId: number,
  payload: MenuCreate,
): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu`, { method: 'POST', body: payload });
}

export function getMenu(
  groupId: number,
  memberToken?: string,
): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu`, { memberToken });
}

export function addMenuItem(
  groupId: number,
  payload: MenuItemCreate,
): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu/items`, {
    method: 'POST',
    body: payload,
  });
}

export function updateMenuItem(
  groupId: number,
  itemId: number,
  payload: MenuItemCreate,
): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu/items/${itemId}`, {
    method: 'PUT',
    body: payload,
  });
}

export function deleteMenuItem(groupId: number, itemId: number): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu/items/${itemId}`, {
    method: 'DELETE',
  });
}

export function recognizeMenu(
  groupId: number,
  image: File,
): Promise<MenuRecognitionRead> {
  const form = new FormData();
  form.append('image', image);
  return request(`/api/groups/${groupId}/menu/recognize`, {
    method: 'POST',
    body: form,
  });
}

export function confirmMenu(
  groupId: number,
  payload?: MenuConfirmRequest,
): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu/confirm`, {
    method: 'POST',
    ...(payload === undefined ? {} : { body: payload }),
  });
}

export function reopenMenu(groupId: number): Promise<MenuRead> {
  return request(`/api/groups/${groupId}/menu/reopen`, { method: 'POST' });
}

export function deleteMenu(groupId: number): Promise<void> {
  return request(`/api/groups/${groupId}/menu`, { method: 'DELETE' });
}
