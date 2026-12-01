import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { focusManager, QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  getActiveGroupId,
  getCurrentActor,
  getGroupSummary,
  getMemberToken,
  getMenu,
  getMyOrder,
  getOrderItemDetails,
  getOrderItemDraftSummary,
  listMyGroups,
  submitAllDraftOrders,
} from '../api/client';
import { OrderEntry } from './OrderEntry';

vi.mock('../api/client', () => ({
  deleteDraftOrderItem: vi.fn(),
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
}));

const menu = {
  id: 2,
  group_id: 8,
  status: 'CONFIRMED',
  source: 'MANUAL',
  items: [
    { id: 7, name: '紅茶', price_int: 50 },
    { id: 9, name: '雞排', price_int: 80 },
  ],
  order_item_count: 0,
  can_reopen: false,
  created_at: '2026-10-02T09:00:00Z',
  updated_at: '2026-10-02T09:00:00Z',
} as Awaited<ReturnType<typeof getMenu>>;

const summary = {
  items: [
    { menu_item_id: 7, draft_total_qty: 5, draft_member_count: 3 },
    { menu_item_id: 9, draft_total_qty: 0, draft_member_count: 0 },
  ],
  draft_order_count: 8,
  draft_item_count: 12,
  draft_total_int: 860,
} as Awaited<ReturnType<typeof getOrderItemDraftSummary>>;

