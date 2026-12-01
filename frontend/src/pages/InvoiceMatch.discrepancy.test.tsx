import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { calculateSplit, getActiveGroupId, getInvoice, saveInvoice } from '../api/client';
import { InvoiceMatch } from './InvoiceMatch';

vi.mock('../api/client', () => ({
  calculateSplit: vi.fn(),
  getActiveGroupId: vi.fn(),
  getCurrentActor: vi.fn(),
  getInvoice: vi.fn(),
  getMemberToken: vi.fn(),
  logout: vi.fn(),
  removeMemberToken: vi.fn(),
  saveInvoice: vi.fn(),
}));

const savedInvoice = {
  id: 1,
  group_id: 8,
  total_amount_int: 1320,
  delivery_fee_int: 60,
  service_fee_int: 0,
  discount_int: 0,
  created_at: '2026-10-02T10:00:00Z',
  submitted_meal_total_int: 1190,
  discrepancy: {
    expected_total_int: 1250,
    actual_total_int: 1320,
    difference_int: 70,
    message: '實付比訂單加總多 70 元，這筆差額會算在你（團長）身上。',
  },
};

describe('InvoiceMatch discrepancy confirmation', () => {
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
    vi.mocked(getInvoice).mockResolvedValue({
      ...savedInvoice,
      total_amount_int: 1200,
      delivery_fee_int: 0,
      submitted_meal_total_int: 1200,
      discrepancy: null,
    } as Awaited<ReturnType<typeof getInvoice>>);
    vi.mocked(saveInvoice).mockResolvedValue(savedInvoice as Awaited<ReturnType<typeof saveInvoice>>);
    vi.mocked(calculateSplit).mockResolvedValue({
      splits: [],
      invoice: savedInvoice,
      total_final_amount_int: 1320,
      participant_count: 0,
      excluded_count: 0,
    } as Awaited<ReturnType<typeof calculateSplit>>);
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    vi.clearAllMocks();
  });

  it('calculates the split only after explicit confirmation', async () => {
    await act(async () => {
      root.render(
        <QueryClientProvider client={new QueryClient()}>
          <InvoiceMatch
            currentLang="en"
            currentTheme="light"
            onToggleLang={vi.fn()}
            onToggleTheme={vi.fn()}
            onNavigate={onNavigate}
          />
        </QueryClientProvider>,
      );
    });

    const numberInputs = mountNode.querySelectorAll<HTMLInputElement>('input[type="number"]');
    const valueSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set;
    act(() => {
      valueSetter?.call(numberInputs[0], '1320');
      numberInputs[0]?.dispatchEvent(new Event('input', { bubbles: true }));
      numberInputs[0]?.dispatchEvent(new Event('change', { bubbles: true }));
      mountNode.querySelector('form')?.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    });

    await act(async () => {
      await vi.waitFor(() => expect(document.body.textContent).toContain('Confirm and calculate split'));
    });
    expect(onNavigate).not.toHaveBeenCalled();

    const confirmButton = Array.from(document.body.querySelectorAll<HTMLButtonElement>('[role="dialog"] button'))
      .find((button) => button.textContent?.includes('Confirm and calculate split'));
    act(() => confirmButton?.click());
    await act(async () => {
      await vi.waitFor(() => expect(calculateSplit).toHaveBeenCalledWith(8));
    });
    expect(onNavigate).toHaveBeenCalledWith('split-settings');
  });
});
