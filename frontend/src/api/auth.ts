import type { components } from './schema';
import { request } from './http';

type UserCreate = components['schemas']['UserCreate'];
type UserLogin = components['schemas']['UserLogin'];
export type UserRead = components['schemas']['UserRead'];
export type ActorRead = components['schemas']['ActorRead'];

export function register(payload: UserCreate): Promise<UserRead> {
  return request('/api/auth/register', { method: 'POST', body: payload });
}

export function login(payload: UserLogin): Promise<UserRead> {
  return request('/api/auth/login', { method: 'POST', body: payload });
}

export function logout(): Promise<void> {
  return request('/api/auth/logout', { method: 'POST' });
}

export function getCurrentActor(memberToken?: string): Promise<ActorRead> {
  return request('/api/auth/me', { memberToken });
}