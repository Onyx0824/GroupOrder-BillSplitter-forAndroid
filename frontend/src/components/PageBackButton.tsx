import React from 'react';
import { ArrowBack } from '@mui/icons-material';

// App.navigate 換頁時會在 history.state 放這個記號
export const IN_APP_HISTORY_KEY = 'groupOrderInApp';

interface PageBackButtonProps {
  label: string;
  fallbackPage: string;
  onNavigate: (page: string) => void;
}

export const PageBackButton: React.FC<PageBackButtonProps> = ({ label, fallbackPage, onNavigate }) => {
  const handleBack = () => {
    // ⚠️ 不能只看 history.length：從 LINE 點邀請連結進來時，上一頁是 LINE 或外部網站，
    // 長度一樣大於 1，按下去就離開系統了（UX 計畫問題 5）。
    // 只有「目前這頁是從系統內換過來的」才往回，否則回到系統內的安全頁面
    const cameFromInsideApp = Boolean((window.history.state as Record<string, unknown> | null)?.[IN_APP_HISTORY_KEY]);
    if (cameFromInsideApp) {
      window.history.back();
      return;
    }
    onNavigate(fallbackPage);
  };

  return (
    <button
      type="button"
      aria-label={label}
      onClick={handleBack}
      className="page-back-button"
    >
      <ArrowBack fontSize="small" aria-hidden="true" />
    </button>
  );
};
