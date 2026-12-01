import { useState, useEffect, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import type { Language, ThemeMode } from './types';
import { getActiveGroupId, getCurrentActor, getMemberToken } from './api/client';
import { IN_APP_HISTORY_KEY } from './components/PageBackButton';

// 引入各頁面元件
import { SignIn } from './pages/SignIn';
import { SignUp } from './pages/SignUp';
import { CreateGroup } from './pages/CreateGroup';
import { JoinGroup } from './pages/JoinGroup';
import { MenuBuilder } from './pages/MenuBuilder';
import { OrderEntry } from './pages/OrderEntry';
import { OrderDashboard } from './pages/OrderDashboard';
import { StoreSummary } from './pages/StoreSummary';
import { InvoiceMatch } from './pages/InvoiceMatch';
import { SplitSettings } from './pages/SplitSettings';
import { PaymentTracking } from './pages/PaymentTracking';
import { MyOrderingGroup } from './pages/MyOrderingGroup';
import { GroupOverview } from './pages/GroupOverview';
import { MyOrders } from './pages/MyOrders';
import { MyPayment } from './pages/MyPayment';

const APP_PAGES = [
  'sign-in',
  'sign-up',
  'create-group',
  'join-group',
  'menu-builder',
  'order-entry',
  'order-board',
  'store-summary',
  'invoice-match',
  'split-settings',
  'payment-tracking',
  'my-group',
  'group-overview',
  'my-orders',
  'my-payment',
] as const;

type AppPage = (typeof APP_PAGES)[number];

const LEADER_ONLY_PAGES: ReadonlySet<AppPage> = new Set([
  'create-group',
  'menu-builder',
  'order-board',
  'store-summary',
  'invoice-match',
  'split-settings',
  'payment-tracking',
]);

interface LeaderRouteGuardProps {
  currentLang: Language;
  children: ReactNode;
}

function LeaderRouteGuard({ currentLang, children }: LeaderRouteGuardProps) {
  const groupId = getActiveGroupId();
  const memberToken = groupId ? getMemberToken(groupId) : undefined;
  const actorQuery = useQuery({
    queryKey: ['route-actor', groupId],
    queryFn: () => getCurrentActor(memberToken),
    retry: false,
  });

  if (actorQuery.isPending) {
    return (
      <div className="access-status-screen">
        <div className="access-status-card" role="status">
          {currentLang === 'zh-TW' ? '正在確認權限…' : 'Checking access…'}
        </div>
      </div>
    );
  }

  if (actorQuery.error || actorQuery.data?.kind !== 'USER') {
    return (
      <div className="access-status-screen">
        <div className="access-status-card" role="alert">
          {currentLang === 'zh-TW' ? '此功能只有團長可以使用。' : 'This feature is available to the group leader only.'}
        </div>
      </div>
    );
  }

  return <>{children}</>;
}

const getPageFromUrl = (): AppPage => {
  const page = new URLSearchParams(window.location.search).get('page');
  if (APP_PAGES.includes(page as AppPage)) return page as AppPage;

  // 團員不需要帳號；加入成功後靠本機保存的 member token 恢復身分。
  const activeGroupId = getActiveGroupId();
  return activeGroupId && getMemberToken(activeGroupId) ? 'my-group' : 'sign-in';
};

export default function App() {
  const [currentLang, setCurrentLang] = useState<Language>(() => {
    return (localStorage.getItem('user_lang') as Language) || 'en';
  });

  const [currentTheme, setCurrentTheme] = useState<ThemeMode>(() => {
    return (localStorage.getItem('user_theme') as ThemeMode) || 'light';
  });

  const [currentPage, setCurrentPage] = useState<AppPage>(getPageFromUrl);
  
  const navigate = (page: string) => {
    if (!APP_PAGES.includes(page as AppPage)) return;

    const nextPage = page as AppPage;
    const url = new URL(window.location.href);
    url.searchParams.set('page', nextPage);

    // 標記「這一頁是從系統內換過來的」，返回鍵靠它判斷上一頁還在不在系統裡（PageBackButton）
    window.history.pushState({ [IN_APP_HISTORY_KEY]: true }, '', url);
    setCurrentPage(nextPage);
  };

  useEffect(() => {
    const handlePopState = () => setCurrentPage(getPageFromUrl());

    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  // 同步 HTML 屬性
  useEffect(() => {
    document.documentElement.setAttribute('lang', currentLang);
    localStorage.setItem('user_lang', currentLang);
  }, [currentLang]);

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', currentTheme);
    localStorage.setItem('user_theme', currentTheme);
  }, [currentTheme]);

  const toggleLang = () => {
    setCurrentLang(prev => (prev === 'en' ? 'zh-TW' : 'en'));
  };

  const toggleTheme = () => {
    setCurrentTheme(prev => (prev === 'light' ? 'dark' : 'light'));
  };

  // 根據目前頁面路由渲染對應元件
  const renderPage = () => {
    const props = {
      currentLang,
      currentTheme,
      onToggleLang: toggleLang,
      onToggleTheme: toggleTheme,
      onNavigate: navigate,
    };

    let page: ReactNode;
    switch (currentPage) {
      case 'sign-in': page = <SignIn {...props} />; break;
      case 'sign-up': page = <SignUp {...props} />; break;
      case 'create-group': page = <CreateGroup {...props} />; break;
      case 'join-group': page = <JoinGroup {...props} />; break;
      case 'menu-builder': page = <MenuBuilder {...props} />; break;
      case 'order-entry': page = <OrderEntry {...props} />; break;
      case 'order-board': page = <OrderDashboard {...props} />; break;
      case 'store-summary': page = <StoreSummary {...props} />; break;
      case 'invoice-match': page = <InvoiceMatch {...props} />; break;
      case 'split-settings': page = <SplitSettings {...props} />; break;
      case 'payment-tracking': page = <PaymentTracking {...props} />; break;
      case 'my-group': page = <MyOrderingGroup {...props} />; break;
      case 'group-overview': page = <GroupOverview {...props} />; break;
      case 'my-orders': page = <MyOrders {...props} />; break;
      case 'my-payment': page = <MyPayment {...props} />; break;
      default: page = <SignIn {...props} />; break;
    }

    return LEADER_ONLY_PAGES.has(currentPage)
      ? <LeaderRouteGuard currentLang={currentLang}>{page}</LeaderRouteGuard>
      : page;
  };

  return <>{renderPage()}</>;
}
