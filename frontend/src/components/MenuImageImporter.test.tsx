import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { confirmMenu, recognizeMenu, type MenuRead } from '../api/menu';
import { prepareMenuImage, replaceObjectUrl } from '../utils/menuImage';
import { MenuImageImporter } from './MenuImageImporter';

vi.mock('../api/menu', () => ({
  confirmMenu: vi.fn(),
  recognizeMenu: vi.fn(),
}));

vi.mock('../utils/menuImage', () => ({
  prepareMenuImage: vi.fn(),
  replaceObjectUrl: vi.fn(),
}));

const recognition = {
  items: [
    { name: 'Milk Tea (Medium)', price_int: 50, source_text: 'M 50' },
    { name: 'Milk Tea (Large)', price_int: null, source_text: 'L unclear' },
  ],
  warnings: ['Add pearls +10 requires review'],
  unresolved_texts: ['Seasonal price'],
};

const confirmedMenu = {
  id: 1,
  group_id: 7,
  status: 'CONFIRMED' as const,
  source: 'PHOTO' as const,
  items: [{ id: 3, name: 'Milk Tea (Medium)', price_int: 50 }],
  order_item_count: 0,
  can_reopen: true,
  created_at: '2026-10-10T00:00:00Z',
  updated_at: '2026-10-10T00:00:00Z',
};

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise;
    reject = rejectPromise;
  });
  return { promise, resolve, reject };
}

