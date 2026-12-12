// ==========================================================================================
// FILE: dashboard/static/dashboard/ai-assistant.js   -   KHUNG CHAT TRỢ LÝ AI (chạy trên trình duyệt)
// Tạo nút tròn góc phải + khung chat; gửi câu hỏi tới /api/ai-assistant/ (dashboard/ai_assistant.py).
// Đọc bộ lọc hiện tại của WebGIS (chỉ số, quận, tháng) qua window._aiAssistantState (xem hookAppState).
// [SUA-AI] Đổi các câu hỏi gợi ý nhanh: QUICK_PROMPTS. Muốn tắt hẳn trợ lý: xoá dòng <script ... ai-assistant.js>
// trong dashboard/templates/dashboard/index.html.
// ==========================================================================================
// ai-assistant.js  –  Widget Trợ lý AI cho WebGIS TP.HCM
// Tự động đồng bộ bộ lọc (indicator, district, month, view_mode) từ trạng thái toàn cục S.
// Gửi POST /api/ai-assistant/ và render Markdown đơn giản trong bubble.
(function () {
  'use strict';

  // ── Quick prompts ──────────────────────────────────────────────────────────
  const QUICK_PROMPTS = [
    'Tóm tắt hiện trạng và mức cảnh báo tại khu vực đang chọn',
    // Không ghi tên chỉ số trong câu gợi ý (vd "đảo nhiệt") để trợ lý dùng đúng chỉ số đang chọn trên bộ lọc
    'Giải thích nguyên nhân của hiện trạng tại khu vực này',
    // Không ghi cứng tháng/năm: dự báo là cuốn chiếu, khoảng tháng thay đổi theo dữ liệu
    'Dự báo xu hướng các tháng tới và độ tin cậy',
    'So sánh khu vực này với trung bình toàn TP.HCM',
  ];

  const WELCOME_HTML = `
        <div class="ai-welcome">
          <span class="ai-welcome-icon">🛰️</span>
          <h3>Trợ lý AI WebGIS TP.HCM</h3>
          <p>Hỏi tôi về dữ liệu môi trường, đảo nhiệt đô thị, ô nhiễm không khí và dự báo XGBoost cho 22 quận/huyện.</p>
        </div>`;

  // ── Lịch sử hội thoại gửi kèm mỗi câu hỏi ─────────────────────────────────
  // [SUA-AI] Số tin nhắn gần nhất gửi lên (6 = 3 lượt hỏi-đáp). Backend tự cắt ở HISTORY_MAX_MESSAGES.
  const HISTORY_LIMIT = 6;
  let history = [];          // [{role: 'user'|'assistant', content}] cũ -> mới
  let chatEpoch = 0;         // tăng khi bấm "Cuộc trò chuyện mới" để bỏ câu trả lời đang chờ của cuộc cũ

  function rememberTurn(question, answer) {
    history.push({ role: 'user', content: question }, { role: 'assistant', content: answer });
    if (history.length > HISTORY_LIMIT) history = history.slice(-HISTORY_LIMIT);
  }

  function resetChat() {
    history = [];
    chatEpoch++;
    isLoading = false;
    removeTyping();
    const feed = document.getElementById('ai-messages');
    if (feed) feed.innerHTML = WELCOME_HTML;
    const sendBtn = document.getElementById('ai-send');
    if (sendBtn) sendBtn.disabled = false;
  }

  // ── Đơn giản hoá Markdown → HTML (không cần thư viện ngoài) ───────────────
  function renderMd(text) {
    if (!text) return '';
    // Escape HTML trước
    let s = text
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');

    s = s.replace(/\r\n?/g, '\n');

    // Tách 1 dòng bảng thành các ô (bỏ dấu | ở đầu và cuối dòng, nếu không sẽ thừa 1 ô rỗng)
    const splitRow = (row) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());

    // Bảng Markdown: dòng tiêu đề, dòng |---|, rồi các dòng dữ liệu
    s = s.replace(/^(\|.+\|)[ \t]*\n(\|[-:| \t]+\|)[ \t]*\n((?:\|.+\|[ \t]*(?:\n|$))+)/gm, (_, head, _sep, body) => {
      const thCells = splitRow(head).map(c => `<th>${c}</th>`).join('');
      const rows = body.trim().split('\n').map(row =>
        `<tr>${splitRow(row).map(c => `<td>${c}</td>`).join('')}</tr>`).join('');
      return `<table><thead><tr>${thCells}</tr></thead><tbody>${rows}</tbody></table>\n`;
    });

    // Tiêu đề
    s = s.replace(/^#{1,6} (.+)$/gm, '<h3>$1</h3>');

    // Trích dẫn "> ..." (đã bị escape thành &gt;)
    s = s.replace(/^&gt; ?(.*)$/gm, '<blockquote>$1</blockquote>');
    s = s.replace(/<\/blockquote>\n<blockquote>/g, '<br>');

    // Danh sách: làm TRƯỚC in nghiêng để dấu "* " đầu dòng không bị hiểu là chữ nghiêng.
    // Cho phép thụt đầu dòng (danh sách con), và chỉ gộp các dòng <li> LIỀN NHAU thành 1 khối.
    s = s.replace(/^[ \t]*[-*+] (.+)$/gm, '<li data-ul>$1</li>');
    s = s.replace(/^[ \t]*(\d+)[.)] (.+)$/gm, '<li data-ol="$1">$2</li>');
    s = s.replace(/(?:<li data-ul>.*<\/li>\n?)+/g, m => `<ul>${m.trim()}</ul>\n`);
    // Giữ số thứ tự gốc (danh sách số bị ngắt bởi danh sách con vẫn đếm tiếp 2, 3...)
    s = s.replace(/(?:<li data-ol="\d+">.*<\/li>\n?)+/g,
      m => `<ol start="${m.match(/data-ol="(\d+)"/)[1]}">${m.trim()}</ol>\n`);
    s = s.replace(/<li data-(?:ul|ol="\d+")>/g, '<li>');

    // Inline code trước, rồi đậm / nghiêng
    s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>');
    s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^\w*])\*([^*\n]+?)\*(?!\w)/g, '$1<em>$2</em>');
    s = s.replace(/(^|[^\w])_([^_\n]+?)_(?!\w)/g, '$1<em>$2</em>');

    // Ghép kết quả: thẻ khối (bảng, danh sách, tiêu đề, trích dẫn) giữ nguyên;
    // phần chữ giữa các khối: dòng trống = đoạn mới <p>, xuống dòng đơn = <br>
    const out = [];
    const blockRe = /<(ul|ol|h3|table|blockquote)\b[^>]*>[\s\S]*?<\/\1>/g;
    const pushText = (t) => {
      t.trim().split(/\n{2,}/).forEach(par => {
        par = par.trim();
        if (par) out.push(`<p>${par.replace(/\n/g, '<br>')}</p>`);
      });
    };
    let last = 0, m;
    while ((m = blockRe.exec(s)) !== null) {
      pushText(s.slice(last, m.index));
      out.push(m[0].replace(/\n/g, ''));
      last = m.index + m[0].length;
    }
    pushText(s.slice(last));
    return out.join('');
  }

  // ── Tạo HTML widget ────────────────────────────────────────────────────────
  function buildWidget() {
    // Backdrop (mobile overlay)
    const backdrop = document.createElement('div');
    backdrop.id = 'ai-backdrop';
    document.body.appendChild(backdrop);

    // Nút FAB
    const fab = document.createElement('button');
    fab.id = 'ai-fab';
    fab.setAttribute('aria-label', 'Mở trợ lý AI');
    fab.setAttribute('title', 'Trợ lý AI Phân tích Môi trường');
    fab.innerHTML = `
      <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor"
           stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 2a10 10 0 0 1 0 20"/>
        <path d="M12 2a10 10 0 0 0 0 20"/>
        <circle cx="12" cy="12" r="3"/>
        <line x1="12" y1="2" x2="12" y2="5"/>
        <line x1="12" y1="19" x2="12" y2="22"/>
        <line x1="2" y1="12" x2="5" y2="12"/>
        <line x1="19" y1="12" x2="22" y2="12"/>
      </svg>
      <span id="ai-fab-badge" aria-hidden="true"></span>`;
    document.body.appendChild(fab);

    // Panel
    const panel = document.createElement('div');
    panel.id = 'ai-panel';
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-label', 'Trợ lý AI Phân tích Môi trường');
    panel.innerHTML = `
      <div id="ai-panel-header">
        <div class="ai-panel-icon">🌡️</div>
        <div id="ai-panel-title">
          <strong>AI Phân tích Môi trường</strong>
          <small>Hỏi về dữ liệu WebGIS TP.HCM</small>
        </div>
        <select id="ai-engine-select" title="Chọn chế độ xử lý">
          <option value="auto">⚡ Tự động (Nhanh & Ổn định)</option>
          <option value="expert">🚀 Chuyên gia Nội bộ (&lt;0.05s)</option>
          <option value="llm">☁️ Cloud AI (Gemini/Groq)</option>
        </select>
        <button id="ai-panel-reset" aria-label="Cuộc trò chuyện mới" title="Cuộc trò chuyện mới (xóa lịch sử)">↺</button>
        <button id="ai-panel-close" aria-label="Đóng">✕</button>
      </div>

      <div id="ai-context-bar" aria-live="polite"></div>

      <div id="ai-messages" role="log" aria-label="Lịch sử hội thoại">${WELCOME_HTML}</div>

      <!-- Hộp gợi ý câu hỏi (có nút ẩn / hiện rõ ràng) -->
      <div id="ai-quick-container" class="is-expanded">
        <div id="ai-quick-header" title="Nhấn vào đây để Ẩn hoặc Hiện gợi ý">
          <div class="ai-quick-header-title">
            <span class="icon">💡</span>
            <span>Gợi ý câu hỏi phân tích</span>
          </div>
          <button id="ai-toggle-prompts-btn" type="button" class="ai-toggle-btn" title="Ẩn/Hiện danh sách gợi ý">
            <span class="btn-text">Thu gọn</span>
            <span class="arrow">▴</span>
          </button>
        </div>
        <div id="ai-quick-prompts" aria-label="Câu hỏi gợi ý nhanh"></div>
      </div>

      <div id="ai-input-bar">
        <textarea id="ai-input" placeholder="Đặt câu hỏi về môi trường TP.HCM…"
                  rows="1" maxlength="2000" aria-label="Nhập câu hỏi"></textarea>
        <button id="ai-send" aria-label="Gửi">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor"
               stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
            <line x1="22" y1="2" x2="11" y2="13"/>
            <polygon points="22 2 15 22 11 13 2 9 22 2"/>
          </svg>
        </button>
      </div>`;
    document.body.appendChild(panel);
  }

  // ── Nhãn ngữ cảnh (đồng bộ với bộ lọc) ───────────────────────────────────
  function getFilterState() {
    // Đọc lại bộ lọc NGAY LÚC NÀY từ giao diện. Không dùng bản lưu cũ, vì app.js đổi quận (bấm bản đồ)
    // hay đổi tháng (nút phát) bằng code, không phát sự kiện change -> bản lưu có thể chậm tới 3 giây.
    if (typeof readStateFromDOM === 'function') readStateFromDOM();
    const S = window._aiAssistantState || {};
    return {
      indicator: S.ind || null,
      district: S.district !== undefined ? S.district : null,
      districtName: S._districtName || 'Toàn thành phố',
      month: S.month || null,
      view_mode: S.mode || 'history',
    };
  }

  function updateContextBar() {
    const bar = document.getElementById('ai-context-bar');
    if (!bar) return;
    const f = getFilterState();
    const tags = [
      f.indicator ? `<span class="ai-ctx-tag">Chỉ số: <span class="val">${f.indicator}</span></span>` : '',
      `<span class="ai-ctx-tag">Khu vực: <span class="val">${f.districtName}</span></span>`,
      f.month ? `<span class="ai-ctx-tag">Tháng: <span class="val">${f.month}</span></span>` : '',
      `<span class="ai-ctx-tag">Chế độ: <span class="val">${f.view_mode === 'history' ? 'Lịch sử' : 'Dự báo'}</span></span>`,
    ].filter(Boolean);
    bar.innerHTML = tags.join('');
  }

  // ── Render tin nhắn ────────────────────────────────────────────────────────
  function appendMsg(role, html, isHtml = false) {
    const feed = document.getElementById('ai-messages');
    if (!feed) return null;

    // Ẩn welcome card lần đầu
    const welcome = feed.querySelector('.ai-welcome');
    if (welcome) welcome.remove();

    const wrap = document.createElement('div');
    wrap.className = `ai-msg ${role}`;

    const avatar = document.createElement('div');
    avatar.className = 'ai-msg-avatar';
    avatar.textContent = role === 'user' ? '👤' : '🤖';

    const bubble = document.createElement('div');
    bubble.className = 'ai-msg-bubble';
    if (isHtml) {
      bubble.innerHTML = html;
    } else {
      bubble.textContent = html;
    }

    wrap.appendChild(avatar);
    wrap.appendChild(bubble);
    feed.appendChild(wrap);
    feed.scrollTop = feed.scrollHeight;
    return bubble;
  }

  function appendError(msg) {
    const feed = document.getElementById('ai-messages');
    if (!feed) return;
    const div = document.createElement('div');
    div.className = 'ai-error-bubble';
    div.textContent = '⚠️ ' + msg;
    feed.appendChild(div);
    feed.scrollTop = feed.scrollHeight;
  }

  function showTyping() {
    const feed = document.getElementById('ai-messages');
    if (!feed) return null;
    const wrap = document.createElement('div');
    wrap.className = 'ai-msg bot';
    wrap.id = 'ai-typing';
    const avatar = document.createElement('div');
    avatar.className = 'ai-msg-avatar';
    avatar.textContent = '🤖';
    const bubble = document.createElement('div');
    bubble.className = 'ai-msg-bubble';
    bubble.innerHTML = `<div class="ai-typing-dots"><span></span><span></span><span></span></div>`;
    wrap.appendChild(avatar);
    wrap.appendChild(bubble);
    feed.appendChild(wrap);
    feed.scrollTop = feed.scrollHeight;
    return wrap;
  }

  function removeTyping() {
    const el = document.getElementById('ai-typing');
    if (el) el.remove();
  }

  // ── Gửi câu hỏi ───────────────────────────────────────────────────────────
  let isLoading = false;
  let unreadCount = 0;
  let panelOpen = false;

  async function sendMessage(text) {
    text = (text || '').trim();
    if (!text || isLoading) return;

    const input = document.getElementById('ai-input');
    const sendBtn = document.getElementById('ai-send');
    if (input) input.value = '';
    if (sendBtn) sendBtn.disabled = true;
    isLoading = true;
    autoResizeInput();

    // Hiện tin nhắn người dùng
    appendMsg('user', text);

    // Hiện typing indicator
    showTyping();

    const f = getFilterState();
    const engineSel = document.getElementById('ai-engine-select');
    const payload = {
      message: text,
      current_indicator: f.indicator || '',
      current_district: f.district !== null ? f.district : 'all',
      current_month: f.month || '',
      view_mode: f.view_mode,
      engine: engineSel ? engineSel.value : 'auto',
      history: history.slice(),          // các lượt TRƯỚC câu hỏi này
    };
    const epoch = chatEpoch;

    try {
      const resp = await fetch('/api/ai-assistant/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': getCsrf() },
        body: JSON.stringify(payload),
      });

      if (epoch !== chatEpoch) return;   // người dùng đã bắt đầu cuộc trò chuyện mới
      removeTyping();

      let data;
      try { data = await resp.json(); } catch { data = {}; }

      if (!resp.ok) {
        appendError(data.error || `Lỗi server ${resp.status}`);
      } else if (data.answer) {
        const html = renderMd(data.answer);
        appendMsg('bot', html, true);
        rememberTurn(text, data.answer);   // chỉ lưu lượt trả lời thành công
        // Badge thông báo khi panel đóng
        if (!panelOpen) {
          unreadCount++;
          const badge = document.getElementById('ai-fab-badge');
          if (badge) {
            badge.textContent = unreadCount;
            badge.classList.add('visible');
          }
        }
      } else {
        appendError('Không nhận được phản hồi từ AI.');
      }
    } catch (err) {
      if (epoch !== chatEpoch) return;
      removeTyping();
      appendError('Lỗi kết nối: ' + err.message);
    } finally {
      if (epoch === chatEpoch) isLoading = false;
      if (sendBtn) sendBtn.disabled = false;
      if (input) input.focus();
    }
  }

  // ── CSRF token ─────────────────────────────────────────────────────────────
  function getCsrf() {
    const meta = document.querySelector('meta[name="csrfmiddlewaretoken"]');
    if (meta) return meta.content;
    const cookie = document.cookie.split(';').find(c => c.trim().startsWith('csrftoken='));
    return cookie ? cookie.split('=')[1].trim() : '';
  }

  // ── Auto-resize textarea ───────────────────────────────────────────────────
  function autoResizeInput() {
    const ta = document.getElementById('ai-input');
    if (!ta) return;
    ta.style.height = 'auto';
    ta.style.height = Math.min(ta.scrollHeight, 120) + 'px';
  }

  // ── Toggle panel ───────────────────────────────────────────────────────────
  function openPanel() {
    const panel = document.getElementById('ai-panel');
    const fab = document.getElementById('ai-fab');
    const backdrop = document.getElementById('ai-backdrop');
    if (panel) panel.classList.add('is-open');
    if (fab) fab.classList.add('is-open');
    if (backdrop) backdrop.classList.add('visible');
    panelOpen = true;
    unreadCount = 0;
    const badge = document.getElementById('ai-fab-badge');
    if (badge) badge.classList.remove('visible');
    updateContextBar();
    // Focus input
    setTimeout(() => {
      const input = document.getElementById('ai-input');
      if (input) input.focus();
    }, 350);
  }

  function closePanel() {
    const panel = document.getElementById('ai-panel');
    const fab = document.getElementById('ai-fab');
    const backdrop = document.getElementById('ai-backdrop');
    if (panel) panel.classList.remove('is-open');
    if (fab) fab.classList.remove('is-open');
    if (backdrop) backdrop.classList.remove('visible');
    panelOpen = false;
  }

  // ── Bind events ────────────────────────────────────────────────────────────
  function bindEvents() {
    const fab = document.getElementById('ai-fab');
    const closeBtn = document.getElementById('ai-panel-close');
    const sendBtn = document.getElementById('ai-send');
    const input = document.getElementById('ai-input');
    const backdrop = document.getElementById('ai-backdrop');
    const quickBar = document.getElementById('ai-quick-prompts');

    if (fab) fab.addEventListener('click', () => panelOpen ? closePanel() : openPanel());
    if (closeBtn) closeBtn.addEventListener('click', closePanel);
    const resetBtn = document.getElementById('ai-panel-reset');
    if (resetBtn) resetBtn.addEventListener('click', resetChat);
    if (backdrop) backdrop.addEventListener('click', closePanel);

    if (input) {
      input.addEventListener('input', autoResizeInput);
      input.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) {
          e.preventDefault();
          sendMessage(input.value);
        }
      });
    }

    if (sendBtn) {
      sendBtn.addEventListener('click', () => {
        const input = document.getElementById('ai-input');
        sendMessage(input ? input.value : '');
      });
    }

    // Quản lý Bật/Tắt Gợi ý câu hỏi
    const quickContainer = document.getElementById('ai-quick-container');
    const toggleBtn = document.getElementById('ai-toggle-prompts-btn');
    const quickHeader = document.getElementById('ai-quick-header');

    function setPromptsExpanded(expand) {
      if (!quickContainer) return;
      quickContainer.classList.toggle('is-expanded', expand);
      quickContainer.classList.toggle('is-collapsed', !expand);
      if (toggleBtn) {
        const textSpan = toggleBtn.querySelector('.btn-text');
        const arrowSpan = toggleBtn.querySelector('.arrow');
        if (textSpan) textSpan.textContent = expand ? 'Thu gọn' : 'Xem 4 gợi ý';
        if (arrowSpan) arrowSpan.textContent = expand ? '▴' : '▾';
        toggleBtn.setAttribute('aria-expanded', expand ? 'true' : 'false');
      }
    }

    if (toggleBtn) {
      toggleBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const isExp = quickContainer && quickContainer.classList.contains('is-expanded');
        setPromptsExpanded(!isExp);
      });
    }

    if (quickHeader) {
      quickHeader.addEventListener('click', () => {
        const isExp = quickContainer && quickContainer.classList.contains('is-expanded');
        setPromptsExpanded(!isExp);
      });
    }

    if (quickBar) {
      quickBar.innerHTML = QUICK_PROMPTS.map(q =>
        `<button class="ai-quick-btn" type="button">${q}</button>`
      ).join('');
      quickBar.querySelectorAll('.ai-quick-btn').forEach(btn => {
        btn.addEventListener('click', () => {
          const text = btn.textContent.replace('⚡ ', '');
          const input = document.getElementById('ai-input');
          if (input) {
            input.value = text;
            autoResizeInput();
          }
          // Tự động thu gọn cụm gợi ý ngay lập tức khi bấm câu hỏi
          setPromptsExpanded(false);
          sendMessage(text);
        });
      });
    }

    // Phím tắt: Ctrl/Cmd + Shift + A
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key === 'A') {
        e.preventDefault();
        panelOpen ? closePanel() : openPanel();
      }
    });

    // Escape đóng panel
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && panelOpen) closePanel();
    });
  }

  // ── Hook vào trạng thái toàn cục của app.js ────────────────────────────────
  // app.js dùng biến S (trong closure), ta tạo một proxy toàn cục để đọc.
  // Cách tiếp cận: sau khi app.js khởi tạo xong, patch các hàm selectDistrict và refresh
  // để cập nhật window._aiAssistantState.
  // Đọc bộ lọc hiện tại từ các ô điều khiển trên giao diện
  function readStateFromDOM() {
    const indEl = document.getElementById('sel-indicator');
    const distEl = document.getElementById('sel-district');
    const monthEl = document.getElementById('month-value');
    const modeEl = document.querySelector('input[name="mode"]:checked');

    const distVal = distEl ? distEl.value : 'all';
    const distId = distVal === 'all' ? NaN : parseInt(distVal, 10);
    const distName = distEl && distEl.selectedOptions[0]
      ? distEl.selectedOptions[0].textContent
      : 'Toàn thành phố';
    const monthTxt = monthEl ? monthEl.textContent.trim() : '';

    window._aiAssistantState = {
      ind: indEl && indEl.value ? indEl.value : null,
      district: Number.isNaN(distId) ? null : distId,      // 0 vẫn là mã hợp lệ, không dùng "|| null"
      _districtName: distName,
      month: /^\d{4}-\d{2}$/.test(monthTxt) ? monthTxt : null,
      mode: modeEl ? modeEl.value : 'history',
    };
  }

  function hookAppState() {
    const readFromDOM = readStateFromDOM;

    // Lắng nghe thay đổi từ sidebar controls
    function attachListeners() {
      const controls = [
        '#sel-indicator', '#sel-district', '#rng-month',
        'input[name="mode"]',
      ];
      controls.forEach(sel => {
        document.querySelectorAll(sel).forEach(el => {
          el.addEventListener('change', () => {
            readFromDOM();
            if (panelOpen) updateContextBar();
          });
          el.addEventListener('input', () => {
            readFromDOM();
            if (panelOpen) updateContextBar();
          });
        });
      });
    }

    // Đọc lần đầu sau khi DOM ổn định
    setTimeout(() => {
      readFromDOM();
      attachListeners();
    }, 1200);

    // Cập nhật định kỳ nhẹ
    setInterval(() => {
      readFromDOM();
      if (panelOpen) updateContextBar();
    }, 3000);
  }

  // ── Khởi tạo ──────────────────────────────────────────────────────────────
  function init() {
    buildWidget();
    bindEvents();
    hookAppState();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();

