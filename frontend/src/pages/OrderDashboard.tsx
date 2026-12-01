import React from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { AccessTime } from '@mui/icons-material';
import { closeGroup, getActiveGroupId, getOrderBoard } from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { recipientSuffix } from '../utils/recipient';

interface OrderDashboardProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const OrderDashboard: React.FC<OrderDashboardProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const queryClient = useQueryClient();
  const boardQuery = useQuery({
    queryKey: ['order-board', groupId],
    refetchInterval: LIVE_REFRESH_MS.busy,
    queryFn: () => getOrderBoard(groupId!),
    enabled: Boolean(groupId),
    retry: false,
  });
  const board = boardQuery.data;
  const closeMutation = useMutation({
    mutationFn: () => closeGroup(groupId!),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['order-board', groupId] });
      void queryClient.invalidateQueries({ queryKey: ['groups'] });
      onNavigate('store-summary');
    },
  });
  const isClosed = board?.is_past_cutoff ?? false;
  const formatDate = (value: string) =>
    new Intl.DateTimeFormat(isZh ? 'zh-TW' : 'en-US', {
      month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
    }).format(new Date(value));

  const handleCloseOrders = () => {
    if (isClosed) {
      onNavigate('store-summary');
      return;
    }
    if (confirm(isZh ? '確定要提前截單嗎？截單後團員將無法修改訂單。' : 'Close orders early? Members will not be able to modify.')) {
      closeMutation.mutate();
    }
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '訂單總覽' : 'Order Overview'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {boardQuery.isPending && <p role="status">{isZh ? '載入訂單中…' : 'Loading orders…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先選擇一個團。' : 'Select a group first.'}</p>}
        {boardQuery.error && <p role="alert">{boardQuery.error.message}</p>}
        {closeMutation.error && <p role="alert">{closeMutation.error.message}</p>}

        {/* 頂部統計指標數據條 */}
        <div className="dashboard-summary">
          <div className="summary-col">
            <div className="summary-label">TOTAL ORDERS</div>
            <div className="summary-value">{board?.submitted_count ?? 0} {isZh ? '筆已送出' : 'submitted'}</div>
          </div>
          <div className="summary-col">
            <div className="summary-label">TOTAL AMOUNT</div>
            <div className="summary-value green">${board?.submitted_total_int ?? 0}</div>
          </div>
          <div className="summary-col">
            <div className="summary-label">STATUS / TIME LEFT</div>
            <div className="summary-value status-dot" style={{ display: 'flex', flexDirection: 'column', gap: '2px' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                <span className="dot green" style={{ width: '8px', height: '8px', backgroundColor: isClosed ? '#c62828' : '#2e7d32', borderRadius: '50%', display: 'inline-block' }}></span>
                <span>{isClosed ? (isZh ? '已截單' : 'Closed') : (isZh ? '收單中' : 'Open')}</span>
              </div>
              <span style={{ fontSize: '11px', color: '#e67e22', fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '3px' }}>
                <AccessTime sx={{ fontSize: 12 }} />
                {board?.closed_at
                  ? `${isZh ? '提前結束' : 'Closed early'} · ${formatDate(board.closed_at)}`
                  : board?.is_past_cutoff
                    ? (isZh ? `原訂截止 ${formatDate(board.cutoff_at)}` : `Deadline ${formatDate(board.cutoff_at)}`)
                    : board ? `${isZh ? '截止' : 'Deadline'} ${formatDate(board.cutoff_at)}` : '—'}
              </span>
            </div>
          </div>
        </div>

        {/* 訂單列表 */}
        <div className="dashboard-orders-list">
          {board && board.orders.length === 0 && <Box sx={{ p: 2, border: '1px dashed var(--glass-border)', borderRadius: '14px', textAlign: 'center' }}>
            {isZh ? '目前還沒有人送出訂單。' : 'No one has submitted an order yet.'}
          </Box>}
          {(board?.orders ?? []).map((order) => (
            <div className="board-item-card" key={order.id}>
              <div className="board-item-info">
                <div className="board-item-name">
                  <span>{order.is_leader ? (isZh ? '你（團長）' : 'You (leader)') : order.display_name}</span>
                </div>
                <div className="board-item-details">{order.items.map((item) => `${item.name} ×${item.qty}${recipientSuffix(item.recipient_name, isZh)}${item.options_note ? ` (${item.options_note})` : ''}`).join('、')}</div>
              </div>
              <div className="board-item-right">
                <div className="board-item-price">${order.total_int}</div>
                <span className={`status-badge ${order.status.toLowerCase()}`}>
                  {order.status === 'LOCKED' ? (isZh ? '已鎖定' : 'Locked') : order.status === 'CONFIRMED' ? (isZh ? '已送出' : 'Submitted') : (isZh ? '草稿' : 'Draft')}
                </span>
              </div>
            </div>
          ))}
        </div>

        {/* 底部操作按鈕 */}
        <div className="btn-group" style={{ marginTop: 'auto', paddingTop: '15px', justifyContent: 'center' }}>
          <button 
            type="button" 
            className="btn-primary" 
            id="btn-close-orders" 
            onClick={handleCloseOrders}
            disabled={!board || closeMutation.isPending}
            style={{ opacity: closeMutation.isPending ? 0.5 : 1 }}
          >
            {closeMutation.isPending ? (isZh ? '截單中…' : 'Closing…') : isClosed ? (isZh ? '查看下單總表' : 'View Order Summary') : (isZh ? '提前結束收單' : 'Close Orders Early')}
          </button>
        </div>

      </Box>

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
