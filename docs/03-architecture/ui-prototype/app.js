document.addEventListener('DOMContentLoaded', () => {
  const htmlEl = document.documentElement;
  const langBtn = document.getElementById('lang-toggle-btn');
  const themeBtn = document.getElementById('theme-toggle-btn');
  let fpInstance = null; // 宣告 Flatpickr 實例變數
  // --- 團購設定與分享 / 邀請頁 (Create Group) ---
  const formCreateGroup = document.querySelector('form');
  const shareModal = document.getElementById('share-modal');
  const btnCopyLink = document.getElementById('btn-copy-link');

  if (shareModal && window.location.pathname.includes('create-group.html')) {
    formCreateGroup.addEventListener('submit', (e) => {
      e.preventDefault(); // 阻止表單預設提交
      shareModal.style.display = 'flex'; // 顯示邀請彈窗
    });

    if (btnCopyLink) {
      btnCopyLink.addEventListener('click', () => {
        navigator.clipboard.writeText("https://order.example.com/join?group=888");
        const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
        alert(isZh ? '邀請連結已複製！' : 'Invite link copied!');
        btnCopyLink.innerHTML = '<i class="fa-solid fa-check"></i> Copied!';
      });
    }
  }

  // --- 店家下單總表複製文字 (Store Summary) ---
  const btnCopySummary = document.getElementById('btn-copy-summary');
  if (btnCopySummary) {
    btnCopySummary.addEventListener('click', () => {
      const orderText = "您好，我要外帶：\n1. 珍珠奶茶(大/少冰/半糖) x3\n2. 拿鐵(去冰) x2";
      navigator.clipboard.writeText(orderText);
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      alert(isZh ? '下單明細已複製到剪貼簿！' : 'Order summary copied!');
    });
  }

  /* ==========================================
     1. 初始化 Flatpickr 日曆選擇器
     ========================================== */
  const deadlineInput = document.getElementById('deadline-input');
  const currentLang = localStorage.getItem('user_lang') || 'en';
  
  if (deadlineInput && typeof flatpickr !== 'undefined') {
    fpInstance = flatpickr(deadlineInput, {
      enableTime: true,
      defaultDate: "2026-10-31 12:00 PM",
      disableMobile: true,
      // 使用自訂 formatDate 函式，確保中英文 AM/PM 與位置正確
      formatDate: (date, formatStr, locale) => {
        const year = date.getFullYear();
        const month = String(date.getMonth() + 1).padStart(2, '0');
        const day = String(date.getDate()).padStart(2, '0');
        let hours = date.getHours();
        const minutes = String(date.getMinutes()).padStart(2, '0');
        const isPM = hours >= 12;
        
        // 轉為 12 小時制
        hours = hours % 12;
        hours = hours ? hours : 12; // 0 時轉為 12
        const formattedHours = String(hours).padStart(2, '0');

        const currentAppLang = document.documentElement.getAttribute('lang');

        if (currentAppLang === 'zh-TW') {
          // 中文格式：2026-10-31 下午 12:00
          const periodZh = isPM ? '下午' : '上午';
          return `${year}-${month}-${day} ${periodZh} ${formattedHours}:${minutes}`;
        } else {
          // 英文格式：2026-10-31 12:00 PM
          const periodEn = isPM ? 'PM' : 'AM';
          return `${year}-${month}-${day} ${formattedHours}:${minutes} ${periodEn}`;
        }
      }
    });
  }

  /* ==========================================
     2. 跨頁面語言記憶與初始化 (LocalStorage)
     ========================================== */
  function applyLanguage(lang) {
    const isEnglish = lang === 'en';
    
    // 設定 html 標籤
    htmlEl.setAttribute('lang', lang);

    // 更新語言按鈕顯示文字
    if (langBtn) {
      langBtn.textContent = isEnglish ? '中文' : 'EN';
    }

    // 更新所有 Input 與 Textarea 的 Placeholder
    document.querySelectorAll('[data-placeholder-en]').forEach(input => {
      input.placeholder = isEnglish
        ? input.getAttribute('data-placeholder-en')
        : input.getAttribute('data-placeholder-zh');
    });

    // 更新 Select Option 的中英文顯示文字
    document.querySelectorAll('select option[data-en]').forEach(option => {
      option.textContent = isEnglish
        ? option.getAttribute('data-en')
        : option.getAttribute('data-zh');
    });

    // 更新 Flatpickr 日曆彈窗語系
    if (fpInstance) {
      fpInstance.set('locale', isEnglish ? 'default' : flatpickr.l10ns.zh);
      if (fpInstance.selectedDates.length > 0) {
        fpInstance.setDate(fpInstance.selectedDates[0], true);
      }
    }
  }

  // 執行跨頁面語言記憶與初始化
  applyLanguage(currentLang);

  // 點擊切換語言事件
  if (langBtn) {
    langBtn.addEventListener('click', () => {
      const activeLang = htmlEl.getAttribute('lang');
      const newLang = activeLang === 'en' ? 'zh-TW' : 'en';
      localStorage.setItem('user_lang', newLang);
      applyLanguage(newLang);
    });
  }

  function applyTheme(theme) {
    const isDark = theme === 'dark';
    htmlEl.setAttribute('data-theme', isDark ? 'dark' : 'light');

    if (themeBtn) {
      themeBtn.innerHTML = `<i class="fa-solid ${isDark ? 'fa-sun' : 'fa-moon'}" aria-hidden="true"></i>`;
      themeBtn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');
      themeBtn.title = isDark ? 'Switch to light mode' : 'Switch to dark mode';
    }
  }

  applyTheme(localStorage.getItem('user_theme') || 'light');

  if (themeBtn) {
    themeBtn.addEventListener('click', () => {
      const newTheme = htmlEl.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      localStorage.setItem('user_theme', newTheme);
      applyTheme(newTheme);
    });
  }

  const loginEmailInput = document.getElementById('email');
  const forgotPasswordBtn = document.getElementById('forgot-password-btn');
  const forgotPasswordModal = document.getElementById('forgot-password-modal');
  const forgotPasswordClose = document.getElementById('forgot-password-close');
  const forgotPasswordForm = document.getElementById('forgot-password-form');
  const resetEmailInput = document.getElementById('reset-email');
  const forgotPasswordStatus = document.getElementById('forgot-password-status');

  if (forgotPasswordBtn && forgotPasswordModal && resetEmailInput) {
    forgotPasswordBtn.addEventListener('click', () => {
      resetEmailInput.value = loginEmailInput ? loginEmailInput.value.trim() : '';
      forgotPasswordStatus.textContent = '';
      forgotPasswordModal.style.display = 'flex';
      resetEmailInput.focus();
    });

    const closeForgotPasswordModal = () => {
      forgotPasswordModal.style.display = 'none';
    };

    if (forgotPasswordClose) {
      forgotPasswordClose.addEventListener('click', closeForgotPasswordModal);
    }

    forgotPasswordModal.addEventListener('click', (event) => {
      if (event.target === forgotPasswordModal) closeForgotPasswordModal();
    });

    document.addEventListener('keydown', (event) => {
      if (event.key === 'Escape' && forgotPasswordModal.style.display === 'flex') {
        closeForgotPasswordModal();
      }
    });

    if (forgotPasswordForm) {
      forgotPasswordForm.addEventListener('submit', (event) => {
        event.preventDefault();
        const isZh = htmlEl.getAttribute('lang') === 'zh-TW';
        forgotPasswordStatus.textContent = isZh
          ? '前端示範已完成；目前尚未連接寄信服務，需串接後端重設密碼 API 才能寄出連結。'
          : 'Demo complete. Email delivery is not connected yet; a password-reset API is needed to send a link.';
      });
    }
  }

  /* ==========================================
     3. 底部導覽列頁面跳轉 (Bottom Navigation)
     ========================================== */
  const navItems = document.querySelectorAll('.bottom-nav .nav-item:not(.theme-btn):not(.lang-btn)');
  if (navItems.length >= 4) {
    // 0: 我要付款/追蹤
    navItems[0].addEventListener('click', () => {
      window.location.href = 'my-payment.html';
    });

    // 1: 我的點餐團 / 我的訂單
    navItems[1].addEventListener('click', () => {
      window.location.href = 'my-group.html';
    });

    // 2: 建立點餐團 / 菜單維護
    navItems[2].addEventListener('click', () => {
      window.location.href = 'create-group.html';
    });

    // 3: 個人帳號 / 登入
    navItems[3].addEventListener('click', () => {
      window.location.href = 'index.html';
    });
  }

  /* ==========================================
     4. 登入與註冊頁面按鈕跳轉 (排除特殊按鈕)
     ========================================== */
  const primaryButtons = document.querySelectorAll('.btn-primary');
  
  primaryButtons.forEach(btn => {
    // 若為完成建立按鈕，跳過通用跳轉邏輯
    if (btn.id === 'btn-complete-menu') return;

    const btnText = btn.textContent.trim();

    // 登入頁 -> 點擊「註冊 / Sign up」
    if (btnText.includes('Sign up') || btnText.includes('註冊')) {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        window.location.href = 'signup.html';
      });
    }

    // 註冊頁 -> 點擊「登入 / Sign in」
    if (btnText.includes('Sign in') || btnText.includes('登入')) {
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        window.location.href = 'index.html';
      });
    }
  });

  /* ==========================================
     5. 點餐入口 Prompt 範例點擊帶入
     ========================================== */
  const samplePrompts = document.querySelectorAll('.sample-prompt-btn');
  const orderTextArea = document.getElementById('order-input');

  if (samplePrompts.length > 0 && orderTextArea) {
    samplePrompts.forEach(promptBtn => {
      promptBtn.addEventListener('click', () => {
        const promptText = promptBtn.textContent.trim();
        orderTextArea.value = promptText;
        orderTextArea.focus();
      });
    });
  }

  /* ==========================================
     6. 菜單建立與維護頁面邏輯 (Menu Builder)
     ========================================== */
  const menuContainer = document.getElementById('menu-items-list');
  if (menuContainer) {
    // 初始化資料 (優先自 localStorage 讀取，若無則取 mockData)
    let menuData = JSON.parse(localStorage.getItem('user_menu_data'));
    if (!menuData && typeof mockData !== 'undefined' && mockData.menuItems) {
      menuData = mockData.menuItems;
      saveMenuData(menuData);
    } else if (!menuData) {
      menuData = [];
    }

    function saveMenuData(data) {
      menuData = data;
      localStorage.setItem('user_menu_data', JSON.stringify(menuData));
      renderMenuList();
    }

    // 渲染列表與更新計數
    function renderMenuList() {
      const countBadge = document.getElementById('menu-count-badge');

      if (countBadge) {
        countBadge.innerHTML = `
          <span class="lang-en">${menuData.length} Added</span>
          <span class="lang-zh">已新增 ${menuData.length} 項</span>
        `;
      }

      menuContainer.innerHTML = menuData.map((item, index) => `
        <div class="list-item">
          <div class="item-title">
            <span class="lang-en">${item.nameEn || item.nameZh}</span>
            <span class="lang-zh">${item.nameZh || item.nameEn}</span>
          </div>
          <div class="price-edit-group">
            <div class="price green">$${item.price}</div>
            <button class="edit-icon-btn" onclick="openEditModal(${index})">
              <i class="fa-solid fa-pen-to-square"></i>
            </button>
          </div>
        </div>
      `).join('');
    }

    // 頁籤模式切換 (貼上文字 / 手動輸入 / 拍照辨識)
    const tabBtns = document.querySelectorAll('.tab-group .tab-btn');
    const panels = {
      paste: document.getElementById('panel-paste'),
      manual: document.getElementById('panel-manual'),
      scan: document.getElementById('panel-scan')
    };

    tabBtns.forEach(btn => {
      btn.addEventListener('click', () => {
        tabBtns.forEach(b => b.classList.remove('active'));
        btn.classList.add('active');

        const mode = btn.getAttribute('data-mode');
        Object.keys(panels).forEach(key => {
          if (panels[key]) panels[key].style.display = (key === mode) ? 'block' : 'none';
        });
      });
    });

    // [貼上文字模式] 解析文字功能
    const btnParse = document.getElementById('btn-parse-text');
    const pasteInput = document.getElementById('paste-input');

    if (btnParse && pasteInput) {
      btnParse.addEventListener('click', () => {
        const text = pasteInput.value.trim();
        if (!text) return;

        const lines = text.split('\n');
        const newItems = [];

        lines.forEach(line => {
          const match = line.match(/^(.+?)\s+(\d+)$/);
          if (match) {
            const name = match[1].trim();
            const price = parseInt(match[2], 10);
            newItems.push({ nameEn: name, nameZh: name, price });
          }
        });

        if (newItems.length > 0) {
          saveMenuData([...menuData, ...newItems]);
          pasteInput.value = '';
        }
      });
    }

    // [手動輸入模式] 新增品項功能
    const btnManual = document.getElementById('btn-add-manual');
    const manualName = document.getElementById('manual-name');
    const manualPrice = document.getElementById('manual-price');

    if (btnManual && manualName && manualPrice) {
      btnManual.addEventListener('click', () => {
        const name = manualName.value.trim();
        const price = parseInt(manualPrice.value, 10);

        if (name && !isNaN(price)) {
          saveMenuData([...menuData, { nameEn: name, nameZh: name, price }]);
          manualName.value = '';
          manualPrice.value = '';
        }
      });
    }

    // [拍照辨識模式] 模擬檔案/相機辨識
    const photoInput = document.getElementById('input-file-photo');
    const cameraInput = document.getElementById('input-camera-photo');

    function handlePhotoUpload(e) {
      const file = e.target.files[0];
      if (file) {
        setTimeout(() => {
          const mockRecognized = [
            { nameEn: 'Iced Americano', nameZh: '冰美式', price: 60 },
            { nameEn: 'Waffle', nameZh: '鬆餅', price: 95 }
          ];
          saveMenuData([...menuData, ...mockRecognized]);
        }, 500);
      }
    }

    if (photoInput) photoInput.addEventListener('change', handlePhotoUpload);
    if (cameraInput) cameraInput.addEventListener('change', handlePhotoUpload);

    // Modal 編輯與刪除邏輯
    const modal = document.getElementById('edit-modal');
    const modalName = document.getElementById('modal-item-name');
    const modalPrice = document.getElementById('modal-item-price');
    const btnSave = document.getElementById('modal-btn-save');
    const btnDelete = document.getElementById('modal-btn-delete');
    const btnClose = document.getElementById('modal-btn-close');

    let currentEditingIndex = null;

    window.openEditModal = function(index) {
      currentEditingIndex = index;
      const item = menuData[index];

      if (modal && item) {
        modalName.value = item.nameZh || item.nameEn;
        modalPrice.value = item.price;
        modal.style.display = 'flex';
      }
    };

    function closeModal() {
      if (modal) modal.style.display = 'none';
      currentEditingIndex = null;
    }

    if (btnClose) btnClose.addEventListener('click', closeModal);

    if (btnSave) {
      btnSave.addEventListener('click', () => {
        if (currentEditingIndex !== null) {
          const name = modalName.value.trim();
          const price = parseInt(modalPrice.value, 10);

          if (name && !isNaN(price)) {
            menuData[currentEditingIndex] = { nameEn: name, nameZh: name, price };
            saveMenuData(menuData);
            closeModal();
          }
        }
      });
    }

    if (btnDelete) {
      btnDelete.addEventListener('click', () => {
        if (currentEditingIndex !== null) {
          menuData.splice(currentEditingIndex, 1);
          saveMenuData(menuData);
          closeModal();
        }
      });
    }

    // 「完成建立」按鈕事件監聽（確認資料並跳轉至 create-group.html）
    const btnComplete = document.getElementById('btn-complete-menu');
    if (btnComplete) {
      btnComplete.addEventListener('click', (e) => {
        e.preventDefault();
        
        if (menuData.length === 0) {
          const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
          alert(isZh ? '菜單目前無項目，請先新增品項！' : 'Menu is empty. Please add items first!');
          return;
        }

        // 儲存最新的菜單資料
        saveMenuData(menuData);

        // 執行跳轉
        window.location.href = 'order-entry.html';
      });
    }

    // 首次載入渲染
    renderMenuList();
  }
});

