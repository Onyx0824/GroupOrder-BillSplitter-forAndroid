import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  getActiveGroupId,
  getCurrentActor,
  getGroupSummary,
  getMemberToken,
  listMyGroups,
  startLineGroupBinding,
  startLineMemberLink,
  unlinkLineGroup,
  unlinkLineMember,
} from '../api/client';
import { MyOrderingGroup } from './MyOrderingGroup';

vi.mock('../api/client', () => ({
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getGroupSummary: vi.fn(),
  getMemberToken: vi.fn(),
  listMyGroups: vi.fn(),
  setActiveGroupId: vi.fn(),
  startLineGroupBinding: vi.fn(),
  startLineMemberLink: vi.fn(),
  unlinkLineGroup: vi.fn(),
  unlinkLineMember: vi.fn(),
}));

const group = {
  id: 8,
  name: '午餐團',
  store_name: '便當店',
  cutoff_at: '2026-10-11T12:00:00Z',
  split_method: 'EQUAL',
  remainder_strategy: 'LEADER_ABSORBS',
  invite_token: 'invite-token-8',
  created_at: '2026-10-11T01:00:00Z',
  is_past_cutoff: false,
  closed_at: null,
  settled_at: null,
};

describe('MyOrderingGroup LINE linking', () => {
  let node: HTMLDivElement;
  let root: Root;
  let clipboard: ReturnType<typeof vi.fn<(text: string) => Promise<void>>>;
  let open: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    node = document.createElement('div');
    document.body.append(node);
    root = createRoot(node);
    clipboard = vi.fn<(text: string) => Promise<void>>().mockResolvedValue(undefined);
    open = vi.fn();
    vi.stubGlobal('navigator', { clipboard: { writeText: clipboard } });
    vi.stubGlobal('open', open);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    vi.mocked(getActiveGroupId).mockReturnValue(undefined);
    vi.mocked(getMemberToken).mockReturnValue(undefined);
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'USER',
      id: 2,
      display: 'leader@example.com',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(listMyGroups).mockResolvedValue([group] as Awaited<ReturnType<typeof listMyGroups>>);
    vi.mocked(getGroupSummary).mockRejectedValue(new Error('member query not expected'));
    vi.mocked(startLineGroupBinding).mockResolvedValue({
      code: 'ABC123',
      command: '/綁定 ABC123',
      expires_at: '2026-10-11T04:10:00Z',
    });
    vi.mocked(startLineMemberLink).mockResolvedValue({
      code: 'MEMBER123',
      bot_url: 'https://line.me/R/oaMessage/@foodbot/?綁定%20MEMBER123',
      expires_at: '2026-10-11T04:10:00Z',
    });
    vi.mocked(unlinkLineGroup).mockResolvedValue(undefined);
    vi.mocked(unlinkLineMember).mockResolvedValue(undefined);
  });

  afterEach(() => {
    act(() => root.unmount());
    node.remove();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  const render = async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <MyOrderingGroup
            currentLang="zh-TW"
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={vi.fn()}
          />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(node.textContent).toContain('午餐團'));
    });
  };

  const button = (label: string) => Array.from(node.querySelectorAll<HTMLButtonElement>('button'))
    .find((item) => item.textContent?.includes(label));

  it('creates and copies a leader group command without any member token', async () => {
    await render();

    await act(async () => {
      button('建立 LINE 群組綁定碼')?.click();
      await vi.waitFor(() => expect(startLineGroupBinding).toHaveBeenCalledWith(8));
    });

    expect(node.textContent).toContain('/綁定 ABC123');
    expect(node.textContent).toContain('10/11');
    await act(async () => {
      button('複製 LINE 綁定指令')?.click();
      await vi.waitFor(() => expect(clipboard).toHaveBeenCalledWith('/綁定 ABC123'));
    });
    expect(startLineMemberLink).not.toHaveBeenCalled();
    expect(getMemberToken).not.toHaveBeenCalled();
  });

  it('disables LINE actions while a leader request is in progress', async () => {
    let resolveRequest!: (value: Awaited<ReturnType<typeof startLineGroupBinding>>) => void;
    const request = new Promise<Awaited<ReturnType<typeof startLineGroupBinding>>>((resolve) => {
      resolveRequest = resolve;
    });
    vi.mocked(startLineGroupBinding).mockReturnValueOnce(request);
    await render();

    const createButton = button('建立 LINE 群組綁定碼');
    const unlinkButton = button('解除 LINE 群組綁定');
    act(() => createButton?.click());

    expect(createButton?.disabled).toBe(true);
    expect(unlinkButton?.disabled).toBe(true);

    await act(async () => {
      resolveRequest({
        code: 'ABC123',
        command: '/綁定 ABC123',
        expires_at: '2026-10-11T04:10:00Z',
      });
      await request;
    });
    expect(createButton?.disabled).toBe(false);
  });

  it('confirms leader unlink and reports API errors accessibly', async () => {
    vi.mocked(unlinkLineGroup).mockRejectedValueOnce(new Error('解除失敗'));
    await render();

    await act(async () => {
      button('解除 LINE 群組綁定')?.click();
      await vi.waitFor(() => expect(unlinkLineGroup).toHaveBeenCalledWith(8));
    });

    expect(window.confirm).toHaveBeenCalled();
    expect(node.querySelector('[role="alert"]')?.textContent).toContain('解除失敗');
  });

  it('starts member linking with the member token and opens the Bot safely', async () => {
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMemberToken).mockReturnValue('member-secret');
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'MEMBER',
      id: 12,
      display: '小明',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(getGroupSummary).mockResolvedValue(group as Awaited<ReturnType<typeof getGroupSummary>>);
    vi.mocked(listMyGroups).mockResolvedValue([]);
    await render();

    expect(node.textContent).toContain('先將官方帳號加為好友');
    await act(async () => {
      button('綁定我的 LINE')?.click();
      await vi.waitFor(() => expect(startLineMemberLink).toHaveBeenCalledWith(8, 'member-secret'));
    });

    expect(open).toHaveBeenCalledWith(
      'https://line.me/R/oaMessage/@foodbot/?綁定%20MEMBER123',
      '_blank',
      'noopener,noreferrer',
    );
    expect(node.textContent).toContain('10/11');
    expect(startLineGroupBinding).not.toHaveBeenCalled();

    await act(async () => {
      button('解除我的 LINE 綁定')?.click();
      await vi.waitFor(() => expect(unlinkLineMember).toHaveBeenCalledWith(8, 'member-secret'));
    });
  });

  it('shows and copies the personal binding message after creating it', async () => {
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMemberToken).mockReturnValue('member-secret');
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'MEMBER',
      id: 12,
      display: '小明',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(getGroupSummary).mockResolvedValue(group as Awaited<ReturnType<typeof getGroupSummary>>);
    vi.mocked(listMyGroups).mockResolvedValue([]);
    await render();

    await act(async () => {
      button('綁定我的 LINE')?.click();
      await vi.waitFor(() => expect(startLineMemberLink).toHaveBeenCalledWith(8, 'member-secret'));
    });
    await act(async () => {
      await vi.waitFor(() => expect(node.textContent).toContain('綁定 MEMBER123'));
    });

    await act(async () => {
      button('複製個人綁定訊息')?.click();
      await vi.waitFor(() => expect(clipboard).toHaveBeenCalledWith('綁定 MEMBER123'));
    });

    button('重新開啟 LINE')?.click();
    expect(open).toHaveBeenCalledTimes(2);
  });

  it('shows missing active group and never calls a linking endpoint', async () => {
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'MEMBER',
      id: 12,
      display: '小明',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(listMyGroups).mockResolvedValue([]);

    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <MyOrderingGroup
            currentLang="zh-TW"
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={vi.fn()}
          />
        </QueryClientProvider>,
      );
    });

    await act(async () => {
      await vi.waitFor(() => expect(node.textContent).toContain('找不到目前的點餐團'));
    });
    expect(startLineGroupBinding).not.toHaveBeenCalled();
    expect(startLineMemberLink).not.toHaveBeenCalled();
  });
});