describe('MenuImageImporter', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onConfirmed: ReturnType<typeof vi.fn<(menu: MenuRead) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onConfirmed = vi.fn<(menu: MenuRead) => void>();
    vi.mocked(prepareMenuImage).mockImplementation(async (file) => file);
    vi.mocked(replaceObjectUrl).mockReturnValue('blob:preview');
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  const renderImporter = async () => {
    await act(async () => {
      root.render(
        <MenuImageImporter groupId={7} isZh={false} onConfirmed={onConfirmed} />,
      );
    });
  };

  const selectFile = async (input: HTMLInputElement) => {
    const file = new File(['menu'], 'menu.png', { type: 'image/png' });
    Object.defineProperty(input, 'files', { value: [file], configurable: true });
    await act(async () => input.dispatchEvent(new Event('change', { bubbles: true })));
    return file;
  };

  const button = (label: string) =>
    Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find(
      (item) => item.textContent?.trim() === label,
    );

  const setInput = (input: HTMLInputElement, value: string) => {
    const valueSetter = Object.getOwnPropertyDescriptor(
      HTMLInputElement.prototype,
      'value',
    )?.set;
    valueSetter?.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };

  const recognize = async () => {
    vi.mocked(recognizeMenu).mockResolvedValueOnce(recognition);
    const upload = mountNode.querySelector<HTMLInputElement>('#menu-image-upload')!;
    await selectFile(upload);
    await act(async () => {
      button('Start recognition')?.click();
      await vi.waitFor(() => expect(recognizeMenu).toHaveBeenCalledOnce());
    });
    await act(async () => {
      await vi.waitFor(() =>
        expect(
          mountNode.querySelector<HTMLInputElement>('[aria-label="Item name 2"]')
            ?.value,
        ).toBe('Milk Tea (Large)'),
      );
    });
  };

  it('offers upload and camera paths, then prevents repeat recognition while pending', async () => {
    await renderImporter();
    const upload = mountNode.querySelector<HTMLInputElement>('#menu-image-upload')!;
    const camera = mountNode.querySelector<HTMLInputElement>('#menu-image-camera')!;
    expect(upload).not.toBeNull();
    expect(camera.getAttribute('capture')).toBe('environment');

    const prepared = await selectFile(camera);
    expect(prepareMenuImage).toHaveBeenCalledWith(expect.any(File));
    expect(recognizeMenu).not.toHaveBeenCalled();
    expect(mountNode.querySelector('img')?.getAttribute('src')).toBe('blob:preview');

    const pending = deferred<typeof recognition>();
    vi.mocked(recognizeMenu).mockReturnValueOnce(pending.promise);
    await act(async () => {
      button('Start recognition')?.click();
      button('Recognizing…')?.click();
    });

    expect(recognizeMenu).toHaveBeenCalledOnce();
    expect(recognizeMenu).toHaveBeenCalledWith(7, prepared);
    expect(button('Recognizing…')?.disabled).toBe(true);

    await act(async () => pending.resolve(recognition));
  });

  it('keeps warnings visible and requires uncertain prices to be corrected', async () => {
    await renderImporter();
    await recognize();

    expect(mountNode.textContent).toContain('Add pearls +10 requires review');
    expect(mountNode.textContent).toContain('Seasonal price');
    expect(mountNode.textContent).toContain('Price required');
    expect(mountNode.textContent).toContain('Correct 1 item before confirming');
    expect(button('Confirm menu')?.disabled).toBe(true);

    const price = mountNode.querySelector<HTMLInputElement>('[aria-label="Price 2"]')!;
    await act(async () => {
      setInput(price, '60');
    });
    expect(mountNode.textContent).not.toContain('Correct 1 item before confirming');
    expect(button('Confirm menu')?.disabled).toBe(false);

    await act(async () => button('Remove item 1')?.click());
    expect(mountNode.textContent).not.toContain('Milk Tea (Medium)');
    await act(async () => button('Add row')?.click());
    expect(mountNode.querySelectorAll('.menu-import-row')).toHaveLength(2);
  });

  it('blocks normalized duplicate names until corrected, then calls confirm', async () => {
    await renderImporter();
    vi.mocked(recognizeMenu).mockResolvedValueOnce({
      items: [
        { name: 'Milk Tea', price_int: 50, source_text: 'Milk Tea 50' },
        { name: ' milk   tea ', price_int: 60, source_text: 'Milk Tea 60' },
      ],
      warnings: [],
      unresolved_texts: [],
    });
    const upload = mountNode.querySelector<HTMLInputElement>('#menu-image-upload')!;
    await selectFile(upload);
    await act(async () => button('Start recognition')?.click());
    await act(async () => {
      await vi.waitFor(() =>
        expect(mountNode.textContent).toContain('Duplicate item name'),
      );
    });

    expect(button('Confirm menu')?.disabled).toBe(true);
    const secondName = mountNode.querySelector<HTMLInputElement>(
      '[aria-label="Item name 2"]',
    )!;
    await act(async () => setInput(secondName, 'Milk Tea (Large)'));
    expect(mountNode.textContent).not.toContain('Duplicate item name');
    expect(button('Confirm menu')?.disabled).toBe(false);

    vi.mocked(confirmMenu).mockResolvedValueOnce(confirmedMenu);
    await act(async () => button('Confirm menu')?.click());
    await act(async () => {
      await vi.waitFor(() => expect(confirmMenu).toHaveBeenCalledOnce());
    });
  });

  it('sends corrected candidates once and reports success', async () => {
    await renderImporter();
    await recognize();
    const price = mountNode.querySelector<HTMLInputElement>('[aria-label="Price 2"]')!;
    await act(async () => {
      setInput(price, '60');
    });
    const pending = deferred<typeof confirmedMenu>();
    vi.mocked(confirmMenu).mockReturnValueOnce(pending.promise);

    await act(async () => {
      button('Confirm menu')?.click();
      button('Confirming…')?.click();
    });

    expect(confirmMenu).toHaveBeenCalledOnce();
    expect(confirmMenu).toHaveBeenCalledWith(7, {
      source: 'PHOTO',
      items: [
        { name: 'Milk Tea (Medium)', price_int: 50 },
        { name: 'Milk Tea (Large)', price_int: 60 },
      ],
    });
    await act(async () => pending.resolve(confirmedMenu));
    expect(onConfirmed).toHaveBeenCalledWith(confirmedMenu);
  });

  it('shows recognition errors without clearing preview or edited candidates', async () => {
    await renderImporter();
    await recognize();
    const name = mountNode.querySelector<HTMLInputElement>('[aria-label="Item name 1"]')!;
    await act(async () => {
      setInput(name, 'Edited drink');
    });
    vi.mocked(recognizeMenu).mockRejectedValueOnce(new Error('Vision unavailable'));

    await act(async () => button('Start recognition')?.click());
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.textContent).toContain('Vision unavailable'));
    });

    expect(mountNode.querySelector('[role="alert"]')?.textContent).toContain(
      'Vision unavailable',
    );
    expect(mountNode.querySelector('img')?.getAttribute('src')).toBe('blob:preview');
    expect(name.value).toBe('Edited drink');
  });

  it('shows confirm errors without clearing preview or candidates', async () => {
    await renderImporter();
    await recognize();
    const price = mountNode.querySelector<HTMLInputElement>('[aria-label="Price 2"]')!;
    await act(async () => {
      setInput(price, '60');
    });
    vi.mocked(confirmMenu).mockRejectedValueOnce(new Error('Confirm failed'));

    await act(async () => button('Confirm menu')?.click());
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.textContent).toContain('Confirm failed'));
    });

    expect(mountNode.querySelector('[role="alert"]')?.textContent).toContain(
      'Confirm failed',
    );
    expect(mountNode.querySelector('img')?.getAttribute('src')).toBe('blob:preview');
    expect(price.value).toBe('60');
  });
});
