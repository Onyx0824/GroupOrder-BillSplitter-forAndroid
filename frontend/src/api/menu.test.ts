import { afterEach, describe, expect, it, vi } from 'vitest';
import { confirmMenu, recognizeMenu } from './menu';

function jsonResponse(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('menu API client', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('posts the selected image as multipart field image', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ items: [], warnings: [], unresolved_texts: [] }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const image = new File(['menu-image'], 'menu.jpg', { type: 'image/jpeg' });

    await recognizeMenu(7, image);

    const [path, init] = fetchMock.mock.calls[0]!;
    expect(path).toBe('/api/groups/7/menu/recognize');
    expect(init?.method).toBe('POST');
    const body = init?.body;
    expect(body).toBeInstanceOf(FormData);
    if (!(body instanceof FormData)) throw new Error('expected FormData body');
    expect(body.get('image')).toBe(image);
    expect(new Headers(init?.headers).has('Content-Type')).toBe(false);
  });

  it('omits the request body for legacy confirm calls', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ status: 'CONFIRMED', items: [] }),
    );
    vi.stubGlobal('fetch', fetchMock);

    await confirmMenu(8);

    const [path, init] = fetchMock.mock.calls[0]!;
    expect(path).toBe('/api/groups/8/menu/confirm');
    expect(init?.method).toBe('POST');
    expect(init?.body).toBeUndefined();
    expect(new Headers(init?.headers).has('Content-Type')).toBe(false);
  });

  it('sends a JSON payload when confirming recognized items', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(
      jsonResponse({ status: 'CONFIRMED', items: [] }),
    );
    vi.stubGlobal('fetch', fetchMock);
    const payload = {
      source: 'PHOTO' as const,
      items: [{ name: '雞腿便當', price_int: 120 }],
    };

    await confirmMenu(9, payload);

    const [, init] = fetchMock.mock.calls[0]!;
    expect(init?.body).toBe(JSON.stringify(payload));
    expect(new Headers(init?.headers).get('Content-Type')).toBe(
      'application/json',
    );
  });
});