/* ==========================================
   7. 動態渲染「我的點餐團」列表 (My Ordering Group)
   ========================================== */
function renderGroupLists() {
  if (typeof mockData === 'undefined' || !mockData.myGroup) return;

  const inProgressContainer = document.getElementById('in-progress-list');
  const historyContainer = document.getElementById('history-list');

  // 渲染「進行中」品項
  if (inProgressContainer && mockData.myGroup.inProgress) {
    inProgressContainer.innerHTML = mockData.myGroup.inProgress.map(item => `
      <div class="list-item">
        <div class="item-title">
          ${item.date} &nbsp;&nbsp;&nbsp;&nbsp; 
          <span class="lang-en">${item.nameEn}</span>
          <span class="lang-zh">${item.nameZh}</span>
        </div>
        <div class="price green">$${item.price}</div>
      </div>
    `).join('');
  }

  // 渲染「歷史紀錄」品項
  if (historyContainer && mockData.myGroup.history) {
    historyContainer.innerHTML = mockData.myGroup.history.map(item => `
      <div class="list-item">
        <div class="item-title">
          ${item.date} &nbsp;&nbsp;&nbsp;&nbsp; 
          <span class="lang-en">${item.nameEn}</span>
          <span class="lang-zh">${item.nameZh}</span>
        </div>
        <div class="price green">$${item.price}</div>
      </div>
    `).join('');
  }
}

