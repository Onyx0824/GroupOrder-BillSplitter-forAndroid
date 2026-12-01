import React from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { calculateSplit, getActiveGroupId, getSplitBoard } from '../api/client';
import { ApiError } from '../api/http';

interface SplitSettingsProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const SplitSettings: React.FC<SplitSettingsProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const groupId = getActiveGroupId();
  const queryClient = useQueryClient();
  const splitQuery = useQuery({
    queryKey: ['split-board', groupId],
    queryFn: async () => {
      try {
        return await getSplitBoard(groupId!);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: Boolean(groupId),
    retry: false,
  });
  const calculateMutation = useMutation({
    mutationFn: () => calculateSplit(groupId!),
    onSuccess: (board) => {
      queryClient.setQueryData(['split-board', groupId], board);
    },
  });
  const splitData = splitQuery.data;
  const formatShare = (label: string, amount: number) => `${label} ${amount < 0 ? '-' : '+'}$${Math.abs(amount)}`;

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '拆帳設定' : 'Split Settings'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {splitQuery.isPending && <p role="status">{isZh ? '載入拆帳結果中…' : 'Loading split…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先選擇一個團。' : 'Select a group first.'}</p>}
        {splitQuery.error && <p role="alert">{splitQuery.error.message}</p>}
        {calculateMutation.error && <p role="alert">{calculateMutation.error.message}</p>}

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '分攤規則' : 'Splitting Rules'}</h2>
        </div>

        <div className="menu-items-list" style={{ marginBottom: '16px' }}>
          <div className="list-item"><span className="item-title">{isZh ? '分攤方式：均分' : 'Method: Equal split'}</span></div>
          <div className="list-item"><span className="item-title">{isZh ? '尾差歸屬：由團長承接' : 'Remainder: Leader absorbs it'}</span></div>
          {splitData && <>
            <div className="list-item"><span className="item-title">{isZh ? '外送費' : 'Delivery'}</span><span>${splitData.invoice.delivery_fee_int}</span></div>
            <div className="list-item"><span className="item-title">{isZh ? '服務費' : 'Service fee'}</span><span>${splitData.invoice.service_fee_int}</span></div>
            <div className="list-item"><span className="item-title">{isZh ? '折抵' : 'Discount'}</span><span>${splitData.invoice.discount_int}</span></div>
          </>}
        </div>

        <div className="menu-section-header" style={{ marginBottom: '8px' }}>
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '拆帳結果' : 'Split Result'}</h2>
        </div>

        <div className="menu-items-list">
          {splitData?.splits.map((split) => (
            <div className="list-item" key={split.id} style={{ flexDirection: 'column', alignItems: 'flex-start', gap: '4px' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
                <span className="item-title" style={{ fontWeight: 600 }}>{split.is_leader ? (isZh ? '你（團長）' : 'You (leader)') : split.display_name}</span>
                <span className="price green" style={{ fontSize: '16px' }}>${split.final_amount_int}</span>
              </div>
              <div style={{ fontSize: '12px', color: 'var(--text-placeholder)' }}>
                {formatShare(isZh ? '餐點' : 'Meals', split.meal_amount_int)} · {formatShare(isZh ? '外送' : 'Delivery', split.delivery_share_int)} · {formatShare(isZh ? '服務費' : 'Service', split.service_fee_share_int)} · {formatShare(isZh ? '折抵' : 'Discount', split.discount_share_int)} · {formatShare(isZh ? '尾差' : 'Remainder', split.remainder_adjustment_int)}
              </div>
            </div>
          ))}
        </div>

        {splitData && <div className="list-item" style={{ flexDirection: 'column', alignItems: 'flex-start', gap: '4px', marginTop: '10px', backgroundColor: 'rgba(255, 255, 255, 0.28)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', width: '100%', alignItems: 'center' }}>
            <span className="item-title" style={{ fontWeight: 'bold' }}>{isZh ? '應付總額／實付總額' : 'Due / Paid'}</span>
            <span className="price green" style={{ fontSize: '17px' }}>${splitData.total_final_amount_int} / ${splitData.invoice.total_amount_int}</span>
          </div>
          <span style={{ fontSize: '12px', color: 'var(--text-placeholder)' }}>{isZh ? `參與 ${splitData.participant_count} 人；未送出訂單 ${splitData.excluded_count} 人` : `${splitData.participant_count} participants; ${splitData.excluded_count} without submitted orders`}</span>
        </div>}

        <button type="button" className="btn-primary invoice-confirm-btn" onClick={() => splitData ? onNavigate('payment-tracking') : calculateMutation.mutate()} style={{ marginTop: '16px' }} disabled={!groupId || splitQuery.isPending || calculateMutation.isPending}>
          {calculateMutation.isPending ? (isZh ? '計算中…' : 'Calculating…') : splitData ? (isZh ? '前往收款追蹤' : 'Go to Payments') : (isZh ? '計算拆帳' : 'Calculate Split')}
        </button>

      </Box>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};