import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BottomNav } from './BottomNav';
import { getCurrentActor, logout } from '../api/client';

vi.mock('../api/client', async () => {
  const actual = await vi.importActual<typeof import('../api/client')>('../api/client');
  return {
    ...actual,
    getCurrentActor: vi.fn(),
    logout: vi.fn(),
    getActiveGroupId: vi.fn(() => undefined),
  };
});

describe('BottomNav', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onNavigate = vi.fn<(page: string) => void>();
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'USER', id: 1, display: 'leader' });
    vi.mocked(logout).mockResolvedValue(undefined);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  const render = async (currentLang: 'en' | 'zh-TW' = 'zh-TW') => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <BottomNav
            currentLang={currentLang}
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={onNavigate}
          />
        </QueryClientProvider>,
      );
    });
    // 身分是非同步查回來的：等底部按鈕從「團長登入」變成「登出」，才代表團長身分已載入
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.querySelector('nav')?.textContent).toMatch(/登出|Sign out/));
    });
  };

  it('keeps account, order and global controls in the bottom bar', async () => {
    await render();
    expect(mountNode.textContent).toContain('登出');
    expect(mountNode.textContent).toContain('點餐');
    expect(mountNode.textContent).not.toContain('加入訂餐團');
  });

  it('signs out an authenticated leader from the account action', async () => {
    await render('en');
    const accountButton = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('nav button'))
      .find((button) => button.textContent?.includes('Sign out'));

    expect(accountButton).toBeTruthy();
    act(() => accountButton?.click());

    await vi.waitFor(() => expect(logout).toHaveBeenCalledOnce());
    expect(onNavigate).toHaveBeenCalledWith('sign-in');
  });

  // 打開「更多功能」選單，回傳選單對話框本身
  const openMore = () => {
    const moreButton = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('nav button')) // 底部列所有按鈕
      .find((button) => button.textContent?.includes('更多功能')); // 找出「更多功能」那顆
    act(() => moreButton?.click()); // 點下去打開選單
    return document.body.querySelector('[role="dialog"]'); // MUI Modal 掛在 body 底下，從 body 找
  };

  // 選單版面採 onyx 的設計（c60f6c0）：沒有獨立的「團長帳號」區塊
  it('hides sign-in and sign-up from the menu once the leader is signed in', async () => {
    await render(); // 預設 mock 成已登入的團長
    const dialog = openMore();

    expect(dialog?.querySelector('[aria-labelledby="leader-account-title"]')).toBeNull(); // 區塊不存在
    expect(dialog?.textContent).not.toContain('團長帳號：登入'); // 登入後不再顯示登入
    expect(dialog?.textContent).not.toContain('團長帳號：註冊'); // 也不顯示註冊
    expect(dialog?.textContent).toContain('建立點餐團'); // 團長功能照常出現
  });

  it('puts sign-in and sign-up first in the feature grid when signed out', async () => {
    vi.mocked(getCurrentActor).mockRejectedValue(new Error('unauthorized'));
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <BottomNav currentLang="zh-TW" currentTheme="light" onToggleLang={vi.fn()} onToggleTheme={vi.fn()} onNavigate={onNavigate} />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(getCurrentActor).toHaveBeenCalled());
    });
    const dialog = openMore();

    const labels = Array.from(dialog?.querySelectorAll('button') ?? []).map((button) => button.textContent); // 選單裡每顆按鈕的文字
    expect(labels.slice(1, 3)).toEqual(['登入', '註冊']); // 第 0 顆是右上角的 ×，接著就是登入、註冊
    expect(dialog?.textContent).not.toContain('建立點餐團'); // 未登入看不到團長功能
  });

  it('shows leader-only features and uses the shared overview name', async () => {
    await render();
    const dialog = openMore();
    expect(dialog?.textContent).toContain('訂單總覽');
    expect(dialog?.textContent).not.toContain('訂單草稿');
    expect(dialog?.textContent).not.toContain('加入訂餐團');
  });
});
