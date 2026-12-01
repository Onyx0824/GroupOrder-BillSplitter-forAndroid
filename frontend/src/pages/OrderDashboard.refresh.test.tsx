import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveGroupId, getCurrentActor, getOrderBoard } from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { OrderDashboard } from './OrderDashboard';

vi.mock('../api/client', () => ({
  closeGroup: vi.fn(),
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getMemberToken: vi.fn(),
  getOrderBoard: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
}));

describe('OrderDashboard live refresh', () => {
  let mountNode: HTMLDivElement;
  let root: Root;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'USER', id: 1, display: 'leader' });
    // 還沒有人點餐的團：畫面會顯示截止時間，所以 cutoff_at 一定要是合法時間
    vi.mocked(getOrderBoard).mockResolvedValue({
      orders: [],
      submitted_total_int: 0,
      draft_total_int: 0,
      submitted_count: 0,
      draft_count: 0,
      is_past_cutoff: false,
      cutoff_at: '2026-10-18T12:00:00Z',
      closed_at: null,
    } as unknown as Awaited<ReturnType<typeof getOrderBoard>>);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  it('polls the board so new member orders appear without reloading', async () => {
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <OrderDashboard currentLang="zh-TW" currentTheme="light" onToggleLang={vi.fn()} onToggleTheme={vi.fn()} onNavigate={vi.fn()} />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(getOrderBoard).toHaveBeenCalledWith(8));
    });

    const options = queryClient.getQueryCache().find({ queryKey: ['order-board', 8] })?.options as { refetchInterval?: number };
    expect(options.refetchInterval).toBe(LIVE_REFRESH_MS.busy);
  });
});
