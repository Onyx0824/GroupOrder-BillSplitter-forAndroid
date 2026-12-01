import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveGroupId, getCurrentActor, getGroupSummary, getMemberToken, getMenu, getMyOrder, saveMyOrder, submitMyOrder } from '../api/client';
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
  submitMyOrder: vi.fn(),
  submitAllDraftOrders: vi.fn(),
  updateDraftOrderItem: vi.fn(),
  deleteDraftOrderItem: vi.fn(),
}));

const existingOrder = {
  id: 3,
  group_member_id: 5,
  display_name: 'Member',
  is_leader: false,
  status: 'DRAFT',
  items: [{ id: 9, menu_item_id: 7, name: '奶茶', qty: 2, subtotal_int: 100, options_note: '少冰' }],
  total_int: 100,
  can_modify: true,
  created_at: '2026-10-02T10:00:00Z',
  updated_at: '2026-10-02T10:00:00Z',
};

describe('OrderEntry item notes', () => {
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
    vi.mocked(getMemberToken).mockReturnValue('member-token');
    vi.mocked(getCurrentActor).mockResolvedValue({
      kind: 'MEMBER',
      id: 5,
      display: 'Member',
    } as Awaited<ReturnType<typeof getCurrentActor>>);
    vi.mocked(getMenu).mockResolvedValue({
      id: 2,
      group_id: 8,
      status: 'CONFIRMED',
      source: 'MANUAL',
      items: [{ id: 7, name: '奶茶', price_int: 50 }],
      order_item_count: 1,
      can_reopen: false,
      created_at: '2026-10-02T09:00:00Z',
      updated_at: '2026-10-02T09:00:00Z',
    } as Awaited<ReturnType<typeof getMenu>>);
    vi.mocked(getGroupSummary).mockResolvedValue({
      name: '午餐團',
      store_name: '飲料店',
      cutoff_at: '2026-10-03T12:00:00Z',
      is_past_cutoff: false,
      closed_at: null,
      settled_at: null,
    } as Awaited<ReturnType<typeof getGroupSummary>>);
    vi.mocked(getMyOrder).mockResolvedValue(existingOrder as Awaited<ReturnType<typeof getMyOrder>>);
    vi.mocked(saveMyOrder).mockResolvedValue(existingOrder as Awaited<ReturnType<typeof saveMyOrder>>);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  it('loads and submits the note with the selected item', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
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
      await vi.waitFor(() => expect(mountNode.querySelector('input[aria-label="奶茶 備註"]')).not.toBeNull());
    });
    const noteInput = mountNode.querySelector<HTMLInputElement>('input[aria-label="奶茶 備註"]');
    expect(noteInput?.value).toBe('少冰');

    act(() => {
      const valueSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      valueSetter?.call(noteInput, '去冰');
      noteInput?.dispatchEvent(new Event('input', { bubbles: true }));
      noteInput?.dispatchEvent(new Event('change', { bubbles: true }));
    });

    const saveButton = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button'))
      .find((button) => button.textContent?.includes('下一步：確認訂單'));
    await act(async () => {
      saveButton?.click();
      await vi.waitFor(() => expect(saveMyOrder).toHaveBeenCalled());
    });

    expect(saveMyOrder).toHaveBeenCalledWith(8, {
      items: [{ menu_item_id: 7, qty: 2, options_note: '去冰', recipient_name: null }],
    }, 'member-token');
    expect(onNavigate).not.toHaveBeenCalled();
    expect(submitMyOrder).not.toHaveBeenCalled();
    expect(mountNode.textContent).toContain('確認訂單');
  });
});
