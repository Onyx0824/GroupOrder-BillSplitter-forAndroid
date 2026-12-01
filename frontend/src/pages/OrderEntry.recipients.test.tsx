import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveGroupId, getCurrentActor, getGroupSummary, getMemberToken, getMenu, getMyOrder, saveMyOrder } from '../api/client';
import { OrderEntry } from './OrderEntry';

vi.mock('../api/client', () => ({
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getGroupSummary: vi.fn(),
  getMemberToken: vi.fn(),
  getMenu: vi.fn(),
  getMyOrder: vi.fn(),
  getOrderItemDetails: vi.fn(),
  getOrderItemDraftSummary: vi.fn(),
  listMyGroups: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
  saveMyOrder: vi.fn(),
  setActiveGroupId: vi.fn(),
  submitAllDraftOrders: vi.fn(),
  submitMyOrder: vi.fn(),
  updateDraftOrderItem: vi.fn(),
  deleteDraftOrderItem: vi.fn(),
}));

type MyOrder = Awaited<ReturnType<typeof getMyOrder>>;

const orderWith = (items: Array<{ id: number; qty: number; note: string | null; recipient: string | null }>) => ({
  id: 3,
  group_member_id: 5,
  display_name: '小華',
  is_leader: false,
  status: 'DRAFT',
  items: items.map((item) => ({
    id: item.id,
    menu_item_id: 7,
    name: '雞腿飯',
    qty: item.qty,
    subtotal_int: 90 * item.qty,
    options_note: item.note,
    recipient_name: item.recipient,
  })),
  total_int: 90 * items.reduce((sum, item) => sum + item.qty, 0),
  can_modify: true,
  created_at: '2026-10-18T10:00:00Z',
  updated_at: '2026-10-18T10:00:00Z',
}) as MyOrder;

describe('OrderEntry recipients (代訂)', () => {
  let mountNode: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMemberToken).mockReturnValue('member-token');
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'MEMBER', id: 5, display: '小華', group_id: 8, role: 'MEMBER' });
    vi.mocked(getMenu).mockResolvedValue({
      id: 2,
      group_id: 8,
      status: 'CONFIRMED',
      source: 'MANUAL',
      items: [{ id: 7, name: '雞腿飯', price_int: 90 }],
      order_item_count: 0,
      can_reopen: true,
      created_at: '2026-10-18T09:00:00Z',
      updated_at: '2026-10-18T09:00:00Z',
    } as Awaited<ReturnType<typeof getMenu>>);
    vi.mocked(getGroupSummary).mockResolvedValue({
      name: '午餐團',
      store_name: '便當店',
      cutoff_at: '2026-10-18T12:00:00Z',
      is_past_cutoff: false,
      closed_at: null,
      settled_at: null,
    } as Awaited<ReturnType<typeof getGroupSummary>>);
    vi.mocked(saveMyOrder).mockImplementation(async () => orderWith([]));
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  const render = async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <OrderEntry currentLang="zh-TW" currentTheme="light" onToggleLang={vi.fn()} onToggleTheme={vi.fn()} onNavigate={vi.fn()} />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.querySelector('input[aria-label="雞腿飯 備註"]')).not.toBeNull());
    });
  };

  const button = (text: string) =>
    Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find((b) => b.textContent === text);

  const clickNext = async () => {
    await act(async () => {
      button('下一步：確認訂單')!.click();
      await vi.waitFor(() => expect(saveMyOrder).toHaveBeenCalled());
    });
  };

  it('restores names from the saved order instead of this device, and saves them back unchanged', async () => {
    // 換一支手機打開：名字只能從後端來（#37 時存在 localStorage，換手機就不見）
    vi.mocked(getMyOrder).mockResolvedValue(orderWith([
      { id: 1, qty: 1, note: '不辣', recipient: null },
      { id: 2, qty: 1, note: '加辣', recipient: '小明' },
    ]));
    await render();
    await act(async () => {
      await vi.waitFor(() => expect(button('小明')).toBeTruthy());
    });

    await clickNext();

    expect(saveMyOrder).toHaveBeenCalledWith(8, {
      items: [
        { menu_item_id: 7, qty: 1, options_note: '不辣', recipient_name: null },
        { menu_item_id: 7, qty: 1, options_note: '加辣', recipient_name: '小明' },
      ],
    }, 'member-token');
  });

  it('keeps the same item for different people as separate lines instead of merging them', async () => {
    vi.mocked(getMyOrder).mockResolvedValue(orderWith([{ id: 1, qty: 1, note: '不辣', recipient: null }]));
    await render();

    // 新增「小明」，替他點一份加辣
    const nameInput = mountNode.querySelector<HTMLInputElement>('input[aria-label="新增點餐暱稱"]')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(nameInput, '小明');
      nameInput.dispatchEvent(new Event('input', { bubbles: true }));
    });
    act(() => button('新增身分')!.click());
    // 10/18 實測：選中的身分要看得出來（打勾＋aria-pressed），不然會替錯的人點
    const selected = mountNode.querySelectorAll('[aria-pressed="true"]');
    expect(selected).toHaveLength(1);
    expect(selected[0].textContent).toBe('✓ 小明');
    act(() => mountNode.querySelector<HTMLButtonElement>('.qty-btn:last-of-type')!.click());
    const noteInput = mountNode.querySelector<HTMLInputElement>('input[aria-label="雞腿飯 備註"]')!;
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(noteInput, '加辣');
      noteInput.dispatchEvent(new Event('input', { bubbles: true }));
    });

    await clickNext();

    // ⚠️ #37 時這裡會送出「雞腿飯 2 份，備註：不辣；加辣」
    expect(saveMyOrder).toHaveBeenCalledWith(8, {
      items: [
        { menu_item_id: 7, qty: 1, options_note: '不辣', recipient_name: null },
        { menu_item_id: 7, qty: 1, options_note: '加辣', recipient_name: '小明' },
      ],
    }, 'member-token');
  });
});
