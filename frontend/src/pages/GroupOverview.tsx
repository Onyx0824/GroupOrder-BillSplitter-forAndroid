import React from 'react';
import { Box, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { closeGroup, getActiveGroupId, getCurrentActor, getGroupSummary, getMemberToken, getMyOrder, getOrderBoard, listMyGroups } from '../api/client';
import { ApiError } from '../api/http';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { copyInviteUrl } from '../utils/invite';

interface GroupOverviewProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

// 餐團總覽：「我的點餐團」點進某一團後的操作中心（UX 計畫問題 4）。
// 只放這團的狀態摘要與入口，訂單、菜單、拆帳等細節仍在原本的頁面——
// 不重寫既有頁面，入口集中在這裡就好（2026-10-18 決定）
export const GroupOverview: React.FC<GroupOverviewProps> = ({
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
  const [shareMessage, setShareMessage] = React.useState('');
  const actorQuery = useQuery({
    queryKey: ['current-actor', groupId],
    queryFn: () => getCurrentActor(memberToken),
    retry: false,
  });
  const isLeader = actorQuery.data?.kind === 'USER';
  const isMember = actorQuery.data?.kind === 'MEMBER';
  const summaryQuery = useQuery({
    queryKey: ['group-summary', groupId],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: () => getGroupSummary(groupId!, memberToken),
    enabled: Boolean(groupId),
    retry: false,
  });
  // 以下兩個只有團長能查：訂單件數與金額、邀請連結
  const boardQuery = useQuery({
    queryKey: ['order-board', groupId],
    refetchInterval: LIVE_REFRESH_MS.busy,
    queryFn: () => getOrderBoard(groupId!),
    enabled: Boolean(groupId) && isLeader,
    retry: false,
  });
  const groupsQuery = useQuery({
    queryKey: ['groups'],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: listMyGroups,
    enabled: isLeader,
  });
  const myOrderQuery = useQuery({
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
    enabled: Boolean(groupId) && isMember,
    retry: false,
  });
  const closeMutation = useMutation({
    mutationFn: () => closeGroup(groupId!),
    onSuccess: () => Promise.all([['group-summary', groupId], ['order-board', groupId], ['groups']]
      .map((queryKey) => queryClient.invalidateQueries({ queryKey }))),
  });

  const summary = summaryQuery.data;
  const board = boardQuery.data;
  const inviteToken = groupsQuery.data?.find((group) => group.id === groupId)?.invite_token;
  const isOpen = Boolean(summary && !summary.is_past_cutoff && !summary.settled_at);
  const status = !summary ? ''
    : summary.settled_at ? (isZh ? '已結案' : 'Settled')
      : summary.closed_at ? (isZh ? '已提前結束收單' : 'Closed early')
        : summary.is_past_cutoff ? (isZh ? '已截單' : 'Closed')
          : (isZh ? '收單中' : 'Open');
  const formatDate = (value: string) => new Intl.DateTimeFormat(isZh ? 'zh-TW' : 'en-US', {
    month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).format(new Date(value));

  const handleClose = () => {
    if (window.confirm(isZh ? '確定要提前結束收單嗎？之後團員就不能再點餐或改單。' : 'Close orders now? Members will no longer be able to order or edit.')) closeMutation.mutate();
  };
  const handleShare = async () => {
    if (inviteToken && await copyInviteUrl(inviteToken, isZh)) setShareMessage(isZh ? '邀請連結已複製。' : 'Invite link copied.');
  };

  // 依身分與團的狀態決定有哪些入口：團員看不到團長功能（UX 計畫問題 4）
  const actions: Array<{ key: string; label: string; onClick: () => void; show: boolean }> = [
    { key: 'order-board', label: isZh ? '訂單總覽' : 'Order Overview', onClick: () => onNavigate('order-board'), show: isLeader },
    { key: 'menu-builder', label: isZh ? '菜單維護' : 'Manage menu', onClick: () => onNavigate('menu-builder'), show: isLeader },
    { key: 'share', label: isZh ? '分享邀請連結' : 'Share invite link', onClick: () => void handleShare(), show: isLeader && isOpen && Boolean(inviteToken) },
    { key: 'close', label: closeMutation.isPending ? (isZh ? '處理中…' : 'Working…') : (isZh ? '提前結束收單' : 'Close orders early'), onClick: handleClose, show: isLeader && isOpen },
    { key: 'store-summary', label: isZh ? '店家總覽' : 'Store summary', onClick: () => onNavigate('store-summary'), show: isLeader && !isOpen },
    { key: 'invoice-match', label: isZh ? '帳單核對' : 'Invoice check', onClick: () => onNavigate('invoice-match'), show: isLeader && !isOpen },
    { key: 'split-settings', label: isZh ? '拆帳設定' : 'Split settings', onClick: () => onNavigate('split-settings'), show: isLeader && !isOpen },
    { key: 'payment-tracking', label: isZh ? '收款追蹤' : 'Payment tracking', onClick: () => onNavigate('payment-tracking'), show: isLeader && !isOpen },
    { key: 'order-entry', label: isZh ? '點餐' : 'Place an order', onClick: () => onNavigate('order-entry'), show: isMember && isOpen },
    { key: 'my-orders', label: isZh ? '我的訂單' : 'My orders', onClick: () => onNavigate('my-orders'), show: isMember },
    { key: 'my-payment', label: isZh ? '我要付多少' : 'My amount due', onClick: () => onNavigate('my-payment'), show: isMember && !isOpen },
  ];

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>
      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500, overflowWrap: 'anywhere' }}>
          {summary?.name ?? (isZh ? '餐團總覽' : 'Group Overview')}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {!groupId && <p role="alert">{isZh ? '請先從「我的點餐團」選一個團。' : 'Choose a group from My groups first.'}</p>}
        {(actorQuery.isPending || summaryQuery.isPending) && Boolean(groupId) && <p role="status">{isZh ? '載入中…' : 'Loading…'}</p>}
        {[actorQuery.error, summaryQuery.error, boardQuery.error, myOrderQuery.error, closeMutation.error].map((error, index) => error
          && <p role="alert" key={index}>{error.message}</p>)}

        {summary && <Box className="list-item" sx={{ flexDirection: 'column', alignItems: 'flex-start', gap: 0.5, mb: 2 }}>
          <Typography sx={{ fontWeight: 700 }}>{summary.store_name} · <span role="status">{status}</span></Typography>
          <Typography sx={{ fontSize: 13, color: 'var(--text-placeholder)' }}>
            {isZh ? '截止' : 'Cutoff'} {formatDate(summary.cutoff_at)}
          </Typography>
          {board && (board.submitted_count + board.draft_count === 0
            ? <Typography>{isZh ? '目前還沒有人送出訂單。' : 'No one has submitted an order yet.'}</Typography>
            : <Typography>
              {isZh
                ? `已送出 ${board.submitted_count} 筆 · 草稿 ${board.draft_count} 筆 · 已送出金額 $${board.submitted_total_int}`
                : `${board.submitted_count} submitted · ${board.draft_count} drafts · $${board.submitted_total_int} submitted`}
            </Typography>)}
          {isMember && myOrderQuery.data !== undefined && <Typography>
            {myOrderQuery.data
              ? (isZh ? `我的訂單：${myOrderQuery.data.items.length} 項 · $${myOrderQuery.data.total_int}` : `My order: ${myOrderQuery.data.items.length} item(s) · $${myOrderQuery.data.total_int}`)
              : (isZh ? '你還沒有點餐。' : 'You have not ordered yet.')}
          </Typography>}
        </Box>}

        {summary && <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 1 }}>
          {actions.filter((action) => action.show).map((action) => (
            <button key={action.key} type="button" className="btn-primary" onClick={action.onClick}
              disabled={action.key === 'close' && closeMutation.isPending}
              style={{ width: '100%', minHeight: '48px', padding: '8px 12px', fontSize: '14px' }}>
              {action.label}
            </button>
          ))}
        </Box>}
        {shareMessage && <p role="status" aria-live="polite" style={{ color: 'var(--text-placeholder)', fontSize: '13px' }}>{shareMessage}</p>}
      </Box>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
