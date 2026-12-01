import React from 'react';
import { Box, Button, Drawer, TextField, Typography } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  deleteDraftOrderItem,
  getOrderItemDetails,
  updateDraftOrderItem,
  type OrderItemDetailEntry,
} from '../api/client';
import type { Language } from '../types';
import { recipientSuffix } from '../utils/recipient';

interface OrderItemDetailsDrawerProps {
  open: boolean;
  groupId: number;
  menuItemId: number | null;
  isClosed: boolean;
  isSettled: boolean;
  currentLang: Language;
  returnFocusRef?: React.RefObject<HTMLElement | null>;
  onClose: () => void;
}

interface EntryDraft {
  qty: string;
  note: string;
}

const affectedKeys = (groupId: number, menuItemId: number) => [
  ['item-summary', groupId],
  ['item-details', groupId, menuItemId],
  ['order-board', groupId],
  ['store-summary', groupId],
  ['my-order', groupId],
];

export const OrderItemDetailsDrawer: React.FC<OrderItemDetailsDrawerProps> = ({
  open,
  groupId,
  menuItemId,
  isClosed,
  isSettled,
  currentLang,
  returnFocusRef,
  onClose,
}) => {
  const isZh = currentLang === 'zh-TW';
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = React.useState<Record<number, EntryDraft>>({});
  const [localError, setLocalError] = React.useState('');
  const detailsQuery = useQuery({
    queryKey: ['item-details', groupId, menuItemId],
    queryFn: () => getOrderItemDetails(groupId, menuItemId!),
    enabled: open && menuItemId !== null,
    retry: false,
  });

  React.useEffect(() => {
    if (!detailsQuery.data) return;
    setDrafts(Object.fromEntries(detailsQuery.data.entries.map((entry) => [entry.order_item_id, {
      qty: String(entry.qty),
      note: entry.options_note ?? '',
    }])));
  }, [detailsQuery.data]);

  const invalidateAffected = async () => {
    if (menuItemId === null) return;
    await Promise.all(affectedKeys(groupId, menuItemId).map((queryKey) =>
      queryClient.invalidateQueries({ queryKey })));
  };

  const updateMutation = useMutation({
    mutationFn: ({ entry, draft }: { entry: OrderItemDetailEntry; draft: EntryDraft }) =>
      updateDraftOrderItem(groupId, entry.order_item_id, {
        qty: Number(draft.qty),
        options_note: draft.note.trim() || null,
      }),
    onSuccess: invalidateAffected,
  });
  const deleteMutation = useMutation({
    mutationFn: (entry: OrderItemDetailEntry) => deleteDraftOrderItem(groupId, entry.order_item_id),
    onSuccess: invalidateAffected,
  });

  const close = React.useCallback(() => {
    onClose();
    returnFocusRef?.current?.focus();
  }, [onClose, returnFocusRef]);

  React.useEffect(() => {
    if (!open) return undefined;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') close();
    };
    document.addEventListener('keydown', handleEscape);
    return () => document.removeEventListener('keydown', handleEscape);
  }, [close, open]);

  const save = (entry: OrderItemDetailEntry) => {
    const draft = drafts[entry.order_item_id] ?? { qty: String(entry.qty), note: entry.options_note ?? '' };
    const qty = Number(draft.qty);
    if (!Number.isInteger(qty) || qty < 1 || qty > 99) {
      setLocalError(isZh ? '數量必須是 1 到 99 的整數。' : 'Quantity must be an integer from 1 to 99.');
      return;
    }
    if (draft.note.length > 100) {
      setLocalError(isZh ? '備註最多 100 個字。' : 'Note must be at most 100 characters.');
      return;
    }
    setLocalError('');
    updateMutation.mutate({ entry, draft });
  };

  const remove = (entry: OrderItemDetailEntry) => {
    const itemName = detailsQuery.data?.name ?? '';
    const message = isZh
      ? `確定刪除 ${entry.display_name} 的「${itemName}」？`
      : `Delete ${entry.display_name}'s “${itemName}”?`;
    if (window.confirm(message)) deleteMutation.mutate(entry);
  };

  const terminalReason = isSettled
    ? (isZh ? '點餐團已結案，所有明細皆為唯讀。' : 'The group is settled; all details are read-only.')
    : isClosed
      ? (isZh ? '已截單，所有明細皆為唯讀。' : 'Ordering is closed; all details are read-only.')
      : '';
  const mutationError = updateMutation.error ?? deleteMutation.error;

  return <Drawer
    anchor="bottom"
    open={open}
    onClose={close}
    ModalProps={{ keepMounted: false }}
  >
    <Box
      data-testid="order-item-details-drawer"
      style={{ width: '100%', maxWidth: '100vw', overflowX: 'hidden' }}
      sx={{ maxHeight: '82vh', overflowY: 'auto', p: 2.5, boxSizing: 'border-box' }}
    >
      <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, alignItems: 'center' }}>
        <Typography variant="h2" sx={{ fontSize: 22, overflowWrap: 'anywhere' }}>
          {detailsQuery.data?.name ?? (isZh ? '品項明細' : 'Item details')}
        </Typography>
        <Button type="button" onClick={close} style={{ minHeight: '44px' }}>
          {isZh ? '關閉' : 'Close'}
        </Button>
      </Box>
      {detailsQuery.isPending && <p role="status">{isZh ? '載入品項明細中…' : 'Loading item details…'}</p>}
      {detailsQuery.error && <p role="alert">{detailsQuery.error.message}</p>}
      {terminalReason && <p role="status">{terminalReason}</p>}
      {localError && <p role="alert">{localError}</p>}
      {mutationError && <p role="alert">{mutationError.message}</p>}
      <Box sx={{ display: 'grid', gap: 1.5, mt: 1 }}>
        {detailsQuery.data?.entries.map((entry) => {
          const editable = entry.can_modify && !isClosed && !isSettled;
          const draft = drafts[entry.order_item_id] ?? { qty: String(entry.qty), note: entry.options_note ?? '' };
          return <Box
            key={entry.order_item_id}
            sx={{ border: '1px solid var(--glass-border)', borderRadius: 2, p: 1.5, overflowWrap: 'anywhere' }}
          >
            <Box sx={{ display: 'flex', justifyContent: 'space-between', gap: 1, flexWrap: 'wrap' }}>
              <strong>{entry.display_name}{recipientSuffix(entry.recipient_name, isZh)}</strong>
              <span>{entry.order_status}</span>
            </Box>
            <Typography sx={{ my: 0.5 }}>{isZh ? '小計' : 'Subtotal'}：${entry.subtotal_int}</Typography>
            {!editable && <Typography sx={{ fontSize: 13, color: 'text.secondary' }}>
              {isZh ? '唯讀：只有未截單的草稿可以修改。' : 'Read-only: only open drafts can be edited.'}
            </Typography>}
            <Box sx={{ display: 'grid', gridTemplateColumns: 'minmax(88px, 0.35fr) minmax(0, 1fr)', gap: 1, mt: 1 }}>
              <TextField
                type="number"
                size="small"
                label={isZh ? '數量' : 'Quantity'}
                slotProps={{ htmlInput: { min: 1, max: 99, 'aria-label': `${entry.display_name} ${isZh ? '數量' : 'quantity'}` } }}
                value={draft.qty}
                disabled={!editable}
                onChange={(event) => setDrafts((current) => ({
                  ...current,
                  [entry.order_item_id]: { ...draft, qty: event.target.value },
                }))}
              />
              <TextField
                size="small"
                label={isZh ? '備註' : 'Note'}
                slotProps={{ htmlInput: { maxLength: 100, 'aria-label': `${entry.display_name} ${isZh ? '備註' : 'note'}` } }}
                value={draft.note}
                disabled={!editable}
                onChange={(event) => setDrafts((current) => ({
                  ...current,
                  [entry.order_item_id]: { ...draft, note: event.target.value },
                }))}
              />
            </Box>
            {entry.can_modify && <Box sx={{ display: 'flex', gap: 1, mt: 1 }}>
              <Button
                type="button"
                variant="contained"
                disabled={!editable || updateMutation.isPending || deleteMutation.isPending}
                onClick={() => save(entry)}
                style={{ minHeight: '44px', flex: 1 }}
              >
                {isZh ? '儲存' : 'Save'}
              </Button>
              <Button
                type="button"
                color="error"
                disabled={!editable || updateMutation.isPending || deleteMutation.isPending}
                onClick={() => remove(entry)}
                style={{ minHeight: '44px', flex: 1 }}
              >
                {isZh ? '刪除' : 'Delete'}
              </Button>
            </Box>}
          </Box>;
        })}
      </Box>
    </Box>
  </Drawer>;
};
