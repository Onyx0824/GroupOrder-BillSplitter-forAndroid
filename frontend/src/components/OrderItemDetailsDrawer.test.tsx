import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  deleteDraftOrderItem,
  getOrderItemDetails,
  updateDraftOrderItem,
} from '../api/client';
import { OrderItemDetailsDrawer } from './OrderItemDetailsDrawer';

vi.mock('../api/client', () => ({
  deleteDraftOrderItem: vi.fn(),
  getOrderItemDetails: vi.fn(),
  updateDraftOrderItem: vi.fn(),
}));

const details = {
  menu_item_id: 7,
  name: '超級長名稱紅茶超級長名稱紅茶',
  price_int: 50,
  draft_total_qty: 2,
  draft_member_count: 1,
  entries: [
    {
      order_item_id: 31,
      group_member_id: 4,
      display_name: '小明很長很長的顯示名稱',
      qty: 2,
      options_note: '少冰無糖而且這是一段很長的備註文字',
      subtotal_int: 100,
      order_status: 'DRAFT',
      can_modify: true,
    },
    {
      order_item_id: 32,
      group_member_id: 5,
      display_name: '小美',
      qty: 1,
      options_note: null,
      subtotal_int: 50,
      order_status: 'CONFIRMED',
      can_modify: false,
    },
    {
      order_item_id: 33,
      group_member_id: 6,
      display_name: '阿華',
      qty: 1,
      options_note: '微冰',
      subtotal_int: 50,
      order_status: 'LOCKED',
      can_modify: false,
    },
  ],
} as Awaited<ReturnType<typeof getOrderItemDetails>>;

describe('OrderItemDetailsDrawer', () => {
  let node: HTMLDivElement;
  let root: Root;
  let queryClient: QueryClient;
  let returnButton: HTMLButtonElement;
  let onClose: ReturnType<typeof vi.fn<() => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    document.body.style.width = '375px';
    node = document.createElement('div');
    document.body.append(node);
    returnButton = document.createElement('button');
    returnButton.textContent = '查看詳細';
    document.body.append(returnButton);
    root = createRoot(node);
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    onClose = vi.fn<() => void>();
    vi.mocked(getOrderItemDetails).mockResolvedValue(details);
    vi.mocked(updateDraftOrderItem).mockResolvedValue(details.entries[0]);
    vi.mocked(deleteDraftOrderItem).mockResolvedValue(undefined);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
  });

  afterEach(() => {
    act(() => root.unmount());
    node.remove();
    returnButton.remove();
    document.body.style.width = '';
    vi.restoreAllMocks();
  });

  const render = async (closed = false, settled = false) => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <OrderItemDetailsDrawer
            open
            groupId={8}
            menuItemId={7}
            isClosed={closed}
            isSettled={settled}
            currentLang="zh-TW"
            returnFocusRef={{ current: returnButton }}
            onClose={onClose}
          />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(document.body.textContent).toContain('小明很長很長的顯示名稱'));
    });
  };

  const button = (label: string) => Array.from(document.querySelectorAll<HTMLButtonElement>('button'))
    .find((item) => item.textContent?.includes(label));

  it('renders mobile-safe details and keeps confirmed/locked rows read-only', async () => {
    await render();

    expect(document.querySelector<HTMLInputElement>('input[aria-label="小明很長很長的顯示名稱 備註"]')?.value)
      .toBe('少冰無糖而且這是一段很長的備註文字');
    expect(document.body.textContent).toContain('$100');
    expect(document.body.textContent).toContain('CONFIRMED');
    expect(document.body.textContent).toContain('LOCKED');
    expect(document.querySelector('table')).toBeNull();
    const drawer = document.querySelector<HTMLElement>('[data-testid="order-item-details-drawer"]');
    expect(drawer?.style.maxWidth).toBe('100vw');
    expect(button('儲存')?.style.minHeight).toBe('44px');
    expect(document.body.textContent).toContain('唯讀');
  });

  it('validates quantity and note, then saves and invalidates every affected view', async () => {
    await render();
    const qty = document.querySelector<HTMLInputElement>('input[aria-label="小明很長很長的顯示名稱 數量"]')!;
    const note = document.querySelector<HTMLInputElement>('input[aria-label="小明很長很長的顯示名稱 備註"]')!;

    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setter?.call(qty, '0');
      qty.dispatchEvent(new Event('input', { bubbles: true }));
      setter?.call(note, 'a'.repeat(101));
      note.dispatchEvent(new Event('input', { bubbles: true }));
      button('儲存')?.click();
    });
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('1 到 99');
    expect(updateDraftOrderItem).not.toHaveBeenCalled();

    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setter?.call(qty, '3');
      qty.dispatchEvent(new Event('input', { bubbles: true }));
      setter?.call(note, '少冰');
      note.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      button('儲存')?.click();
      await vi.waitFor(() => expect(updateDraftOrderItem).toHaveBeenCalledWith(8, 31, {
        qty: 3,
        options_note: '少冰',
      }));
    });
    for (const key of [
      ['item-summary', 8],
      ['item-details', 8, 7],
      ['order-board', 8],
      ['store-summary', 8],
      ['my-order', 8],
    ]) expect(invalidate).toHaveBeenCalledWith({ queryKey: key });
  });

  it('keeps local edits on save failure and confirms deletion with member and item names', async () => {
    vi.mocked(updateDraftOrderItem).mockRejectedValueOnce(new Error('儲存失敗'));
    await render();
    const qty = document.querySelector<HTMLInputElement>('input[aria-label="小明很長很長的顯示名稱 數量"]')!;
    act(() => {
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      setter?.call(qty, '4');
      qty.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await act(async () => {
      button('儲存')?.click();
      await vi.waitFor(() => expect(document.querySelector('[role="alert"]')?.textContent).toContain('儲存失敗'));
    });
    expect(qty.value).toBe('4');

    await act(async () => {
      button('刪除')?.click();
      await vi.waitFor(() => expect(deleteDraftOrderItem).toHaveBeenCalledWith(8, 31));
    });
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('小明很長很長的顯示名稱'));
    expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('超級長名稱紅茶超級長名稱紅茶'));
  });

  it('disables edits after cutoff and closes with Escape while restoring focus', async () => {
    await render(true);
    expect(document.body.textContent).toContain('已截單');
    expect(button('儲存')?.disabled).toBe(true);
    const focus = vi.spyOn(returnButton, 'focus');

    await act(async () => {
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      await vi.waitFor(() => expect(onClose).toHaveBeenCalled());
    });
    expect(focus).toHaveBeenCalled();
  });
});
