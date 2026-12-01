import React, { useState } from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { ContentCopy } from '@mui/icons-material';
import {
  getActiveGroupId,
  getPaymentBoard,
  markPaymentPaid,
  markPaymentUnpaid,
  settleGroup,
  updatePaymentAccount,
} from '../api/client';
import { ApiError } from '../api/http';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';

interface PaymentTrackingProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const PaymentTracking: React.FC<PaymentTrackingProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const queryClient = useQueryClient();
  const [paymentAccountOverride, setPaymentAccountOverride] = useState<string | null>(null);
  const boardQuery = useQuery({
    queryKey: ['payment-board', groupId],
    refetchInterval: LIVE_REFRESH_MS.busy,
    queryFn: () => getPaymentBoard(groupId!),
    enabled: Boolean(groupId),
    retry: false,
  });
  const board = boardQuery.data;
  const paymentAccount = paymentAccountOverride ?? board?.payment_account ?? '';
  const applyBoard = (updatedBoard: NonNullable<typeof board>) =>
    queryClient.setQueryData(['payment-board', groupId], updatedBoard);
  const accountMutation = useMutation({
    mutationFn: () => updatePaymentAccount(groupId!, { account: paymentAccount.trim() }),
    onSuccess: applyBoard,
  });
  const paidMutation = useMutation({
    mutationFn: (paymentId: number) => markPaymentPaid(groupId!, paymentId),
    onSuccess: applyBoard,
  });
  const unpaidMutation = useMutation({
    mutationFn: (paymentId: number) => markPaymentUnpaid(groupId!, paymentId),
    onSuccess: applyBoard,
  });
  const settlementMutation = useMutation({
    mutationFn: (force: boolean) => settleGroup(groupId!, force),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['groups'] });
      onNavigate('my-group');
    },
    onError: (error, force) => {
      if (!(error instanceof ApiError) || error.status !== 409 || force || !board) return;
      const unpaidRows = board.rows.filter((row) => row.status !== 'PAID');
      const details = unpaidRows.map((row) => `${row.display_name}: $${row.amount_int}`).join('\n');
      if (window.confirm(`${error.message}\n\n${details}\n\n${isZh ? '仍要結案嗎？' : 'Settle anyway?'}`)) {
        settlementMutation.mutate(true);
      }
    },
  });
  const rows = board?.rows ?? [];
  const unpaidRows = rows.filter((row) => row.status !== 'PAID');
  const collectedRows = rows.filter((row) => row.status === 'PAID');

  const handleCopyReminder = () => {
    if (unpaidRows.length === 0) return;
    const names = unpaidRows.map((row) => row.display_name).join(isZh ? '、' : ', ');
    const text = isZh
      ? `提醒：以下團員尚未完成付款：${names}。請至團購頁查看應付金額。`
      : `Reminder: payment is still pending for ${names}. Please check the group page for your amount.`;
    void navigator.clipboard.writeText(text);
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '收款追蹤' : 'Payment Tracking'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {boardQuery.isPending && <p role="status">{isZh ? '載入收款資料中…' : 'Loading payments…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先選擇一個團。' : 'Select a group first.'}</p>}
        {boardQuery.error && <p role="alert">{boardQuery.error.message}</p>}
        {accountMutation.error && <p role="alert">{accountMutation.error.message}</p>}
        {paidMutation.error && <p role="alert">{paidMutation.error.message}</p>}
        {unpaidMutation.error && <p role="alert">{unpaidMutation.error.message}</p>}
        {settlementMutation.error && !(settlementMutation.error instanceof ApiError && settlementMutation.error.status === 409) && <p role="alert">{settlementMutation.error.message}</p>}

        <form onSubmit={(event) => { event.preventDefault(); accountMutation.mutate(); }}>
          <div className="form-group">
            <label>{isZh ? '收款資訊' : 'Payment account'}</label>
            <input className="input-control" value={paymentAccount} onChange={(event) => setPaymentAccountOverride(event.target.value)} maxLength={100} placeholder={isZh ? '銀行代碼與帳號或其他收款方式' : 'Bank account or other payment details'} required />
          </div>
          <button type="submit" className="btn-primary" disabled={!groupId || !paymentAccount.trim() || accountMutation.isPending}>
            {accountMutation.isPending ? (isZh ? '儲存中…' : 'Saving…') : (isZh ? '儲存收款資訊' : 'Save payment account')}
          </button>
        </form>

        <div className="dashboard-summary" style={{ marginBottom: '16px' }}>
          <div className="summary-col">
            <span className="summary-label">{isZh ? '已收' : 'COLLECTED'}</span>
            <span className="summary-value green">${board?.summary.collected_int ?? 0}</span>
          </div>
          <div className="summary-col">
            <span className="summary-label">{isZh ? '待收' : 'PENDING'}</span>
            <span className="summary-value" style={{ color: '#e67e22' }}>${board?.summary.pending_int ?? 0}</span>
          </div>
          <div className="summary-col">
            <span className="summary-label">{isZh ? '總計' : 'TOTAL'}</span>
            <span className="summary-value" style={{ fontWeight: 'bold' }}>${board?.summary.expected_int ?? 0}</span>
          </div>
        </div>

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '已收款' : 'Collected'}</h2>
        </div>

        <div className="menu-items-list" style={{ marginBottom: '14px' }}>
          {collectedRows.map((item) => (
            <div className="list-item" key={item.id}>
              <span className="item-title" style={{ fontWeight: 500 }}>{item.display_name}</span>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <span className="price green" style={{ fontSize: '15px' }}>${item.amount_int}</span>
                <button type="button" className="status-badge confirmed" onClick={() => unpaidMutation.mutate(item.id)} disabled={unpaidMutation.isPending}>{isZh ? '取消已收' : 'Undo paid'}</button>
              </div>
            </div>
          ))}
        </div>

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '待收款' : 'Pending'}</h2>
        </div>

        <div className="menu-items-list">
          {unpaidRows.map((item) => (
            <div className="list-item" key={item.id}>
              <span className="item-title" style={{ fontWeight: 500 }}>{item.display_name}
                {item.reported_account_last5 && <span style={{ display: 'block', fontSize: '12px', color: 'var(--text-placeholder)' }}>{isZh ? `已回報末五碼 ${item.reported_account_last5}` : `Reported account ending ${item.reported_account_last5}`}</span>}
              </span>
              <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                <span className="price green" style={{ fontSize: '15px' }}>${item.amount_int}</span>
                <button type="button" className="status-badge pending" onClick={() => paidMutation.mutate(item.id)} disabled={paidMutation.isPending}>{isZh ? '標記已收' : 'Mark paid'}</button>
              </div>
            </div>
          ))}
        </div>

        <button type="button" className="btn-primary" onClick={handleCopyReminder} disabled={unpaidRows.length === 0} style={{ marginTop: 'auto' }}>
          <ContentCopy sx={{ mr: 1, fontSize: 16 }} />{isZh ? '複製催款訊息' : 'Copy reminder'}
        </button>
        <button type="button" className="btn-primary invoice-confirm-btn" onClick={() => settlementMutation.mutate(false)} disabled={!groupId || !board || settlementMutation.isPending}>
          {settlementMutation.isPending ? (isZh ? '結案中…' : 'Settling…') : (isZh ? '結案' : 'Settle group')}
        </button>

      </Box>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