renderGroupLists();

/* ==========================================
   8. 動態渲染「訂單看板」 (Order Dashboard)
   ========================================== */
function renderDashboard() {
  const boardContainer = document.getElementById('board-orders-list');
  if (!boardContainer || typeof mockData === 'undefined' || !mockData.dashboardOrders) return;

  const orders = mockData.dashboardOrders;

  // 動態渲染成員訂單列表
  boardContainer.innerHTML = orders.map(order => `
    <div class="board-item-card">
      <div class="board-item-info">
        <div class="board-item-name">
          <span class="lang-en">${order.nameEn}</span>
          <span class="lang-zh">${order.nameZh}</span>
        </div>
        <div class="board-item-details">${order.items}</div>
      </div>
      <div class="board-item-right">
        <div class="board-item-price">$${order.price}</div>
        <span class="status-badge ${order.status}">
          <span class="lang-en">${order.status === 'confirmed' ? 'Confirmed' : 'Pending'}</span>
          <span class="lang-zh">${order.status === 'confirmed' ? '已確認' : '待確認'}</span>
        </span>
      </div>
    </div>
  `).join('');

  // 關閉訂單按鈕點擊事件
  const btnCloseOrders = document.getElementById('btn-close-orders');
  const statusVal = document.getElementById('group-status-val');
  
  if (btnCloseOrders) {
    btnCloseOrders.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      
      if (confirm(isZh ? '確定要提前截單嗎？截單後團員將無法修改訂單。' : 'Close orders early? Members will not be able to modify.')) {
        if (statusVal) {
          statusVal.innerHTML = `
            <div style="display: flex; align-items: center; gap: 4px; color: #c62828;">
              <span class="dot" style="background-color: #c62828;"></span>
              <span class="lang-en">Closed</span>
              <span class="lang-zh">已截單</span>
            </div>
          `;
        }
        btnCloseOrders.disabled = true;
        btnCloseOrders.style.opacity = '0.5';

        alert(isZh ? '已鎖定訂單並發送截單推播！\n即將為您整理「店家下單總表」...' : 'Orders closed! Generating summary...');
        window.location.href = 'store-summary.html';
      }
    });
  }
}

