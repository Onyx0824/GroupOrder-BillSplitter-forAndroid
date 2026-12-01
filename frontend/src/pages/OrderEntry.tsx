import React, { useEffect, useState } from 'react';
import { Box, Button, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { OrderItemDetailsDrawer } from '../components/OrderItemDetailsDrawer';
import {
  getActiveGroupId,
  getCurrentActor,
  getGroupSummary,
  getMemberToken,
  getMenu,
  getMyOrder,
  getOrderItemDraftSummary,
  listMyGroups,
  saveMyOrder,
  setActiveGroupId,
  submitAllDraftOrders,
  submitMyOrder,
} from '../api/client';
import { ApiError } from '../api/http';
import { LIVE_REFRESH_MS } from '../utils/liveRefresh';
import { SELF_LABEL, toIdentity, toRecipientName } from '../utils/recipient';

interface OrderEntryProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const OrderEntry: React.FC<OrderEntryProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const [selectedGroupId, setSelectedGroupId] = useState<number | undefined>(() => getActiveGroupId());
  const groupId = selectedGroupId;
  const memberToken = groupId ? getMemberToken(groupId) : undefined;
  const queryClient = useQueryClient();
  const actorQuery = useQuery({
    queryKey: ['current-actor', groupId],
    queryFn: () => getCurrentActor(memberToken),
    enabled: true,
    retry: false,
  });
  const groupsQuery = useQuery({
    queryKey: ['groups'],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: listMyGroups,
    enabled: actorQuery.data?.kind === 'USER',
    retry: false,
  });
  const menuQuery = useQuery({
    queryKey: ['menu', groupId],
    refetchInterval: LIVE_REFRESH_MS.rare,
    queryFn: () => getMenu(groupId!, memberToken),
    enabled: Boolean(groupId),
    retry: false,
  });
  const groupQuery = useQuery({
    queryKey: ['group-summary', groupId],
    queryFn: () => getGroupSummary(groupId!, memberToken),
    enabled: Boolean(groupId),
    refetchInterval: LIVE_REFRESH_MS.waiting,
    retry: false,
  });
  const myOrderQuery = useQuery({
    queryKey: ['my-order', groupId],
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
  const itemSummaryQuery = useQuery({
    queryKey: ['item-summary', groupId],
    queryFn: () => getOrderItemDraftSummary(groupId!),
    enabled: Boolean(groupId) && actorQuery.data?.kind === 'USER',
    refetchInterval: LIVE_REFRESH_MS.waiting,
    refetchOnWindowFocus: true,
    retry: false,
  });
  // 新增了但還沒存進訂單的名字；已經存過的名字從後端的訂單讀回來
  const [addedIdentityNames, setAddedIdentityNames] = useState<string[]>([]);
  const [activeIdentity, setActiveIdentity] = useState(SELF_LABEL);
  const [newIdentityName, setNewIdentityName] = useState('');
  // 使用者動過的數量與備註（依身分分開）；沒動過的身分直接顯示後端的值
  const [identityQuantities, setIdentityQuantities] = useState<Record<string, Record<number, number>>>({});
  const [identityNotes, setIdentityNotes] = useState<Record<string, Record<number, string>>>({});
  const groupSelectionInitializedRef = React.useRef(false);
  const [selectedMenuItemId, setSelectedMenuItemId] = useState<number | null>(null);
  const [batchReviewOpen, setBatchReviewOpen] = useState(false);
  const [reviewOpen, setReviewOpen] = useState(false);
  const detailsTriggerRef = React.useRef<HTMLElement | null>(null);
  const menuItems = menuQuery.data?.items ?? [];
  const isClosed = groupQuery.data?.is_past_cutoff ?? false;
  const isSettled = Boolean(groupQuery.data?.settled_at);
  const isLeader = actorQuery.data?.kind === 'USER';
  const canOrder = Boolean(menuQuery.data?.status === 'CONFIRMED' && !isClosed);
  // 後端訂單依代訂名稱分組（PR #40）：名字和數量都從伺服器來，換手機或清除瀏覽器資料也不會不見
  const serverQuantities: Record<string, Record<number, number>> = {};
  const serverNotes: Record<string, Record<number, string>> = {};
  for (const item of myOrderQuery.data?.items ?? []) {
    const identity = toIdentity(item.recipient_name);
    serverQuantities[identity] = { ...serverQuantities[identity], [item.menu_item_id]: item.qty };
    serverNotes[identity] = { ...serverNotes[identity], [item.menu_item_id]: item.options_note ?? '' };
  }
  const identityNames = [...new Set([SELF_LABEL, ...Object.keys(serverQuantities), ...addedIdentityNames])];
  const getIdentityQuantities = (identity: string) =>
    identityQuantities[identity] ?? serverQuantities[identity] ?? {};
  const getIdentityNotes = (identity: string) =>
    identityNotes[identity] ?? serverNotes[identity] ?? {};
  const activeQuantities = getIdentityQuantities(activeIdentity);
  const activeNotes = getIdentityNotes(activeIdentity);
  const addIdentity = () => {
    const name = newIdentityName.trim();
    if (!name) return;
    if (identityNames.includes(name)) {
      alert(isZh ? '這個暱稱已經存在。' : 'That nickname already exists.');
      return;
    }
    setAddedIdentityNames((current) => [...current, name]);
    setActiveIdentity(name);
    setNewIdentityName('');
  };
  const saveMutation = useMutation({
    mutationFn: () => saveMyOrder(
      groupId!,
      {
        // 每個身分的每個品項各送一筆，不再合併數量或把備註串起來（UX 計畫問題 8）
        items: identityNames.flatMap((identity) => menuItems
          .filter((item) => (getIdentityQuantities(identity)[item.id] ?? 0) > 0)
          .map((item) => ({
            menu_item_id: item.id,
            qty: getIdentityQuantities(identity)[item.id],
            options_note: getIdentityNotes(identity)[item.id]?.trim() || null,
            recipient_name: toRecipientName(identity),
          }))),
      },
      memberToken,
    ),
    onSuccess: (order) => {
      queryClient.setQueryData(['my-order', groupId], order);
      // 存好之後以伺服器為準；留著本機的修改會蓋掉之後 LINE 加點的數量
      setIdentityQuantities({});
      setIdentityNotes({});
      setReviewOpen(true);
    },
  });
  const submitMutation = useMutation({
    mutationFn: () => submitMyOrder(groupId!, memberToken),
    onSuccess: (order) => {
      queryClient.setQueryData(['my-order', groupId], order);
      onNavigate('my-orders');
    },
  });
  const batchMutation = useMutation({
    mutationFn: () => submitAllDraftOrders(groupId!),
    onSuccess: async () => {
      await Promise.all([
        ['item-summary', groupId],
        ['order-board', groupId],
        ['store-summary', groupId],
        ['my-order', groupId],
      ].map((queryKey) => queryClient.invalidateQueries({ queryKey })));
      setBatchReviewOpen(false);
    },
  });

  const itemDraftSummary = new Map(
    (itemSummaryQuery.data?.items ?? []).map((item) => [item.menu_item_id, item]),
  );

  const handleQtyChange = (index: number, delta: number) => {
    setIdentityQuantities((currentByIdentity) => {
      const currentIdentityQuantities = currentByIdentity[activeIdentity]
        ?? serverQuantities[activeIdentity] ?? {};
      const current = currentIdentityQuantities[index] || 0;
      const next = Math.max(0, current + delta);
      return { ...currentByIdentity, [activeIdentity]: { ...currentIdentityQuantities, [index]: next } };
    });
  };

  const handleSaveDraft = () => {
    if (!groupId || !canOrder || !identityNames.some((identity) => menuItems.some((item) => (getIdentityQuantities(identity)[item.id] ?? 0) > 0))) {
      alert(isZh ? '請至少選擇一個品項。' : 'Choose at least one item.');
      return;
    }
    saveMutation.mutate();
  };

  useEffect(() => {
    if (actorQuery.data?.kind !== 'USER' || !groupsQuery.data) return;

    const openGroups = groupsQuery.data.filter((group) => !group.is_past_cutoff && !group.settled_at);
    if (openGroups.length === 0) {
      if (selectedGroupId !== undefined) setSelectedGroupId(undefined);
      return;
    }

    if (openGroups.length === 1 && !openGroups.some((group) => group.id === selectedGroupId)) {
      setSelectedGroupId(openGroups[0].id);
      setActiveGroupId(openGroups[0].id);
      return;
    }

    if (openGroups.length > 1 && !groupSelectionInitializedRef.current) {
      groupSelectionInitializedRef.current = true;
      setSelectedGroupId(undefined);
      setReviewOpen(false);
    }
  }, [actorQuery.data?.kind, groupsQuery.data, selectedGroupId]);

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '我要點餐' : 'Order Entry'}
        </Typography>
      </Box>

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        
        {actorQuery.data?.kind === 'USER' && (groupsQuery.data?.some((group) => !group.is_past_cutoff && !group.settled_at) ?? false) && <Box sx={{ mb: 2 }}>
          <Typography component="h2" className="section-title" sx={{ mb: 1 }}>{isZh ? '先選擇點餐團' : 'Choose an ordering group first'}</Typography>
          <Box sx={{ display: 'grid', gap: 1 }}>
            {(groupsQuery.data ?? []).filter((group) => !group.is_past_cutoff && !group.settled_at).map((group) => (
              <Button
                key={group.id}
                type="button"
                variant={selectedGroupId === group.id ? 'contained' : 'outlined'}
                onClick={() => {
                  if (selectedGroupId !== group.id && identityNames.some((identity) => Object.values(getIdentityQuantities(identity)).some((qty) => qty > 0) || Object.values(getIdentityNotes(identity)).some(Boolean)) && !window.confirm(isZh ? '目前有尚未儲存的內容，確定切換餐團嗎？' : 'You have unsaved items. Switch groups anyway?')) return;
                  setSelectedGroupId(group.id);
                  setActiveGroupId(group.id);
                  setReviewOpen(false);
                  // 換團時清掉上一團還沒存的修改，名字與數量改由新團的訂單帶回來
                  setAddedIdentityNames([]);
                  setActiveIdentity(SELF_LABEL);
                  setIdentityQuantities({});
                  setIdentityNotes({});
                }}
                sx={{ minHeight: 52, justifyContent: 'space-between', textTransform: 'none' }}
              >
                <span>{group.name} · {group.store_name}</span>
                <span>{isZh ? `截止 ${new Date(group.cutoff_at).toLocaleString('zh-TW')}` : new Date(group.cutoff_at).toLocaleString()}</span>
              </Button>
            ))}
          </Box>
        </Box>}
        {actorQuery.data?.kind === 'USER' && groupsQuery.data && !groupsQuery.data.some((group) => !group.is_past_cutoff && !group.settled_at) && <p role="status">
          {isZh ? '目前沒有可以點餐的餐團。' : 'There are no open ordering groups available.'}
        </p>}
        {menuQuery.isPending && <p role="status">{isZh ? '載入菜單中…' : 'Loading menu…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先加入或選擇一個團。' : 'Join or select a group first.'}</p>}
        {menuQuery.error && <p role="alert">{menuQuery.error.message}</p>}
        {groupQuery.error && <p role="alert">{groupQuery.error.message}</p>}
        {myOrderQuery.error && <p role="alert">{myOrderQuery.error.message}</p>}
        {actorQuery.error && <p role="alert">{actorQuery.error.message}</p>}
        {isLeader && itemSummaryQuery.isPending && <p role="status">{isZh ? '載入團員草稿彙總中…' : 'Loading member draft summary…'}</p>}
        {isLeader && itemSummaryQuery.error && <p role="alert">{itemSummaryQuery.error.message}</p>}
        {saveMutation.error && <p role="alert">{saveMutation.error.message}</p>}
        {submitMutation.error && <p role="alert">{submitMutation.error.message}</p>}
        {batchMutation.error && <p role="alert">{batchMutation.error.message}</p>}
        {groupQuery.data && <Box sx={{ mb: 2, p: 1.5, border: '1px solid var(--glass-border)', borderRadius: '14px' }}>
          <Typography component="h2" sx={{ fontSize: 16, fontWeight: 700, mb: 0.5 }}>
            {isZh ? '目前點餐團' : 'Current ordering group'}
          </Typography>
          <Typography role="status">
            {groupQuery.data.name} · {groupQuery.data.store_name}
            {isClosed && ` · ${groupQuery.data.closed_at
              ? (isZh ? `團長已於 ${new Intl.DateTimeFormat('zh-TW', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(groupQuery.data.closed_at))} 提前結束收單` : `Closed early at ${new Intl.DateTimeFormat('en-US', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }).format(new Date(groupQuery.data.closed_at))}`)
              : (isZh ? '已截止收單' : 'Ordering closed')}`}
          </Typography>
        </Box>}
        {isClosed && actorQuery.data?.kind === 'MEMBER' && <button
          type="button"
          className="btn-primary"
          onClick={() => onNavigate('my-payment')}
          style={{ marginBottom: '16px' }}
        >
          {isZh ? '查看我的應付金額' : 'View my amount due'}
        </button>}
        {isSettled && <p role="status">{isZh ? '點餐團已結案，團員草稿僅供查看。' : 'This group is settled; member drafts are read-only.'}</p>}

        {!reviewOpen && <Box className="identity-panel">
          <Typography component="h2" className="section-title" sx={{ m: 0, mb: 1 }}>
            {isZh ? '這份餐點是誰的？' : 'Who are these items for?'}
          </Typography>
          <Typography sx={{ fontSize: 13, color: 'var(--text-placeholder)', mb: 1 }}>
            {isZh ? '可以替不同人分開點餐，費用都算在你身上。' : 'Order for several people separately; everything is billed to you.'}
          </Typography>
          <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap', mb: 1 }}>
            {identityNames.map((identity) => (
              <button
                key={identity}
                type="button"
                className={`identity-pill${activeIdentity === identity ? ' active' : ''}`}
                aria-pressed={activeIdentity === identity}
                onClick={() => setActiveIdentity(identity)}
              >
                {/* 打勾不只靠顏色，色弱也分得出現在選的是誰 */}
                {activeIdentity === identity ? `✓ ${identity}` : identity}
              </button>
            ))}
          </Box>
          <Box sx={{ display: 'flex', gap: 1, alignItems: 'stretch' }}>
            <input
              className="input-control"
              aria-label={isZh ? '新增點餐暱稱' : 'Add ordering nickname'}
              placeholder={isZh ? '例如：小美、大名' : 'e.g. Amy, David'}
              value={newIdentityName}
              onChange={(event) => setNewIdentityName(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') addIdentity(); }}
              maxLength={30}
              style={{ flex: 1, minWidth: 0 }}
            />
            <button type="button" className="btn-secondary identity-add-button" onClick={addIdentity}>
              {isZh ? '新增身分' : 'Add person'}
            </button>
          </Box>
        </Box>}

        {!reviewOpen && <>
        <div className="menu-section-header">
          <h2 className="section-title" style={{ margin: 0 }}>
            {isZh ? '從菜單挑選' : 'Select from Menu'}
          </h2>
        </div>

        <div className="menu-items-list" style={{ marginTop: '10px' }}>
          {menuItems.map((item) => {
            const qty = activeQuantities[item.id] || 0;
            return (
              <div className="list-item" key={item.id} style={{ flexDirection: 'column', alignItems: 'stretch', gap: '8px' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '8px' }}>
                  <div className="item-title">
                    <span>{item.name}</span>
                  </div>
                  <div className="price-edit-group">
                    <div className="price green" style={{ marginRight: '6px' }}>${item.price_int}</div>
                    <div className="quantity-control">
                      <button type="button" className="qty-btn" onClick={() => handleQtyChange(item.id, -1)} disabled={!canOrder}>-</button>
                      <span className="qty-val">{qty}</span>
                      <button type="button" className="qty-btn" onClick={() => handleQtyChange(item.id, 1)} disabled={!canOrder}>+</button>
                    </div>
                  </div>
                </div>
                <input
                  type="text"
                  className="input-control"
                  aria-label={isZh ? `${item.name} 備註` : `${item.name} note`}
                  placeholder={isZh ? '備註（例如：少冰、不辣）' : 'Note (e.g. less ice, no chili)'}
                  value={activeNotes[item.id] ?? ''}
                  maxLength={100}
                  onChange={(event) => setIdentityNotes((currentByIdentity) => ({
                    ...currentByIdentity,
                    [activeIdentity]: {
                      ...(currentByIdentity[activeIdentity] ?? getIdentityNotes(activeIdentity)),
                      [item.id]: event.target.value,
                    },
                  }))}
                  disabled={!canOrder}
                />
                {isLeader && itemSummaryQuery.data && (() => {
                  const draft = itemDraftSummary.get(item.id);
                  const hasDraft = Boolean(draft && draft.draft_total_qty > 0);
                  return <Box className="leader-item-summary" sx={{ mt: 0.5, overflowWrap: 'anywhere' }}>
                    <Typography sx={{ fontSize: 13 }}>
                      {hasDraft
                        ? (isZh
                          ? `草稿共 ${draft!.draft_total_qty} 份／${draft!.draft_member_count} 人`
                          : `${draft!.draft_total_qty} draft item(s) from ${draft!.draft_member_count} member(s)`)
                        : (isZh ? '尚無團員訂購' : 'No member drafts yet')}
                    </Typography>
                    {hasDraft && <Button
                      type="button"
                      variant="text"
                      onClick={(event) => {
                        detailsTriggerRef.current = event.currentTarget;
                        setSelectedMenuItemId(item.id);
                      }}
                      sx={{ minHeight: 44, px: 0, textTransform: 'none' }}
                    >
                      {isZh ? '查看詳細' : 'View details'}
                    </Button>}
                  </Box>;
                })()}
              </div>
            );
          })}
        </div>

        {isLeader && <Box sx={{ mt: 2, p: 1.5, border: '1px solid var(--glass-border)', borderRadius: '14px' }}>
          {!batchReviewOpen && <Button
            type="button"
            variant="contained"
            disabled={
              itemSummaryQuery.isPending
              || !itemSummaryQuery.data?.draft_order_count
              || isClosed
              || isSettled
              || batchMutation.isPending
            }
            onClick={() => setBatchReviewOpen(true)}
            sx={{ width: '100%', minHeight: 44, textTransform: 'none' }}
          >
            {isZh ? '確認並送出全部草稿' : 'Review and submit all drafts'}
          </Button>}
          {batchReviewOpen && itemSummaryQuery.data && <Box>
            <Typography component="h3" sx={{ fontWeight: 700 }}>{isZh ? '準備送出：' : 'Ready to submit:'}</Typography>
            <Typography>{itemSummaryQuery.data.draft_order_count} {isZh ? '位團員' : 'members'}</Typography>
            <Typography>{itemSummaryQuery.data.draft_item_count} {isZh ? '個品項' : 'items'}</Typography>
            <Typography>{isZh ? `總金額 ${itemSummaryQuery.data.draft_total_int} 元` : `Total $${itemSummaryQuery.data.draft_total_int}`}</Typography>
            <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
              <Button
                type="button"
                disabled={batchMutation.isPending}
                onClick={() => setBatchReviewOpen(false)}
                sx={{ flex: 1, minHeight: 44, textTransform: 'none' }}
              >
                {isZh ? '返回檢查' : 'Back to review'}
              </Button>
              <Button
                type="button"
                variant="contained"
                disabled={batchMutation.isPending || isClosed || isSettled}
                onClick={() => batchMutation.mutate()}
                sx={{ flex: 1, minHeight: 44, textTransform: 'none' }}
              >
                {batchMutation.isPending ? (isZh ? '送出中…' : 'Submitting…') : (isZh ? '確認送出' : 'Confirm submit')}
              </Button>
            </Box>
          </Box>}
        </Box>}

        </>}

        {reviewOpen && <Box sx={{ mt: 2 }}>
          <Typography component="h2" className="section-title">{isZh ? '確認訂單' : 'Confirm order'}</Typography>
          {identityNames.map((identity) => {
            const identityItems = menuItems.filter((item) => (getIdentityQuantities(identity)[item.id] ?? 0) > 0);
            if (identityItems.length === 0) return null;
            return <Box key={identity} sx={{ mb: 1.5 }}>
              <Typography sx={{ fontWeight: 700, mb: 0.5 }}>{identity}</Typography>
              {identityItems.map((item) => (
                <Box key={`${identity}-${item.id}`} className="list-item" sx={{ flexDirection: 'column', alignItems: 'flex-start', gap: 0.5 }}>
                  <Typography>{item.name} × {getIdentityQuantities(identity)[item.id]}</Typography>
                  {getIdentityNotes(identity)[item.id] && <Typography sx={{ fontSize: 13, color: 'var(--text-placeholder)' }}>{getIdentityNotes(identity)[item.id]}</Typography>}
                </Box>
              ))}
            </Box>;
          })}
          <Typography sx={{ mt: 1, fontWeight: 700 }}>{isZh ? '合計' : 'Total'}: ${myOrderQuery.data?.total_int ?? 0}</Typography>
        </Box>}

        <div className="btn-group" style={{ marginTop: 'auto', paddingTop: '15px', justifyContent: 'center' }}>
          {reviewOpen && <button type="button" className="btn-primary" onClick={() => setReviewOpen(false)} style={{ background: 'rgba(255, 255, 255, 0.65)' }}>
            {isZh ? '返回修改' : 'Edit items'}
          </button>}
          {!reviewOpen && <button type="button" className="btn-primary" onClick={handleSaveDraft} style={{ maxWidth: '220px' }} disabled={!groupId || !canOrder || saveMutation.isPending}>
            {saveMutation.isPending ? (isZh ? '儲存中…' : 'Saving…') : (isZh ? '下一步：確認訂單' : 'Next: Confirm order')}
          </button>}
          {reviewOpen && <button type="button" className="btn-primary" onClick={() => submitMutation.mutate()} disabled={!myOrderQuery.data?.can_modify || submitMutation.isPending}>
            {submitMutation.isPending ? (isZh ? '送出中…' : 'Submitting…') : (isZh ? '確認送出' : 'Confirm & send')}
          </button>}
        </div>

      </Box>

      {groupId && <OrderItemDetailsDrawer
        open={selectedMenuItemId !== null}
        groupId={groupId}
        menuItemId={selectedMenuItemId}
        isClosed={isClosed}
        isSettled={isSettled}
        currentLang={currentLang}
        returnFocusRef={detailsTriggerRef}
        onClose={() => setSelectedMenuItemId(null)}
      />}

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
