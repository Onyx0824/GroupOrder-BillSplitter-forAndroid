import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { closeGroup, getActiveGroupId, getCurrentActor, getGroupSummary, getMemberToken, getMyOrder, getOrderBoard, listMyGroups } from '../api/client';
import { GroupOverview } from './GroupOverview';

vi.mock('../api/client', () => ({
  closeGroup: vi.fn(),
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getGroupSummary: vi.fn(),
  getMemberToken: vi.fn(),
  getMyOrder: vi.fn(),
  getOrderBoard: vi.fn(),
  listMyGroups: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
}));

const openSummary = { name: '午餐團', store_name: '便當店', cutoff_at: '2026-10-19T04:00:00Z', is_past_cutoff: false, closed_at: null, settled_at: null };
const emptyBoard = { orders: [], submitted_total_int: 0, draft_total_int: 0, submitted_count: 0, draft_count: 0, is_past_cutoff: false, cutoff_at: openSummary.cutoff_at, closed_at: null };

describe('GroupOverview', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onNavigate = vi.fn<(page: string) => void>();
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getGroupSummary).mockResolvedValue(openSummary);
    vi.mocked(getOrderBoard).mockResolvedValue(emptyBoard as unknown as Awaited<ReturnType<typeof getOrderBoard>>);
    vi.mocked(listMyGroups).mockResolvedValue([{ id: 8, invite_token: 'invite-8' }] as unknown as Awaited<ReturnType<typeof listMyGroups>>);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
    vi.restoreAllMocks();
  });

  const render = async (waitForText: string) => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <GroupOverview currentLang="zh-TW" currentTheme="light" onToggleLang={vi.fn()} onToggleTheme={vi.fn()} onNavigate={onNavigate} />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.textContent).toContain(waitForText));
    });
  };
  const buttonLabels = () => Array.from(mountNode.querySelectorAll<HTMLButtonElement>('.glass-card button')).map((b) => b.textContent);

  const asLeader = () => {
    vi.mocked(getMemberToken).mockReturnValue(undefined);
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'USER', id: 1, display: 'leader@example.com' });
  };

  it('gives the leader one place for status, orders, menu, sharing and closing an open group', async () => {
    asLeader();
    await render('分享邀請連結');

    expect(mountNode.textContent).toContain('收單中');
    // 沒有訂單時要明講，不能只剩截單按鈕（UX 計畫問題 4）
    expect(mountNode.textContent).toContain('目前還沒有人送出訂單。');
    expect(buttonLabels()).toEqual(['訂單總覽', '菜單維護', '分享邀請連結', '提前結束收單']);

    act(() => Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find((b) => b.textContent === '訂單總覽')!.click());
    expect(onNavigate).toHaveBeenCalledWith('order-board');
  });

  it('closes orders only after the leader confirms', async () => {
    asLeader();
    vi.mocked(closeGroup).mockResolvedValue({} as Awaited<ReturnType<typeof closeGroup>>);
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    await render('提前結束收單');
    const closeButton = () => Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find((b) => b.textContent === '提前結束收單')!;

    act(() => closeButton().click());
    expect(closeGroup).not.toHaveBeenCalled();

    await act(async () => {
      closeButton().click();
      await vi.waitFor(() => expect(closeGroup).toHaveBeenCalledWith(8));
    });
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it('switches the leader to billing actions once the group is closed', async () => {
    asLeader();
    vi.mocked(getGroupSummary).mockResolvedValue({ ...openSummary, is_past_cutoff: true, closed_at: '2026-10-18T03:00:00Z' });
    await render('已提前結束收單');

    expect(buttonLabels()).toEqual(['訂單總覽', '菜單維護', '店家總覽', '帳單核對', '拆帳設定', '收款追蹤']);
  });

  it('shows a member only their own ordering, orders and payment — no leader features', async () => {
    vi.mocked(getMemberToken).mockReturnValue('member-token');
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'MEMBER', id: 5, display: '小華', group_id: 8, role: 'MEMBER' });
    vi.mocked(getMyOrder).mockResolvedValue({ items: [{ id: 1 }, { id: 2 }], total_int: 180 } as unknown as Awaited<ReturnType<typeof getMyOrder>>);
    await render('我的訂單：2 項 · $180');

    expect(buttonLabels()).toEqual(['點餐', '我的訂單']);
    expect(getOrderBoard).not.toHaveBeenCalled();
    expect(listMyGroups).not.toHaveBeenCalled();
  });
});