// 頁面載入時執行渲染
renderDashboard();

/* ==========================================
   9. 動態渲染「點餐頁面」與數量選擇邏輯 (Order Entry)
   ========================================== */
function renderOrderEntryMenu() {
  const container = document.getElementById('order-menu-list');
  if (!container) return;

  // 取得菜單資料 (優先使用 LocalStorage，次用 mockData)
  let menuData = JSON.parse(localStorage.getItem('user_menu_data'));
  if (!menuData && typeof mockData !== 'undefined' && mockData.menuItems) {
    menuData = mockData.menuItems;
  } else if (!menuData) {
    menuData = [];
  }

  // 初始化選購數量狀態 (索引對應數量)
  const orderQuantities = {};

  function renderList() {
    container.innerHTML = menuData.map((item, index) => {
      const qty = orderQuantities[index] || 0;
      return `
        <div class="list-item">
          <div class="item-title">
            <span class="lang-en">${item.nameEn || item.nameZh}</span>
            <span class="lang-zh">${item.nameZh || item.nameEn}</span>
          </div>
          <div class="price-edit-group">
            <div class="price green" style="margin-right: 6px;">$${item.price}</div>
            <div class="quantity-control">
              <button class="qty-btn" onclick="updateOrderQty(${index}, -1)">-</button>
              <span class="qty-val">${qty}</span>
              <button class="qty-btn" onclick="updateOrderQty(${index}, 1)">+</button>
            </div>
          </div>
        </div>
      `;
    }).join('');
  }

  window.updateOrderQty = function(index, change) {
    const current = orderQuantities[index] || 0;
    const next = Math.max(0, current + change);
    orderQuantities[index] = next;
    renderList();
  };

  // 自然語言送出/解析按鈕事件
  const btnParseOrder = document.getElementById('btn-parse-order');
  const orderInput = document.getElementById('order-input');

  if (btnParseOrder && orderInput) {
    btnParseOrder.addEventListener('click', () => {
      const text = orderInput.value.trim();
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';

      if (!text) {
        alert(isZh ? '請先輸入點餐內容！' : 'Please enter order text!');
        return;
      }

      // 模擬 AI 解析並自動對應菜單品項與數量
      menuData.forEach((item, index) => {
        if (text.includes(item.nameZh) || (item.nameEn && text.toLowerCase().includes(item.nameEn.toLowerCase()))) {
          orderQuantities[index] = (orderQuantities[index] || 0) + 1;
        }
      });

      renderList();
      alert(isZh ? '已完成自然語言解析並更新草稿！' : 'Order parsed and draft updated!');
    });
  }

  // 確認訂單草稿按鈕觸發邏輯
  const btnSubmit = document.getElementById('btn-submit-order');
  if (btnSubmit) {
    btnSubmit.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      alert(isZh ? '已順利送出訂單草稿！' : 'Order Draft Submitted!');
      window.location.href = 'order-board.html'; // 導向訂單看板頁面
    });
  }

  renderList();
}

// 頁面載入時觸發渲染
renderOrderEntryMenu();

/* ==========================================
   10. 動態渲染與手動輸入統一風格「發票明細與比對」 (Invoice Match)
   ========================================== */
