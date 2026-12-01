// src/components/BottomNav.tsx
import React from 'react';
import { Box, Button, IconButton, Modal, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { 
  AccountBalance,
  Apps,
  DarkMode, 
  Description,
  Groups,
  LightMode, 
  Login,
  PersonAdd,
  Receipt,
  Restaurant,
  AttachMoney, 
  ListAlt, 
  AddBox, 
  Logout,
  ViewList,
} from '@mui/icons-material';
import type { Language, ThemeMode } from '../types';
import { getActiveGroupId, getCurrentActor, getMemberToken, logout, removeMemberToken } from '../api/client';
import { ApiError } from '../api/http';
import { PageBackButton } from './PageBackButton';

interface BottomNavProps {
  currentLang: Language;
  currentTheme: ThemeMode;
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const BottomNav: React.FC<BottomNavProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isDark = currentTheme === 'dark';
  const isZh = currentLang === 'zh-TW';
  const [moreOpen, setMoreOpen] = React.useState(false);
  const queryClient = useQueryClient();
  const activeGroupId = getActiveGroupId();
  const actorQuery = useQuery({
    queryKey: ['current-actor', activeGroupId],
    queryFn: () => getCurrentActor(activeGroupId ? getMemberToken(activeGroupId) : undefined),
    retry: false,
  });
  const isLeader = actorQuery.data?.kind === 'USER';
  const isAuthenticated = Boolean(actorQuery.data);
  const signOutMutation = useMutation({
    mutationFn: async () => {
      const groupId = getActiveGroupId();
      try {
        const actor = await getCurrentActor(groupId ? getMemberToken(groupId) : undefined);
        if (actor.kind === 'USER') {
          await logout();
        } else {
          removeMemberToken(actor.group_id!);
        }
      } catch (error) {
        if (!(error instanceof ApiError && error.status === 401)) throw error;
        if (groupId) removeMemberToken(groupId);
      }
      localStorage.removeItem('active_group_id');
    },
    onSuccess: () => {
      queryClient.clear();
      onNavigate('sign-in');
    },
    onError: (error) => window.alert(error.message),
  });
  const handleLeaderAction = () => {
    if (isLeader) {
      signOutMutation.mutate();
      return;
    }
    onNavigate('sign-in');
  };
  const featureItems = [
    // 選單版面採 onyx 的設計（c60f6c0，11/15 組內決定改回）：
    // 登入／註冊直接放在功能格子最前面，團長登入後就隱藏，不另設「團長帳號」區塊。
    // 團長登入後要登出，用底部列的「登出」或選單最下方的「登出或離開團」
    ...(!isLeader ? [ // 還不是團長（未登入或只是團員）才顯示這兩顆
      { page: 'sign-in', label: isZh ? '登入' : 'Sign in', icon: <Login /> }, // 前往登入頁
      { page: 'sign-up', label: isZh ? '註冊' : 'Sign up', icon: <PersonAdd /> }, // 前往註冊頁
    ] : []), // 已是團長：不放任何帳號按鈕
    ...(isAuthenticated ? [
      { page: 'my-group', label: isZh ? '我的點餐團' : 'My groups', icon: <Groups /> },
      { page: 'order-entry', label: isZh ? '點餐' : 'Place an order', icon: <Restaurant /> },
      { page: 'my-orders', label: isZh ? '我的訂單' : 'My orders', icon: <ListAlt /> },
      { page: 'my-payment', label: isZh ? '我的應付金額' : 'My amount due', icon: <AccountBalance /> },
    ] : []),
    ...(isLeader ? [
      { page: 'create-group', label: isZh ? '建立點餐團' : 'Create a group', icon: <AddBox /> },
      { page: 'order-board', label: isZh ? '訂單總覽' : 'Order Overview', icon: <ViewList /> },
      { page: 'store-summary', label: isZh ? '店家總覽' : 'Store summary', icon: <Receipt /> },
      { page: 'invoice-match', label: isZh ? '帳單核對' : 'Invoice check', icon: <Description /> },
      { page: 'split-settings', label: isZh ? '拆帳設定' : 'Split settings', icon: <AccountBalance /> },
      { page: 'payment-tracking', label: isZh ? '收款追蹤' : 'Payment tracking', icon: <AttachMoney /> },
    ] : []),
  ];
  const navigateFromMore = (page: string) => {
    setMoreOpen(false);
    onNavigate(page);
  };
  const featureButtonSx = {
    minHeight: 52,
    justifyContent: 'flex-start',
    textAlign: 'left',
    px: 1.25,
    borderRadius: '14px',
    color: 'var(--text-main)',
    backgroundColor: 'var(--input-glass-bg)',
    border: 'var(--glass-border)',
    fontSize: 12,
    '& .MuiButton-startIcon': { mr: 0.75 },
  } as const;

  return (
    <>
      <PageBackButton
        label={isZh ? '返回上一頁' : 'Go back'}
        fallbackPage={isAuthenticated ? 'my-group' : 'sign-in'}
        onNavigate={onNavigate}
      />
      <Box
        component="nav"
        className="bottom-nav"
        aria-label={isZh ? '主要導覽' : 'Main navigation'}
        sx={{
          width: '100%',
          maxWidth: 414,
          minHeight: 68,
          background: isDark ? 'rgba(35, 47, 54, 0.92)' : 'rgba(230, 240, 242, 0.72)',
          backdropFilter: 'blur(14px)',
          borderRadius: '22px',
          border: '1px solid rgba(255, 255, 255, 0.7)',
          display: 'flex',
          justifyContent: 'space-around',
          alignItems: 'center',
          px: '6px',
          boxShadow: '2px 2px 4px rgba(0, 0, 0, 0.25)',
          flexShrink: 0,
          my: 1,
        }}
      >
        <IconButton
          onClick={onToggleTheme}
          aria-label={isZh ? (isDark ? '切換為淺色模式' : '切換為深色模式') : (isDark ? 'Switch to light mode' : 'Switch to dark mode')}
          title={isZh ? '切換主題' : 'Toggle theme'}
          sx={{ width: 44, height: 44, color: 'var(--text-main)' }}
        >
          {isDark ? <LightMode fontSize="small" /> : <DarkMode fontSize="small" />}
        </IconButton>
        <Button
          className="bottom-nav-action"
          onClick={handleLeaderAction}
          disabled={isLeader && signOutMutation.isPending}
          startIcon={isLeader ? <Logout /> : <Login />}
        >
          {isLeader
            ? (signOutMutation.isPending ? (isZh ? '登出中…' : 'Signing out…') : (isZh ? '登出' : 'Sign out'))
            : (isZh ? '團長登入' : 'Leader')}
        </Button>
        <Button className="bottom-nav-action" onClick={() => setMoreOpen(true)} startIcon={<Apps />} aria-haspopup="dialog">
          {isZh ? '更多功能' : 'More'}
        </Button>
        <Button className="bottom-nav-action" onClick={() => onNavigate(isAuthenticated ? 'order-entry' : 'sign-in')} startIcon={<Restaurant />}>
          {isZh ? '點餐' : 'Order'}
        </Button>
        <Box
          component="button"
          className="nav-item lang-btn"
          onClick={onToggleLang}
          aria-label={isZh ? '切換語言' : 'Change language'}
          title={isZh ? '切換語言' : 'Change language'}
          sx={{
            fontSize: '12px',
            fontWeight: 'bold',
            background: isDark ? 'rgba(255, 255, 255, 0.12)' : 'rgba(0, 0, 0, 0.08)',
              flex: '0 0 44px',
              width: 44,
              height: 44,
            border: 'none',
            borderRadius: '12px',
            cursor: 'pointer',
            color: 'var(--text-main)',
          }}
        >
          {currentLang === 'en' ? '中文' : 'EN'}
        </Box>
      </Box>

      <Modal
        open={moreOpen}
        onClose={() => setMoreOpen(false)}
        aria-labelledby="more-features-title"
        sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', p: 2 }}
      >
        <Box
          role="dialog"
          aria-modal="true"
          aria-labelledby="more-features-title"
          sx={{
            width: '100%',
            maxWidth: 390,
            maxHeight: 'min(82dvh, 720px)',
            overflowY: 'auto',
            p: 2.5,
            borderRadius: '24px',
            color: 'var(--text-main)',
            background: 'var(--card-glass-bg)',
            backgroundImage: 'var(--glass-light-gradient)',
            backdropFilter: 'var(--glass-blur)',
            border: 'var(--glass-border)',
            boxShadow: 'var(--figma-drop-shadow)',
            outline: 'none',
          }}
        >
          <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 2 }}>
            <Typography id="more-features-title" variant="h2" className="section-title" sx={{ m: 0 }}>
              {isZh ? '所有功能' : 'All features'}
            </Typography>
            <IconButton onClick={() => setMoreOpen(false)} aria-label={isZh ? '關閉' : 'Close'} sx={{ color: 'var(--text-main)' }}>
              <span aria-hidden="true">×</span>
            </IconButton>
          </Box>
          <Box sx={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 1 }}>
            {featureItems.map((item) => (
              <Button
                key={item.page}
                onClick={() => navigateFromMore(item.page)}
                startIcon={item.icon}
                sx={featureButtonSx}
              >
                {item.label}
              </Button>
            ))}
          </Box>
          <Button
            fullWidth
            onClick={() => signOutMutation.mutate()}
            disabled={signOutMutation.isPending}
            startIcon={<Logout />}
            sx={{ mt: 1.5, minHeight: 48, color: 'var(--text-main)' }}
          >
            {signOutMutation.isPending ? (isZh ? '處理中…' : 'Working…') : (isZh ? '登出或離開團' : 'Sign out or leave group')}
          </Button>
        </Box>
      </Modal>
    </>
  );
};
