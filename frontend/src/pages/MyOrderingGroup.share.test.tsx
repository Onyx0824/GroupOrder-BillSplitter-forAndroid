import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveGroupId, getCurrentActor, getGroupSummary, getMemberToken, listMyGroups } from '../api/client';
import { MyOrderingGroup } from './MyOrderingGroup';

vi.mock('../api/client', () => ({
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getGroupSummary: vi.fn(),
  getMemberToken: vi.fn(),
  listMyGroups: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
  setActiveGroupId: vi.fn(),
  startLineGroupBinding: vi.fn(),
  startLineMemberLink: vi.fn(),
  unlinkLineGroup: vi.fn(),
  unlinkLineMember: vi.fn(),
}));

const openGroup = {
  id: 8,
  name: '午餐團',
  store_name: '便當店',
  cutoff_at: '2026-10-03T12:00:00Z',
  split_method: 'EQUAL',
  remainder_strategy: 'LEADER_ABSORBS',
  invite_token: 'invite-token-8',
  created_at: '2026-10-02T09:00:00Z',
  is_past_cutoff: false,
  closed_at: null,
  settled_at: null,
};

describe('MyOrderingGroup invite sharing', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let writeText: ReturnType<typeof vi.fn<(text: string) => Promise<void>>>;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    writeText = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    onNavigate = vi.fn<(page: string) => void>();
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    vi.mocked(getActiveGroupId).mockReturnValue(undefined);
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'USER',
      id: 2,
      display: 'leader@example.com',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(getGroupSummary).mockRejectedValue(new Error('Unexpected member summary query'));
    vi.mocked(getMemberToken).mockReturnValue(undefined);
    vi.mocked(listMyGroups).mockResolvedValue([openGroup] as Awaited<ReturnType<typeof listMyGroups>>);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  const renderPage = async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <MyOrderingGroup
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
      await vi.waitFor(() => expect(mountNode.textContent).toContain('午餐團'));
    });
  };

  it('opens the group overview when a group is chosen', async () => {
    await renderPage();
    // 「我的點餐團」只負責選團，點進去先到餐團總覽（UX 計畫問題 4）；以前這顆按鈕其實是跳訂單總覽
    act(() => Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent === '查看餐團總覽')!.click());

    expect(onNavigate).toHaveBeenCalledWith('group-overview');
  });

  it('copies an invite URL with the join route and token', async () => {
    window.history.replaceState({}, '', '/?page=my-group&old=value#section');
    await renderPage();

    const shareButton = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent?.includes('分享邀請連結'));
    expect(shareButton).toBeDefined();

    await act(async () => {
      shareButton?.click();
      await vi.waitFor(() => expect(writeText).toHaveBeenCalledOnce());
    });

    const copiedUrl = new URL(writeText.mock.calls[0][0]);
    expect(copiedUrl.searchParams.get('page')).toBe('join-group');
    expect(copiedUrl.searchParams.get('invite')).toBe('invite-token-8');
    expect(copiedUrl.searchParams.has('old')).toBe(false);
    expect(copiedUrl.hash).toBe('');
  });

  it('hides the invite action after the group cutoff', async () => {
    vi.mocked(listMyGroups).mockResolvedValue([{
      ...openGroup,
      is_past_cutoff: true,
    }] as Awaited<ReturnType<typeof listMyGroups>>);
    await renderPage();

    expect(mountNode.textContent).not.toContain('分享邀請連結');
    expect(writeText).not.toHaveBeenCalled();
  });
});