function renderInvoiceMatch() {
  const container = document.getElementById('invoice-items-list');
  if (!container || typeof mockData === 'undefined' || !mockData.invoiceMatch) return;

  const data = mockData.invoiceMatch;

  // 計算發票總金額與差異
  const invoiceTotal = data.items.reduce((sum, item) => sum + item.totalPrice, 0);
  const orderTotal = data.orderTotal;
  const mismatch = invoiceTotal - orderTotal;

  // 1. 渲染類別標籤
  const categoryBadge = document.getElementById('invoice-category-badge');
  if (categoryBadge) {
    categoryBadge.innerHTML = `
      <span class="lang-en">${data.categoryEn}</span>
      <span class="lang-zh">${data.categoryZh}</span>
    `;
  }

  // 2. 動態渲染品項列表（加入刪除按鈕）
  container.innerHTML = data.items.map((item, index) => `
    <div class="list-item" style="flex-direction: column; align-items: flex-start; gap: 4px;">
      <div style="display: flex; justify-content: space-between; width: 100%; align-items: center;">
        <span class="item-title">
          <span class="lang-en">${item.nameEn}</span>
          <span class="lang-zh">${item.nameZh}</span>
        </span>
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="price green">$${item.totalPrice}</span>
          <button class="edit-icon-btn" onclick="deleteInvoiceItem(${index})" style="color: #c62828;">
            <i class="fa-solid fa-trash-can"></i>
          </button>
        </div>
      </div>
      <div style="font-size: 12px; color: var(--text-placeholder);">
        <span class="lang-en">Qty: ${item.qty} × $${item.unitPrice}</span>
        <span class="lang-zh">數量: ${item.qty} × $${item.unitPrice}</span>
      </div>
    </div>
  `).join('');

  // 刪除品項全域函數
  window.deleteInvoiceItem = function(index) {
    data.items.splice(index, 1);
    renderInvoiceMatch();
  };

  // 3. 填入金額統計
  const elInvoiceTotal = document.getElementById('invoice-total');
  const elOrderTotal = document.getElementById('order-total');
  const elMismatchTotal = document.getElementById('mismatch-total');
  const elWarning = document.getElementById('mismatch-warning');

  if (elInvoiceTotal) elInvoiceTotal.textContent = `$${invoiceTotal}`;
  if (elOrderTotal) elOrderTotal.textContent = `$${orderTotal}`;

  if (elMismatchTotal) {
    const formatDiff = mismatch < 0 ? `-$${Math.abs(mismatch)}` : `+$${mismatch}`;
    elMismatchTotal.innerHTML = `
      <span style="width: 6px; height: 6px; background-color: #c62828; border-radius: 50%; display: inline-block;"></span>
      ${formatDiff}
    `;
  }

  if (elWarning) {
    if (mismatch !== 0) {
      const diffVal = Math.abs(mismatch);
      elWarning.style.display = 'block';
      elWarning.innerHTML = `
        <i class="fa-solid fa-triangle-exclamation" style="margin-right: 2px;"></i>
        <span class="lang-en">Group orders exceed the printed invoice by $${diffVal}</span>
        <span class="lang-zh">團購訂單超出發票金額 $${diffVal}</span>
      `;
    } else {
      elWarning.style.display = 'none';
    }
  }

  /* ------------------------------------------
     頁籤切換與手動新增輸入框功能
     ------------------------------------------ */
  const btnManual = document.getElementById('btn-tab-manual');
  const btnScan = document.getElementById('btn-tab-scan');
  const manualPanel = document.getElementById('invoice-manual-panel');
  const fileScanInput = document.getElementById('input-invoice-scan');
  const btnConfirm = document.getElementById('btn-confirm-proceed');

  // [功能 1] 點擊「手動輸入」：切換開關手動輸入面板
  if (btnManual && manualPanel) {
    btnManual.onclick = () => {
      btnManual.classList.add('active');
      if (btnScan) btnScan.classList.remove('active');
      manualPanel.style.display = 'block';
    };
  }

  // [功能 2] 點擊「掃描發票」：隱藏手動輸入面板並啟動檔案選擇
  if (btnScan && fileScanInput && manualPanel) {
    btnScan.onclick = () => {
      btnScan.classList.add('active');
      if (btnManual) btnManual.classList.remove('active');
      manualPanel.style.display = 'none';
      fileScanInput.click();
    };

    fileScanInput.onchange = (e) => {
      if (e.target.files.length > 0) {
        const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
        alert(isZh ? '已完成發票影像 OCR 辨識！' : 'Invoice image recognized successfully!');
      }
    };
  }

  // [功能 3] 手動輸入面板中的「新增發票品項」按鈕
  const btnAdd = document.getElementById('btn-add-invoice-item');
  const inputName = document.getElementById('invoice-manual-name');
  const inputQty = document.getElementById('invoice-manual-qty');
  const inputPrice = document.getElementById('invoice-manual-price');

  if (btnAdd && inputName && inputQty && inputPrice) {
    btnAdd.onclick = () => {
      const name = inputName.value.trim();
      const qty = parseInt(inputQty.value, 10) || 1;
      const price = parseInt(inputPrice.value, 10);

      if (name && !isNaN(price)) {
        data.items.push({
          nameEn: name,
          nameZh: name,
          qty: qty,
          unitPrice: price,
          totalPrice: qty * price
        });

        // 清空輸入框並重新渲染
        inputName.value = '';
        inputQty.value = '1';
        inputPrice.value = '';
        renderInvoiceMatch();
      }
    };
  }

  // [功能 4] 確認並繼續按鈕
  if (btnConfirm) {
    btnConfirm.onclick = () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      alert(isZh ? '發票明細確認無誤，即將進入拆帳設定！' : 'Invoice confirmed. Proceeding to split bill settings!');
    };
  }
}

// 頁面載入時觸發
renderInvoiceMatch();

/* ==========================================
   11. 動態渲染與互動「拆帳設定與結果」 (Split Settings)
   ========================================== */
function renderSplitSettings() {
  const rulesContainer = document.getElementById('split-rules-list');
  const resultsContainer = document.getElementById('split-results-list');
  if (!rulesContainer || !resultsContainer || typeof mockData === 'undefined' || !mockData.splitSettings) return;

  const data = mockData.splitSettings;

  // 1. 渲染分攤規則
  rulesContainer.innerHTML = data.rules.map(rule => {
    const amtText = rule.amount !== null ? (rule.amount < 0 ? `-$${Math.abs(rule.amount)}` : `$${rule.amount}`) : '';
    return `
      <div class="list-item" style="padding: 10px 16px;">
        <span class="item-title">
          <span class="lang-en">${rule.nameEn} ${amtText}</span>
          <span class="lang-zh">${rule.nameZh} ${amtText}</span>
        </span>
        <span style="font-size: 13px; color: var(--text-placeholder); font-style: italic;">
          <span class="lang-en">${rule.ruleEn}</span>
          <span class="lang-zh">${rule.ruleZh}</span>
        </span>
      </div>
    `;
  }).join('');

  // 2. 渲染成員拆帳結果
  resultsContainer.innerHTML = data.members.map(member => `
    <div class="list-item" style="flex-direction: column; align-items: flex-start; gap: 4px;">
      <div style="display: flex; justify-content: space-between; width: 100%; align-items: center;">
        <span class="item-title" style="font-weight: 600;">
          <span class="lang-en">${member.nameEn}</span>
          <span class="lang-zh">${member.nameZh}</span>
        </span>
        <span class="price green" style="font-size: 16px;">$${member.total}</span>
      </div>
      <div style="font-size: 12px; color: var(--text-placeholder);">
        <span class="lang-en">${member.detailsEn}</span>
        <span class="lang-zh">${member.detailsZh}</span>
      </div>
    </div>
  `).join('');

  // 3. 確認並送出按鈕跳轉/通知
  const btnConfirmSplit = document.getElementById('btn-confirm-split');
  if (btnConfirmSplit) {
    btnConfirmSplit.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      alert(isZh ? '拆帳結果已確認並成功發送收款通知給所有成員！' : 'Split bill confirmed and payment notices sent!');
      window.location.href = 'my-group.html'; // 可跳轉回我的點餐團頁面
    });
  }
}

