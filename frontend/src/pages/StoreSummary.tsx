import React from 'react';
import { Box, Typography } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { ContentCopy, ArrowForward } from '@mui/icons-material';
import { getActiveGroupId, getOrderBoard } from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';

interface StoreSummaryProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const StoreSummary: React.FC<StoreSummaryProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const boardQuery = useQuery({
    queryKey: ['order-board', groupId],
    refetchInterval: LIVE_REFRESH_MS.busy,
    queryFn: () => getOrderBoard(groupId!),
    enabled: Boolean(groupId),
    retry: false,
  });
  const submittedOrders = (boardQuery.data?.orders ?? []).filter(
    (order) => order.status === 'CONFIRMED' || order.status === 'LOCKED',
  );
  const lineItems = new Map<string, { name: string; note: string | null; qty: number }>();
  for (const order of submittedOrders) {
    for (const item of order.items) {
      const key = `${item.name}\u0000${item.options_note ?? ''}`;
      const existing = lineItems.get(key);
      lineItems.set(key, {
        name: item.name,
        note: item.options_note,
        qty: (existing?.qty ?? 0) + item.qty,
      });
    }
  }
  const summaryItems = [...lineItems.values()];

  const handleCopySummary = () => {
    const orderText = summaryItems
      .map((item, index) => `${index + 1}. ${item.name}${item.note ? ` (${item.note})` : ''} x${item.qty}`)
      .join('\n');
    void navigator.clipboard.writeText(`${isZh ? '您好，我要訂：' : 'Order:'}\n${orderText}`);
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '下單總表' : 'Order Summary'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {boardQuery.isPending && <p role="status">{isZh ? '整理訂單中…' : 'Loading orders…'}</p>}
        {boardQuery.error && <p role="alert">{boardQuery.error.message}</p>}
        {summaryItems.length === 0 && !boardQuery.isPending && <p className="empty-state-message">{isZh ? '目前沒有已送出的品項。' : 'No submitted items yet.'}</p>}
        <div className="menu-section-header">
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '向店家下單品項' : 'Items to Order'}</h2>
          <span className="count-badge">{summaryItems.reduce((count, item) => count + item.qty, 0)} {isZh ? '份' : 'items'}</span>
        </div>

        <div className="menu-items-list" style={{ marginTop: '10px' }}>
          {summaryItems.map((item) => (
          <div className="list-item" key={`${item.name}-${item.note ?? ''}`} style={{ flexDirection: 'column', alignItems: 'flex-start', gap: '4px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
              <span className="item-title" style={{ fontWeight: 600 }}>{item.name}{item.note ? ` (${item.note})` : ''}</span>
              <span className="price green" style={{ fontSize: '16px' }}>× {item.qty}</span>
            </div>
          </div>
          ))}
        </div>

        <div className="btn-group" style={{ flexDirection: 'column', gap: '12px', marginTop: 'auto', paddingTop: '15px' }}>
          <button type="button" className="btn-primary" onClick={handleCopySummary} disabled={summaryItems.length === 0} style={{ background: 'rgba(255, 255, 255, 0.75)', width: '100%' }}>
            <ContentCopy sx={{ mr: 1, fontSize: 16 }} />
            {isZh ? '複製下單文字' : 'Copy Order Text'}
          </button>
          <button type="button" className="btn-primary invoice-confirm-btn" onClick={() => onNavigate('invoice-match')} style={{ width: '100%' }}>
            {isZh ? '拿到發票，開始對帳' : 'Next: Invoice Match'}
            <ArrowForward sx={{ ml: 1, fontSize: 16 }} />
          </button>
        </div>

      </Box>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
