import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CreateGroup } from './CreateGroup';
import { getCurrentActor } from '../api/client';
import { getDefaultDeadline } from '../utils/date';

vi.mock('../api/client', () => ({
  createGroup: vi.fn(),
  getCurrentActor: vi.fn(),
  setActiveGroupId: vi.fn(),
  // 頁面裡的 BottomNav 會用到以下幾個
  getActiveGroupId: vi.fn(),
  getMemberToken: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
}));

describe('CreateGroup access', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onNavigate = vi.fn<(page: string) => void>();
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'MEMBER',
      id: 12,
      display: 'Member',
      group_id: 4,
      role: 'MEMBER',
    });
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  it('defaults the deadline to tomorrow at local noon', () => {
    expect(getDefaultDeadline(new Date(2026, 9, 30, 23, 45))).toBe('2026-10-31T12:00');
    expect(getDefaultDeadline(new Date(2026, 11, 31, 23, 45))).toBe('2027-01-01T12:00');
  });

  it('redirects a member to leader sign-in without showing the create form', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <CreateGroup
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
      await vi.waitFor(() => expect(onNavigate).toHaveBeenCalledWith('sign-in'));
    });
    expect(mountNode.querySelector('form')).toBeNull();
  });
});