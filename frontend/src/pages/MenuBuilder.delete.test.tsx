import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { deleteMenu, getActiveGroupId, getMenu, reopenMenu } from '../api/client';
import { MenuBuilder } from './MenuBuilder';

vi.mock('../api/client', () => ({
  addMenuItem: vi.fn(),
  confirmMenu: vi.fn(),
  createMenu: vi.fn(),
  deleteMenu: vi.fn(),
  deleteMenuItem: vi.fn(),
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getMenu: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
  reopenMenu: vi.fn(),
  updateMenuItem: vi.fn(),
}));

const menu = {
  id: 2,
  group_id: 8,
  status: 'DRAFT',
  source: 'MANUAL',
  items: [{ id: 7, name: '奶茶', price_int: 50 }],
  order_item_count: 0,
  can_reopen: false,
  created_at: '2026-10-02T09:00:00Z',
  updated_at: '2026-10-02T09:00:00Z',
};

describe('MenuBuilder whole-menu deletion', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;
  let confirmSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onNavigate = vi.fn<(page: string) => void>();
    confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMenu).mockResolvedValue(menu as Awaited<ReturnType<typeof getMenu>>);
    vi.mocked(deleteMenu).mockResolvedValue(undefined);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    confirmSpy.mockRestore();
    vi.clearAllMocks();
  });

  const renderPage = async (currentLang: 'en' | 'zh-TW' = 'zh-TW') => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <MenuBuilder
            currentLang={currentLang}
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={onNavigate}
          />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.textContent).toContain('奶茶'));
    });
  };

  it('confirms and deletes a menu that has no order items', async () => {
    await renderPage();
    const deleteButton = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent?.includes('刪除整份菜單'));
    expect(deleteButton).toBeDefined();

    await act(async () => {
      deleteButton?.click();
      await vi.waitFor(() => expect(deleteMenu).toHaveBeenCalledWith(8));
    });

    expect(confirmSpy).toHaveBeenCalledOnce();
    expect(mountNode.querySelector('button.btn-danger')).toBeNull();
    expect(mountNode.textContent).toContain('新增品項');
  });

  it('does not offer whole-menu deletion when order items exist', async () => {
    vi.mocked(getMenu).mockResolvedValue({
      ...menu,
      status: 'CONFIRMED',
      order_item_count: 1,
    } as Awaited<ReturnType<typeof getMenu>>);

    await renderPage();

    expect(mountNode.textContent).not.toContain('刪除整份菜單');
    expect(deleteMenu).not.toHaveBeenCalled();
  });

  it('only exposes image replacement after a confirmed menu is reopened', async () => {
    const confirmed = {
      ...menu,
      status: 'CONFIRMED',
      can_reopen: true,
    } as Awaited<ReturnType<typeof getMenu>>;
    vi.mocked(getMenu).mockResolvedValue(confirmed);
    vi.mocked(reopenMenu).mockResolvedValue({
      ...confirmed,
      status: 'DRAFT',
      can_reopen: false,
    });

    await renderPage('en');
    expect(mountNode.querySelector('#menu-image-upload')).toBeNull();

    const reopenButton = Array.from(
      mountNode.querySelectorAll<HTMLButtonElement>('button'),
    ).find((item) => item.textContent?.includes('Edit confirmed menu'));
    await act(async () => {
      reopenButton?.click();
      await vi.waitFor(() => expect(reopenMenu).toHaveBeenCalledWith(8));
    });
    const scanButton = Array.from(
      mountNode.querySelectorAll<HTMLButtonElement>('button'),
    ).find((item) => item.textContent?.includes('Scan Photo'));
    await act(async () => scanButton?.click());

    expect(mountNode.querySelector('#menu-image-upload')).not.toBeNull();
  });
});
