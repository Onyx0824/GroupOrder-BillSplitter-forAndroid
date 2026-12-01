import React from 'react';
import { Box, Button, Typography } from '@mui/material';
import { useQuery } from '@tanstack/react-query';
import { ContentCopy } from '@mui/icons-material';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import {
  getActiveGroupId,
  getCurrentActor,
  getGroupSummary,
  getMemberToken,
  listMyGroups,
  setActiveGroupId,
  startLineGroupBinding,
  startLineMemberLink,
  unlinkLineGroup,
  unlinkLineMember,
  type LineGroupBindingStart,
  type LineMemberLinkStart,
} from '../api/client';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { copyInviteUrl } from '../utils/invite';

interface MyOrderingGroupProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const MyOrderingGroup: React.FC<MyOrderingGroupProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const formatMemberBindingMessage = (code: string) => `綁定 ${code.trim()}`;
  const formatGroupBindingCommand = (code: string) => `/綁定 ${code.trim()}`;
  const [shareMessage, setShareMessage] = React.useState('');
  const [lineMessage, setLineMessage] = React.useState('');
  const [lineError, setLineError] = React.useState('');
  const [lineBusy, setLineBusy] = React.useState('');
  const [groupLineBindings, setGroupLineBindings] = React.useState<Record<number, LineGroupBindingStart>>({});
  const [memberLineLink, setMemberLineLink] = React.useState<LineMemberLinkStart | null>(null);
  const activeGroupId = getActiveGroupId();
  const memberToken = activeGroupId ? getMemberToken(activeGroupId) : undefined;
  const actorQuery = useQuery({
    queryKey: ['current-actor', activeGroupId],
    queryFn: () => getCurrentActor(memberToken),
    retry: false,
  });
  const groupsQuery = useQuery({
    queryKey: ['groups'],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: listMyGroups,
    enabled: actorQuery.data?.kind === 'USER',
  });
  const memberGroupQuery = useQuery({
    queryKey: ['group-summary', activeGroupId],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: () => getGroupSummary(activeGroupId!, memberToken),
    enabled: actorQuery.data?.kind === 'MEMBER' && Boolean(activeGroupId),
    retry: false,
  });
  const groups = groupsQuery.data ?? [];
  const activeGroups = groups.filter((group) => group.settled_at === null);
  const settledGroups = groups.filter((group) => group.settled_at !== null);
  const formatDate = (value: string) =>
    new Intl.DateTimeFormat(isZh ? 'zh-TW' : 'en-US', {
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).format(new Date(value));

  const errorText = (error: unknown) => error instanceof Error
    ? error.message
    : (isZh ? 'LINE 操作失敗，請稍後再試。' : 'LINE action failed. Please try again.');

  const runLineAction = async (key: string, action: () => Promise<void>) => {
    setLineBusy(key);
    setLineError('');
    setLineMessage('');
    try {
      await action();
    } catch (error) {
      setLineError(errorText(error));
    } finally {
      setLineBusy('');
    }
  };

  const handleStartGroupBinding = (groupId: number) => runLineAction(`group-start-${groupId}`, async () => {
    const result = await startLineGroupBinding(groupId);
    setGroupLineBindings((current) => ({ ...current, [groupId]: result }));
    setLineMessage(isZh ? 'LINE 群組綁定碼已建立。' : 'LINE group binding command created.');
  });

  const handleCopyGroupCommand = async (command: string) => {
    try {
      await navigator.clipboard.writeText(command);
      setLineMessage(isZh ? 'LINE 綁定指令已複製。' : 'LINE binding command copied.');
      setLineError('');
    } catch (error) {
      setLineError(errorText(error));
    }
  };

  const handleUnlinkGroup = (groupId: number) => {
    if (!window.confirm(isZh ? '確定解除這個 LINE 群組綁定？' : 'Unlink this LINE group?')) return;
    void runLineAction(`group-unlink-${groupId}`, async () => {
      await unlinkLineGroup(groupId);
      setGroupLineBindings((current) => {
        const next = { ...current };
        delete next[groupId];
        return next;
      });
      setLineMessage(isZh ? '已解除 LINE 群組綁定。' : 'LINE group unlinked.');
    });
  };

  const handleStartMemberLink = () => {
    if (!activeGroupId || !memberToken) {
      setLineError(isZh ? '找不到目前的點餐團或團員憑證。' : 'Current group or member credential is missing.');
      return;
    }
    void runLineAction('member-start', async () => {
      const result = await startLineMemberLink(activeGroupId, memberToken);
      setMemberLineLink(result);
      window.open(result.bot_url, '_blank', 'noopener,noreferrer');
      setLineMessage(isZh ? '已開啟 LINE，請傳送預填的綁定訊息。' : 'LINE opened. Send the prefilled binding message.');
    });
  };

  const handleCopyMemberMessage = async () => {
    if (!memberLineLink) return;
    try {
      await navigator.clipboard.writeText(formatMemberBindingMessage(memberLineLink.code));
      setLineMessage(isZh ? '個人綁定訊息已複製。' : 'Personal binding message copied.');
      setLineError('');
    } catch (error) {
      setLineError(errorText(error));
    }
  };

  const handleReopenMemberLine = () => {
    if (!memberLineLink) return;
    window.open(memberLineLink.bot_url, '_blank', 'noopener,noreferrer');
  };

  const handleUnlinkMember = () => {
    if (!activeGroupId || !memberToken) {
      setLineError(isZh ? '找不到目前的點餐團或團員憑證。' : 'Current group or member credential is missing.');
      return;
    }
    if (!window.confirm(isZh ? '確定解除你的 LINE 綁定？' : 'Unlink your LINE account?')) return;
    void runLineAction('member-unlink', async () => {
      await unlinkLineMember(activeGroupId, memberToken);
      setMemberLineLink(null);
      setLineMessage(isZh ? '已解除你的 LINE 綁定。' : 'Your LINE account was unlinked.');
    });
  };

  const handleShareGroup = async (inviteToken: string) => {
    if (await copyInviteUrl(inviteToken, isZh)) setShareMessage(isZh ? '邀請連結已複製。' : 'Invite link copied.');
  };
  // 點進某一團都先到「餐團總覽」，再從那裡進訂單總覽、菜單、截單（UX 計畫問題 4）
  const openOverview = (groupId: number) => {
    setActiveGroupId(groupId);
    onNavigate('group-overview');
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '我的點餐團' : 'My Ordering Group'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        {actorQuery.isPending && <p role="status">{isZh ? '確認登入狀態中…' : 'Checking session…'}</p>}
        {actorQuery.error && <p role="alert">{actorQuery.error.message}</p>}

        {actorQuery.data?.kind === 'MEMBER' && memberGroupQuery.data && <>
          <h2 className="section-title">{isZh ? '目前加入的團' : 'Current group'}</h2>
          <button className="list-item" onClick={() => openOverview(activeGroupId!)} style={{ cursor: 'pointer', width: '100%', textAlign: 'left' }}>
            <div className="item-title">
              <span>{memberGroupQuery.data.name}</span>
              <span style={{ display: 'block', fontSize: '12px', color: 'var(--text-placeholder)' }}>{memberGroupQuery.data.store_name} · {formatDate(memberGroupQuery.data.cutoff_at)}</span>
            </div>
            <span className="status-badge">{memberGroupQuery.data.is_past_cutoff ? (isZh ? '已截單' : 'Closed') : (isZh ? '收單中' : 'Open')}</span>
          </button>
          {memberGroupQuery.data.is_past_cutoff && <button type="button" className="btn-primary" onClick={() => onNavigate('my-payment')} style={{ marginTop: '12px' }}>{isZh ? '查看應付金額' : 'View amount due'}</button>}
          <Box sx={{ mt: 2, p: 2, border: '1px solid var(--glass-border)', borderRadius: '14px' }}>
            <Typography sx={{ fontSize: 14, mb: 1 }}>
              {isZh ? '請先將官方帳號加為好友，再按下方按鈕開啟 LINE。請把「綁定」和代碼之間只有一個半形空格的訊息傳給官方帳號。' : 'Add the official account as a friend, then open LINE. Send the message exactly as shown, with one regular space between “綁定” and the code.'}
            </Typography>
            <Button type="button" variant="outlined" disabled={lineBusy !== ''} onClick={handleStartMemberLink} sx={{ minHeight: 44, width: '100%', textTransform: 'none' }}>
              {lineBusy === 'member-start' ? (isZh ? '建立中…' : 'Preparing…') : (isZh ? '綁定我的 LINE' : 'Link my LINE')}
            </Button>
            {memberLineLink && <Box sx={{ mt: 1 }}>
              <Typography sx={{ fontSize: 13 }}>{isZh ? '個人綁定訊息：' : 'Personal binding message:'}</Typography>
              <Typography component="code" sx={{ display: 'block', mt: 0.5, overflowWrap: 'anywhere' }}>
                {formatMemberBindingMessage(memberLineLink.code)}
              </Typography>
              <Typography sx={{ mt: 0.5, fontSize: 13 }}>
                {isZh ? '有效至：' : 'Expires: '}{formatDate(memberLineLink.expires_at)}
              </Typography>
              <Button type="button" startIcon={<ContentCopy />} onClick={() => void handleCopyMemberMessage()} sx={{ minHeight: 44, width: '100%', mt: 1, textTransform: 'none' }}>
                {isZh ? '複製個人綁定訊息' : 'Copy personal binding message'}
              </Button>
              <Button type="button" onClick={handleReopenMemberLine} sx={{ minHeight: 44, width: '100%', textTransform: 'none' }}>
                {isZh ? '重新開啟 LINE' : 'Reopen LINE'}
              </Button>
            </Box>}
            <Button type="button" color="error" disabled={lineBusy !== ''} onClick={handleUnlinkMember} sx={{ minHeight: 44, width: '100%', mt: 1, textTransform: 'none' }}>
              {isZh ? '解除我的 LINE 綁定' : 'Unlink my LINE'}
            </Button>
          </Box>
          <p className="empty-state-message">{isZh ? '團員歷史紀錄 API 尚未提供。' : 'Member group history is not available from the API yet.'}</p>
        </>}

        {actorQuery.data?.kind === 'MEMBER' && !activeGroupId && <p role="alert">{isZh ? '找不到目前的點餐團，請重新開啟邀請連結。' : 'No active group was found. Reopen the invite link.'}</p>}

        {actorQuery.data?.kind === 'MEMBER' && memberGroupQuery.error && <p role="alert">{memberGroupQuery.error.message}</p>}

        {actorQuery.data?.kind === 'USER' && <>
        <h2 className="section-title">{isZh ? '進行中' : 'In Progress'}</h2>
        <div className="menu-items-list">
          {activeGroups.map((group) => (
            <Box
              className="list-item"
              key={group.id}
              sx={{ flexDirection: 'column', alignItems: 'stretch', gap: 1 }}
            >
              <button
                type="button"
                onClick={() => openOverview(group.id)}
                style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '8px', width: '100%', minHeight: '44px', border: 0, padding: 0, background: 'transparent', color: 'var(--text-main)', textAlign: 'left', cursor: 'pointer' }}
              >
                <div className="item-title">
                  <span>{group.name}</span>
                  <span style={{ display: 'block', fontSize: '12px', color: 'var(--text-placeholder)' }}>{group.store_name} · {formatDate(group.cutoff_at)}</span>
                </div>
                <span className="status-badge">{group.is_past_cutoff ? (isZh ? '已截單' : 'Closed') : (isZh ? '收單中' : 'Open')}</span>
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => openOverview(group.id)}
                style={{ width: '100%', minHeight: '44px', padding: '8px 12px', fontSize: '14px' }}
              >
                {isZh ? '查看餐團總覽' : 'Open group overview'}
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => { setActiveGroupId(group.id); onNavigate('menu-builder'); }}
                style={{ width: '100%', minHeight: '44px', padding: '8px 12px', fontSize: '14px' }}
              >
                {isZh ? '管理菜單／新增或修改品項' : 'Manage menu / Add or edit items'}
              </button>
              {!group.is_past_cutoff && <Button
                type="button"
                variant="outlined"
                startIcon={<ContentCopy />}
                onClick={() => void handleShareGroup(group.invite_token)}
                sx={{ minHeight: 44, borderRadius: '14px', borderColor: 'var(--glass-border)', color: 'var(--text-main)', textTransform: 'none' }}
              >
                {isZh ? '分享邀請連結' : 'Share invite link'}
              </Button>}
              {!group.is_past_cutoff && <Box sx={{ p: 1.5, border: '1px solid var(--glass-border)', borderRadius: '14px' }}>
                <Button
                  type="button"
                  variant="outlined"
                  disabled={lineBusy !== ''}
                  onClick={() => void handleStartGroupBinding(group.id)}
                  sx={{ width: '100%', minHeight: 44, textTransform: 'none' }}
                >
                  {lineBusy === `group-start-${group.id}` ? (isZh ? '建立中…' : 'Creating…') : (isZh ? '建立 LINE 群組綁定碼' : 'Create LINE group command')}
                </Button>
                {groupLineBindings[group.id] && <Box sx={{ mt: 1 }}>
                  <Typography sx={{ fontSize: 13, mb: 0.5 }}>
                    {isZh ? '請將下列完整指令貼到 LINE 群組；「/綁定」和代碼之間只有一個半形空格。' : 'Paste this exact command into the LINE group; use one regular space between “/綁定” and the code.'}
                  </Typography>
                  <Typography component="code" sx={{ display: 'block', overflowWrap: 'anywhere' }}>{formatGroupBindingCommand(groupLineBindings[group.id].code)}</Typography>
                  <Typography sx={{ fontSize: 13 }}>{isZh ? '有效至：' : 'Expires: '}{formatDate(groupLineBindings[group.id].expires_at)}</Typography>
                  <Button type="button" onClick={() => void handleCopyGroupCommand(formatGroupBindingCommand(groupLineBindings[group.id].code))} sx={{ minHeight: 44, width: '100%', textTransform: 'none' }}>
                    {isZh ? '複製 LINE 綁定指令' : 'Copy LINE binding command'}
                  </Button>
                </Box>}
                <Button
                  type="button"
                  color="error"
                  disabled={lineBusy !== ''}
                  onClick={() => handleUnlinkGroup(group.id)}
                  sx={{ width: '100%', minHeight: 44, mt: 1, textTransform: 'none' }}
                >
                  {isZh ? '解除 LINE 群組綁定' : 'Unlink LINE group'}
                </Button>
              </Box>}
            </Box>
          ))}
          {shareMessage && <p role="status" aria-live="polite" style={{ color: 'var(--text-placeholder)', fontSize: '13px' }}>{shareMessage}</p>}
          {lineMessage && <p role="status" aria-live="polite">{lineMessage}</p>}
          {lineError && <p role="alert">{lineError}</p>}
          {!groupsQuery.isPending && activeGroups.length === 0 && <p className="empty-state-message">{isZh ? '目前沒有進行中的團。' : 'No active groups.'}</p>}
        </div>

        <h2 className="section-title" style={{ marginTop: '14px' }}>{isZh ? '歷史紀錄' : 'History'}</h2>
        <div className="menu-items-list">
          {settledGroups.map((group) => (
            <button className="list-item" key={group.id} onClick={() => openOverview(group.id)} style={{ cursor: 'pointer', width: '100%', textAlign: 'left' }}>
              <div className="item-title">
                <span>{group.name}</span>
                <span style={{ display: 'block', fontSize: '12px', color: 'var(--text-placeholder)' }}>{group.store_name} · {group.settled_at ? formatDate(group.settled_at) : ''}</span>
              </div>
              <span className="status-badge">{isZh ? '已結案' : 'Settled'}</span>
            </button>
          ))}
        </div>

        {groupsQuery.error && <p role="alert">{groupsQuery.error.message}</p>}
        <button type="button" className="btn-primary" onClick={() => onNavigate('create-group')} style={{ marginTop: 'auto' }}>
          {isZh ? '建立新團' : 'Create Group'}
        </button>
        </>}

        {actorQuery.data?.kind === 'MEMBER' && lineMessage && <p role="status" aria-live="polite">{lineMessage}</p>}
        {actorQuery.data?.kind === 'MEMBER' && lineError && <p role="alert">{lineError}</p>}

        {!actorQuery.isPending && actorQuery.error && <button type="button" className="btn-primary" onClick={() => onNavigate('sign-in')} style={{ marginTop: 'auto' }}>{isZh ? '前往登入' : 'Sign in'}</button>}

      </Box>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