// 頁面載入時執行渲染
renderSplitSettings();

/* ==========================================
   12. 動態渲染與互動「收款追蹤」 (Payment Tracking)
   ========================================== */
function renderPaymentTracking() {
  const collectedContainer = document.getElementById('collected-members-list');
  const pendingContainer = document.getElementById('pending-members-list');
  if (!collectedContainer || !pendingContainer || typeof mockData === 'undefined' || !mockData.paymentTracking) return;

  const data = mockData.paymentTracking;

  // 動態計算已收、待收與總計金額
  const sumCollected = data.collected.reduce((acc, item) => acc + item.amount, 0);
  const sumPending = data.pending.reduce((acc, item) => acc + item.amount, 0);
  const sumTotal = sumCollected + sumPending;

  // 更新頂部統計條
  const elCollected = document.getElementById('summary-collected');
  const elPending = document.getElementById('summary-pending');
  const elTotal = document.getElementById('summary-total');

  if (elCollected) elCollected.textContent = `$${sumCollected}`;
  if (elPending) elPending.textContent = `$${sumPending}`;
  if (elTotal) elTotal.textContent = `$${sumTotal}`;

  // 1. 渲染已收款列表 (綠色 Paid 標籤)
  collectedContainer.innerHTML = data.collected.map(item => `
    <div class="list-item">
      <span class="item-title" style="font-weight: 500;">
        <span class="lang-en">${item.nameEn}</span>
        <span class="lang-zh">${item.nameZh}</span>
      </span>
      <div style="display: flex; align-items: center; gap: 10px;">
        <span class="price green" style="font-size: 15px;">$${item.amount}</span>
        <span class="status-badge confirmed">
          <span class="lang-en">Paid</span>
          <span class="lang-zh">已付</span>
        </span>
      </div>
    </div>
  `).join('');

  // 2. 渲染待收款列表 (紅色 Unpaid 標籤，點擊可標記為已付)
  pendingContainer.innerHTML = data.pending.map((item, index) => `
    <div class="list-item" style="cursor: pointer;" onclick="markAsPaid(${index})">
      <span class="item-title" style="font-weight: 500;">
        <span class="lang-en">${item.nameEn}</span>
        <span class="lang-zh">${item.nameZh}</span>
      </span>
      <div style="display: flex; align-items: center; gap: 10px;">
        <span class="price green" style="font-size: 15px;">$${item.amount}</span>
        <span class="status-badge pending">
          <span class="lang-en">Unpaid</span>
          <span class="lang-zh">未付</span>
        </span>
      </div>
    </div>
  `).join('');

  // 團長手動點擊待付成員將其標記為已收
  window.markAsPaid = function(index) {
    const paidItem = data.pending.splice(index, 1)[0];
    if (paidItem) {
      data.collected.push(paidItem);
      renderPaymentTracking();
    }
  };

  // 3. 發送催款按鈕互動
    const btnReminder = document.getElementById('btn-send-reminder');
    if (btnReminder) {
      btnReminder.addEventListener('click', () => {
        const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
        if (data.pending.length === 0) {
          alert(isZh ? '所有成員皆已完成付款！' : 'All members have paid!');
        } else {
          const names = data.pending.map(i => isZh ? i.nameZh : i.nameEn).join('、');
          const amountMsg = data.pending.map(i => `${isZh ? i.nameZh : i.nameEn}: $${i.amount}`).join('\n');
          
          // 實際複製催款文字到剪貼簿
          const reminderText = `【點餐團付款提醒】\n請以下成員協助匯款：\n${amountMsg}\n\n銀行帳號：012-345678-9`;
          navigator.clipboard.writeText(reminderText);
          
          alert(isZh ? `已向待付款成員（${names}）發送催款！\n\n(催款訊息與銀行帳號已複製到剪貼簿，可直接貼至 LINE 群組)` : `Payment reminder copied to clipboard for ${names}!`);
        }
      });
    }
}

// 頁面載入時觸發渲染
renderPaymentTracking();

/* ==========================================
   13. Q 版 QR Code 點擊開啟相機與加入點餐團 (Join Group)
   ========================================== */
function initJoinGroup() {
  const btnScanQr = document.getElementById('btn-scan-qr');
  const inputQrCamera = document.getElementById('input-qr-camera');
  const inviteLinkInput = document.getElementById('invite-link');
  const displayNameInput = document.getElementById('display-name');
  const btnJoin = document.getElementById('btn-join-group');

  if (!btnJoin) return;

  // 1. 點擊 Q 版 QR Code 或下方提示字，喚醒手機相機拍照
  if (btnScanQr && inputQrCamera) {
    btnScanQr.addEventListener('click', () => {
      inputQrCamera.click();
    });

    // 相機拍照或選取檔案後觸發
    inputQrCamera.addEventListener('change', (e) => {
      if (e.target.files.length > 0) {
        if (inviteLinkInput) {
          inviteLinkInput.value = 'https://order.example.com/join?group=888';
        }
        const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
        alert(isZh ? '相機掃描成功！已自動帶入點餐團邀請連結。' : 'Camera QR Code scanned successfully!');
      }
    });
  }

  // 2. 點擊「加入點餐團」提交
  btnJoin.addEventListener('click', () => {
    const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
    const name = displayNameInput ? displayNameInput.value.trim() : '';

    if (!name) {
      alert(isZh ? '請輸入顯示名稱以加入點餐團！' : 'Please enter your display name!');
      return;
    }

    localStorage.setItem('user_display_name', name);
    alert(isZh ? `歡迎 ${name}！已成功加入點餐團。` : `Welcome ${name}! Joined group successfully.`);
    
    // 跳轉至點餐入口頁面 (畫面 10)
    window.location.href = 'order-entry.html';
  });
}

