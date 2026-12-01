import React, { useState } from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { ContentCopy } from '@mui/icons-material';
import { getActiveGroupId, getMemberToken, getMyOrder, getMySplit, reportTransfer } from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { keepDigits } from '../utils/validation';
import { recipientSuffix } from '../utils/recipient';

interface MyPaymentProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const MyPayment: React.FC<MyPaymentProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const memberToken = groupId ? getMemberToken(groupId) : undefined;
  const queryClient = useQueryClient();
  const [accountLast5, setAccountLast5] = useState('');
  const splitQuery = useQuery({
    queryKey: ['my-split', groupId],
    refetchInterval: LIVE_REFRESH_MS.waiting,
    queryFn: () => getMySplit(groupId!, memberToken),
    enabled: Boolean(groupId),
    retry: false,
  });
  const orderQuery = useQuery({
    queryKey: ['my-order', groupId],
    refetchInterval: LIVE_REFRESH_MS.waiting,
    queryFn: () => getMyOrder(groupId!, memberToken),
    enabled: Boolean(groupId),
    retry: false,
  });
  const paymentData = splitQuery.data;
  const payment = paymentData?.payment;
  const reportMutation = useMutation({
    mutationFn: () => reportTransfer(groupId!, { account_last5: accountLast5 }, memberToken),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['my-split', groupId] });
      setAccountLast5('');
    },
  });

  const copyAccount = () => {
    if (paymentData?.payment_account) void navigator.clipboard.writeText(paymentData.payment_account);
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '我要付多少' : 'My Payment'}
        </Typography>
      </Box>

      {/* 上方應付總額突出卡片 */}
      {splitQuery.isPending && <p role="status">{isZh ? '載入拆帳中…' : 'Loading split…'}</p>}
      {!groupId && <p role="alert">{isZh ? '請先加入或選擇一個團。' : 'Join or select a group first.'}</p>}
      {splitQuery.error && <p role="alert">{splitQuery.error.message}</p>}
      {paymentData && <>
      <div className="payment-hero-card">
        <div className="hero-label">{isZh ? '你需要付' : 'You Owe'}</div>
        <div className="hero-amount">${paymentData.split.final_amount_int}</div>
        <div className="hero-subtext">{paymentData.group_name} · {paymentData.store_name}</div>
        <span className={`status-badge ${payment?.status === 'UNPAID' ? 'pending' : 'confirmed'}`} style={{ fontSize: '10px', padding: '2px 8px', marginTop: '4px' }}>
          {payment?.status === 'PAID'
            ? (isZh ? '已收款' : 'PAID')
            : payment?.reported_account_last5
              ? (isZh ? '已回報轉帳，待團長確認' : 'Reported, awaiting leader')
              : payment
                ? (isZh ? '未付款' : 'UNPAID')
                : paymentData.split.is_leader
                  ? (isZh ? '團長份額' : 'Leader share')
                  : (isZh ? '沒有個人收款紀錄' : 'No payment record')}
        </span>
      </div>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '金額明細' : 'Breakdown'}</h2>
        </div>

        <div className="menu-items-list">
          {(orderQuery.data?.items ?? []).map((item) => (
            <div className="list-item" key={item.id} style={{ padding: '9px 16px' }}>
              <span className="item-title" style={{ fontSize: '14px' }}>{item.name} × {item.qty}{recipientSuffix(item.recipient_name, isZh)}</span>
              <span className="price green" style={{ fontSize: '14px' }}>${item.subtotal_int}</span>
            </div>
          ))}
          {orderQuery.error && <p role="alert">{orderQuery.error.message}</p>}
        </div>

        <div className="menu-items-list" style={{ marginTop: '4px', marginBottom: '12px' }}>
          <div className="list-item" style={{ padding: '9px 16px' }}>
            <span className="item-title" style={{ fontWeight: 600, fontSize: '14px' }}>{isZh ? '餐點小計' : 'Food Subtotal'}</span>
            <span className="price green" style={{ fontSize: '14px' }}>${paymentData.split.meal_amount_int}</span>
          </div>
          <div className="list-item" style={{ padding: '9px 16px' }}>
            <span className="item-title" style={{ fontSize: '13px', color: 'var(--text-placeholder)' }}>{isZh ? '外送費分攤' : 'Delivery share'}</span>
            <span className="price green" style={{ fontSize: '13px' }}>${paymentData.split.delivery_share_int}</span>
          </div>
          <div className="list-item" style={{ padding: '9px 16px' }}>
            <span className="item-title" style={{ fontSize: '13px', color: '#387b28' }}>{isZh ? '服務費分攤' : 'Service fee share'}</span>
            <span className="price green" style={{ fontSize: '13px' }}>+${paymentData.split.service_fee_share_int}</span>
          </div>
          <div className="list-item" style={{ padding: '9px 16px' }}>
            <span className="item-title" style={{ fontSize: '13px', color: 'var(--text-placeholder)' }}>{isZh ? '折抵分攤' : 'Discount share'}</span>
            <span className="price green" style={{ fontSize: '13px' }}>${paymentData.split.discount_share_int}</span>
          </div>
          {paymentData.split.remainder_adjustment_int !== 0 && <div className="list-item" style={{ padding: '9px 16px' }}>
            <span className="item-title" style={{ fontSize: '13px' }}>{isZh ? '尾差調整' : 'Remainder adjustment'}</span>
            <span className="price green" style={{ fontSize: '13px' }}>${paymentData.split.remainder_adjustment_int}</span>
          </div>
          }
        </div>

        <div className="list-item" style={{ justifyContent: 'space-between', backgroundColor: 'rgba(255, 255, 255, 0.28)', marginBottom: '14px' }}>
          <span className="item-title" style={{ fontWeight: 'bold' }}>{isZh ? '應付總額' : 'Total Due'}</span>
          <span className="price green" style={{ fontSize: '17px' }}>${paymentData.split.final_amount_int}</span>
        </div>

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '收款資訊' : 'Payment Info'}</h2>
        </div>

        <div className="payment-info-box">
          <div className="payment-info-row">
            <span className="label">{isZh ? '付款對象' : 'Pay to'}</span>
            <span className="value">{isZh ? '團長' : 'Group leader'}</span>
          </div>
          <div className="payment-info-row">
            <span className="label">{isZh ? '付款方式' : 'Method'}</span>
            <span className="value">{isZh ? '依團長提供的收款資訊' : 'As specified by the leader'}</span>
          </div>
          <div className="payment-info-row">
            <span className="label">{isZh ? '帳號' : 'Account'}</span>
            <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
              <span className="value" style={{ fontFamily: 'monospace', fontSize: '13px' }}>{paymentData.payment_account ?? (isZh ? '團長尚未提供' : 'Not provided yet')}</span>
              <button type="button" className="edit-icon-btn" onClick={copyAccount} disabled={!paymentData.payment_account} style={{ color: 'var(--price-green)' }}>
                <ContentCopy sx={{ fontSize: 14 }} />
              </button>
            </div>
          </div>
        </div>

        {payment && payment.status !== 'PAID' && <form onSubmit={(event) => { event.preventDefault(); reportMutation.mutate(); }}>
          <div className="form-group">
            <label>{isZh ? '轉出帳號末五碼' : 'Last five digits of sending account'}</label>
            {/* 不設 maxLength：全形數字要先進 onChange 才能轉成半形，長度交給 keepDigits 控制 */}
            <input type="text" inputMode="numeric" pattern="[0-9]{5}" className="input-control" aria-label={isZh ? '轉出帳號末五碼' : 'Last five digits of sending account'} value={accountLast5} onChange={(event) => setAccountLast5(keepDigits(event.target.value, 5))} required />
            {/* 按鈕在未滿 5 碼時是停用的；不說明原因的話，使用者只會覺得「按了沒反應」 */}
            {accountLast5.length < 5 && <p role="status" style={{ fontSize: '13px', color: 'var(--text-placeholder)', margin: '6px 0 0' }}>
              {isZh ? `請填滿 5 碼數字（目前 ${accountLast5.length} 碼）` : `Enter all 5 digits (${accountLast5.length}/5)`}
            </p>}
          </div>
          <button type="submit" className="btn-primary invoice-confirm-btn" disabled={accountLast5.length !== 5 || reportMutation.isPending}>
            {reportMutation.isPending ? (isZh ? '回報中…' : 'Reporting…') : payment?.reported_account_last5 ? (isZh ? '更新轉帳回報' : 'Update transfer report') : (isZh ? '回報已轉帳' : 'Report transfer')}
          </button>
          {/* 結果緊貼在按鈕下面：原本錯誤訊息在頁首、成功時什麼都不顯示，按下去像沒反應 */}
          {reportMutation.error && <p role="alert">{reportMutation.error.message}</p>}
          {payment.reported_account_last5 && <p role="status">
            {isZh
              ? `✅ 已回報末五碼 ${payment.reported_account_last5}，等團長確認收款。`
              : `✅ Reported ${payment.reported_account_last5}. Waiting for the leader to confirm.`}
          </p>}
        </form>}
        {!payment && <p role="status">{isZh ? '此筆拆帳沒有個人收款紀錄。' : 'There is no payment record for this split.'}</p>}

      </Box>
      </>}

      <BottomNav
        currentLang={currentLang}
        currentTheme={currentTheme}
        onToggleLang={onToggleLang}
        onToggleTheme={onToggleTheme}
        onNavigate={onNavigate}
      />
    </Box>
  );
};