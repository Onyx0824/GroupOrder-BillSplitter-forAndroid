/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 後端位址。用環境變數是為了讓 Docker 裡的前端容器能指向 `app` 容器，
// 本機直接跑 npm run dev 時則走 localhost:8000
const BACKEND_URL = process.env.VITE_BACKEND_URL ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    // 0.0.0.0：讓容器外面連得進來。只在本機跑的話 localhost 就夠，
    // 但設成這樣兩種情況都能動
    host: '0.0.0.0',
    port: 5173,
    watch: {
      // ⚠️ 在 Docker 裡跑時這行不能省（2026-09-23 實際踩到）。
      //
      // 症狀：改了程式碼，容器裡的檔案**內容確實更新了**（bind mount 有同步），
      // 但畫面完全沒變，Vite 的 log 也不會出現任何 HMR 訊息——
      // 看起來像「改了沒生效」，很容易誤判成瀏覽器快取而白花時間硬重新整理。
      //
      // 原因：Vite 靠作業系統的 inotify 事件知道「檔案改了」，
      // 而 Windows／macOS 主機的檔案事件**傳不進 Linux 容器**。
      // 檔案內容會同步，但那個「通知」不會。
      //
      // usePolling 改成主動定時去問「檔案變了嗎」，不依賴事件。
      // 代價是持續佔用一點 CPU，對開發機完全無感。
      //
      // 📌 後端沒這個問題是因為 uvicorn 的 watchfiles 自己有輪詢後備機制，
      // Vite 預設沒有。
      usePolling: true,
      interval: 300,
    },
    proxy: {
      // ⚠️ 這段 proxy 是整個前後端分離架構能運作的關鍵（ADR-0007 2.1）。
      //
      // 問題：登入狀態存在 httpOnly cookie 裡。前端在 5173、後端在 8000，
      // 瀏覽器視為**不同來源**，預設不會把 cookie 跨來源送出去。
      //
      // 繞過的方法有兩種：
      //   (A) 後端設 SameSite=None; Secure —— 但 Secure 需要 HTTPS，
      //       本機沒有憑證，cookie 會直接不被送出，而且錯誤訊息不會說原因
      //   (B) proxy：前端自己把 /api/* 轉給後端。瀏覽器看到的請求
      //       從頭到尾都是 localhost:5173，**根本沒有跨來源這回事**
      //
      // 我們選 (B)，因為它把問題從根源消除，不必動任何 cookie 屬性。
      // 部署時由同一個反向代理（nginx 之類）扮演同樣角色。
      '/api': {
        target: BACKEND_URL,
        changeOrigin: true,
      },
    },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
    // ⚠️ 把測試的時區釘死在台北。不釘的話，`toLocaleTimeString` 會跟著
    // 執行環境的時區跑——本機（台北）跟 CI（UTC）會得到差 8 小時的答案，
    // 症狀是「本機綠、CI 紅」而且看起來毫無道理。
    //
    // 釘成 Asia/Taipei 而不是 UTC，是因為這個系統本來就是單一時區應用
    // （見 app/models/core.py 的設計註解），測試環境跟正式使用情境一致
    // 比較不會出現「測試通過但實際顯示錯」。
    env: { TZ: 'Asia/Taipei' },
  },
})
