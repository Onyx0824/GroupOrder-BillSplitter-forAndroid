import { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { IN_APP_HISTORY_KEY, PageBackButton } from './PageBackButton';

describe('PageBackButton', () => {
  let mountNode: HTMLDivElement;
  let root: Root;
  let onNavigate: ReturnType<typeof vi.fn<(page: string) => void>>;
  let back: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
    mountNode = document.createElement('div');
    document.body.append(mountNode);
    root = createRoot(mountNode);
    onNavigate = vi.fn<(page: string) => void>();
    back = vi.spyOn(window.history, 'back').mockImplementation(() => undefined);
    act(() => root.render(<PageBackButton label="返回上一頁" fallbackPage="my-group" onNavigate={onNavigate} />));
  });

  afterEach(() => {
    act(() => root.unmount());
    mountNode.remove();
    back.mockRestore();
    window.history.replaceState(null, '', '/');
  });

  const clickBack = () => act(() => mountNode.querySelector<HTMLButtonElement>('button[aria-label="返回上一頁"]')!.click());

  it('stays inside the app when the page was opened from an outside link such as LINE', () => {
    // 從 LINE 點邀請連結：瀏覽器有上一頁（LINE），但這一頁沒有系統內換頁的記號
    window.history.pushState(null, '', '/?page=join-group');
    expect(window.history.length).toBeGreaterThan(1);

    clickBack();

    expect(back).not.toHaveBeenCalled();
    expect(onNavigate).toHaveBeenCalledWith('my-group');
  });

  it('goes back to the previous page when it was reached by navigating inside the app', () => {
    window.history.pushState({ [IN_APP_HISTORY_KEY]: true }, '', '/?page=order-entry');

    clickBack();

    expect(back).toHaveBeenCalledOnce();
    expect(onNavigate).not.toHaveBeenCalled();
  });
});