// 頁面載入時初始化
initJoinGroup();

/* ==========================================
   15. 動態渲染與互動「訂單草稿」 (Draft Order)
   ========================================== */
function renderOrderDraft() {
  const container = document.getElementById('draft-items-list');
  const elSubtotal = document.getElementById('draft-subtotal-price');
  const elReviewCount = document.getElementById('draft-review-count');
  const btnConfirm = document.getElementById('btn-confirm-draft');
  const btnEdit = document.getElementById('btn-edit-items');

  if (!container || typeof mockData === 'undefined' || !mockData.orderDraft) return;

  const data = mockData.orderDraft;

  // 計算小計金額與待確認項目數
  const subtotal = data.items.reduce((sum, item) => sum + item.price, 0);
  const pendingCount = data.items.filter(item => item.needsInput).length;

  if (elSubtotal) elSubtotal.textContent = `$${subtotal}`;
  if (elReviewCount) {
    elReviewCount.innerHTML = `
      <span class="lang-en">${pendingCount} item needs review</span>
      <span class="lang-zh">${pendingCount} 項待確認</span>
    `;
  }

  // 動態渲染品項列表
  container.innerHTML = data.items.map((item, index) => `
    <div class="list-item" style="flex-direction: column; align-items: flex-start; gap: 4px;" onclick="editDraftItem(${index})">
      <div style="display: flex; justify-content: space-between; width: 100%; align-items: center;">
        <span class="item-title" style="font-weight: 600;">
          <span class="lang-en">${item.nameEn}</span>
          <span class="lang-zh">${item.nameZh}</span>
        </span>
        <div style="display: flex; align-items: center; gap: 8px;">
          <span class="price green" style="font-size: 15px;">$${item.price}</span>
          <span class="item-check-square"></span>
        </div>
      </div>
      <div style="font-size: 12px; color: var(--text-placeholder);">
        <span class="lang-en">${item.detailsEn}</span>
        <span class="lang-zh">${item.detailsZh}</span>
      </div>
      ${item.needsInput ? `
        <div class="warning-text" style="display: flex; justify-content: space-between; width: 100%; align-items: center; margin-top: 6px; background: rgba(211, 47, 47, 0.08); padding: 6px 10px; border-radius: 8px;">
          <div style="display: flex; align-items: center; gap: 4px;">
            <i class="fa-solid fa-triangle-exclamation" style="font-size: 11px;"></i>
            <span class="lang-en">${item.warningEn}</span>
            <span class="lang-zh">${item.warningZh}</span>
          </div>
          <button type="button" class="btn-primary btn-danger" style="flex: none; min-width: auto; padding: 4px 14px; font-size: 11px; border-radius: 12px; margin: 0;">
            <span class="lang-en">Fix</span>
            <span class="lang-zh">點擊補齊</span>
          </button>
        </div>
      ` : ''}
    </div>
  `).join('');

  // 點擊缺項項目進行補充
  window.editDraftItem = function(index) {
    const item = data.items[index];
    if (item.needsInput) {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      const input = prompt(isZh ? `請補充 ${item.nameZh} 的規格（大小與冰量）：` : `Please enter options for ${item.nameEn}:`, "大杯、少冰");
      if (input) {
        item.needsInput = false;
        item.price = 70; // 填寫後自動計價
        item.detailsEn = 'Qty: 1 · Size: Large · Ice: Less';
        item.detailsZh = `數量: 1 · 規格: ${input}`;
        renderOrderDraft();
      }
    }
  };

  // 編輯項目按鈕
  if (btnEdit) {
    btnEdit.addEventListener('click', () => {
      window.location.href = 'order-entry.html';
    });
  }

  // 確認送出按鈕
  if (btnConfirm) {
    btnConfirm.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      const hasUnresolved = data.items.some(i => i.needsInput);

      if (hasUnresolved) {
        alert(isZh ? '還有餐點尚未補充完整規格，請先補充完畢！' : 'Please complete the item details before submitting!');
        return;
      }

      alert(isZh ? '訂單已成功送出給團長！' : 'Order submitted to group leader successfully!');
      window.location.href = 'my-orders.html';
    });
  }
}

// 頁面載入時觸發渲染
renderOrderDraft();

/* ==========================================
   16. 動態渲染與互動「我的訂單」 (My Orders)
   ========================================== */
function renderMyOrders() {
  const activeContainer = document.getElementById('my-active-order-list');
  const historyContainer = document.getElementById('my-order-history-list');
  const elSubtotal = document.getElementById('my-order-subtotal');
  const btnModify = document.getElementById('btn-modify-order');
  const btnCancel = document.getElementById('btn-cancel-order');

  if (!activeContainer || typeof mockData === 'undefined' || !mockData.myOrders) return;

  const data = mockData.myOrders;

  // 1. 渲染當前點餐品項與計算小計
  const subtotal = data.activeGroup.items.reduce((sum, i) => sum + i.price, 0);
  if (elSubtotal) elSubtotal.textContent = `$${subtotal}`;

  activeContainer.innerHTML = data.activeGroup.items.map(item => `
    <div class="list-item" style="flex-direction: column; align-items: flex-start; gap: 4px;">
      <div style="display: flex; justify-content: space-between; width: 100%; align-items: center;">
        <span class="item-title" style="font-weight: 600;">
          <span class="lang-en">${item.nameEn}</span>
          <span class="lang-zh">${item.nameZh}</span>
        </span>
        <span class="price green" style="font-size: 15px;">$${item.price}</span>
      </div>
      <div style="font-size: 12px; color: var(--text-placeholder);">
        <span class="lang-en">${item.detailsEn}</span>
        <span class="lang-zh">${item.detailsZh}</span>
      </div>
    </div>
  `).join('');

  // 2. 渲染歷史訂單列表
  if (historyContainer) {
    historyContainer.innerHTML = data.history.map(item => `
      <div class="list-item" style="flex-direction: column; align-items: flex-start; gap: 4px;">
        <div style="display: flex; justify-content: space-between; width: 100%; align-items: center;">
          <span class="item-title">
            <span class="lang-en">${item.nameEn}</span>
            <span class="lang-zh">${item.nameZh}</span>
          </span>
          <div style="display: flex; align-items: center; gap: 8px;">
            <span class="price green" style="font-size: 15px;">$${item.price}</span>
            <span class="status-badge closed">
              <span class="lang-en">${item.statusEn}</span>
              <span class="lang-zh">${item.statusZh}</span>
            </span>
          </div>
        </div>
        <div style="font-size: 12px; color: var(--text-placeholder);">${item.date}</div>
      </div>
    `).join('');
  }

  // 3. 修改按鈕事件
  if (btnModify) {
    btnModify.addEventListener('click', () => {
      window.location.href = 'order-entry.html';
    });
  }

  // 4. 取消按鈕事件
  if (btnCancel) {
    btnCancel.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      if (confirm(isZh ? '確定要取消這筆訂單嗎？' : 'Are you sure you want to cancel this order?')) {
        data.activeGroup.items = [];
        renderMyOrders();
        alert(isZh ? '訂單已成功取消。' : 'Order cancelled successfully.');
      }
    });
  }
}