describe('OrderEntry leader draft management', () => {
  let node: HTMLDivElement;
  let root: Root;
  let queryClient: QueryClient;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    node = document.createElement('div');
    document.body.append(node);
    root = createRoot(node);
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    onNavigate = vi.fn<(page: string) => void>();
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMemberToken).mockReturnValue(undefined);
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'USER', id: 1, display: 'leader@example.com' });
    // 團長只有一個收單中的團時，點餐頁會自動選它（計畫問題 3），id 要跟 getActiveGroupId 一致
    vi.mocked(listMyGroups).mockResolvedValue([{
      id: 8,
      name: '午餐團',
      store_name: '飲料店',
      cutoff_at: '2026-10-03T12:00:00Z',
      split_method: 'PROPORTIONAL',
      remainder_strategy: 'LEADER_ABSORBS',
      invite_token: 'invite-token',
      created_at: '2026-10-02T09:00:00Z',
      is_past_cutoff: false,
      closed_at: null,
      settled_at: null,
    }] as Awaited<ReturnType<typeof listMyGroups>>);
    vi.mocked(getMenu).mockResolvedValue(menu);
    vi.mocked(getGroupSummary).mockResolvedValue({
      name: '午餐團',
      store_name: '飲料店',
      cutoff_at: '2026-10-12T12:00:00Z',
      is_past_cutoff: false,
      closed_at: null,
      settled_at: null,
    });
    vi.mocked(getMyOrder).mockResolvedValue(null as unknown as Awaited<ReturnType<typeof getMyOrder>>);
    vi.mocked(getOrderItemDraftSummary).mockResolvedValue(summary);
    vi.mocked(getOrderItemDetails).mockResolvedValue({
      menu_item_id: 7,
      name: '紅茶',
      price_int: 50,
      draft_total_qty: 5,
      draft_member_count: 3,
      entries: [],
    });
    vi.mocked(submitAllDraftOrders).mockResolvedValue({
      submitted_order_count: 8,
      submitted_item_count: 12,
      submitted_total_int: 860,
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    node.remove();
    focusManager.setFocused(undefined);
    vi.restoreAllMocks();
  });

  const render = async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <OrderEntry
            currentLang="zh-TW"
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={onNavigate}
          />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(node.textContent).toContain('紅茶'));
    });
  };

  const button = (label: string) => Array.from(node.querySelectorAll<HTMLButtonElement>('button'))
    .find((item) => item.textContent?.includes(label));

  it('never fetches or exposes leader-only data to an ordinary member', async () => {
    vi.mocked(getMemberToken).mockReturnValue('member-token');
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'MEMBER', id: 4, display: '小明' });
    await render();

    expect(getOrderItemDraftSummary).not.toHaveBeenCalled();
    expect(node.textContent).not.toContain('草稿共');
    expect(node.textContent).not.toContain('查看詳細');
    expect(node.textContent).not.toContain('確認並送出全部草稿');
  });

  it('shows per-item totals, zero state and configures 15-second focus refresh', async () => {
    await render();

    await act(async () => {
      await vi.waitFor(() => expect(node.textContent).toContain('草稿共 5 份／3 人'));
    });
    expect(node.textContent).toContain('尚無團員訂購');
    const query = queryClient.getQueryCache().find({ queryKey: ['item-summary', 8] });
    const options = query?.options as { refetchInterval?: number; refetchOnWindowFocus?: boolean };
    expect(options.refetchInterval).toBe(15_000);
    expect(options.refetchOnWindowFocus).toBe(true);

    const calls = vi.mocked(getOrderItemDraftSummary).mock.calls.length;
    await act(async () => {
      focusManager.setFocused(false);
      focusManager.setFocused(true);
      await vi.waitFor(() => expect(getOrderItemDraftSummary).toHaveBeenCalledTimes(calls + 1));
    });
  });

  it('opens details for the correct item and exposes loading, error and terminal states', async () => {
    let resolveSummary!: (value: Awaited<ReturnType<typeof getOrderItemDraftSummary>>) => void;
    const pending = new Promise<Awaited<ReturnType<typeof getOrderItemDraftSummary>>>((resolve) => {
      resolveSummary = resolve;
    });
    vi.mocked(getOrderItemDraftSummary).mockReturnValueOnce(pending);
    await render();
    expect(node.textContent).toContain('載入團員草稿彙總中');

    await act(async () => {
      resolveSummary(summary);
      await pending;
      await vi.waitFor(() => expect(button('查看詳細')).toBeTruthy());
    });
    act(() => button('查看詳細')?.click());
    await act(async () => {
      await vi.waitFor(() => expect(getOrderItemDetails).toHaveBeenCalledWith(8, 7));
    });

    vi.mocked(getOrderItemDraftSummary).mockRejectedValueOnce(new Error('彙總失敗'));
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ['item-summary', 8] });
      await vi.waitFor(() => expect(node.querySelector('[role="alert"]')?.textContent).toContain('彙總失敗'));
    });

    vi.mocked(getGroupSummary).mockResolvedValue({
      name: '午餐團', store_name: '飲料店', cutoff_at: '2026-10-12T12:00:00Z',
      is_past_cutoff: true, closed_at: '2026-10-11T12:00:00Z', settled_at: '2026-10-11T13:00:00Z',
    });
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ['group-summary', 8] });
      await vi.waitFor(() => expect(node.textContent).toContain('已結案'));
    });
    expect(button('確認並送出全部草稿')?.disabled).toBe(true);
  });

  it('reviews the 8/12/860 batch, returns without mutation, then submits and invalidates', async () => {
    await render();
    await act(async () => {
      await vi.waitFor(() => expect(button('確認並送出全部草稿')?.disabled).toBe(false));
    });
    act(() => button('確認並送出全部草稿')?.click());
    expect(node.textContent).toContain('8 位團員');
    expect(node.textContent).toContain('12 個品項');
    expect(node.textContent).toContain('860 元');
    act(() => button('返回檢查')?.click());
    expect(submitAllDraftOrders).not.toHaveBeenCalled();

    const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
    act(() => button('確認並送出全部草稿')?.click());
    await act(async () => {
      button('確認送出')?.click();
      await vi.waitFor(() => expect(submitAllDraftOrders).toHaveBeenCalledWith(8));
    });
    expect(onNavigate).not.toHaveBeenCalled();
    for (const key of [
      ['item-summary', 8], ['order-board', 8], ['store-summary', 8], ['my-order', 8],
    ]) expect(invalidate).toHaveBeenCalledWith({ queryKey: key });
  });

  it('disables an empty batch and preserves the page on server failure', async () => {
    vi.mocked(getOrderItemDraftSummary).mockResolvedValue({ ...summary, draft_order_count: 0, draft_item_count: 0, draft_total_int: 0 });
    await render();
    expect(button('確認並送出全部草稿')?.disabled).toBe(true);

    vi.mocked(getOrderItemDraftSummary).mockResolvedValue(summary);
    vi.mocked(submitAllDraftOrders).mockRejectedValueOnce(new Error('批次送出失敗'));
    await act(async () => {
      await queryClient.invalidateQueries({ queryKey: ['item-summary', 8] });
      await vi.waitFor(() => expect(button('確認並送出全部草稿')?.disabled).toBe(false));
    });
    act(() => button('確認並送出全部草稿')?.click());
    await act(async () => {
      button('確認送出')?.click();
      await vi.waitFor(() => expect(node.querySelector('[role="alert"]')?.textContent).toContain('批次送出失敗'));
    });
    expect(node.textContent).toContain('紅茶');
    expect(node.textContent).toContain('8 位團員');
  });
});
