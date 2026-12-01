import React from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { cancelMyOrder, getActiveGroupId, getGroupSummary, getMemberToken, getMyOrder } from '../api/client';
import { ApiError } from '../api/http';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { recipientSuffix } from '../utils/recipient';

interface MyOrdersProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const MyOrders: React.FC<MyOrdersProps> = ({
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
  const orderQuery = useQuery({
    queryKey: ['my-order', groupId],
    refetchInterval: LIVE_REFRESH_MS.waiting,
    queryFn: async () => {
      try {
        return await getMyOrder(groupId!, memberToken);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: Boolean(groupId),
    retry: false,
  });
  const groupQuery = useQuery({
    queryKey: ['group-summary', groupId],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: () => getGroupSummary(groupId!, memberToken),
    enabled: Boolean(groupId),
    retry: false,
  });
  const order = orderQuery.data;
  const cancelMutation = useMutation({
    mutationFn: () => cancelMyOrder(groupId!, memberToken),
    onSuccess: (updatedOrder) => queryClient.setQueryData(['my-order', groupId], updatedOrder),
  });

  const handleCancelOrder = () => {
    if (groupId && order?.can_modify && confirm(isZh ? '確定要取消這筆訂單嗎？' : 'Are you sure you want to cancel this order?')) {
      cancelMutation.mutate();
    }
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <div className="header-group" style={{ justifyContent: 'space-between', padding: '0 10px', width: '100%' }}>
        <div style={{ width: '70px' }}></div>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '我的訂單' : 'My Orders'}
        </Typography>
        <div style={{ width: '70px', textAlign: 'right' }}>
          <span className="status-badge confirmed" style={{ fontSize: '10px', padding: '3px 8px' }}>
            {order?.status ?? '—'}
          </span>
        </div>
      </div>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {orderQuery.isPending && <p role="status">{isZh ? '載入訂單中…' : 'Loading order…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先加入或選擇一個團。' : 'Join or select a group first.'}</p>}
        {orderQuery.error && <p role="alert">{orderQuery.error.message}</p>}
        {groupQuery.error && <p role="alert">{groupQuery.error.message}</p>}
        {cancelMutation.error && <p role="alert">{cancelMutation.error.message}</p>}
        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0, fontSize: '15px' }}>
            {groupQuery.data ? `${groupQuery.data.name} · ${groupQuery.data.store_name}` : (isZh ? '目前團' : 'Current group')}
          </h2>
        </div>

        <div className="menu-items-list" style={{ marginBottom: '12px' }}>
          {(order?.items.length ?? 0) === 0 ? (
            <p style={{ fontSize: '13px', color: 'var(--text-placeholder)', textAlign: 'center', padding: '10px' }}>
              {isZh ? '目前無進行中的點餐' : 'No active items'}
            </p>
          ) : (
            order?.items.map((item) => (
              <div className="list-item" key={item.id} style={{ flexDirection: 'column', alignItems: 'flex-start', gap: '4px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
                  <span className="item-title" style={{ fontWeight: 600 }}>
                    {item.name} × {item.qty}{recipientSuffix(item.recipient_name, isZh)}
                  </span>
                  <span className="price green" style={{ fontSize: '15px' }}>${item.subtotal_int}</span>
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text-placeholder)' }}>
                  {item.options_note ?? ''}
                </div>
              </div>
            ))
          )}
        </div>

        <div className="list-item" style={{ justifyContent: 'space-between', backgroundColor: 'rgba(255, 255, 255, 0.28)', marginBottom: '16px' }}>
          <span className="item-title" style={{ fontWeight: 'bold' }}>{isZh ? '小計' : 'Subtotal'}</span>
          <span className="price green" style={{ fontSize: '17px' }}>${order?.total_int ?? 0}</span>
        </div>

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '歷史訂單' : 'Order History'}</h2>
        </div>

        <div className="menu-items-list">
          <p style={{ fontSize: '13px', color: 'var(--text-placeholder)' }}>
            {isZh ? '歷史訂單查詢 API 尚未提供。' : 'Order history is not available from the API yet.'}
          </p>
        </div>

      </Box>

      <div className="btn-group" style={{ marginBottom: '15px' }}>
        <button type="button" className="btn-primary" onClick={() => onNavigate('order-entry')} disabled={!order?.can_modify} style={{ background: 'rgba(255, 255, 255, 0.75)' }}>
          {isZh ? '修改' : 'Modify'}
        </button>
        <button type="button" className="btn-primary btn-danger" onClick={handleCancelOrder} disabled={!order?.can_modify || cancelMutation.isPending}>
          {isZh ? '取消' : 'Cancel'}
        </button>
      </div>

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
