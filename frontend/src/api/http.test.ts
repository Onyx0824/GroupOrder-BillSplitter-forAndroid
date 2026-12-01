import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError, request } from './http';

describe('request', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('sends JSON with the member token and same-origin credentials', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ id: 3 }), {
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await expect(
      request<{ id: number }>('/api/groups', {
        method: 'POST',
        body: { name: 'Lunch' },
        memberToken: 'member-secret',
      }),
    ).resolves.toEqual({ id: 3 });

    const [, init] = fetchMock.mock.calls[0]!;
    const headers = new Headers(init?.headers);
    expect(init?.credentials).toBe('same-origin');
    expect(headers.get('Accept')).toBe('application/json');
    expect(headers.get('Content-Type')).toBe('application/json');
    expect(headers.get('X-Member-Token')).toBe('member-secret');
    expect(init?.body).toBe(JSON.stringify({ name: 'Lunch' }));
  });

  it('passes FormData through without setting Content-Type', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      new Response(JSON.stringify({ items: [] }), {
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const form = new FormData();
    form.append('image', new File(['image'], 'menu.jpg', { type: 'image/jpeg' }));

    await request('/api/groups/1/menu/recognize', {
      method: 'POST',
      body: form,
    });

    const [, init] = fetchMock.mock.calls[0]!;
    const headers = new Headers(init?.headers);
    expect(init?.body).toBe(form);
    expect(headers.has('Content-Type')).toBe(false);
  });

  it('returns undefined for a no-content response', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(null, { status: 204 })));

    await expect(request<void>('/api/auth/logout', { method: 'POST' })).resolves.toBeUndefined();
  });

  it('converts FastAPI errors to ApiError', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn<typeof fetch>().mockResolvedValue(
        new Response(JSON.stringify({ detail: 'email 或密碼錯誤' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        }),
      ),
    );

    await expect(request('/api/auth/login')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      message: 'email 或密碼錯誤',
    } satisfies Partial<ApiError>);
  });
});
