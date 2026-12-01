import React, { useState } from 'react';
import { Box, Modal, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { validateRequiredFields } from '../utils/validation';
import { calculateSplit, getActiveGroupId, getInvoice, saveInvoice } from '../api/client';
import { ApiError } from '../api/http';

interface InvoiceMatchProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const InvoiceMatch: React.FC<InvoiceMatchProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const queryClient = useQueryClient();
  const [tabMode, setTabMode] = useState<'manual' | 'scan'>('manual');
  const [discrepancyOpen, setDiscrepancyOpen] = useState(false);
  const [formOverrides, setFormOverrides] = useState<Partial<Record<'totalAmount' | 'deliveryFee' | 'serviceFee' | 'discount', string>>>({});
  const invoiceQuery = useQuery({
    queryKey: ['invoice', groupId],
    queryFn: async () => {
      try {
        return await getInvoice(groupId!);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: Boolean(groupId),
    retry: false,
  });
  const invoice = invoiceQuery.data;
  const splitMutation = useMutation({
    mutationFn: () => calculateSplit(groupId!),
    onSuccess: (splitBoard) => {
      queryClient.setQueryData(['split-board', groupId], splitBoard);
      setDiscrepancyOpen(false);
      onNavigate('split-settings');
    },
  });
  const totalAmount = formOverrides.totalAmount ?? (invoice ? String(invoice.total_amount_int) : '');
  const deliveryFee = formOverrides.deliveryFee ?? String(invoice?.delivery_fee_int ?? 0);
  const serviceFee = formOverrides.serviceFee ?? String(invoice?.service_fee_int ?? 0);
  const discount = formOverrides.discount ?? String(Math.abs(invoice?.discount_int ?? 0));
  const saveMutation = useMutation({
    mutationFn: (payload: { total_amount_int: number; delivery_fee_int: number; service_fee_int: number; discount_int: number }) => saveInvoice(groupId!, payload),
    onSuccess: (invoice) => {
      queryClient.setQueryData(['invoice', groupId], invoice);
      if (invoice.discrepancy) {
        setDiscrepancyOpen(true);
      } else {
        splitMutation.mutate();
      }
    },
  });

  const parseAmount = (value: string): number | null => {
    if (!/^\d+$/.test(value.trim())) return null;
    const amount = Number(value);
    return Number.isSafeInteger(amount) ? amount : null;
  };

  const handleSaveInvoice = (event: React.FormEvent) => {
    event.preventDefault();
    if (!validateRequiredFields([{ value: totalAmount, label: isZh ? '實付總額' : 'Total paid' }], isZh)) return;
    const total = parseAmount(totalAmount);
    const delivery = parseAmount(deliveryFee);
    const service = parseAmount(serviceFee);
    const discountAmount = parseAmount(discount);
    if (total === null || total <= 0 || delivery === null || service === null || discountAmount === null) {
      alert(isZh ? '金額請輸入非負整數，實付總額須大於 0。' : 'Enter whole non-negative amounts; total paid must be greater than zero.');
      return;
    }
    if (groupId) {
      saveMutation.mutate({
        total_amount_int: total,
        delivery_fee_int: delivery,
        service_fee_int: service,
        discount_int: -discountAmount,
      });
    }
  };

  const mismatch = invoice?.discrepancy?.difference_int ?? 0;

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '發票明細與比對' : 'Invoice Match'}
        </Typography>
      </Box>

      <div className="invoice-tab-group">
        <button type="button" className={`invoice-tab-btn ${tabMode === 'manual' ? 'active' : ''}`} onClick={() => setTabMode('manual')}>
          {isZh ? '手動輸入' : 'Manual Input'}
        </button>
        <button type="button" className={`invoice-tab-btn ${tabMode === 'scan' ? 'active' : ''}`} onClick={() => setTabMode('scan')}>
          {isZh ? '掃描發票' : 'Scan Receipt'}
        </button>
      </div>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {invoiceQuery.isPending && <p role="status">{isZh ? '載入帳單中…' : 'Loading invoice…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先選擇一個團。' : 'Select a group first.'}</p>}
        {invoiceQuery.error && <p role="alert">{invoiceQuery.error.message}</p>}
        {saveMutation.error && <p role="alert">{saveMutation.error.message}</p>}
        {splitMutation.error && <p role="alert">{splitMutation.error.message}</p>}

        {tabMode === 'manual' && (
          <form onSubmit={handleSaveInvoice} style={{ marginBottom: '12px' }}>
            <div className="form-group">
              <label>{isZh ? '實付總額（必填）' : 'Total Paid (required)'}</label>
              <input type="number" inputMode="numeric" min="1" step="1" className="input-control" value={totalAmount} onChange={(e) => setFormOverrides((current) => ({ ...current, totalAmount: e.target.value }))} required />
            </div>
            <div className="form-group">
              <label>{isZh ? '外送費' : 'Delivery Fee'}</label>
              <input type="number" inputMode="numeric" min="0" step="1" className="input-control" value={deliveryFee} onChange={(e) => setFormOverrides((current) => ({ ...current, deliveryFee: e.target.value }))} />
            </div>
            <div className="form-group">
              <label>{isZh ? '服務費' : 'Service Fee'}</label>
              <input type="number" inputMode="numeric" min="0" step="1" className="input-control" value={serviceFee} onChange={(e) => setFormOverrides((current) => ({ ...current, serviceFee: e.target.value }))} />
            </div>
            <div className="form-group">
              <label>{isZh ? '折抵' : 'Discount'}</label>
              <input type="number" inputMode="numeric" min="0" step="1" className="input-control" value={discount} onChange={(e) => setFormOverrides((current) => ({ ...current, discount: e.target.value }))} />
            </div>
            <button type="submit" className="btn-primary" style={{ width: '100%', padding: '8px 0', fontSize: '13px', marginTop: '2px' }} disabled={!groupId || saveMutation.isPending}>
              {saveMutation.isPending ? (isZh ? '儲存中…' : 'Saving…') : (isZh ? '儲存帳單並拆帳' : 'Save Invoice & Continue')}
            </button>
          </form>
        )}

        {tabMode === 'scan' && (
          <p role="status">{isZh ? '發票影像辨識尚未提供，請手動輸入實付總額。' : 'Receipt scanning is not available yet. Enter the total manually.'}</p>
        )}

        {invoice && (
          <>
            <div className="menu-section-header">
              <div className="section-title" style={{ margin: 0 }}>{isZh ? '帳單摘要' : 'Invoice Summary'}</div>
            </div>
            <div className="dashboard-summary" style={{ marginTop: '16px', marginBottom: '8px' }}>
              <div className="summary-col">
                <span className="summary-label">INVOICE TOTAL</span>
                <span className="summary-value green">${invoice.total_amount_int}</span>
              </div>
              <div className="summary-col">
                <span className="summary-label">SUBMITTED ORDERS</span>
                <span className="summary-value green">${invoice.submitted_meal_total_int}</span>
              </div>
              <div className="summary-col">
                <span className="summary-label">DIFFERENCE</span>
                <span className="summary-value" style={{ color: mismatch === 0 ? 'inherit' : '#c62828' }}>
                  {mismatch < 0 ? `-$${Math.abs(mismatch)}` : `+$${mismatch}`}
                </span>
              </div>
            </div>
            {invoice.discrepancy && <p role="status">{invoice.discrepancy.message}</p>}
          </>
        )}

      </Box>

      <Modal
        open={discrepancyOpen}
        onClose={() => setDiscrepancyOpen(false)}
        aria-labelledby="invoice-discrepancy-title"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', p: 2 }}
      >
        <Box className="modal-card" role="dialog" aria-modal="true" aria-labelledby="invoice-discrepancy-title" sx={{ width: '100%', maxWidth: 360, p: 3, borderRadius: '24px', position: 'relative' }}>
          <Typography id="invoice-discrepancy-title" variant="h2" className="section-title" sx={{ mt: 0, mb: 1 }}>
            {isZh ? '請核對帳單總額' : 'Review invoice total'}
          </Typography>
          <p style={{ color: 'var(--text-placeholder)', fontSize: '14px', lineHeight: 1.5, marginBottom: '16px' }}>
            {invoice?.discrepancy?.message}
          </p>
          {invoice?.discrepancy && <div className="menu-items-list" style={{ marginBottom: '16px' }}>
            <div className="list-item"><span>{isZh ? '餐點與費用推算' : 'Expected total'}</span><strong>${invoice.discrepancy.expected_total_int}</strong></div>
            <div className="list-item"><span>{isZh ? '實付總額' : 'Amount paid'}</span><strong>${invoice.discrepancy.actual_total_int}</strong></div>
            <div className="list-item"><span>{isZh ? '差額（由團長承擔）' : 'Difference (leader absorbs)'}</span><strong>{invoice.discrepancy.difference_int > 0 ? '+' : '−'}${Math.abs(invoice.discrepancy.difference_int)}</strong></div>
          </div>}
          {splitMutation.error && <p role="alert">{splitMutation.error.message}</p>}
          <div className="btn-group" style={{ gap: '10px' }}>
            <button type="button" className="btn-primary" onClick={() => setDiscrepancyOpen(false)}>
              {isZh ? '返回修正' : 'Back to edit'}
            </button>
            <button type="button" className="btn-primary" onClick={() => splitMutation.mutate()} disabled={!groupId || splitMutation.isPending}>
              {splitMutation.isPending
                ? (isZh ? '正在計算拆帳…' : 'Calculating split…')
                : (isZh ? '確認並計算拆帳' : 'Confirm and calculate split')}
            </button>
          </div>
        </Box>
      </Modal>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
