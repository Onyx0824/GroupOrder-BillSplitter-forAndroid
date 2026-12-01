import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getActiveGroupId, getCurrentActor, getMemberToken, getMyOrder, getMySplit, reportTransfer } from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { MyPayment } from './MyPayment';

vi.mock('../api/client', () => ({
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getMemberToken: vi.fn(),
  getMyOrder: vi.fn(),
  getMySplit: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
  reportTransfer: vi.fn(),
}));

type MySplit = Awaited<ReturnType<typeof getMySplit>>;

// 團員還沒回報轉帳的拆帳結果
const unreportedSplit = {
  split: {
    id: 1,
    group_member_id: 5,
    display_name: 'Member',
    is_leader: false,
    meal_amount_int: 100,
    delivery_share_int: 10,
    service_fee_share_int: 0,
    discount_share_int: 0,
    remainder_adjustment_int: 0,
    final_amount_int: 110,
    created_at: '2026-10-18T09:00:00Z',
    updated_at: '2026-10-18T09:00:00Z',
  },
  group_name: '午餐團',
  store_name: '便當店',
  invoice_total_amount_int: 220,
  participant_count: 2,
  payment: { transfer_note_code: 'A1B2', status: 'UNPAID', reported_account_last5: null, marked_paid_at: null },
  payment_account: '012-345678',
} as MySplit;

describe('MyPayment transfer report', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let queryClient: QueryClient;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    vi.mocked(getActiveGroupId).mockReturnValue(8);
    vi.mocked(getMemberToken).mockReturnValue('member-token');
    vi.mocked(getCurrentActor).mockResolvedValue({ kind: 'MEMBER', id: 5, display: 'Member', group_id: 8, role: 'MEMBER' });
    vi.mocked(getMyOrder).mockResolvedValue({ items: [] } as unknown as Awaited<ReturnType<typeof getMyOrder>>);
    vi.mocked(getMySplit).mockResolvedValue(unreportedSplit);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  const render = async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={queryClient}>
          <MyPayment currentLang="zh-TW" currentTheme="light" onToggleLang={vi.fn()} onToggleTheme={vi.fn()} onNavigate={vi.fn()} />
        </QueryClientProvider>,
      );
    });
    await act(async () => {
      await vi.waitFor(() => expect(mountNode.querySelector('input[aria-label="轉出帳號末五碼"]')).not.toBeNull());
    });
  };

  const typeInto = (input: HTMLInputElement, value: string) => {
    act(() => {
      const valueSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
      valueSetter?.call(input, value);
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
  };

  it('explains why the button is disabled until all five digits are entered', async () => {
    await render();
    const input = mountNode.querySelector<HTMLInputElement>('input[aria-label="轉出帳號末五碼"]')!;
    const button = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find((b) => b.textContent === '回報已轉帳')!;

    expect(button.disabled).toBe(true);
    expect(mountNode.textContent).toContain('請填滿 5 碼數字（目前 0 碼）');

    typeInto(input, '123');
    expect(mountNode.textContent).toContain('目前 3 碼');
  });

  it('accepts full-width digits, reports them, and confirms right under the button', async () => {
    vi.mocked(reportTransfer).mockResolvedValue({ ...unreportedSplit.payment!, reported_account_last5: '45678' });
    await render();
    const input = mountNode.querySelector<HTMLInputElement>('input[aria-label="轉出帳號末五碼"]')!;

    typeInto(input, '４５６７８');
    expect(input.value).toBe('45678');
    expect(mountNode.textContent).not.toContain('請填滿 5 碼數字');

    // 送出後重新查詢拆帳，伺服器回來的資料已經有末五碼
    vi.mocked(getMySplit).mockResolvedValue({
      ...unreportedSplit,
      payment: { ...unreportedSplit.payment!, reported_account_last5: '45678' },
    });
    const button = Array.from(mountNode.querySelectorAll<HTMLButtonElement>('button')).find((b) => b.textContent === '回報已轉帳')!;
    await act(async () => {
      button.click();
      await vi.waitFor(() => expect(mountNode.textContent).toContain('✅ 已回報末五碼 45678，等團長確認收款。'));
    });
    expect(reportTransfer).toHaveBeenCalledWith(8, { account_last5: '45678' }, 'member-token');
  });

  it('shows a failed report next to the button instead of at the top of the page', async () => {
    vi.mocked(reportTransfer).mockRejectedValue(new Error('回報失敗，請再試一次'));
    await render();
    typeInto(mountNode.querySelector<HTMLInputElement>('input[aria-label="轉出帳號末五碼"]')!, '12345');

    const form = mountNode.querySelector('form')!;
    await act(async () => {
      form.querySelector<HTMLButtonElement>('button[type="submit"]')!.click();
      await vi.waitFor(() => expect(form.textContent).toContain('回報失敗，請再試一次'));
    });
  });

  it('polls the split so a leader marking the payment as received shows up without reloading', async () => {
    await render();
    const options = queryClient.getQueryCache().find({ queryKey: ['my-split', 8] })?.options as { refetchInterval?: number };
    expect(options.refetchInterval).toBe(LIVE_REFRESH_MS.waiting);
  });
});
