/* WorkTrae WebUI — vanilla JS single page app. */
(function () {
  'use strict';

  // ──────────────────────────── 基础工具 ────────────────────────────
  var ICONS = window.WT_ICONS || {};

  function ic(name, size, cls) {
    var body = ICONS[name] || ICONS['circle-dot'] || '';
    return '<svg class="icon ' + (cls || '') + '" width="' + (size || 18) + '" height="' + (size || 18) +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  function pad(n) { return String(n).padStart(2, '0'); }

  function parseDate(value) {
    if (!value) return null;
    var d = new Date(value);
    return isNaN(d.getTime()) ? null : d;
  }
  function fmtFull(value) {
    var d = parseDate(value);
    if (!d) return value ? String(value) : '—';
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) +
      ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function fmtTime(value) {
    var d = parseDate(value);
    if (!d) return '—';
    return pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }
  function fmtClock(value) {
    var d = parseDate(value);
    if (!d) return '—';
    return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
  }
  function fmtNum(value) {
    var n = Number(value);
    if (!isFinite(n)) return String(value == null ? '' : value);
    return n.toLocaleString('zh-CN', { maximumFractionDigits: 2 });
  }
  function initials(name) {
    var text = String(name || '?').trim();
    if (!text) return '?';
    if (/^[\u4e00-\u9fa5]/.test(text)) return text.slice(0, 1);
    var parts = text.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return text.slice(0, 2).toUpperCase();
  }
  function maskUid(uid) {
    var s = String(uid || '');
    if (s.length <= 10) return s;
    return s.slice(0, 4) + '…' + s.slice(-4);
  }
  function roleLabel(role) {
    return { admin: '管理员', operator: '操作员', viewer: '只读' }[role] || '只读';
  }
  function rolePill(role) {
    var cls = { admin: 'accent', operator: 'purple', viewer: '' }[role] || '';
    return '<span class="pill ' + cls + '">' + esc(roleLabel(role)) + '</span>';
  }

  // ──────────────────────────── 全局状态 ────────────────────────────
  var state = {
    user: null,
    perms: [],
    csrf: '',
    page: 'dashboard',
    vendor: 'trae',
    theme: localStorage.getItem('wt-theme') || 'light',
    accent: localStorage.getItem('wt-accent') || 'blue',
    accentCustom: localStorage.getItem('wt-accent-custom') || '',
    brightness: Number(localStorage.getItem('wt-brightness') || 100),
    status: null,
    settings: null,
    logs: null,
    users: null,
    security: null,
    preview: null,
    logLines: 100,
    logAuto: true,
    checkinPending: null,
    pollTimer: null,
  };

  var NAV_ITEMS = [
    { key: 'dashboard', label: '概览', icon: 'layout-dashboard', perm: 'view', title: '概览', subtitle: '今日签到进度与运行状态' },
    { key: 'accounts', label: '账号', icon: 'users', perm: 'view', title: '账号', subtitle: 'Trae 与 WorkBuddy 账号与余额' },
    { key: 'logs', label: '运行日志', icon: 'scroll-text', perm: 'view', title: '运行日志', subtitle: '实时查看今天的运行输出' },
    { section: '安全与管理' },
    { key: 'security', label: '安全中心', icon: 'shield', perm: 'security', title: '安全中心', subtitle: '登录风控、封禁管理与操作审计' },
    { key: 'users', label: '用户管理', icon: 'user-cog', perm: 'users', title: '用户管理', subtitle: '添加用户并分配角色权限' },
    { key: 'settings', label: '系统设置', icon: 'settings', perm: 'schedule', title: '系统设置', subtitle: '外观、开机自启动、定时签到、接口与 WebUI' },
    { section: '账户' },
    { key: 'profile', label: '个人中心', icon: 'user-round', perm: 'view', title: '个人中心', subtitle: '个人资料与登录密码' },
  ];

  function hasPerm(perm) { return state.perms.indexOf(perm) !== -1; }
  function canSee(page) {
    for (var i = 0; i < NAV_ITEMS.length; i++) {
      var item = NAV_ITEMS[i];
      if (item.key === page) return hasPerm(item.perm);
    }
    return false;
  }

  // ──────────────────────────── API ────────────────────────────
  function ApiError(message, status, code, data) {
    this.message = message || '请求失败';
    this.status = status || 0;
    this.code = code || '';
    this.data = data || null;
  }
  ApiError.prototype = Object.create(Error.prototype);

  async function api(path, options) {
    options = options || {};
    var method = options.method || 'GET';
    var headers = { 'Accept': 'application/json' };
    var body;
    if (method !== 'GET') {
      headers['Content-Type'] = 'application/json';
      if (state.csrf) headers['X-CSRF-Token'] = state.csrf;
      body = JSON.stringify(options.body || {});
    }
    var resp;
    try {
      resp = await fetch(path, { method: method, headers: headers, body: body, credentials: 'same-origin' });
    } catch (e) {
      throw new ApiError('无法连接服务器，请检查服务是否在运行', 0, 'network');
    }
    var data = {};
    try { data = await resp.json(); } catch (e) { data = {}; }
    if (resp.status === 401 && path !== '/api/login' && path !== '/api/setup') {
      handleSessionExpired();
      throw new ApiError(data.message || '登录已失效，请重新登录', 401, 'unauthorized', data);
    }
    if (!resp.ok) {
      throw new ApiError(data.message || data.error || ('请求失败（HTTP ' + resp.status + '）'),
        resp.status, data.error || '', data);
    }
    return data;
  }

  // ──────────────────────────── 外观 / 主题 ────────────────────────────
  var mediaDark = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  var THEME_LABELS = { auto: '跟随系统', light: '浅色', dark: '深色' };
  var ACCENT_PRESETS = [
    { key: 'blue', name: '海蓝', light: '#2563eb', dark: '#60a5fa' },
    { key: 'violet', name: '星紫', light: '#7c3aed', dark: '#a78bfa' },
    { key: 'emerald', name: '松绿', light: '#059669', dark: '#34d399' },
    { key: 'amber', name: '琥珀', light: '#d97706', dark: '#fbbf24' },
    { key: 'rose', name: '玫红', light: '#e11d48', dark: '#fb7185' },
    { key: 'cyan', name: '青蓝', light: '#0891b2', dark: '#22d3ee' },
    { key: 'slate', name: '石墨', light: '#475569', dark: '#94a3b8' },
  ];
  var THEME_BASE = {
    light: { bg: '#f3f5fa', card: '#ffffff', subtle: '#f8fafd', input: '#ffffff', log: '#f6f8fc' },
    dark: { bg: '#0b1020', card: '#151c2e', subtle: '#0f1626', input: '#1c263c', log: '#0d1424' },
  };

  function clamp(n, lo, hi) { return Math.min(hi, Math.max(lo, n)); }
  function hexToRgb(hex) {
    var h = String(hex || '').replace('#', '').trim();
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return null;
    return { r: parseInt(h.slice(0, 2), 16), g: parseInt(h.slice(2, 4), 16), b: parseInt(h.slice(4, 6), 16) };
  }
  function rgbToHex(rgb) {
    function p(n) { var v = Math.round(clamp(n, 0, 255)).toString(16); return v.length < 2 ? '0' + v : v; }
    return '#' + p(rgb.r) + p(rgb.g) + p(rgb.b);
  }
  function mixHex(a, b, t) {
    var ca = hexToRgb(a), cb = hexToRgb(b);
    if (!ca || !cb) return a || b;
    return rgbToHex({
      r: ca.r + (cb.r - ca.r) * t,
      g: ca.g + (cb.g - ca.g) * t,
      b: ca.b + (cb.b - ca.b) * t,
    });
  }
  function shadeHex(hex, amount) {
    return amount >= 0 ? mixHex(hex, '#ffffff', amount) : mixHex(hex, '#000000', -amount);
  }
  function rgba(hex, alpha) {
    var c = hexToRgb(hex);
    if (!c) return 'rgba(37, 99, 235, ' + alpha + ')';
    return 'rgba(' + c.r + ', ' + c.g + ', ' + c.b + ', ' + alpha + ')';
  }

  function resolveTheme() {
    if (state.theme === 'light' || state.theme === 'dark') return state.theme;
    return mediaDark && mediaDark.matches ? 'dark' : 'light';
  }
  function accentSpec(mode) {
    if (state.accent === 'custom' && state.accentCustom && hexToRgb(state.accentCustom)) {
      var custom = state.accentCustom;
      return {
        base: custom,
        hover: mode === 'dark' ? shadeHex(custom, 0.16) : shadeHex(custom, -0.12),
        soft: rgba(custom, mode === 'dark' ? 0.2 : 0.12),
        ring: rgba(custom, mode === 'dark' ? 0.34 : 0.24),
        second: mixHex(custom, mode === 'dark' ? '#c4b5fd' : '#8b5cf6', 0.3),
      };
    }
    var preset = ACCENT_PRESETS.filter(function (p) { return p.key === state.accent; })[0] || ACCENT_PRESETS[0];
    var base = mode === 'dark' ? preset.dark : preset.light;
    return {
      base: base,
      hover: mode === 'dark' ? shadeHex(base, 0.14) : shadeHex(base, -0.12),
      soft: rgba(base, mode === 'dark' ? 0.2 : 0.12),
      ring: rgba(base, mode === 'dark' ? 0.34 : 0.24),
      second: mixHex(base, mode === 'dark' ? '#c4b5fd' : '#8b5cf6', 0.3),
    };
  }

  function applyTheme() {
    var mode = resolveTheme();
    var root = document.documentElement;
    root.setAttribute('data-theme', mode);
    var accent = accentSpec(mode);
    root.style.setProperty('--accent', accent.base);
    root.style.setProperty('--accent-hover', accent.hover);
    root.style.setProperty('--accent-soft', accent.soft);
    root.style.setProperty('--accent-ring', accent.ring);
    root.style.setProperty('--accent-2', accent.second);

    var brightness = clamp(Number(state.brightness) || 100, 80, 120);
    var delta = (brightness - 100) / 100;
    var base = THEME_BASE[mode];
    var bg = shadeHex(base.bg, delta);
    var card = shadeHex(base.card, delta * (mode === 'light' ? 0.65 : 0.55));
    var subtle = shadeHex(base.subtle, delta * 0.75);
    var input = shadeHex(base.input, delta * 0.6);
    var log = shadeHex(base.log, delta * 0.8);
    root.style.setProperty('--bg', bg);
    root.style.setProperty('--card', card);
    root.style.setProperty('--card-subtle', subtle);
    root.style.setProperty('--input-bg', input);
    root.style.setProperty('--log-bg', log);
    root.style.setProperty('--topbar-bg', rgba(bg, mode === 'dark' ? 0.8 : 0.82));
    root.style.setProperty('--sidebar-bg', rgba(mode === 'dark' ? card : '#ffffff', mode === 'dark' ? 0.78 : 0.82));
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', bg);
  }

  function saveAppearance() {
    try {
      localStorage.setItem('wt-theme', state.theme);
      localStorage.setItem('wt-accent', state.accent);
      localStorage.setItem('wt-accent-custom', state.accentCustom || '');
      localStorage.setItem('wt-brightness', String(state.brightness));
    } catch (e) {}
  }

  function syncAppearanceControls(root) {
    var scope = root || document;
    $$('[data-theme-value]', scope).forEach(function (btn) {
      btn.classList.toggle('active', btn.dataset.themeValue === state.theme);
    });
    $$('[data-accent]', scope).forEach(function (btn) {
      btn.classList.toggle('active', btn.dataset.accent === state.accent);
    });
    var customLabel = $('.swatch-custom', scope);
    if (customLabel) customLabel.classList.toggle('active', state.accent === 'custom');
    var custom = $('#ap-custom-color', scope);
    if (custom) custom.value = state.accentCustom || '#2563eb';
    var range = $('#ap-brightness', scope);
    if (range) range.value = String(clamp(Number(state.brightness) || 100, 80, 120));
    var val = $('#ap-brightness-val', scope);
    if (val) val.textContent = clamp(Number(state.brightness) || 100, 80, 120) + '%';
    var btn = $('#appearance-btn');
    if (btn) btn.innerHTML = ic('sparkles', 15) + ' 外观 · ' + THEME_LABELS[state.theme];
  }

  function setThemeValue(value) {
    state.theme = value;
    saveAppearance();
    applyTheme();
    renderSidebar();
    syncAppearanceControls(document);
  }
  function setAccentValue(key, custom) {
    state.accent = key;
    if (key === 'custom' && custom) state.accentCustom = custom;
    saveAppearance();
    applyTheme();
    syncAppearanceControls(document);
  }
  function setBrightnessValue(value) {
    state.brightness = clamp(Number(value) || 100, 80, 120);
    saveAppearance();
    applyTheme();
    syncAppearanceControls(document);
  }
  function resetAppearance() {
    state.theme = 'light';
    state.accent = 'blue';
    state.accentCustom = '';
    state.brightness = 100;
    saveAppearance();
    applyTheme();
    renderSidebar();
    syncAppearanceControls(document);
    toast('已恢复默认外观', 'success', 1800);
  }

  function bindAppearanceControls(root) {
    $$('[data-theme-value]', root).forEach(function (btn) {
      btn.addEventListener('click', function () {
        setThemeValue(btn.dataset.themeValue);
        toast('主题已切换为「' + THEME_LABELS[state.theme] + '」', 'info', 1600);
      });
    });
    $$('[data-accent]', root).forEach(function (btn) {
      btn.addEventListener('click', function () { setAccentValue(btn.dataset.accent); });
    });
    var custom = $('#ap-custom-color', root);
    if (custom) custom.addEventListener('input', function () { setAccentValue('custom', custom.value); });
    var range = $('#ap-brightness', root);
    if (range) range.addEventListener('input', function () { setBrightnessValue(range.value); });
    var reset = $('#ap-reset', root);
    if (reset) reset.addEventListener('click', resetAppearance);
  }

  function appearanceControlsHtml() {
    var swatches = ACCENT_PRESETS.map(function (p) {
      return '<button type="button" class="swatch' + (state.accent === p.key ? ' active' : '') +
        '" data-accent="' + p.key + '" title="' + p.name + '"><i style="background:' + p.light + '"></i><span>' + p.name + '</span></button>';
    }).join('');
    var themeBtns = ['light', 'dark', 'auto'].map(function (key) {
      var icon = key === 'light' ? 'sun' : (key === 'dark' ? 'moon' : 'monitor');
      return '<button type="button" class="' + (state.theme === key ? 'active' : '') +
        '" data-theme-value="' + key + '">' + ic(icon, 14) + ' ' + THEME_LABELS[key] + '</button>';
    }).join('');
    var bright = clamp(Number(state.brightness) || 100, 80, 120);
    return '<div class="appearance-panel">' +
      '<div class="appearance-block"><div class="appearance-label">主题模式</div>' +
      '<div class="segmented appearance-seg">' + themeBtns + '</div>' +
      '<div class="appearance-hint">浅色 / 深色可手动切换，也可跟随系统自动变化。</div></div>' +
      '<div class="appearance-block"><div class="appearance-label">强调色（主题色）</div>' +
      '<div class="swatch-row">' + swatches +
      '<label class="swatch swatch-custom' + (state.accent === 'custom' ? ' active' : '') + '">' +
      '<input type="color" id="ap-custom-color" value="' + esc(state.accentCustom || '#2563eb') + '">' +
      '<span>自定义</span></label></div></div>' +
      '<div class="appearance-block"><div class="appearance-label">界面亮度 <span class="faint" id="ap-brightness-val">' +
      bright + '%</span></div>' +
      '<input class="range" id="ap-brightness" type="range" min="80" max="120" step="5" value="' + bright + '">' +
      '<div class="appearance-hint">背景或卡片太亮 / 太暗时，用这里二次微调亮度（80%～120%）。</div></div>' +
      '<div class="appearance-actions"><button type="button" class="btn secondary sm" id="ap-reset">' +
      ic('rotate-ccw', 14) + ' 恢复默认外观</button></div>' +
      '</div>';
  }

  function openAppearanceModal() {
    openModal({
      title: '外观设置',
      desc: '主题、强调色与亮度都保存在当前浏览器，刷新后依然生效。',
      narrow: true,
      body: appearanceControlsHtml(),
      footer: '<button type="button" class="btn primary" id="ap-close">完成</button>',
      onMount: function (root) {
        bindAppearanceControls(root);
        var closeBtn = $('#ap-close', root);
        if (closeBtn) closeBtn.addEventListener('click', closeModal);
      },
    });
  }

  if (mediaDark && mediaDark.addEventListener) {
    mediaDark.addEventListener('change', function () { if (state.theme === 'auto') applyTheme(); });
  }

  // ──────────────────────────── Toast / Modal ────────────────────────────
  function toast(message, type, duration) {
    type = type || 'success';
    var root = $('#toast-root');
    if (!root) return;
    while (root.children.length >= 4) root.removeChild(root.firstChild);
    var iconName = { success: 'circle-check', error: 'circle-x', warning: 'triangle-alert', info: 'info' }[type] || 'info';
    var el = document.createElement('div');
    el.className = 'toast ' + type;
    el.innerHTML = ic(iconName, 17) + '<div class="grow">' + esc(message) + '</div>';
    root.appendChild(el);
    setTimeout(function () {
      el.classList.add('leaving');
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 220);
    }, duration || 3600);
  }

  var activeModal = null;

  function modalKeyHandler(ev) {
    if (ev.key === 'Escape') closeModal();
  }
  function closeModal() {
    if (!activeModal) return;
    var ctx = activeModal;
    activeModal = null;
    document.removeEventListener('keydown', modalKeyHandler);
    var root = $('#modal-root');
    if (root) root.innerHTML = '';
    if (ctx.onClose) { try { ctx.onClose(); } catch (e) {} }
  }
  function openModal(opts) {
    closeModal();
    var root = $('#modal-root');
    root.innerHTML = '<div class="modal-backdrop" data-modal-backdrop>' +
      '<div class="modal ' + (opts.narrow ? 'narrow' : '') + '" role="dialog" aria-modal="true">' +
      '<div class="modal-head"><div class="modal-title">' + esc(opts.title) + '</div>' +
      (opts.desc ? '<div class="modal-desc">' + esc(opts.desc) + '</div>' : '') + '</div>' +
      '<div class="modal-body">' + (opts.body || '') + '</div>' +
      '<div class="modal-foot">' + (opts.footer || '') + '</div>' +
      '</div></div>';
    activeModal = { onClose: opts.onClose || null };
    document.addEventListener('keydown', modalKeyHandler);
    var backdrop = $('[data-modal-backdrop]', root);
    backdrop.addEventListener('mousedown', function (ev) {
      if (ev.target === backdrop) closeModal();
    });
    if (opts.onMount) opts.onMount(root);
    var first = root.querySelector('input:not([type="hidden"]):not(:disabled), select, textarea');
    if (first) setTimeout(function () { try { first.focus(); } catch (e) {} }, 50);
    return root;
  }

  function confirmModal(opts) {
    return new Promise(function (resolve) {
      var done = false;
      function finish(val) {
        if (done) return;
        done = true;
        closeModal();
        resolve(val);
      }
      openModal({
        title: opts.title,
        narrow: true,
        body: '<div class="modal-msg">' + (opts.message || '') + '</div>',
        footer: '<button type="button" class="btn secondary" id="modal-cancel">' + esc(opts.cancelText || '取消') + '</button>' +
          '<button type="button" class="btn ' + (opts.danger ? 'danger' : 'primary') + '" id="modal-ok">' +
          esc(opts.confirmText || '确认') + '</button>',
        onClose: function () { if (!done) { done = true; resolve(false); } },
        onMount: function (r) {
          $('#modal-cancel', r).addEventListener('click', function () { finish(false); });
          $('#modal-ok', r).addEventListener('click', function () { finish(true); });
        },
      });
    });
  }

  function setLoading(btn, loading, text) {
    if (!btn) return;
    if (loading) {
      if (!btn.dataset.original) btn.dataset.original = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = '<span class="spinner"></span> ' + esc(text || '请稍候…');
    } else {
      btn.disabled = false;
      if (btn.dataset.original) btn.innerHTML = btn.dataset.original;
    }
  }

  function showFormError(el, message) {
    if (!el) return;
    el.hidden = !message;
    el.innerHTML = message ? ic('circle-alert', 15) + '<span>' + esc(message) + '</span>' : '';
  }

  // ──────────────────────────── 轮询 ────────────────────────────
  function stopPolling() {
    if (state.pollTimer) { clearInterval(state.pollTimer); state.pollTimer = null; }
  }
  function startPolling(fn, ms) {
    stopPolling();
    state.pollTimer = setInterval(function () { if (!document.hidden) fn(); }, ms);
  }

  // ──────────────────────────── 认证界面 ────────────────────────────
  function renderLogin() {
    var view = $('#auth-view');
    view.innerHTML = '<div class="auth-card">' +
      '<div class="auth-brand"><div class="brand-mark">' + ic('check', 20) + '</div>' +
      '<div><div class="auth-brand-name">WorkTrae</div><div class="auth-brand-sub">自动签到管理面板</div></div></div>' +
      '<h2 class="auth-title">登录</h2>' +
      '<p class="auth-sub">使用管理员分配的账号登录 WebUI。</p>' +
      '<form class="auth-form" id="login-form" novalidate>' +
      '<div class="field"><label for="login-username">用户名</label>' +
      '<input class="input" id="login-username" autocomplete="username" placeholder="请输入用户名" maxlength="32"></div>' +
      '<div class="field"><label for="login-password">密码</label><div class="input-wrap">' +
      '<input class="input" id="login-password" type="password" autocomplete="current-password" placeholder="请输入密码" maxlength="128">' +
      '<button type="button" class="input-eye" data-eye="login-password" aria-label="显示密码">' + ic('eye', 17) + '</button>' +
      '</div></div>' +
      '<div class="form-error" id="login-error" hidden></div>' +
      '<button class="btn primary block" type="submit" id="login-submit">登录</button>' +
      '</form>' +
      '<div class="auth-foot">' + ic('shield-check', 14) + '<span>仅限授权用户访问 · 登录失败过多将封禁 IP</span></div>' +
      '</div>';

    $('#login-form').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#login-error');
      showFormError(errEl, '');
      var username = $('#login-username').value.trim();
      var password = $('#login-password').value;
      if (!username || !password) { showFormError(errEl, '请输入用户名和密码'); return; }
      var btn = $('#login-submit');
      setLoading(btn, true, '登录中…');
      try {
        var res = await api('/api/login', { method: 'POST', body: { username: username, password: password } });
        enterApp(res);
      } catch (e) {
        showFormError(errEl, e.message || '登录失败');
        setLoading(btn, false);
      }
    });
  }

  function renderSetup() {
    var view = $('#auth-view');
    view.innerHTML = '<div class="auth-card">' +
      '<div class="auth-brand"><div class="brand-mark">' + ic('check', 20) + '</div>' +
      '<div><div class="auth-brand-name">WorkTrae</div><div class="auth-brand-sub">自动签到管理面板</div></div></div>' +
      '<h2 class="auth-title">初始化管理员</h2>' +
      '<p class="auth-sub">首次使用请创建管理员账号。一次性初始化码显示在桌面面板「WebUI」页签里（重启面板会重新生成）。</p>' +
      '<form class="auth-form" id="setup-form" novalidate>' +
      '<div class="field"><label for="setup-code">一次性初始化码</label>' +
      '<input class="input mono" id="setup-code" maxlength="32" autocomplete="off" placeholder="桌面面板 WebUI 页签中的 10 位字母数字"></div>' +
      '<div class="field"><label for="setup-username">管理员用户名</label>' +
      '<input class="input" id="setup-username" autocomplete="username" maxlength="32" placeholder="3~32 位字母、数字、下划线"></div>' +
      '<div class="field"><label for="setup-display">显示名（可选）</label>' +
      '<input class="input" id="setup-display" maxlength="32" placeholder="默认与用户名相同"></div>' +
      '<div class="field"><label for="setup-password">登录密码（8~128 位任意字符）</label><div class="input-wrap">' +
      '<input class="input" id="setup-password" type="password" autocomplete="new-password" maxlength="128" placeholder="至少 8 位，可用长密码">' +
      '<button type="button" class="input-eye" data-eye="setup-password" aria-label="显示密码">' + ic('eye', 17) + '</button>' +
      '</div></div>' +
      '<div class="field"><label for="setup-password2">确认密码</label>' +
      '<input class="input" id="setup-password2" type="password" autocomplete="new-password" maxlength="128" placeholder="再输入一次"></div>' +
      '<div class="form-error" id="setup-error" hidden></div>' +
      '<button class="btn primary block" type="submit" id="setup-submit">创建管理员并进入</button>' +
      '</form>' +
      '<div class="auth-foot">' + ic('key-round', 14) + '<span>初始化码只在桌面面板「WebUI」页签显示，不写入日志</span></div>' +
      '</div>';

    $('#setup-form').addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#setup-error');
      showFormError(errEl, '');
      var code = $('#setup-code').value.trim();
      var username = $('#setup-username').value.trim();
      var displayName = $('#setup-display').value.trim();
      var password = $('#setup-password').value;
      var password2 = $('#setup-password2').value;
      if (code.length < 6 || code.length > 32) { showFormError(errEl, '请输入桌面面板 WebUI 页签里的一次性初始化码'); return; }
      if (!username) { showFormError(errEl, '请输入管理员用户名'); return; }
      if (password.length < 8) { showFormError(errEl, '密码至少 8 位（支持最多 128 位）'); return; }
      if (password !== password2) { showFormError(errEl, '两次输入的密码不一致'); return; }
      var btn = $('#setup-submit');
      setLoading(btn, true, '创建中…');
      try {
        var res = await api('/api/setup', {
          method: 'POST',
          body: { code: code, username: username, displayName: displayName, password: password },
        });
        enterApp(res);
      } catch (e) {
        showFormError(errEl, e.message || '初始化失败');
        setLoading(btn, false);
      }
    });
  }

  function resetToAuth(mode) {
    stopPolling();
    closeModal();
    state.user = null;
    state.perms = [];
    state.csrf = '';
    state.status = null;
    state.settings = null;
    state.logs = null;
    state.users = null;
    state.security = null;
    state.preview = null;
    var appView = $('#app-view');
    var authView = $('#auth-view');
    appView.hidden = true;
    authView.hidden = false;
    if (mode === 'setup') renderSetup(); else renderLogin();
  }

  function handleSessionExpired() {
    if (!state.user) return;
    toast('登录已失效，请重新登录', 'warning');
    resetToAuth('login');
  }

  function enterApp(sess) {
    state.user = sess.user;
    state.perms = sess.permissions || [];
    state.csrf = sess.csrf || '';
    var authView = $('#auth-view');
    authView.hidden = true;
    authView.innerHTML = '';
    $('#app-view').hidden = false;
    var hashPage = (location.hash || '').replace(/^#\/?/, '');
    var initial = canSee(hashPage) ? hashPage : 'dashboard';
    state.page = initial;
    renderSidebar();
    navigate(initial);
    toast('欢迎回来，' + (state.user.displayName || state.user.username), 'info', 2400);
  }

  async function logout() {
    try { await api('/api/logout', { method: 'POST' }); } catch (e) {}
    try { history.replaceState(null, '', '/'); } catch (e) {}
    resetToAuth('login');
    toast('已退出登录', 'info', 2000);
  }

  // ──────────────────────────── 外壳 ────────────────────────────
  function renderSidebar() {
    var sidebar = $('#sidebar');
    if (!sidebar) return;
    var items = NAV_ITEMS.filter(function (item) { return item.section || hasPerm(item.perm); });
    var themeLabel = THEME_LABELS[state.theme] || '浅色';
    var html = '<div class="sidebar-brand"><div class="brand-mark">' + ic('check', 18) + '</div>' +
      '<div><div class="sidebar-brand-name">WorkTrae</div>' +
      '<div class="sidebar-brand-sub">自动签到管理面板</div></div></div>' +
      '<nav class="nav">';
    items.forEach(function (item) {
      if (item.section) {
        html += '<div class="nav-section">' + esc(item.section) + '</div>';
      } else {
        html += '<button type="button" class="nav-item ' + (state.page === item.key ? 'active' : '') +
          '" data-nav="' + item.key + '">' + ic(item.icon, 17) + '<span>' + esc(item.label) + '</span></button>';
      }
    });
    html += '</nav><div class="sidebar-foot">' +
      '<div class="side-foot-row">' +
      '<button type="button" class="btn ghost sm" data-action="theme" title="外观设置">' + ic('sparkles', 15) +
      ' 外观 · ' + themeLabel + '</button>' +
      '<button type="button" class="icon-btn" data-action="logout" title="退出登录" aria-label="退出登录">' +
      ic('log-out', 17) + '</button></div>' +
      '<button type="button" class="side-user" data-nav="profile">' +
      '<span class="avatar">' + esc(initials(state.user.displayName || state.user.username)) + '</span>' +
      '<span class="grow"><span class="side-user-name truncate" style="display:block">' +
      esc(state.user.displayName || state.user.username) + '</span>' +
      '<span class="side-user-role">' + esc(state.user.roleLabel) + ' · @' + esc(state.user.username) + '</span></span>' +
      '</button></div>';
    sidebar.innerHTML = html;
    $$('[data-nav]', sidebar).forEach(function (el) {
      el.addEventListener('click', function () { navigate(el.dataset.nav); });
    });
    var themeBtn = $('[data-action="theme"]', sidebar);
    if (themeBtn) themeBtn.addEventListener('click', openAppearanceModal);
    var logoutBtn = $('[data-action="logout"]', sidebar);
    if (logoutBtn) logoutBtn.addEventListener('click', logout);
  }

  function openSidebar() {
    $('#sidebar').classList.add('open');
    $('#sidebar-backdrop').classList.add('show');
  }
  function closeSidebar() {
    $('#sidebar').classList.remove('open');
    $('#sidebar-backdrop').classList.remove('show');
  }

  function navigate(page) {
    if (!canSee(page)) page = 'dashboard';
    state.page = page;
    if (location.hash !== '#/' + page) {
      try { history.replaceState(null, '', '#/' + page); } catch (e) { location.hash = '#/' + page; }
    }
    closeSidebar();
    renderSidebar();
    renderPage();
  }

  function renderPage() {
    stopPolling();
    var meta = NAV_ITEMS.filter(function (i) { return i.key === state.page; })[0] || NAV_ITEMS[0];
    $('#page-title').textContent = meta.title;
    $('#page-subtitle').textContent = meta.subtitle || '';
    $('#topbar-actions').innerHTML = '';
    var content = $('#page-content');
    content.innerHTML = '<div class="empty"><div class="spinner lg"></div></div>';
    var loaders = {
      dashboard: loadDashboard,
      accounts: loadAccounts,
      logs: loadLogs,
      security: loadSecurity,
      users: loadUsers,
      settings: loadSettings,
      profile: loadProfile,
    };
    (loaders[state.page] || loadDashboard)();
  }

  function renderLoadError(err) {
    var content = $('#page-content');
    content.innerHTML = '<div class="card"><div class="empty">' +
      '<div class="empty-icon">' + ic('circle-alert', 20) + '</div>' +
      '<div class="empty-title">加载失败</div>' +
      '<div class="empty-desc">' + esc(err && err.message ? err.message : '请稍后重试') + '</div>' +
      '<button type="button" class="btn secondary sm mt-8" id="retry-load">' + ic('refresh-cw', 14) + ' 重试</button>' +
      '</div></div>';
    var btn = $('#retry-load');
    if (btn) btn.addEventListener('click', renderPage);
  }

  // ──────────────────────────── 通用片段 ────────────────────────────
  function statePillClass(st) {
    return { done: 'success', pending: 'warning', cooldown: 'warning', off: '' }[st] || '';
  }

  function logLineClass(line) {
    if (/❌|失败|异常|\[X\]|错误|鉴权失败/.test(line)) return 'err';
    if (/⚠️|待重试|冷却|警告|读取失败/.test(line)) return 'warn';
    if (/✅|🎉|成功|\[OK\]/.test(line)) return 'ok';
    return '';
  }

  function accountListHtml(accounts, vendor, opts) {
    opts = opts || {};
    if (!accounts || !accounts.length) {
      return '<div class="empty"><div class="empty-icon">' + ic('users', 20) + '</div>' +
        '<div class="empty-title">还没有 ' + (vendor === 'workbuddy' ? 'WorkBuddy' : 'Trae') + ' 账号</div>' +
        '<div class="empty-desc">请在桌面面板的账号列表里读取本机账号或手动添加。</div></div>';
    }
    return '<div class="account-list">' + accounts.map(function (acc) {
      var region = acc.regionLabel
        ? '<span class="pill ' + (acc.region === 'global' ? 'accent' : '') + '">' + esc(acc.regionLabel) + '</span>'
        : '';
      var credits = '';
      if (acc.credits !== null && acc.credits !== undefined && acc.credits !== '') {
        credits = '<div class="account-credits"><span>积分</span>' + esc(fmtNum(acc.credits)) + '</div>';
      }
      var meta = [];
      if (acc.uid) {
        meta.push('<span class="mono">' + esc(opts.fullUid ? acc.uid : maskUid(acc.uid)) + '</span>');
      }
      if (acc.cooldownMin) meta.push('<span>冷却中 · 约 ' + esc(acc.cooldownMin) + ' 分钟</span>');
      return '<div class="account-row">' +
        '<span class="state-dot ' + esc(acc.state || 'off') + '"></span>' +
        '<div class="grow"><div class="account-name">' + esc(acc.name || '未命名') + ' ' + region + '</div>' +
        (meta.length ? '<div class="account-meta">' + meta.join('') + '</div>' : '') + '</div>' +
        '<span class="pill ' + statePillClass(acc.state) + '">' + esc(acc.stateText || '') + '</span>' +
        credits + '</div>';
    }).join('') + '</div>';
  }

  function vendorSegHtml() {
    return '<div class="segmented" id="vendor-seg">' +
      '<button type="button" data-vendor="trae" class="' + (state.vendor === 'trae' ? 'active' : '') + '">Trae</button>' +
      '<button type="button" data-vendor="workbuddy" class="' + (state.vendor === 'workbuddy' ? 'active' : '') + '">WorkBuddy</button>' +
      '</div>';
  }

  function bindVendorSeg(rerender) {
    $$('#vendor-seg button').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.vendor = btn.dataset.vendor;
        rerender();
      });
    });
  }

  function vendorInfo(vendor) {
    var s = state.status || {};
    var info = (s.vendors || {})[vendor];
    if (info) return info;
    return { accounts: s.accounts || [], progress: s.progress || {}, lastRun: s.lastRun || null };
  }

  // ──────────────────────────── 概览 ────────────────────────────
  async function loadDashboard() {
    try {
      var results = await Promise.all([
        api('/api/status'),
        api('/api/logs?limit=8').catch(function () { return { lines: [] }; }),
      ]);
      state.status = results[0];
      state.preview = results[1].lines || [];
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'dashboard') return;
    renderDashboard();
    startPolling(async function () {
      if (state.page !== 'dashboard') return;
      try {
        var results = await Promise.all([
          api('/api/status'),
          api('/api/logs?limit=8').catch(function () { return { lines: [] }; }),
        ]);
        state.status = results[0];
        state.preview = results[1].lines || [];
      } catch (e) {
        return;
      }
      if (state.page === 'dashboard') renderDashboard();
    }, 4000);
  }

  function renderDashboard() {
    var s = state.status || {};
    var vendor = state.vendor;
    var info = vendorInfo(vendor);
    var accounts = info.accounts || [];
    var progress = info.progress || {};
    var sch = s.schedule || {};
    var panel = s.panel || {};
    var total = Number(progress.total || 0);
    var done = Number(progress.done || 0);
    var pct = total > 0 ? Math.min(100, Math.round(done / total * 100)) : 0;
    var allDone = !!progress.allDone;
    var running = !!panel.running;
    var last = info.lastRun || null;
    var pending = state.checkinPending === vendor;
    var canCheckin = hasPerm('checkin');
    var label = vendor === 'workbuddy' ? 'WorkBuddy' : 'Trae';

    var statusValue, statusSub;
    if (!total) {
      statusValue = '暂无账号';
      statusSub = '<span class="pill">未配置</span>';
    } else if (allDone) {
      statusValue = '已全部签到';
      statusSub = '<span class="pill success">' + ic('check', 12) + ' 今日完成</span>';
    } else if (done > 0) {
      statusValue = '进行中';
      statusSub = '<span class="pill warning">还有 ' + (total - done) + ' 个未完成</span>';
    } else {
      statusValue = '未签到';
      statusSub = '<span class="pill warning">等待签到</span>';
    }

    var checkinBtn = '<button type="button" class="btn primary" id="btn-checkin"' +
      ((!canCheckin || running || total === 0 || pending) ? ' disabled' : '') +
      (canCheckin ? '' : ' title="当前账号没有触发签到的权限"') + '>' +
      (pending ? '<span class="spinner"></span> 正在触发…' : ic('zap', 16) + ' 立即签到') + '</button>';

    var previewLines = state.preview || [];
    var previewHtml = previewLines.length
      ? '<div class="log-box compact" id="dash-log">' + previewLines.map(function (line) {
        return '<span class="log-line ' + logLineClass(line) + '">' + esc(line) + '</span>';
      }).join('\n') + '</div>'
      : '<div class="log-box compact"><span class="log-empty">今天还没有日志输出</span></div>';

    var html = '<div class="stack">' +
      '<div class="hero-row">' +
      '<div class="row gap-8">' + vendorSegHtml() +
      (running ? '<span class="pill accent"><span class="dot"></span> 签到进行中' +
        (panel.runningVendor ? ' · ' + esc(panel.runningVendor === 'workbuddy' ? 'WorkBuddy' : 'Trae') : '') + '</span>' : '') +
      '</div>' +
      '<div class="hero-actions">' +
      '<span class="faint small" id="updated-at">更新于 ' + esc(fmtClock(s.time)) + '</span>' +
      '<button type="button" class="btn secondary" id="btn-refresh">' + ic('refresh-cw', 15) + ' 刷新</button>' +
      checkinBtn + '</div></div>' +

      '<div class="stat-grid">' +
      '<div class="stat-card"><div class="stat-label">' + ic('activity', 15) + ' 今日进度</div>' +
      '<div class="stat-value">' + done + ' <span class="faint" style="font-size:16px;font-weight:500">/ ' + total + '</span></div>' +
      '<div class="progress ' + (allDone ? 'success' : '') + '"><span style="width:' + pct + '%"></span></div>' +
      '<div class="stat-sub">' + pct + '% 完成</div></div>' +

      '<div class="stat-card"><div class="stat-label">' + ic('circle-check', 15) + ' 签到状态</div>' +
      '<div class="stat-value sm">' + esc(statusValue) + '</div>' +
      '<div class="stat-sub">' + statusSub + '</div></div>' +

      '<div class="stat-card"><div class="stat-label">' + ic('calendar-clock', 15) + ' 定时签到</div>' +
      '<div class="stat-value">' + esc(sch.time || '00:02') + '</div>' +
      '<div class="stat-sub">下次 ' + esc(fmtTime(sch.nextRun)) + '</div></div>' +

      '<div class="stat-card"><div class="stat-label">' + ic('server', 15) + ' 面板状态</div>' +
      '<div class="stat-value sm">' + (running ? '签到中' : '在线') + '</div>' +
      '<div class="stat-sub">' + esc(s.version || '') + ' · 接口 v' + esc((s.api || {}).version || '—') + '</div></div>' +
      '</div>' +

      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('users', 16) + ' ' + label + ' 账号</div>' +
      '<div class="card-desc">' + (last ? '最近一轮：' + esc(fmtTime(last.at)) + ' · ' + esc(last.summary || '') : '今日还没有运行记录') + '</div></div>' +
      '<span class="pill">' + accounts.length + ' 个账号</span></div>' +
      accountListHtml(accounts, vendor, {}) + '</div>' +

      '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('terminal', 16) + ' 最近日志</div>' +
      '<div class="card-desc">今天的最新输出，完整内容见「运行日志」</div></div>' +
      '<button type="button" class="btn ghost sm" id="btn-open-logs">查看全部 ' + ic('chevron-right', 14) + '</button></div>' +
      previewHtml + '</div>' +
      '</div>';

    var content = $('#page-content');
    content.innerHTML = html;

    bindVendorSeg(renderDashboard);

    var refreshBtn = $('#btn-refresh');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', async function () {
        try {
          var results = await Promise.all([
            api('/api/status'),
            api('/api/logs?limit=8').catch(function () { return { lines: [] }; }),
          ]);
          state.status = results[0];
          state.preview = results[1].lines || [];
          renderDashboard();
        } catch (e) {
          toast(e.message || '刷新失败', 'error');
        }
      });
    }
    var openLogs = $('#btn-open-logs');
    if (openLogs) openLogs.addEventListener('click', function () { navigate('logs'); });
    var checkinBtnEl = $('#btn-checkin');
    if (checkinBtnEl) checkinBtnEl.addEventListener('click', function () { triggerCheckin(vendor); });

    var dashLog = $('#dash-log');
    if (dashLog) dashLog.scrollTop = dashLog.scrollHeight;
  }

  async function triggerCheckin(vendor) {
    if (state.checkinPending) return;
    state.checkinPending = vendor;
    renderDashboard();
    try {
      var res = await api('/api/checkin', { method: 'POST', body: { vendor: vendor } });
      if (res && res.ok) toast(res.message || '已开始签到', 'success');
      else toast((res && res.error) || '触发失败', 'error');
    } catch (e) {
      toast(e.message || '触发失败', 'error');
    }
    state.checkinPending = null;
    setTimeout(async function () {
      try { state.status = await api('/api/status'); } catch (e) {}
      if (state.page === 'dashboard') renderDashboard();
    }, 700);
    if (state.page === 'dashboard') renderDashboard();
  }

  // ──────────────────────────── 账号 ────────────────────────────
  async function loadAccounts() {
    try {
      state.status = await api('/api/status');
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'accounts') return;
    renderAccounts();
    startPolling(async function () {
      if (state.page !== 'accounts') return;
      try { state.status = await api('/api/status'); } catch (e) { return; }
      if (state.page === 'accounts') renderAccounts();
    }, 5000);
  }

  function renderAccounts() {
    var vendor = state.vendor;
    var info = vendorInfo(vendor);
    var accounts = info.accounts || [];
    var label = vendor === 'workbuddy' ? 'WorkBuddy' : 'Trae';
    var progress = info.progress || {};
    var html = '<div class="stack">' +
      '<div class="hero-row"><div class="row gap-8">' + vendorSegHtml() + '</div>' +
      '<div class="row gap-8"><span class="pill success">已签到 ' + Number(progress.done || 0) + '</span>' +
      '<span class="pill">共 ' + accounts.length + ' 个账号</span></div></div>' +
      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('users', 16) + ' ' + label + ' 账号列表</div>' +
      '<div class="card-desc">查看每个账号的签到状态、冷却情况与当前积分</div></div></div>' +
      accountListHtml(accounts, vendor, { fullUid: true }) + '</div>' +
      '<div class="form-note">' + ic('info', 15) +
      '<span>账号的添加、编辑、切换与删除需要在桌面面板完成；WebUI 仅提供查看。</span></div>' +
      '</div>';
    $('#page-content').innerHTML = html;
    bindVendorSeg(renderAccounts);
  }

  // ──────────────────────────── 日志 ────────────────────────────
  async function loadLogs() {
    try {
      var res = await api('/api/logs?limit=' + state.logLines);
      state.logs = res.lines || [];
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'logs') return;
    renderLogsPage();
    startPolling(async function () {
      if (state.page !== 'logs' || !state.logAuto) return;
      await refreshLogs();
    }, 3000);
  }

  async function refreshLogs() {
    try {
      var res = await api('/api/logs?limit=' + state.logLines);
      state.logs = res.lines || [];
    } catch (e) {
      return;
    }
    if (state.page === 'logs') updateLogBox();
  }

  function logLinesHtml(lines) {
    if (!lines || !lines.length) {
      return '<span class="log-empty">今天还没有日志输出</span>';
    }
    return lines.map(function (line) {
      return '<span class="log-line ' + logLineClass(line) + '">' + esc(line) + '</span>';
    }).join('\n');
  }

  function updateLogBox() {
    var box = $('#log-box');
    if (!box) return;
    var atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
    box.innerHTML = logLinesHtml(state.logs);
    if (atBottom) box.scrollTop = box.scrollHeight;
  }

  function renderLogsPage() {
    var html = '<div class="stack">' +
      '<div class="card">' +
      '<div class="log-toolbar">' +
      '<div class="log-toolbar-left">' +
      '<div class="segmented" id="log-lines-seg">' +
      [50, 100, 200].map(function (n) {
        return '<button type="button" data-lines="' + n + '" class="' + (state.logLines === n ? 'active' : '') + '">' + n + ' 行</button>';
      }).join('') + '</div>' +
      '<label class="switch"><input type="checkbox" id="log-auto" ' + (state.logAuto ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span class="switch-label">自动刷新</span></label>' +
      '</div>' +
      '<div class="log-toolbar-right">' +
      '<button type="button" class="btn secondary sm" id="btn-log-refresh">' + ic('refresh-cw', 14) + ' 刷新</button>' +
      '<button type="button" class="btn secondary sm" id="btn-log-copy">' + ic('copy', 14) + ' 复制</button>' +
      '</div></div></div>' +
      '<pre class="log-box" id="log-box">' + logLinesHtml(state.logs) + '</pre>' +
      '</div>';
    $('#page-content').innerHTML = html;

    $$('#log-lines-seg button').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        state.logLines = Number(btn.dataset.lines);
        $$('#log-lines-seg button').forEach(function (b) {
          b.classList.toggle('active', Number(b.dataset.lines) === state.logLines);
        });
        await refreshLogs();
      });
    });
    var auto = $('#log-auto');
    if (auto) auto.addEventListener('change', function () {
      state.logAuto = auto.checked;
      if (state.logAuto) refreshLogs();
    });
    var refreshBtn = $('#btn-log-refresh');
    if (refreshBtn) refreshBtn.addEventListener('click', refreshLogs);
    var copyBtn = $('#btn-log-copy');
    if (copyBtn) copyBtn.addEventListener('click', async function () {
      var text = (state.logs || []).join('\n');
      if (!text) { toast('没有可复制的日志', 'info'); return; }
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          var ta = document.createElement('textarea');
          ta.value = text;
          ta.style.position = 'fixed';
          ta.style.opacity = '0';
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          document.body.removeChild(ta);
        }
        toast('日志已复制到剪贴板', 'success');
      } catch (e) {
        toast('复制失败，请手动选择文本复制', 'error');
      }
    });
    var box = $('#log-box');
    if (box) box.scrollTop = box.scrollHeight;
  }

  // ──────────────────────────── 安全中心 ────────────────────────────
  async function loadSecurity() {
    try {
      state.security = await api('/api/security');
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'security') return;
    renderSecurity();
  }

  function banExpiryText(ban) {
    if (ban.type === 'permanent') return '永久';
    var remain = ban.remainingMinutes;
    if (remain == null) return fmtFull(ban.expiresAt);
    if (remain >= 60) return '约 ' + Math.ceil(remain / 60) + ' 小时后（' + fmtFull(ban.expiresAt) + '）';
    return '约 ' + remain + ' 分钟后（' + fmtFull(ban.expiresAt) + '）';
  }

  function renderSecurity() {
    var sec = state.security || {};
    var bans = sec.bans || [];
    var loginLog = sec.loginLog || [];
    var audit = sec.audit || [];
    var cfg = sec.settings || {};
    var permanent = bans.filter(function (b) { return b.type === 'permanent'; }).length;
    var failedCount = loginLog.filter(function (x) { return !x.ok; }).length;

    var bansHtml = bans.length
      ? '<div class="table-wrap"><table class="table"><thead><tr>' +
        '<th>IP 地址</th><th>类型</th><th>原因</th><th>到期时间</th><th>封禁时间</th><th>操作人</th><th class="right">操作</th>' +
        '</tr></thead><tbody>' +
        bans.map(function (ban) {
          return '<tr><td><span class="mono cell-main">' + esc(ban.ip) + '</span></td>' +
            '<td><span class="pill ' + (ban.type === 'permanent' ? 'danger' : 'warning') + '">' +
            (ban.type === 'permanent' ? '永久封禁' : '临时封禁') + '</span></td>' +
            '<td>' + esc(ban.reason || '—') + '</td>' +
            '<td>' + esc(banExpiryText(ban)) + '</td>' +
            '<td class="nowrap">' + esc(fmtFull(ban.createdAt)) + '</td>' +
            '<td>' + esc(ban.by || '—') + '</td>' +
            '<td class="right"><button type="button" class="btn secondary sm" data-unban="' + esc(ban.ip) + '">' +
            ic('lock-open', 14) + ' 解封</button></td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty"><div class="empty-icon">' + ic('shield-check', 20) + '</div>' +
        '<div class="empty-title">当前没有被封禁的 IP</div>' +
        '<div class="empty-desc">登录失败次数达到阈值会自动封禁，也可以在上方手动封禁。</div></div>';

    var loginHtml = loginLog.length
      ? '<div class="table-wrap table-scroll"><table class="table"><thead><tr>' +
        '<th>时间</th><th>IP</th><th>用户名</th><th>结果</th><th>说明</th></tr></thead><tbody>' +
        loginLog.slice(0, 60).map(function (item) {
          var pill = item.ok ? '<span class="pill success">成功</span>'
            : (/封禁/.test(item.reason || '') ? '<span class="pill warning">已封禁</span>'
              : '<span class="pill danger">失败</span>');
          return '<tr><td class="nowrap">' + esc(fmtFull(item.ts)) + '</td>' +
            '<td><span class="mono">' + esc(item.ip) + '</span></td>' +
            '<td>' + esc(item.username || '—') + '</td>' +
            '<td>' + pill + '</td><td>' + esc(item.reason || '') + '</td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty"><div class="empty-icon">' + ic('history', 20) + '</div>' +
        '<div class="empty-title">暂无登录记录</div></div>';

    var actionNames = {
      setup: '初始化', auto_ban: '自动封禁', ban: '手动封禁', unban: '解封',
      user_create: '创建用户', user_update: '更新用户', user_delete: '删除用户',
      change_password: '修改密码', password: '修改密码', profile: '修改资料',
      security_settings: '安全设置', settings: '安全设置',
    };
    var auditHtml = audit.length
      ? '<div class="table-wrap table-scroll"><table class="table"><thead><tr>' +
        '<th>时间</th><th>操作人</th><th>操作</th><th>详情</th><th>来源 IP</th></tr></thead><tbody>' +
        audit.slice(0, 60).map(function (item) {
          return '<tr><td class="nowrap">' + esc(fmtFull(item.ts)) + '</td>' +
            '<td>' + esc(item.actor || '—') + '</td>' +
            '<td><span class="pill">' + esc(actionNames[item.action] || item.action || '操作') + '</span></td>' +
            '<td>' + esc(item.detail || '') + '</td>' +
            '<td><span class="mono">' + esc(item.ip || '—') + '</span></td></tr>';
        }).join('') + '</tbody></table></div>'
      : '<div class="empty"><div class="empty-icon">' + ic('scroll-text', 20) + '</div>' +
        '<div class="empty-title">暂无操作记录</div></div>';

    var html = '<div class="stack">' +
      '<div class="stat-grid">' +
      '<div class="stat-card"><div class="stat-label">' + ic('ban', 15) + ' 当前封禁 IP</div>' +
      '<div class="stat-value">' + bans.length + '</div><div class="stat-sub">永久 ' + permanent + ' · 临时 ' + (bans.length - permanent) + '</div></div>' +
      '<div class="stat-card"><div class="stat-label">' + ic('shield-alert', 15) + ' 失败登录记录</div>' +
      '<div class="stat-value">' + failedCount + '</div><div class="stat-sub">最近 ' + loginLog.length + ' 条登录记录</div></div>' +
      '<div class="stat-card"><div class="stat-label">' + ic('fingerprint', 15) + ' 自动封禁策略</div>' +
      '<div class="stat-value sm">' + (cfg.autoBanEnabled ? (cfg.maxFailures + ' 次 / ' + cfg.failureWindowMin + ' 分钟') : '已关闭') + '</div>' +
      '<div class="stat-sub">' + (cfg.autoBanEnabled ? '临时封禁 ' + cfg.banMinutes + ' 分钟 · 第 ' + cfg.permanentAfter + ' 次转永久' : '仅记录失败，不自动封禁') + '</div></div>' +
      '<div class="stat-card"><div class="stat-label">' + ic('clock', 15) + ' 会话有效期</div>' +
      '<div class="stat-value">' + esc(cfg.sessionHours) + ' <span class="faint" style="font-size:14px;font-weight:500">小时</span></div>' +
      '<div class="stat-sub">登录后自动过期</div></div>' +
      '</div>' +

      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('ban', 16) + ' 封禁列表</div>' +
      '<div class="card-desc">被封禁的 IP 无法登录 WebUI；临时封禁到期自动解封</div></div>' +
      '<button type="button" class="btn secondary sm" id="btn-sec-refresh">' + ic('refresh-cw', 14) + ' 刷新</button></div>' +
      bansHtml + '</div>' +

      '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('shield-ban', 16) + ' 手动封禁 IP</div>' +
      '<div class="card-desc">手动封禁立即生效，并会注销该 IP 已登录的会话</div></div></div>' +
      '<form class="inline-form" id="ban-form" novalidate>' +
      '<div class="field"><label for="ban-ip">IP 地址</label>' +
      '<input class="input mono" id="ban-ip" placeholder="例如 192.168.1.50" maxlength="64"></div>' +
      '<div class="field narrow"><label for="ban-minutes">封禁时长</label>' +
      '<select class="select" id="ban-minutes">' +
      '<option value="60">1 小时</option><option value="1440">24 小时</option>' +
      '<option value="10080">7 天</option><option value="43200">30 天</option>' +
      '<option value="0">永久封禁</option></select></div>' +
      '<div class="field"><label for="ban-reason">原因（可选）</label>' +
      '<input class="input" id="ban-reason" placeholder="例如：异常登录尝试" maxlength="120"></div>' +
      '<button type="submit" class="btn danger" id="btn-ban">' + ic('ban', 15) + ' 封禁 IP</button>' +
      '</form></div>' +

      '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('shield', 16) + ' 登录风控设置</div>' +
      '<div class="card-desc">同一 IP 在统计窗口内登录失败达到阈值会自动封禁，多次自动封禁后升级为永久封禁</div></div></div>' +
      '<form class="settings-form" id="risk-form" novalidate>' +
      '<div class="form-grid">' +
      '<div class="span-2"><label class="switch"><input type="checkbox" id="risk-auto" ' + (cfg.autoBanEnabled ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">启用自动封禁</span><br>' +
      '<span class="switch-desc">关闭后只记录失败次数，不会自动封禁 IP</span></span></label></div>' +
      '<div class="field"><label for="risk-max">失败次数阈值</label>' +
      '<input class="input" id="risk-max" type="number" min="1" max="50" value="' + esc(cfg.maxFailures) + '">' +
      '<span class="hint">1~50 次</span></div>' +
      '<div class="field"><label for="risk-window">统计窗口（分钟）</label>' +
      '<input class="input" id="risk-window" type="number" min="1" max="1440" value="' + esc(cfg.failureWindowMin) + '">' +
      '<span class="hint">1~1440 分钟</span></div>' +
      '<div class="field"><label for="risk-ban">临时封禁时长（分钟）</label>' +
      '<input class="input" id="risk-ban" type="number" min="1" max="43200" value="' + esc(cfg.banMinutes) + '">' +
      '<span class="hint">1~43200 分钟</span></div>' +
      '<div class="field"><label for="risk-perm">自动转永久封禁次数</label>' +
      '<input class="input" id="risk-perm" type="number" min="1" max="50" value="' + esc(cfg.permanentAfter) + '">' +
      '<span class="hint">同一 IP 第 N 次触发自动封禁时转为永久</span></div>' +
      '<div class="field"><label for="risk-session">登录会话有效期（小时）</label>' +
      '<input class="input" id="risk-session" type="number" min="1" max="720" value="' + esc(cfg.sessionHours) + '">' +
      '<span class="hint">1~720 小时</span></div>' +
      '<div class="field" style="justify-content:flex-end"><label class="switch"><input type="checkbox" id="risk-proxy" ' + (cfg.trustProxy ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">信任代理头</span><br>' +
      '<span class="switch-desc">仅在反向代理后面开启（X-Forwarded-For）</span></span></label></div>' +
      '</div>' +
      '<div class="form-error" id="risk-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-risk">' + ic('check', 15) + ' 保存风控设置</button></div>' +
      '</form></div>' +

      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('history', 16) + ' 登录尝试记录</div>' +
      '<div class="card-desc">最近 60 条登录与封禁记录</div></div></div>' + loginHtml + '</div>' +

      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('scroll-text', 16) + ' 操作审计</div>' +
      '<div class="card-desc">用户管理、封禁、安全设置等管理操作记录</div></div></div>' + auditHtml + '</div>' +
      '</div>';

    $('#page-content').innerHTML = html;

    var refreshBtn = $('#btn-sec-refresh');
    if (refreshBtn) refreshBtn.addEventListener('click', loadSecurity);

    $$('[data-unban]').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        var ip = btn.dataset.unban;
        var ok = await confirmModal({
          title: '解封 IP',
          message: '确定解除对 <strong>' + esc(ip) + '</strong> 的封禁吗？解封后该 IP 可以重新尝试登录。',
          confirmText: '解封',
        });
        if (!ok) return;
        try {
          var res = await api('/api/security/unban', { method: 'POST', body: { ip: ip } });
          toast(res.message || '已解封', 'success');
          await loadSecurity();
        } catch (e) {
          toast(e.message || '解封失败', 'error');
        }
      });
    });

    var banForm = $('#ban-form');
    if (banForm) banForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var ip = $('#ban-ip').value.trim();
      if (!ip) { toast('请输入要封禁的 IP 地址', 'warning'); return; }
      var minutes = Number($('#ban-minutes').value);
      var reason = $('#ban-reason').value.trim();
      var durationText = minutes === 0 ? '永久封禁' : ('封禁 ' + (minutes >= 1440 ? Math.round(minutes / 1440) + ' 天' : minutes + ' 分钟'));
      var ok = await confirmModal({
        title: '封禁 IP',
        message: '确定对 <strong>' + esc(ip) + '</strong> 执行' + durationText + '吗？该 IP 将无法登录 WebUI。',
        confirmText: '确认封禁',
        danger: true,
      });
      if (!ok) return;
      try {
        var res = await api('/api/security/ban', {
          method: 'POST', body: { ip: ip, minutes: minutes, reason: reason },
        });
        toast(res.message || '已封禁', 'success');
        await loadSecurity();
      } catch (e) {
        toast(e.message || '封禁失败', 'error');
      }
    });

    var riskForm = $('#risk-form');
    if (riskForm) riskForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#risk-error');
      showFormError(errEl, '');
      var payload = {
        autoBanEnabled: $('#risk-auto').checked,
        maxFailures: Number($('#risk-max').value),
        failureWindowMin: Number($('#risk-window').value),
        banMinutes: Number($('#risk-ban').value),
        permanentAfter: Number($('#risk-perm').value),
        sessionHours: Number($('#risk-session').value),
        trustProxy: $('#risk-proxy').checked,
      };
      var btn = $('#btn-save-risk');
      setLoading(btn, true, '保存中…');
      try {
        var res = await api('/api/security/settings', { method: 'POST', body: payload });
        toast(res.message || '风控设置已保存', 'success');
        await loadSecurity();
      } catch (e) {
        showFormError(errEl, e.message || '保存失败');
        setLoading(btn, false);
      }
    });
  }

  // ──────────────────────────── 用户管理 ────────────────────────────
  async function loadUsers() {
    try {
      var res = await api('/api/users');
      state.users = res.users || [];
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'users') return;
    renderUsers();
  }

  function renderUsers() {
    var users = state.users || [];
    var rows = users.map(function (u) {
      var isSelf = u.id === state.user.id;
      return '<tr>' +
        '<td><div class="row gap-8"><span class="avatar sm">' + esc(initials(u.displayName || u.username)) + '</span>' +
        '<div><div class="cell-main">' + esc(u.displayName || u.username) +
        (isSelf ? ' <span class="pill accent">当前</span>' : '') + '</div>' +
        '<div class="cell-sub">@' + esc(u.username) + '</div></div></div></td>' +
        '<td>' + rolePill(u.role) + '</td>' +
        '<td>' + (u.enabled ? '<span class="pill success">启用</span>' : '<span class="pill">已停用</span>') + '</td>' +
        '<td>' + (u.lastLoginAt
          ? '<div>' + esc(fmtFull(u.lastLoginAt)) + '</div><div class="cell-sub mono">' + esc(u.lastLoginIp || '') + '</div>'
          : '<span class="faint">从未登录</span>') + '</td>' +
        '<td class="nowrap">' + esc(fmtFull(u.createdAt)) + '</td>' +
        '<td class="right"><div class="actions">' +
        '<button type="button" class="icon-btn" data-edit-user="' + esc(u.id) + '" title="编辑">' + ic('square-pen', 16) + '</button>' +
        '<button type="button" class="icon-btn danger" data-del-user="' + esc(u.id) + '" title="删除"' +
        (isSelf ? ' disabled' : '') + '>' + ic('trash-2', 16) + '</button>' +
        '</div></td></tr>';
    }).join('');

    var html = '<div class="stack">' +
      '<div class="card flush">' +
      '<div class="card-head"><div><div class="card-title">' + ic('user-cog', 16) + ' 用户列表</div>' +
      '<div class="card-desc">共 ' + users.length + ' 个用户 · 管理员可管理全部功能，操作员可签到与改定时，只读仅可查看</div></div>' +
      '<button type="button" class="btn primary sm" id="btn-add-user">' + ic('user-plus', 15) + ' 添加用户</button></div>' +
      (users.length
        ? '<div class="table-wrap"><table class="table"><thead><tr>' +
          '<th>用户</th><th>角色</th><th>状态</th><th>最近登录</th><th>创建时间</th><th class="right">操作</th>' +
          '</tr></thead><tbody>' + rows + '</tbody></table></div>'
        : '<div class="empty"><div class="empty-icon">' + ic('users', 20) + '</div><div class="empty-title">还没有用户</div></div>') +
      '</div>' +
      '<div class="form-note">' + ic('info', 15) +
      '<span>至少需要保留一个启用的管理员账号；停用或删除用户会立即注销该用户的登录会话。</span></div>' +
      '</div>';
    $('#page-content').innerHTML = html;

    var addBtn = $('#btn-add-user');
    if (addBtn) addBtn.addEventListener('click', function () { openUserModal(null); });
    $$('[data-edit-user]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var target = (state.users || []).filter(function (u) { return u.id === btn.dataset.editUser; })[0];
        if (target) openUserModal(target);
      });
    });
    $$('[data-del-user]').forEach(function (btn) {
      btn.addEventListener('click', async function () {
        var target = (state.users || []).filter(function (u) { return u.id === btn.dataset.delUser; })[0];
        if (!target) return;
        var ok = await confirmModal({
          title: '删除用户',
          message: '确定删除用户 <strong>' + esc(target.displayName || target.username) + '（@' + esc(target.username) + '）</strong> 吗？此操作不可撤销。',
          confirmText: '删除',
          danger: true,
        });
        if (!ok) return;
        try {
          await api('/api/users/delete', { method: 'POST', body: { id: target.id } });
          toast('用户已删除', 'success');
          await loadUsers();
        } catch (e) {
          toast(e.message || '删除失败', 'error');
        }
      });
    });
  }

  function openUserModal(user) {
    var isEdit = !!user;
    var isSelf = isEdit && user.id === state.user.id;
    var roleDesc = {
      admin: '管理员：管理全部功能，包括用户、安全中心、接口与 WebUI 设置',
      operator: '操作员：查看面板、触发签到、修改定时与补签设置',
      viewer: '只读：只能查看状态、账号与运行日志',
    };
    var body = '<div class="field"><label for="user-username">用户名</label>' +
      '<input class="input" id="user-username" maxlength="32" autocomplete="off" placeholder="3~32 位字母、数字、下划线" ' +
      'value="' + (isEdit ? esc(user.username) : '') + '"' + (isEdit ? ' disabled' : '') + '></div>' +
      '<div class="field"><label for="user-display">显示名</label>' +
      '<input class="input" id="user-display" maxlength="32" placeholder="可选，默认与用户名相同" value="' + (isEdit ? esc(user.displayName || '') : '') + '"></div>' +
      '<div class="field"><label for="user-role">角色</label>' +
      '<select class="select" id="user-role"' + (isSelf ? ' disabled' : '') + '>' +
      ['admin', 'operator', 'viewer'].map(function (r) {
        return '<option value="' + r + '"' + ((isEdit ? user.role : 'viewer') === r ? ' selected' : '') + '>' + roleLabel(r) + '</option>';
      }).join('') + '</select>' +
      '<span class="hint" id="user-role-desc">' + esc(roleDesc[isEdit ? user.role : 'viewer']) + '</span></div>' +
      (isEdit
        ? '<label class="switch"><input type="checkbox" id="user-enabled" ' + (user.enabled ? 'checked' : '') + (isSelf ? ' disabled' : '') + '>' +
          '<span class="switch-track"></span><span><span class="switch-label">启用账号</span><br>' +
          '<span class="switch-desc">停用后该用户无法登录，已登录会话立即失效</span></span></label>'
        : '') +
      '<div class="field"><label for="user-password">' + (isEdit ? '重置密码（可选）' : '初始密码') + '</label>' +
      '<div class="input-wrap"><input class="input" id="user-password" type="password" autocomplete="new-password" maxlength="128" ' +
      'placeholder="' + (isEdit ? '留空则不修改' : '至少 8 位') + '">' +
      '<button type="button" class="input-eye" data-eye="user-password">' + ic('eye', 17) + '</button></div></div>' +
      '<div class="form-error" id="user-error" hidden></div>';

    var footer = '<button type="button" class="btn secondary" id="user-cancel">取消</button>' +
      '<button type="button" class="btn primary" id="user-save">' + (isEdit ? '保存修改' : '创建用户') + '</button>';

    openModal({
      title: isEdit ? '编辑用户' : '添加用户',
      desc: isEdit ? '修改显示名、角色、状态或重置密码' : '创建一个可以登录 WebUI 的新账号',
      body: body,
      footer: footer,
      onMount: function (root) {
        var roleSel = $('#user-role', root);
        if (roleSel) roleSel.addEventListener('change', function () {
          var desc = $('#user-role-desc', root);
          if (desc) desc.textContent = roleDesc[roleSel.value] || '';
        });
        $('#user-cancel', root).addEventListener('click', closeModal);
        $('#user-save', root).addEventListener('click', async function () {
          var errEl = $('#user-error', root);
          showFormError(errEl, '');
          var username = $('#user-username', root).value.trim();
          var displayName = $('#user-display', root).value.trim();
          var role = roleSel ? roleSel.value : 'viewer';
          var password = $('#user-password', root).value;
          var btn = $('#user-save', root);
          if (!isEdit) {
            if (!username) { showFormError(errEl, '请输入用户名'); return; }
            if (password.length < 8) { showFormError(errEl, '密码至少 8 位'); return; }
          } else if (password && password.length < 8) {
            showFormError(errEl, '新密码至少 8 位'); return;
          }
          var payload;
          var url;
          if (isEdit) {
            payload = { id: user.id, displayName: displayName };
            if (!isSelf) {
              payload.role = role;
              var enabledEl = $('#user-enabled', root);
              payload.enabled = enabledEl ? enabledEl.checked : user.enabled;
            }
            if (password) payload.password = password;
            url = '/api/users/update';
          } else {
            payload = { username: username, displayName: displayName, role: role, password: password };
            url = '/api/users';
          }
          setLoading(btn, true, '保存中…');
          try {
            var res = await api(url, { method: 'POST', body: payload });
            closeModal();
            toast(res.message || (isEdit ? '用户已更新' : '用户已创建'), 'success');
            await loadUsers();
          } catch (e) {
            showFormError(errEl, e.message || '保存失败');
            setLoading(btn, false);
          }
        });
      },
    });
  }

  // ──────────────────────────── 系统设置 ────────────────────────────
  async function loadSettings() {
    try {
      state.settings = await api('/api/settings');
    } catch (e) {
      renderLoadError(e);
      return;
    }
    if (state.page !== 'settings') return;
    renderSettings();
  }

  function apiCardHtml(apiConf) {
    var running = !!apiConf.running;
    var stateText = running ? '运行中' : (apiConf.enabled ? '未启动' : '已关闭');
    var stateClass = running ? 'success' : '';
    return '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('send', 16) + ' 机器人接口（AstrBot）</div>' +
      '<div class="card-desc">给 AstrBot 等外部程序使用的 HTTP 接口。设置通讯密码后，所有接口请求使用 AES-256-GCM 加密并防重放。</div></div>' +
      '<span class="pill ' + stateClass + '">' + stateText + '</span></div>' +
      '<form class="settings-form" id="api-form" novalidate>' +
      '<label class="switch"><input type="checkbox" id="api-enabled" ' + (apiConf.enabled ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">启用机器人接口</span><br>' +
      '<span class="switch-desc">关闭后 AstrBot 插件无法连接面板</span></span></label>' +
      '<div class="form-grid">' +
      '<div class="field"><label for="api-host">监听地址</label>' +
      '<input class="input mono" id="api-host" maxlength="64" placeholder="127.0.0.1" value="' + esc(apiConf.host || '127.0.0.1') + '">' +
      '<span class="hint">127.0.0.1 仅本机；跨机访问改成 0.0.0.0</span></div>' +
      '<div class="field"><label for="api-port">端口</label>' +
      '<input class="input" id="api-port" type="number" min="1" max="65535" value="' + esc(apiConf.port != null ? apiConf.port : 8791) + '"></div>' +
      '<div class="field"><label for="api-token">接口令牌</label><div class="input-wrap">' +
      '<input class="input" id="api-token" type="password" autocomplete="new-password" placeholder="' +
      (apiConf.hasToken ? '已设置（留空保持不变）' : '未设置（留空表示仅本机访问）') + '">' +
      '<button type="button" class="input-eye" data-eye="api-token">' + ic('eye', 17) + '</button></div>' +
      (apiConf.hasToken ? '<label class="check"><input type="checkbox" id="api-clear-token"> 清除已设置的令牌</label>' : '') +
      '</div>' +
      '<div class="field"><label for="api-password">通讯密码</label><div class="input-wrap">' +
      '<input class="input" id="api-password" type="password" autocomplete="new-password" placeholder="' +
      (apiConf.hasPassword ? '已设置（留空保持不变）' : '未设置（至少 8 位）') + '">' +
      '<button type="button" class="input-eye" data-eye="api-password">' + ic('eye', 17) + '</button></div>' +
      (apiConf.hasPassword ? '<label class="check"><input type="checkbox" id="api-clear-password"> 清除通讯密码（关闭加密通讯）</label>' : '') +
      '</div></div>' +
      '<div class="form-note">' + ic('info', 15) +
      '<span>AstrBot 插件里填写与这里一致的地址、端口、接口令牌与通讯密码；开启通讯密码后，插件会自动改用加密通道，明文请求会被拒绝。</span></div>' +
      '<div class="form-error" id="api-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-api">' + ic('check', 15) + ' 保存接口设置</button></div>' +
      '</form></div>';
  }

  function webuiCardHtml(webuiConf) {
    var running = !!webuiConf.running;
    var stateText = running ? '运行中' : (webuiConf.enabled ? '未启动' : '已关闭');
    var stateClass = running ? 'success' : '';
    return '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('globe', 16) + ' WebUI 服务</div>' +
      '<div class="card-desc">浏览器访问本面板的服务；修改端口或监听地址后服务会立即重启。关闭后需要回到桌面面板重新开启。</div></div>' +
      '<span class="pill ' + stateClass + '">' + stateText + '</span></div>' +
      '<form class="settings-form" id="webui-form" novalidate>' +
      '<label class="switch"><input type="checkbox" id="webui-enabled" ' + (webuiConf.enabled ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">启用 WebUI 面板</span><br>' +
      '<span class="switch-desc">' + (running && webuiConf.url ? '当前访问地址：' + esc(webuiConf.url) : '关闭后浏览器无法访问') + '</span></span></label>' +
      '<div class="form-grid">' +
      '<div class="field"><label for="webui-host">监听地址</label>' +
      '<input class="input mono" id="webui-host" maxlength="64" placeholder="0.0.0.0" value="' + esc(webuiConf.host || '0.0.0.0') + '">' +
      '<span class="hint">0.0.0.0 允许局域网访问；127.0.0.1 仅本机访问</span></div>' +
      '<div class="field"><label for="webui-port">端口</label>' +
      '<input class="input" id="webui-port" type="number" min="1" max="65535" value="' + esc(webuiConf.port != null ? webuiConf.port : 8792) + '">' +
      '<span class="hint">不能与机器人接口端口相同</span></div>' +
      '</div>' +
      '<div class="form-error" id="webui-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-webui">' + ic('check', 15) + ' 保存 WebUI 设置</button></div>' +
      '</form></div>';
  }

  function appearanceCardHtml() {
    return '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('sparkles', 16) + ' 外观与主题</div>' +
      '<div class="card-desc">浅色 / 深色 / 跟随系统，可调整强调色与界面亮度；设置保存在当前浏览器。</div></div></div>' +
      appearanceControlsHtml() + '</div>';
  }

  function startupCardHtml(startupConf) {
    var supported = startupConf.supported !== false;
    var enabled = !!startupConf.enabled;
    return '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('power', 16) + ' 开机自启动与首次签到</div>' +
      '<div class="card-desc">设备开机登录 Windows 后自动启动桌面面板（托盘常驻）；设备启动后首次打开面板会自动补签今天未签的账号（在「定时与补签」里开关）。</div></div>' +
      '<span class="pill ' + (enabled ? 'success' : '') + '">' + (enabled ? '已开启' : '未开启') + '</span></div>' +
      '<form class="settings-form" id="startup-form" novalidate>' +
      '<label class="switch"><input type="checkbox" id="startup-enabled" ' + (enabled ? 'checked ' : '') +
      (supported ? '' : 'disabled ') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">登录 Windows 后自动启动桌面面板</span><br>' +
      '<span class="switch-desc">' + (supported
        ? '写入系统「启动」文件夹快捷方式，开机登录后自动运行并托盘常驻；关闭后开机不自动运行。'
        : '仅 Windows 桌面端支持开机自启动。') + '</span></span></label>' +
      '<div class="form-error" id="startup-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-startup"' +
      (supported ? '' : ' disabled') + '>' + ic('check', 15) + ' 保存启动设置</button></div>' +
      '</form></div>';
  }

  function renderSettings() {
    var st = state.settings || {};
    var sch = st.schedule || {};
    var startup = st.startup || {};
    var isAdmin = hasPerm('settings_api');
    var html = '<div class="stack">' +
      appearanceCardHtml() +
      '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('clock', 16) + ' 定时与补签</div>' +
      '<div class="card-desc">每天到点自动签到；默认 00:02 跨天首批，排队最少。设置对 Trae 与 WorkBuddy 同时生效。</div></div></div>' +
      '<form class="settings-form" id="schedule-form" novalidate>' +
      '<div class="form-grid">' +
      '<div class="field"><label for="set-time">每日签到时间</label>' +
      '<input class="input mono" id="set-time" maxlength="5" placeholder="00:02" value="' + esc(sch.time || '00:02') + '">' +
      '<span class="hint">24 小时制，北京时间，例如 00:02</span></div>' +
      '<div class="field"><label for="set-deadline">补签截止时间</label>' +
      '<input class="input mono" id="set-deadline" maxlength="5" placeholder="23:30" value="' + esc(sch.retryDeadline || '23:30') + '">' +
      '<span class="hint">超过这个时间当天不再自动补签</span></div>' +
      '<div class="field"><label for="set-interval">补签间隔（分钟）</label>' +
      '<input class="input" id="set-interval" type="number" min="5" max="720" value="' + esc(sch.retryIntervalMin != null ? sch.retryIntervalMin : 60) + '"></div>' +
      '<div class="field"><label for="set-max">最多补签次数</label>' +
      '<input class="input" id="set-max" type="number" min="1" max="30" value="' + esc(sch.retryMax != null ? sch.retryMax : 6) + '"></div>' +
      '<div class="span-2 form-grid">' +
      '<label class="switch"><input type="checkbox" id="set-retry" ' + (sch.retryEnabled ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">失败自动补签</span><br>' +
      '<span class="switch-desc">签到未全部完成时按间隔重试</span></span></label>' +
      '<label class="switch"><input type="checkbox" id="set-catchup" ' + (sch.catchUp ? 'checked' : '') + '>' +
      '<span class="switch-track"></span><span><span class="switch-label">设备启动 / 首次打开面板时自动补签</span><br>' +
      '<span class="switch-desc">设备开机或面板启动时今天还没签的账号自动补上</span></span></label>' +
      '</div></div>' +
      '<div class="form-error" id="schedule-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-schedule">' + ic('check', 15) + ' 保存定时设置</button></div>' +
      '</form></div>' +
      startupCardHtml(startup) +
      (isAdmin ? apiCardHtml(st.api || {}) : '') +
      (isAdmin ? webuiCardHtml(st.webui || {}) : '') +
      '</div>';

    $('#page-content').innerHTML = html;
    bindAppearanceControls($('#page-content'));

    var scheduleForm = $('#schedule-form');
    if (scheduleForm) scheduleForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#schedule-error');
      showFormError(errEl, '');
      var payload = {
        time: $('#set-time').value.trim(),
        retryDeadline: $('#set-deadline').value.trim(),
        retryIntervalMin: Number($('#set-interval').value),
        retryMax: Number($('#set-max').value),
        retryEnabled: $('#set-retry').checked,
        catchUp: $('#set-catchup').checked,
      };
      if (!/^\d{1,2}:\d{2}$/.test(payload.time)) { showFormError(errEl, '签到时间格式应为 HH:MM，例如 00:02'); return; }
      if (!/^\d{1,2}:\d{2}$/.test(payload.retryDeadline)) { showFormError(errEl, '补签截止时间格式应为 HH:MM，例如 23:30'); return; }
      var btn = $('#btn-save-schedule');
      setLoading(btn, true, '保存中…');
      try {
        var res = await api('/api/schedule', { method: 'POST', body: payload });
        toast(res.message || '定时设置已保存', 'success');
        await loadSettings();
      } catch (e) {
        showFormError(errEl, e.message || '保存失败');
        setLoading(btn, false);
      }
    });

    var apiForm = $('#api-form');
    if (apiForm) apiForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#api-error');
      showFormError(errEl, '');
      var payload = {
        enabled: $('#api-enabled').checked,
        host: $('#api-host').value.trim(),
        port: Number($('#api-port').value),
      };
      var token = $('#api-token').value.trim();
      var clearToken = $('#api-clear-token');
      if (clearToken && clearToken.checked) payload.clearToken = true;
      else if (token) payload.token = token;
      var password = $('#api-password').value.trim();
      var clearPassword = $('#api-clear-password');
      if (clearPassword && clearPassword.checked) payload.clearPassword = true;
      else if (password) payload.password = password;
      var btn = $('#btn-save-api');
      setLoading(btn, true, '保存中…');
      try {
        var res = await api('/api/settings/api', { method: 'POST', body: payload });
        toast(res.message || '接口配置已保存', 'success');
        setTimeout(loadSettings, 900);
      } catch (e) {
        showFormError(errEl, e.message || '保存失败');
        setLoading(btn, false);
      }
    });

    var webuiForm = $('#webui-form');
    if (webuiForm) webuiForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#webui-error');
      showFormError(errEl, '');
      var current = (state.settings || {}).webui || {};
      var enabled = $('#webui-enabled').checked;
      var host = $('#webui-host').value.trim();
      var port = Number($('#webui-port').value);
      if (current.enabled && !enabled) {
        var ok = await confirmModal({
          title: '关闭 WebUI',
          message: '关闭 WebUI 后当前页面将立即无法访问，需要在桌面面板的「WebUI」页签里重新开启。确定继续吗？',
          confirmText: '关闭 WebUI',
          danger: true,
        });
        if (!ok) return;
      }
      var btn = $('#btn-save-webui');
      setLoading(btn, true, '保存中…');
      try {
        var res = await api('/api/settings/webui', {
          method: 'POST', body: { enabled: enabled, host: host, port: port },
        });
        if (!enabled) {
          stopPolling();
          $('#page-content').innerHTML = '<div class="card"><div class="empty">' +
            '<div class="empty-icon">' + ic('power', 20) + '</div>' +
            '<div class="empty-title">WebUI 已关闭</div>' +
            '<div class="empty-desc">' + esc(res.message || '服务已停止，可关闭此页面；如需重新开启，请在桌面面板的「WebUI」页签里启用。') + '</div>' +
            '</div></div>';
          return;
        }
        var portChanged = Number(current.port) !== port || String(current.host || '') !== host;
        toast(res.message || 'WebUI 配置已保存', 'success');
        if (portChanged) {
          toast('监听地址或端口已修改，服务正在重启；请使用新地址访问', 'info', 5000);
          setTimeout(loadSettings, 1400);
        } else {
          setTimeout(loadSettings, 1200);
        }
      } catch (e) {
        showFormError(errEl, e.message || '保存失败');
        setLoading(btn, false);
      }
    });

    var startupForm = $('#startup-form');
    if (startupForm) startupForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#startup-error');
      showFormError(errEl, '');
      var enabled = $('#startup-enabled').checked;
      var btn = $('#btn-save-startup');
      setLoading(btn, true, '保存中…');
      try {
        var res = await api('/api/settings/startup', {
          method: 'POST', body: { enabled: enabled },
        });
        toast(res.message || '启动设置已保存', 'success');
        await loadSettings();
      } catch (e) {
        showFormError(errEl, e.message || '保存失败');
        setLoading(btn, false);
      }
    });
  }

  // ──────────────────────────── 个人中心 ────────────────────────────
  function loadProfile() {
    var u = state.user || {};
    var html = '<div class="stack">' +
      '<div class="card">' +
      '<div class="profile-head">' +
      '<span class="avatar lg">' + esc(initials(u.displayName || u.username)) + '</span>' +
      '<div class="grow"><div class="profile-name">' + esc(u.displayName || u.username) + ' ' + rolePill(u.role) + '</div>' +
      '<div class="profile-handle">@' + esc(u.username) + '</div></div>' +
      '<button type="button" class="btn secondary sm" id="btn-edit-profile">' + ic('square-pen', 14) + ' 编辑显示名</button>' +
      '</div>' +
      '<hr class="divider mt-16">' +
      '<div class="info-grid mt-16">' +
      '<div class="info-item"><div class="info-label">角色权限</div><div class="info-value">' + esc(u.roleLabel) + '</div></div>' +
      '<div class="info-item"><div class="info-label">用户名</div><div class="info-value mono">' + esc(u.username) + '</div></div>' +
      '<div class="info-item"><div class="info-label">创建时间</div><div class="info-value">' + esc(fmtFull(u.createdAt)) + '</div></div>' +
      '<div class="info-item"><div class="info-label">最近登录</div><div class="info-value">' + esc(fmtFull(u.lastLoginAt)) +
      (u.lastLoginIp ? ' · <span class="mono">' + esc(u.lastLoginIp) + '</span>' : '') + '</div></div>' +
      '</div></div>' +

      '<div class="card">' +
      '<div class="card-head"><div><div class="card-title">' + ic('key-round', 16) + ' 修改密码</div>' +
      '<div class="card-desc">修改成功后需要重新登录，其他设备上的会话会同时失效</div></div></div>' +
      '<form class="settings-form" id="password-form" novalidate>' +
      '<div class="form-grid">' +
      '<div class="field span-2"><label for="pw-old">当前密码</label><div class="input-wrap">' +
      '<input class="input" id="pw-old" type="password" autocomplete="current-password" maxlength="128" placeholder="输入当前密码">' +
      '<button type="button" class="input-eye" data-eye="pw-old">' + ic('eye', 17) + '</button></div></div>' +
      '<div class="field"><label for="pw-new">新密码</label><div class="input-wrap">' +
      '<input class="input" id="pw-new" type="password" autocomplete="new-password" maxlength="128" placeholder="至少 8 位">' +
      '<button type="button" class="input-eye" data-eye="pw-new">' + ic('eye', 17) + '</button></div></div>' +
      '<div class="field"><label for="pw-new2">确认新密码</label>' +
      '<input class="input" id="pw-new2" type="password" autocomplete="new-password" maxlength="128" placeholder="再输入一次"></div>' +
      '</div>' +
      '<div class="form-error" id="pw-error" hidden></div>' +
      '<div class="form-actions"><button type="submit" class="btn primary" id="btn-save-pw">' + ic('check', 15) + ' 更新密码</button></div>' +
      '</form></div>' +

      '<div class="form-note">' + ic('shield-check', 15) +
      '<span>个人中心仅支持修改显示名与密码，不提供头像上传；登录会话保存在 HttpOnly Cookie 中，并带 CSRF 校验。</span></div>' +
      '</div>';

    $('#page-content').innerHTML = html;

    var editBtn = $('#btn-edit-profile');
    if (editBtn) editBtn.addEventListener('click', function () {
      openModal({
        title: '编辑显示名',
        narrow: true,
        body: '<div class="field"><label for="profile-display">显示名</label>' +
          '<input class="input" id="profile-display" maxlength="32" value="' + esc(state.user.displayName || '') + '" placeholder="最多 32 个字符"></div>' +
          '<div class="form-error" id="profile-error" hidden></div>',
        footer: '<button type="button" class="btn secondary" id="profile-cancel">取消</button>' +
          '<button type="button" class="btn primary" id="profile-save">保存</button>',
        onMount: function (root) {
          $('#profile-cancel', root).addEventListener('click', closeModal);
          $('#profile-save', root).addEventListener('click', async function () {
            var name = $('#profile-display', root).value.trim();
            var errEl = $('#profile-error', root);
            showFormError(errEl, '');
            if (!name) { showFormError(errEl, '显示名不能为空'); return; }
            var btn = $('#profile-save', root);
            setLoading(btn, true, '保存中…');
            try {
              var res = await api('/api/me/profile', { method: 'POST', body: { displayName: name } });
              state.user = res.user;
              closeModal();
              renderSidebar();
              loadProfile();
              toast(res.message || '资料已更新', 'success');
            } catch (e) {
              showFormError(errEl, e.message || '保存失败');
              setLoading(btn, false);
            }
          });
        },
      });
    });

    var pwForm = $('#password-form');
    if (pwForm) pwForm.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var errEl = $('#pw-error');
      showFormError(errEl, '');
      var oldPassword = $('#pw-old').value;
      var newPassword = $('#pw-new').value;
      var newPassword2 = $('#pw-new2').value;
      if (!oldPassword) { showFormError(errEl, '请输入当前密码'); return; }
      if (newPassword.length < 8) { showFormError(errEl, '新密码至少 8 位'); return; }
      if (newPassword !== newPassword2) { showFormError(errEl, '两次输入的新密码不一致'); return; }
      var btn = $('#btn-save-pw');
      setLoading(btn, true, '更新中…');
      try {
        var res = await api('/api/me/password', {
          method: 'POST', body: { oldPassword: oldPassword, newPassword: newPassword },
        });
        toast(res.message || '密码已更新，请重新登录', 'success');
        setTimeout(function () { resetToAuth('login'); }, 1100);
      } catch (e) {
        showFormError(errEl, e.message || '修改失败');
        setLoading(btn, false);
      }
    });
  }

  // ──────────────────────────── 全局事件与启动 ────────────────────────────
  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest ? ev.target.closest('[data-eye]') : null;
    if (!btn) return;
    var input = document.getElementById(btn.dataset.eye);
    if (!input) return;
    var show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    btn.innerHTML = ic(show ? 'eye-off' : 'eye', 17);
  });

  function bindGlobal() {
    var menuBtn = $('#menu-btn');
    if (menuBtn) {
      menuBtn.innerHTML = ic('menu', 19);
      menuBtn.addEventListener('click', openSidebar);
    }
    var apBtn = $('#appearance-btn');
    if (apBtn) {
      apBtn.innerHTML = ic('sparkles', 15) + ' 外观 · ' + (THEME_LABELS[state.theme] || '浅色');
      apBtn.addEventListener('click', openAppearanceModal);
    }
    var backdrop = $('#sidebar-backdrop');
    if (backdrop) backdrop.addEventListener('click', closeSidebar);
    window.addEventListener('hashchange', function () {
      if (!state.user) return;
      var page = (location.hash || '').replace(/^#\/?/, '');
      if (page && page !== state.page && canSee(page)) navigate(page);
    });
  }

  async function boot() {
    applyTheme();
    bindGlobal();
    syncAppearanceControls();
    try {
      var pub = await api('/api/public');
      if (!pub.initialized) {
        resetToAuth('setup');
        return;
      }
      var sess = await api('/api/session');
      enterApp(sess);
    } catch (e) {
      resetToAuth('login');
    } finally {
      var bootEl = $('#boot');
      if (bootEl && bootEl.parentNode) bootEl.parentNode.removeChild(bootEl);
    }
  }

  boot();
})();