// 頁面載入時觸發渲染
renderMyOrders();

/* ==========================================
   17. 動態渲染與互動「我要付多少」 (My Payment)
   ========================================== */
function renderMyPayment() {
  const breakdownContainer = document.getElementById('my-payment-breakdown-list');
  const subtotalContainer = document.getElementById('my-payment-subtotal-list');
  const infoBox = document.getElementById('my-payment-info-box');
  const heroAmount = document.getElementById('my-payment-hero-amount');
  const heroSubtext = document.getElementById('my-payment-hero-subtext');
  const totalDue = document.getElementById('my-payment-total-due');
  const statusBadge = document.getElementById('my-payment-status-badge');
  const btnMarkPaid = document.getElementById('btn-mark-paid');

  if (!breakdownContainer || typeof mockData === 'undefined' || !mockData.myPayment) return;

  const data = mockData.myPayment;

  // 1. 填入英雄金額卡片與應付總額
  if (heroAmount) heroAmount.textContent = `$${data.totalAmount}`;
  if (totalDue) totalDue.textContent = `$${data.totalAmount}`;
  if (heroSubtext) {
    heroSubtext.innerHTML = `
      <span class="lang-en">${data.groupNameEn}</span>
      <span class="lang-zh">${data.groupNameZh}</span>
    `;
  }

  // 2. 渲染個人餐點品項
  breakdownContainer.innerHTML = data.items.map(item => `
    <div class="list-item" style="padding: 9px 16px;">
      <span class="item-title" style="font-size: 14px;">
        <span class="lang-en">${item.nameEn}</span>
        <span class="lang-zh">${item.nameZh}</span>
      </span>
      <span class="price green" style="font-size: 14px;">$${item.price}</span>
    </div>
  `).join('');

  // 3. 渲染小計、外送費分攤與折扣分攤
  if (subtotalContainer) {
    subtotalContainer.innerHTML = `
      <div class="list-item" style="padding: 9px 16px;">
        <span class="item-title" style="font-weight: 600; font-size: 14px;">
          <span class="lang-en">Food Subtotal</span>
          <span class="lang-zh">餐點小計</span>
        </span>
        <span class="price green" style="font-size: 14px;">$${data.foodSubtotal}</span>
      </div>
      <div class="list-item" style="padding: 9px 16px;">
        <span class="item-title" style="font-size: 13px; color: var(--text-placeholder);">
          <span class="lang-en">${data.deliveryFee.nameEn}</span>
          <span class="lang-zh">${data.deliveryFee.nameZh}</span>
        </span>
        <span class="price green" style="font-size: 13px;">+$${data.deliveryFee.amount}</span>
      </div>
      <div class="list-item" style="padding: 9px 16px;">
        <span class="item-title" style="font-size: 13px; color: #387b28;">
          <span class="lang-en">${data.discount.nameEn}</span>
          <span class="lang-zh">${data.discount.nameZh}</span>
        </span>
        <span class="price green" style="font-size: 13px; color: #387b28;">-$${Math.abs(data.discount.amount)}</span>
      </div>
    `;
  }

  // 4. 渲染團長收款資訊
  if (infoBox) {
    infoBox.innerHTML = `
      <div class="payment-info-row">
        <span class="label"><span class="lang-en">Pay to</span><span class="lang-zh">付款對象</span></span>
        <span class="value"><span class="lang-en">${data.paymentInfo.payToEn}</span><span class="lang-zh">${data.paymentInfo.payToZh}</span></span>
      </div>
      <div class="payment-info-row">
        <span class="label"><span class="lang-en">Method</span><span class="lang-zh">付款方式</span></span>
        <span class="value"><span class="lang-en">${data.paymentInfo.methodEn}</span><span class="lang-zh">${data.paymentInfo.methodZh}</span></span>
      </div>
      <div class="payment-info-row">
        <span class="label"><span class="lang-en">Account</span><span class="lang-zh">帳號</span></span>
        <div style="display:flex; align-items:center; gap:8px;">
          <span class="value" id="bank-acc-text" style="font-family: monospace; font-size: 13px;">${data.paymentInfo.account}</span>
          <button type="button" class="edit-icon-btn" onclick="navigator.clipboard.writeText('${data.paymentInfo.account}'); alert('帳號已複製！');" style="color:var(--price-green);">
            <i class="fa-regular fa-copy"></i>
          </button>
        </div>
      </div>
    `;
  }
  
  // 5. 標記已付款按鈕互動與狀態切換
  if (btnMarkPaid && statusBadge) {
    btnMarkPaid.addEventListener('click', () => {
      const isZh = document.documentElement.getAttribute('lang') === 'zh-TW';
      data.status = 'PAID';

      statusBadge.className = 'status-badge confirmed';
      statusBadge.innerHTML = `
        <span class="lang-en">PAID</span>
        <span class="lang-zh">已付款</span>
      `;

      btnMarkPaid.style.opacity = '0.6';
      btnMarkPaid.disabled = true;

      alert(isZh ? '已成功通知團長你已完成付款！' : 'Notified leader that you have paid!');
    });
  }
}

// 頁面載入時觸發渲染
renderMyPayment();