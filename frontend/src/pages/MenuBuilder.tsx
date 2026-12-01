import React, { useState } from 'react';
import { Box, Typography, Modal } from '@mui/material';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import type { Language } from '../types';
import { BottomNav } from '../components/BottomNav';
import { MenuImageImporter } from '../components/MenuImageImporter';
import { Edit } from '@mui/icons-material';
import { validateRequiredFields } from '../utils/validation';
import {
  addMenuItem,
  confirmMenu,
  createMenu,
  deleteMenu,
  deleteMenuItem,
  getActiveGroupId,
  getMenu,
  reopenMenu,
  updateMenuItem,
  type MenuRead,
} from '../api/client';
import { ApiError } from '../api/http';

interface MenuBuilderProps {
  currentLang: Language;
  currentTheme: 'light' | 'dark';
  onToggleLang: () => void;
  onToggleTheme: () => void;
  onNavigate: (page: string) => void;
}

export const MenuBuilder: React.FC<MenuBuilderProps> = ({
  currentLang,
  currentTheme,
  onToggleLang,
  onToggleTheme,
  onNavigate,
}) => {
  const isZh = currentLang === 'zh-TW';
  const [mode, setMode] = useState<'paste' | 'manual' | 'scan'>('manual');
  const groupId = getActiveGroupId();
  const queryClient = useQueryClient();
  const [manualName, setManualName] = useState('');
  const [manualPrice, setManualPrice] = useState('');
  const [pasteText, setPasteText] = useState('');
  const [pasteError, setPasteError] = useState('');
  const [editItemId, setEditItemId] = useState<number | null>(null);
  const [modalName, setModalName] = useState('');
  const [modalPrice, setModalPrice] = useState('');
  const menuKey = ['menu', groupId] as const;
  const menuQuery = useQuery({
    queryKey: menuKey,
    queryFn: async (): Promise<MenuRead | null> => {
      try {
        return await getMenu(groupId!);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled: Boolean(groupId),
    retry: false,
  });
  const menu = menuQuery.data;
  const menuItems = menu?.items ?? [];
  const itemMutation = useMutation({
    mutationFn: (item: { name: string; price_int: number }) =>
      menu
        ? addMenuItem(groupId!, item)
        : createMenu(groupId!, { source: 'MANUAL', items: [item] }),
    onSuccess: (updatedMenu) => queryClient.setQueryData(menuKey, updatedMenu),
  });
  const editMutation = useMutation({
    mutationFn: (input: { itemId: number; name: string; price_int: number }) =>
      updateMenuItem(groupId!, input.itemId, {
        name: input.name,
        price_int: input.price_int,
      }),
    onSuccess: (updatedMenu) => {
      queryClient.setQueryData(menuKey, updatedMenu);
      setEditItemId(null);
    },
  });
  const deleteMutation = useMutation({
    mutationFn: (itemId: number) => deleteMenuItem(groupId!, itemId),
    onSuccess: (updatedMenu) => {
      queryClient.setQueryData(menuKey, updatedMenu);
      setEditItemId(null);
    },
  });
  const deleteMenuMutation = useMutation({
    mutationFn: () => deleteMenu(groupId!),
    onSuccess: () => queryClient.setQueryData(menuKey, null),
  });
  const confirmMutation = useMutation({
    mutationFn: () => confirmMenu(groupId!),
    onSuccess: (updatedMenu) => {
      queryClient.setQueryData(menuKey, updatedMenu);
      onNavigate('order-entry');
    },
  });
  const reopenMutation = useMutation({
    mutationFn: () => reopenMenu(groupId!),
    onSuccess: (updatedMenu) => queryClient.setQueryData(menuKey, updatedMenu),
  });
  const pasteMutation = useMutation({
    mutationFn: async (text: string) => {
      const parsedItems = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean).map((line) => {
        const match = line.match(/^(.+?)[\s,，\t]+(\d+)\s*(?:元)?$/);
        if (!match) return null;
        const name = match[1].trim();
        const price_int = Number(match[2]);
        return name && Number.isSafeInteger(price_int) && price_int > 0
          ? { name, price_int }
          : null;
      });
      if (parsedItems.length === 0 || parsedItems.some((item) => item === null)) {
        throw new Error(isZh
          ? '請每行輸入「品項名稱 價格」，例如：雞腿飯 100。'
          : 'Enter one item per line as “item name price”, for example: Chicken rice 100.');
      }
      const items = parsedItems as Array<{ name: string; price_int: number }>;
      if (!menu) return createMenu(groupId!, { source: 'PASTED_TEXT', items });
      let updatedMenu = menu;
      for (const item of items) updatedMenu = await addMenuItem(groupId!, item);
      return updatedMenu;
    },
    onSuccess: (updatedMenu) => {
      queryClient.setQueryData(menuKey, updatedMenu);
      setPasteText('');
      setPasteError('');
    },
    onError: (error) => setPasteError(error instanceof Error ? error.message : String(error)),
  });

  const handleAddManual = () => {
    const priceNum = /^\d+$/.test(manualPrice.trim()) ? Number(manualPrice) : NaN;
    
    if (!validateRequiredFields(
      [
        { value: manualName, label: isZh ? '品項名稱' : 'Item name' },
        { value: manualPrice, label: isZh ? '單價' : 'Price' },
      ],
      isZh,
    )) return;
    
    if (!Number.isSafeInteger(priceNum) || priceNum <= 0) {
      alert(isZh ? '單價必須大於 0。' : 'Price must be greater than 0.');
      return;
    }
    if (!groupId) return;
    itemMutation.mutate({ name: manualName.trim(), price_int: priceNum });
    setManualName('');
    setManualPrice('');
  };

  const openEdit = (item: (typeof menuItems)[number]) => {
    setEditItemId(item.id);
    setModalName(item.name);
    setModalPrice(String(item.price_int));
  };

  const handleSaveEdit = () => {
    const priceNum = /^\d+$/.test(modalPrice.trim()) ? Number(modalPrice) : NaN;
    if (editItemId === null || !Number.isSafeInteger(priceNum) || priceNum < 0) return;
    editMutation.mutate({ itemId: editItemId, name: modalName.trim(), price_int: priceNum });
  };

  const handleDeleteItem = () => {
    if (editItemId !== null) deleteMutation.mutate(editItemId);
  };

  const handleDeleteMenu = () => {
    if (!groupId || !menu || menu.order_item_count > 0) return;
    const confirmed = window.confirm(isZh ? '確定要刪除整份菜單嗎？此操作無法復原。' : 'Delete the entire menu? This cannot be undone.');
    if (confirmed) deleteMenuMutation.mutate();
  };

  const handleImageMenuConfirmed = (updatedMenu: MenuRead) => {
    queryClient.setQueryData(menuKey, updatedMenu);
    onNavigate('order-entry');
  };

  return (
    <Box className="app-container" sx={{ width: '100%', maxWidth: 414, height: '100vh', p: '20px', display: 'flex', flexDirection: 'column', alignItems: 'center', mx: 'auto' }}>
      <div className="notch"></div>

      <Box className="header-group" sx={{ width: '100%', textAlign: 'center', my: 2 }}>
        <Typography variant="h1" className="page-title" sx={{ fontSize: '32px', fontStyle: 'italic', fontWeight: 500 }}>
          {isZh ? '菜單建立與維護' : 'Menu Builder'}
        </Typography>
      </Box>

      {menu?.status !== 'CONFIRMED' && <div className="tab-group">
        <button type="button" className={`tab-btn ${mode === 'paste' ? 'active' : ''}`} onClick={() => setMode('paste')}>
          {isZh ? '貼上文字' : 'Paste Text'}
        </button>
        <button type="button" className={`tab-btn ${mode === 'manual' ? 'active' : ''}`} onClick={() => setMode('manual')}>
          {isZh ? '手動輸入' : 'Manual Input'}
        </button>
        <button type="button" className={`tab-btn ${mode === 'scan' ? 'active' : ''}`} onClick={() => setMode('scan')}>
          {isZh ? '拍照辨識' : 'Scan Photo'}
        </button>
      </div>}

      <Box className="glass-card" sx={{ width: '100%', flex: 1, p: 3, borderRadius: '26px', display: 'flex', flexDirection: 'column', overflowY: 'auto' }}>
        
        {mode === 'paste' && (
          <div className="mode-panel" style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            <Typography component="h2" className="section-title" sx={{ m: 0 }}>
              {isZh ? '貼上菜單文字' : 'Paste menu text'}
            </Typography>
            <p role="status" style={{ margin: 0 }}>
              {isZh ? '每行輸入一個品項，品項名稱和價格之間用空格、Tab 或逗號分隔。' : 'Enter one item per line. Separate the item name and price with a space, Tab, or comma.'}
            </p>
            <textarea
              className="input-control textarea-control"
              aria-label={isZh ? '貼上菜單文字' : 'Paste menu text'}
              placeholder={isZh ? '雞腿飯 100\n排骨飯 120\n珍珠奶茶, 60' : 'Chicken rice 100\nPork chop rice 120\nMilk tea, 60'}
              value={pasteText}
              onChange={(event) => { setPasteText(event.target.value); setPasteError(''); }}
              style={{ minHeight: '150px', resize: 'vertical', lineHeight: 1.5 }}
              disabled={pasteMutation.isPending}
            />
            {pasteError && <p role="alert" className="warning-text" style={{ margin: 0 }}>{pasteError}</p>}
            <button
              type="button"
              className="btn-primary"
              onClick={() => pasteMutation.mutate(pasteText)}
              disabled={!groupId || !pasteText.trim() || pasteMutation.isPending}
              style={{ minHeight: '44px' }}
            >
              {pasteMutation.isPending ? (isZh ? '加入中…' : 'Adding…') : (isZh ? '解析並加入菜單' : 'Parse and add to menu')}
            </button>
          </div>
        )}

        {menu?.status === 'CONFIRMED' && (
          <div className="menu-confirmed-banner" role="status">
            <p>
              {menu.can_reopen
                ? (isZh ? '菜單已確認。開始有人點餐前，仍可調整品項。' : 'Menu confirmed. You can still edit it before anyone orders.')
                : (isZh ? '菜單已確認且已有團員點餐，為避免價格不一致，目前不能修改。' : 'Orders have been placed, so the confirmed menu is locked to keep prices consistent.')}
            </p>
            {menu.can_reopen && <button type="button" className="btn-primary" onClick={() => reopenMutation.mutate()} disabled={reopenMutation.isPending}>
              {reopenMutation.isPending ? (isZh ? '開啟編輯中…' : 'Reopening…') : (isZh ? '編輯已確認菜單' : 'Edit confirmed menu')}
            </button>}
          </div>
        )}

        {mode === 'manual' && menu?.status !== 'CONFIRMED' && (
          <div className="mode-panel">
            <div className="form-group">
              <label>{isZh ? '品項名稱' : 'Item Name'}</label>
              <input type="text" className="input-control" value={manualName} onChange={(e) => setManualName(e.target.value)} placeholder={isZh ? '輸入品項名稱...' : 'Item name...'} />
            </div>
            <div className="form-group">
              <label>{isZh ? '單價' : 'Price'}</label>
              <input type="number" className="input-control" value={manualPrice} onChange={(e) => setManualPrice(e.target.value)} placeholder={isZh ? '輸入金額...' : 'Price...'} />
            </div>
            <button type="button" className="btn-primary" onClick={handleAddManual} disabled={itemMutation.isPending || !groupId}>
              {itemMutation.isPending ? (isZh ? '儲存中…' : 'Saving…') : (isZh ? '新增品項' : 'Add Item')}
            </button>
          </div>
        )}

        {mode === 'scan' && menu?.status !== 'CONFIRMED' && groupId && (
          <MenuImageImporter
            groupId={groupId}
            isZh={isZh}
            onConfirmed={handleImageMenuConfirmed}
          />
        )}

        {menuQuery.isPending && <p role="status">{isZh ? '載入菜單中…' : 'Loading menu…'}</p>}
        {!groupId && <p role="alert">{isZh ? '請先選擇或建立一個團。' : 'Select or create a group first.'}</p>}
        {menuQuery.error && <p role="alert">{menuQuery.error.message}</p>}
        {itemMutation.error && <p role="alert">{itemMutation.error.message}</p>}
        {editMutation.error && <p role="alert">{editMutation.error.message}</p>}
        {deleteMutation.error && <p role="alert">{deleteMutation.error.message}</p>}
        {deleteMenuMutation.error && <p role="alert">{deleteMenuMutation.error.message}</p>}
        {confirmMutation.error && <p role="alert">{confirmMutation.error.message}</p>}
        {reopenMutation.error && <p role="alert">{reopenMutation.error.message}</p>}
        <div className="menu-section-header">
          <h2 className="section-title" style={{ margin: 0 }}>{isZh ? '菜單項目' : 'Menu Items'}</h2>
          <span className="count-badge">{menuItems.length} {isZh ? '項' : 'Added'}</span>
        </div>

        <div className="menu-items-list" style={{ marginTop: '8px' }}>
          {menuItems.map((item) => (
            <div className="list-item" key={item.id}>
              <div className="item-title"><span>{item.name}</span></div>
              <div className="price-edit-group">
                <div className="price green">${item.price_int}</div>
                <button type="button" className="edit-icon-btn" onClick={() => openEdit(item)} disabled={menu?.status === 'CONFIRMED'}>
                  <Edit fontSize="small" />
                </button>
              </div>
            </div>
          ))}
        </div>

        <div className="btn-group" style={{ marginTop: 'auto', paddingTop: '15px', justifyContent: 'center' }}>
          {menu && menu.order_item_count === 0 && <button type="button" className="btn-primary btn-danger" onClick={handleDeleteMenu} disabled={deleteMenuMutation.isPending}>
            {deleteMenuMutation.isPending ? (isZh ? '刪除中…' : 'Deleting…') : (isZh ? '刪除整份菜單' : 'Delete entire menu')}
          </button>}
          {(mode !== 'scan' || menu?.status === 'CONFIRMED') && (
            <button type="button" className="btn-primary" onClick={() => menu?.status === 'CONFIRMED' ? onNavigate('order-entry') : confirmMutation.mutate()} style={{ maxWidth: '200px' }} disabled={!groupId || menuItems.length === 0 || confirmMutation.isPending}>
              {confirmMutation.isPending ? (isZh ? '確認中…' : 'Confirming…') : (menu?.status === 'CONFIRMED' ? (isZh ? '前往點餐' : 'Continue') : (isZh ? '確認菜單' : 'Confirm Menu'))}
            </button>
          )}
        </div>

      </Box>

      {/* 編輯 Modal */}
      <Modal open={editItemId !== null} onClose={() => setEditItemId(null)} sx={{ display: 'flex', alignItems: 'center', justifyContent: 'center', p: 2 }}>
        <Box className="modal-card" sx={{ width: '100%', maxWidth: 350, p: 3, borderRadius: '26px', position: 'relative' }}>
          <button type="button" className="modal-close-btn" onClick={() => setEditItemId(null)}>×</button>
          <Typography variant="h3" className="section-title" sx={{ mt: 0, mb: 2 }}>{isZh ? '編輯品項' : 'Edit Item'}</Typography>
          <div className="form-group">
            <label>{isZh ? '品項名稱' : 'Item Name'}</label>
            <input type="text" className="input-control" value={modalName} onChange={(e) => setModalName(e.target.value)} />
          </div>
          <div className="form-group">
            <label>{isZh ? '單價' : 'Price'}</label>
            <input type="number" className="input-control" value={modalPrice} onChange={(e) => setModalPrice(e.target.value)} />
          </div>
          <div className="btn-group" style={{ marginTop: '15px' }}>
            <button type="button" className="btn-primary btn-danger" onClick={handleDeleteItem} disabled={deleteMutation.isPending}>{isZh ? '刪除' : 'Delete'}</button>
            <button type="button" className="btn-primary" onClick={handleSaveEdit} disabled={editMutation.isPending}>{isZh ? '儲存' : 'Save'}</button>
          </div>
        </Box>
      </Modal>

      <BottomNav currentLang={currentLang} currentTheme={currentTheme} onToggleLang={onToggleLang} onToggleTheme={onToggleTheme} onNavigate={onNavigate} />
    </Box>
  );
};
