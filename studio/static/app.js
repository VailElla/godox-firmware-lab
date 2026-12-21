/* ============================================================================
 * Godox密钥工坊 · Godox Key Studio — 前端应用（零依赖、无构建）
 * 对接 studio/server.py 的 HTTP API，见 studio/API.md。
 * ========================================================================== */
(function () {
  'use strict';

  /* ------------------------------------------------------------------ 工具 */
  var $ = function (id) { return document.getElementById(id); };

  function esc(value) {
    return String(value === undefined || value === null ? '' : value)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function fmtSize(bytes) {
    if (typeof bytes !== 'number' || !isFinite(bytes)) return '—';
    if (bytes < 1024) return bytes + ' B';
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
    return (bytes / 1024 / 1024).toFixed(2) + ' MB';
  }

  function shortSha(sha, head, tail) {
    if (!sha) return '—';
    var h = head === undefined ? 8 : head;
    var t = tail === undefined ? 8 : tail;
    if (sha.length <= h + t + 1) return sha;
    return sha.slice(0, h) + '…' + sha.slice(-t);
  }

  function shortTime(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
  }

  function shortDay(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return p(d.getMonth() + 1) + '-' + p(d.getDate());
  }

  function shortClock(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return p(d.getHours()) + ':' + p(d.getMinutes());
  }

  function fmtDateTime(iso) {
    if (!iso) return '—';
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) +
      ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function ico(name, size, cls) {
    if (window.StudioIcons && typeof window.StudioIcons.svg === 'function') {
      return window.StudioIcons.svg(name, size || 16, cls);
    }
    return '';
  }

  function svg(nameOrPaths, cls, size) {
    if (ICON[nameOrPaths]) return ico(ICON[nameOrPaths], size || 16, cls);
    if (window.StudioIcons && typeof window.StudioIcons.paths === 'function' && window.StudioIcons.paths(nameOrPaths)) {
      return ico(nameOrPaths, size || 16, cls);
    }
    return '<svg class="' + (cls || '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" ' +
      'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + nameOrPaths + '</svg>';
  }

  var ICON = {
    check: 'check',
    alert: 'alert',
    download: 'download',
    zip: 'zip',
    refresh: 'refresh',
    upload: 'upload',
    copy: 'copy',
    key: 'key',
    device: 'cpu',
    clock: 'clock',
    flash: 'flash',
    trigger: 'trigger',
    book: 'book',
    close: 'close',
    cloudDownload: 'cloudDownload'
  };

  /* --------------------------------------------------------------- 状态 */
  var state = {
    mock: /(?:^|[?&])mock=1(?:&|$)/.test(window.location.search),
    loading: false,
    devices: [],
    keyRules: null,
    selected: new Set(),
    deviceFilter: 'all',
    deviceQuery: '',
    deviceOptions: {},
    compactOptions: (function () {
      try { return window.localStorage.getItem('godox_compact_opts') !== '0'; }
      catch (e) { return true; }
    })(),
    key: { text: '', hex: '', decimal: null, sync1: '', sync0: '', valid: false, checking: false },
    arSecret: (function () {
      try { return String(window.localStorage.getItem('godox_ar_secret') || '').trim(); }
      catch (e) { return ''; }
    })(),
    keyPresets: [],
    keySeq: 0,
    health: null,
    generating: false,
    fetchingFirmware: false,
    fetchingDeviceIds: {},
    fwStatus: null,
    build: null,
    history: [],
    historyExpanded: false,
    mockBuilds: [],
    wizardStep: 1,
    activeView: 'studio',
    synergy: {
      loaded: false,
      loading: false,
      scanning: false,
      bound: false,
      apk: null,
      x3usb: null,
      ble: null,
      activeGroup: 'ALL',
      scanDevices: [],
      lastPulse: null,
      brandCounter: 0
    },
    flasher: {
      bound: false,
      scanning: false,
      starting: false,
      scanWarnings: [],
      watchUsb: true,
      autoFlash: false,
      watchTimer: null,
      countdownTimer: null,
      countdownTarget: null,
      sourceMode: 'direct',
      directKind: 'patch',
      directDeviceId: '',
      directSearch: '',
      pickerOpen: false,
      pickerSeries: 'all',
      directKey: '',
      unified: {
        min_power: '1024',
        max_power: '1.1',
        anti_replay: true,
        touch_ui: true,
        led_suite: false,
        usb_trigger: true,
        tx_id: '0'
      },
      queue: [],
      done: [],
      flashedHwKeys: {},
      skippedAutoHwKeys: {},
      activeFlashTarget: null,
      devices: [],
      selectedDeviceId: '',
      token: '',
      source: '',
      firmware: null,
      compatibility: {},
      job: null,
      pollTimer: null
    }
  };

  var els = {};

  /* -------------------------------------------------------------- API 层 */
  function apiFetch(path, init) {
    if (state.mock) return mockFetch(path, init);
    var method = (init && init.method ? String(init.method) : 'GET').toUpperCase();
    var canRetry = method === 'GET' || path === '/api/key/validate';

    function runOnce(attempt) {
      return fetch(path, init).then(function (res) {
        return res.text().then(function (text) {
          var data = null;
          try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
          if (!res.ok || (data && data.ok === false)) {
            var err = new Error((data && data.error) || ('请求失败（HTTP ' + res.status + '）'));
            err.status = res.status;
            err.data = data;
            throw err;
          }
          return data;
        });
      }).catch(function (err) {
        // 浏览器网络中断 / Keep-Alive 重置导致的 TypeError: Failed to fetch
        if (!err || typeof err.status === 'undefined') {
          if (canRetry && attempt < 1) {
            return new Promise(function (resolve) { setTimeout(resolve, 160); })
              .then(function () { return runOnce(attempt + 1); });
          }
          setStatus('offline', '连接断开');
          var netErr = new Error('无法连接本地服务，请确认 OpenFlashStudio / 密钥工坊仍在运行');
          netErr.network = true;
          throw netErr;
        }
        throw err;
      });
    }
    return runOnce(0);
  }

  function apiGet(path) { return apiFetch(path, { method: 'GET' }); }

  function apiPost(path, body) {
    return apiFetch(path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    });
  }

  function apiDelete(path) { return apiFetch(path, { method: 'DELETE' }); }

  /* -------------------------------------------------------------- 键盘 */
  function isTypingTarget(el) {
    if (!el) return false;
    var tag = (el.tagName || '').toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || el.isContentEditable;
  }

  /* ----------------------------------------------------------- 状态灯 */
  function setStatus(kind, text) {
    if (!els.statusChip) return;
    els.statusChip.className = 'status-chip ' + (
      kind === 'online' ? 'is-online' : kind === 'offline' ? 'is-offline' : 'is-loading');
    els.statusText.textContent = text;
  }

  /* ------------------------------------------------------------ Toast */
  function toast(kind, title, message, timeout) {
    var root = els.toastRoot;
    if (!root) return;
    var wrap = document.createElement('div');
    wrap.className = 'toast toast-' + (kind || 'info');
    wrap.setAttribute('data-testid', 'toast');
    var icon = kind === 'success' ? 'checkCircle' : kind === 'error' ? 'alert' : 'info';
    wrap.innerHTML =
      '<span class="toast-icon">' + ico(icon, 16) + '</span>' +
      '<div class="toast-body"><strong>' + esc(title) + '</strong>' +
      (message ? '<p>' + esc(message) + '</p>' : '') + '</div>' +
      '<button type="button" class="toast-close" aria-label="关闭提示">' + ico('close', 13) + '</button>';
    wrap.querySelector('.toast-close').addEventListener('click', function () { remove(); });
    root.appendChild(wrap);
    var timer = setTimeout(remove, timeout || 6500);
    function remove() {
      clearTimeout(timer);
      if (!wrap.parentNode) return;
      wrap.classList.add('hide');
      setTimeout(function () { if (wrap.parentNode) wrap.parentNode.removeChild(wrap); }, 220);
    }
  }

  /* ------------------------------------------------------------ Modal */
  function openModal(html) {
    var root = els.modalRoot;
    root.innerHTML = '<div class="modal-backdrop" data-close="1"></div>' +
      '<div class="modal-card" role="dialog" aria-modal="true"><button type="button" class="modal-close" aria-label="关闭">' + ico('close', 14) + '</button>' +
      html + '</div>';
    root.classList.add('open');
    root.classList.add('show');
    root.querySelector('.modal-close').addEventListener('click', closeModal);
    root.querySelector('.modal-backdrop').addEventListener('click', closeModal);
    var first = root.querySelector('input, button.modal-input, select');
    if (first) setTimeout(function () { first.focus(); }, 60);
  }

  function closeModal() {
    var root = els.modalRoot;
    root.classList.remove('open');
    root.classList.remove('show');
    root.innerHTML = '';
  }

  /* -------------------------------------------------------- 设备渲染 */
  function deviceKindLabel(kind) {
    return kind === 'trigger' ? '引闪器' : '闪光灯';
  }

  function firmwareBadge(dev) {
    var fw = dev.firmware || {};
    if (!fw.present) {
      if (fw.fetchable) {
        return '<span class="device-status status-fetchable" title="' + esc(fw.official_url || '支持从Godox官网自动拉取并校验 SHA-256') + '">' +
          ico('cloudDownload', 13, 'dot') + '官网可自动拉取</span>';
      }
      return '<span class="device-status status-missing">' + ico('alert', 13, 'dot') + '缺原版固件</span>';
    }
    if (!fw.matches) {
      if (fw.fetchable) {
        return '<span class="device-status status-fetchable" title="本地校验未通过，可从Godox官网自动重新拉取">' +
          ico('cloudDownload', 13, 'dot') + '官网可自动拉取</span>';
      }
      return '<span class="device-status status-mismatch">' + ico('alert', 13, 'dot') + 'sha256 不匹配</span>';
    }
    return '<span class="device-status status-ok">' + ico('checkCircle', 13, 'dot') + '固件就绪</span>';
  }

  /* 设备分组：引闪器在前，闪光灯在后 */
  var DEVICE_GROUPS = [
    { key: 'trigger', label: '引闪器', icon: 'trigger', icoClass: 'ico-trigger', kindClass: 'kind-trigger' },
    { key: 'flash', label: '闪光灯', icon: 'flash', icoClass: 'ico-flash', kindClass: 'kind-flash' }
  ];

  /* 补丁固件版本号：全系 122 款统一为 V9.1.2（2 位段码屏机内受玻璃位宽所限显示 U-9.1 / U 91） */
  var SPEEDLITE_ID_RE = /^(v1|v480|v860|v350|tt685|tt350|it30|it32|luxmaster)/;
  function patchedFwVersion(dev) {
    if (dev && dev.patched_fw_version) return String(dev.patched_fw_version);
    return 'V9.1.2';
  }
  function isSpeedliteDev(dev) {
    if (!dev || dev.kind === 'trigger' || dev.kind === 'receiver') return false;
    return SPEEDLITE_ID_RE.test(String(dev.id || '').toLowerCase());
  }

  /* 刷入后「密钥开关」对照：来自 keypatch/devices/*.py 的补丁语义 */
  var USAGE_SWITCH = {
    x3c: { on: '快捷面板 KEY 磁贴或长按拨轮 / M / C ≈1.5 秒 → 密钥模式（打开时密钥灯嘀响一声）', tip: '补丁版 V9.1.2 · 支持 5 槽位预设保存/读取、16 分组 A-F/0-9、无线 ID 00–99 (KEY^ID) 与 1/512..1/8192 & 1/1..1.3/1；双发兼容普通灯' },
    x3s: { on: '快捷面板 KEY 磁贴或长按拨轮 / M / C ≈1.5 秒 → 密钥模式', tip: '补丁版 V9.1.2 · 支持 5 槽位预设保存/读取、16 分组 A-F/0-9、无线 ID 00–99 (KEY^ID) 与 1/512..1/8192 & 1/1..1.3/1' },
    x3pro: { on: '菜单新增独立 KEY 项或长按拨轮 ≈1.5 秒 → 密钥模式', tip: '补丁版 V9.1.2 · 全 16 分组 A-F/0-9 · 无线 ID 00–99 · 1/512..1/8192 & 1/1..1.3/1 · 原生预设与造型灯闪光' },
    x3pros: { on: '菜单新增独立 KEY 项 → ON（原版无线 ID 00–99 独立可用）', tip: '补丁版 V9.1.2 · 双发兼容普通灯 · 16 分组 A-F/0-9 · 1/512..1/8192 & 1/1..1.3/1' },
    x2ts: { on: 'X2T-S (Z01 / CM4)：MENU → C.Fn 新增独立 KEY 项 → ON（原版 BEEP 完整保留）', tip: '补丁版 V9.1.2 · 5 槽位预设保存/读取 · 掉电保存 · 16 分组 A-F/0-9 · ID 00–99 · 1/256..1/8192 & 1/1..1.3/1' },
    x2ts_v1: { on: 'X2T-S (标准版 / 非 Z01 · CM0)：MENU → C.Fn 新增独立 KEY 项 → ON', tip: '补丁版 V9.1.2 · 5 槽位预设保存/读取 · 掉电保存 · 16 分组 A-F/0-9 · ID 00–99 · 1/256..1/8192 & 1/1..1.3/1' },
    x2tc: { on: 'X2T-C (Z02)：MENU → C.Fn 新增独立 KEY 项 → ON（原版 LIGHT 背光完整保留）', tip: '补丁版 V9.1.2 · 5 槽位预设保存/读取 · 掉电保存 · 16 分组 A-F/0-9 · ID 00–99 · 1/256..1/8192 & 1/1..1.3/1' },
    ad100: { on: 'C.Fn 新增独立 KEY 项 → ON', tip: '补丁版 V9.1.2 · 改值即时生效，掉电保存 · 16 分组 A-F/0-9 · ID 00–99 · 1/1024..1.1/1' },
    ad200: { on: 'C.Fn 新增独立 KEY 项 → ON（原版功能 100% 保留）', tip: '补丁版 V9.1.2（2 位段码屏显示 U-9.1）· 改值即时生效 · 16 分组 A-F/0-9 · ID 00–99 · 1/1024..1.1/1' },
    ad200proii_mask: { on: '菜单新增独立 KEY 项 → ON（原版蒙版 MASK 完整保留）', tip: '补丁版 V9.1.2 · 16 分组 A-F/0-9 · ID 00–99 · 默认 1/1024..1.1/1 · 普通 M 可选 1/8192（实验，未测光）' },
    ad300: { on: 'C.Fn 新增独立 KEY 项 → ON（原版功能 100% 保留）', tip: '补丁版 V9.1.2（2 位段码屏显示 U-9.1）· 改值即时生效 · 16 分组 A-F/0-9 · ID 00–99 · 1/1024..1.1/1' },
    v1c: { on: 'C.Fn 新增独立 KEY 项 → ON（原版 LIGHT 完整保留）', tip: '补丁版 V9.1.2 · 无线标识 TX/RX · C.Fn 屏蔽光控 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组' },
    v1s: { on: 'C.Fn 新增独立 KEY 项 → ON（原版 LIGHT 完整保留）', tip: '补丁版 V9.1.2 · 无线标识 TX/RX · C.Fn 屏蔽光控 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组' },
    v860iiic: { on: 'C.Fn 新增独立 KEY 项 → ON（原版 LIGHT 完整保留）', tip: '补丁版 V9.1.2 · 无线标识 TX/RX · C.Fn 屏蔽光控 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组' },
    v860iiis: { on: 'C.Fn 新增独立 KEY 项 → ON（原版 LIGHT 完整保留）', tip: '补丁版 V9.1.2 · 无线标识 TX/RX · C.Fn 屏蔽光控 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组' }
  };
  var USAGE_DEFAULT = { on: '在设备 C.Fn 菜单中将独立新增的 KEY 开关设为 ON（KEY 框内可独立切换抗重放 12B SPECK）', tip: '原版菜单项 100% 保留；支持 16 分组 A-F/0-9、ID 00–99、1/1024..1.1/1 与 3 层 SPECK-64/128 抗重放' };

  function getDeviceUsage(devOrId) {
    var dev = (devOrId && typeof devOrId === 'object') ? devOrId : deviceById(devOrId);
    var id = String((dev && dev.id) || devOrId || '').toLowerCase();
    var u = dev && dev.usage;
    if (u && typeof u === 'object') {
      var onText = u.toggle || u.on || '';
      var tipParts = [];
      if (u.tip) tipParts.push(u.tip);
      else {
        if (u.indicator) tipParts.push('状态提示：' + u.indicator);
        if (u.persistence) tipParts.push('掉电保存：' + u.persistence);
        if (u.side_effect) tipParts.push(u.side_effect);
      }
      if (onText) return { on: onText, tip: tipParts.join(' · '), raw: u };
    } else if (typeof u === 'string' && u.trim()) {
      return { on: u.trim(), tip: '', raw: null };
    }
    var fb = USAGE_SWITCH[id] || USAGE_DEFAULT;
    return { on: fb.on, tip: fb.tip || '', raw: null };
  }

  function normalizeDeviceOptions(dev) {
    if (!dev || !dev.options) return [];
    if (Array.isArray(dev.options)) {
      return dev.options.filter(function (o) { return o && typeof o === 'object'; });
    }
    if (typeof dev.options === 'object') {
      return Object.keys(dev.options).map(function (k) {
        var v = dev.options[k];
        if (v && typeof v === 'object') return Object.assign({ id: k }, v);
        return { id: k, label: k, type: typeof v === 'boolean' ? 'bool' : 'text', default: v };
      });
    }
    return [];
  }

  function deviceSeriesMatch(dev, filter) {
    if (!filter || filter === 'all') return true;
    var fw = dev.firmware || {};
    if (filter === 'ready') return !!(fw.present && fw.matches);
    var hay = (String(dev.id || '') + ' ' + String(dev.model || '') + ' ' + String(dev.name || '')).toLowerCase();
    if (filter === 'x3') return /\bx3/.test(hay) || hay.indexOf('x3-') >= 0 || hay.indexOf('x3 ') >= 0;
    if (filter === 'x2t') return /\bx2t|\bx1t/.test(hay);
    if (filter === 'xpro') return /\bxpro|\bx-pro/.test(hay);
    if (filter === 'ad') return /\bad\d|\bqt|\bsk|\bdp|\bms\d/.test(hay);
    if (filter === 'v1') return /\bv1($|[^0-9])|\bv1[csnfop]|\bv100/.test(hay);
    if (filter === 'v860') return /v860|v850/.test(hay);
    if (filter === 'tt') return /\btt\d|\bv350|\bv480|\bit\d|\blux/.test(hay);
    return true;
  }

  function matchesDeviceFilter(dev) {
    if (!deviceSeriesMatch(dev, state.deviceFilter)) return false;
    var q = String(state.deviceQuery || '').trim().toLowerCase();
    if (!q) return true;
    var hay = [dev.id, dev.model, dev.name, dev.firmware_version, dev.contributor, dev.notes, dev.kind === 'trigger' ? '引闪器 trigger' : '闪光灯 flash']
      .join(' ').toLowerCase();
    return q.split(/\s+/).every(function (tok) { return hay.indexOf(tok) >= 0; });
  }

  function contribBadgeHtml(dev, compact) {
    var c = String((dev && dev.contributor) || '').trim();
    if (!c) return '';
    return '<span class="dev-contrib-badge' + (compact ? ' is-xs' : '') + '" title="由 ' + esc(c) + ' 开发功能基线并融合进 Studio">' +
      esc(c) + ' 开发</span>';
  }

  function deviceInGroup(dev, groupKey) {
    return groupKey === 'trigger' ? dev.kind === 'trigger' : dev.kind !== 'trigger';
  }

  function deviceCardHtml(dev) {
    var fw = dev.firmware || {};
    var selected = state.selected.has(dev.id);
    var isReady = !!(fw.present && fw.matches);
    var isFetchable = !isReady && !!fw.fetchable;
    var needUpload = !isReady && !isFetchable;
    var isFetchingOne = !!state.fetchingDeviceIds[dev.id] || (state.fetchingFirmware && isFetchable);
    var kindClass = dev.kind === 'trigger' ? 'kind-trigger' : 'kind-flash';
    var icoClass = dev.kind === 'trigger' ? 'ico-trigger' : 'ico-flash';
    var kindIcon = dev.kind === 'trigger' ? ICON.trigger : ICON.flash;
    var devOpts = normalizeDeviceOptions(dev);
    var pVer = patchedFwVersion(dev);
    var spLit = isSpeedliteDev(dev);
    return '' +
      '<article class="device-card' + (selected ? ' is-selected' : '') + (needUpload ? ' needs-firmware' : '') + (isFetchable ? ' is-fetchable' : '') + '"' +
      ' data-testid="device-card" data-device-id="' + esc(dev.id) + '"' +
      ' role="checkbox" aria-checked="' + (selected ? 'true' : 'false') + '" tabindex="0">' +
        '<label class="device-check" title="选择此设备">' +
          '<input type="checkbox" class="sr-only" data-testid="device-select" data-device-id="' + esc(dev.id) + '"' +
            (selected ? ' checked' : '') + ' aria-label="选择 ' + esc(dev.name) + '">' +
          '<span class="check" aria-hidden="true">' + svg(ICON.check) + '</span>' +
        '</label>' +
        '<div class="device-head">' +
          '<span class="device-kind-ico ' + icoClass + '" aria-hidden="true">' + svg(kindIcon) + '</span>' +
          '<div class="device-id">' +
            '<h3 class="device-model">' + esc(dev.model || dev.name) + '</h3>' +
            '<div class="device-sub">' +
              '<span class="kind-tag ' + kindClass + '">' + deviceKindLabel(dev.kind) + '</span>' +
              (dev.firmware_version ? '<span class="device-ver mono">' + esc(dev.firmware_version) + '</span>' : '') +
              '<span class="device-ver-patched mono" title="刷入补丁后的机内显示版本号">→ ' + esc(pVer) + '</span>' +
              contribBadgeHtml(dev, false) +
              (devOpts.length ? '<span class="device-opt-tag" title="该设备支持 ' + devOpts.length + ' 项可选固件增强">+' + devOpts.length + ' 增强</span>' : '') +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="device-cap-tags mono">' +
          '<span class="device-cap-tag">16分组 A-F/0-9</span>' +
          '<span class="device-cap-tag">ID锁 00–99</span>' +
          '<span class="device-cap-tag">1/1024</span>' +
          '<span class="device-cap-tag is-od">1.1/1</span>' +
          '<span class="device-cap-tag is-ar" title="3 层 SPECK-64/128 抗重放 (12B 白化 · 640us · 频偏 · 独立开关)">抗重放 12B</span>' +
          (spLit ? '<span class="device-cap-tag">TX/RX·屏蔽光控</span>' : '') +
        '</div>' +
        (dev.danger_warning
          ? '<div class="device-danger-banner" role="alert"><strong>' + ico('alert', 13) + ' 警示：</strong>' + esc(dev.danger_warning) + '</div>'
          : '') +
        '<p class="device-notes" title="' + esc(dev.notes || dev.name) + '">' + esc(dev.notes || dev.name) + '</p>' +
        '<div class="device-foot">' +
          firmwareBadge(dev) +
          '<span class="device-size">' + esc(fmtSize(fw.size)) + '</span>' +
        '</div>' +
        '<div class="device-meta">' +
          '<span class="sha" title="原版固件 sha256">sha ' + esc(shortSha(fw.sha256 || dev.original_sha256, 10, 8)) + '</span>' +
          (dev.base ? '<span class="device-base">' + esc(dev.base) + '</span>' : '') +
        '</div>' +
        (isFetchable
          ? '<div class="device-card-actions">' +
              '<button type="button" class="btn btn-soft btn-amber btn-xs device-fetch-one" data-device-id="' + esc(dev.id) + '"' +
                (isFetchingOne ? ' disabled' : '') + '>' +
                svg(ICON.cloudDownload) + '<span>' + (isFetchingOne ? '拉取中…' : '立即拉取') + '</span></button>' +
              '<button type="button" class="btn btn-ghost btn-xs device-upload" data-device-id="' + esc(dev.id) + '">' +
                svg(ICON.upload) + '<span>手动上传</span></button>' +
            '</div>'
          : (needUpload
            ? '<button type="button" class="btn btn-ghost btn-xs device-upload" data-device-id="' + esc(dev.id) + '">' +
              svg(ICON.upload) + '<span>上传原版固件</span></button>'
            : '')) +
      '</article>';
  }

  function bindDeviceCards() {
    Array.prototype.forEach.call(els.devicesGrid.querySelectorAll('[data-testid="device-card"]'), function (card) {
      var id = card.getAttribute('data-device-id');
      card.addEventListener('click', function (ev) {
        if (ev.target.closest('button, label, input, a')) return;
        toggleDevice(id);
      });
      card.addEventListener('keydown', function (ev) {
        if (ev.key === ' ' || ev.key === 'Enter') {
          ev.preventDefault();
          toggleDevice(id);
        }
      });
      var box = card.querySelector('[data-testid="device-select"]');
      if (box) {
        box.addEventListener('change', function () {
          setDeviceSelected(id, box.checked);
          if (box.checked) pulseCard(card);
        });
      }
      var fetchBtn = card.querySelector('.device-fetch-one');
      if (fetchBtn) {
        fetchBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          fetchSingleFirmware(id);
        });
      }
      var up = card.querySelector('.device-upload');
      if (up) {
        up.addEventListener('click', function (ev) {
          ev.stopPropagation();
          openUploadModal(deviceById(id));
        });
      }
      // 拖拽上传（缺固件的卡片）
      card.addEventListener('dragover', function (ev) {
        if (!card.classList.contains('needs-firmware') && !card.classList.contains('is-fetchable')) return;
        ev.preventDefault();
        card.classList.add('drop-target');
      });
      card.addEventListener('dragleave', function () { card.classList.remove('drop-target'); });
      card.addEventListener('drop', function (ev) {
        if (!card.classList.contains('needs-firmware') && !card.classList.contains('is-fetchable')) return;
        ev.preventDefault();
        card.classList.remove('drop-target');
        var file = ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files[0];
        if (file) uploadFirmware(deviceById(id), file);
      });
    });
  }

  function renderDevices() {
    var grid = els.devicesGrid;
    var empty = els.devicesEmpty;
    if (!state.devices.length) {
      grid.innerHTML = '';
      empty.classList.remove('hidden');
      empty.innerHTML =
        '<span class="empty-icon">' + svg(ICON.device) + '</span>' +
        '<strong>未识别到设备</strong><p>请确认 <code>keypatch/devices/</code> 中有设备模块，然后刷新。</p>';
      if (els.deviceFilterMeta) els.deviceFilterMeta.textContent = '';
      updateSelectionUI();
      return;
    }
    var visible = state.devices.filter(matchesDeviceFilter);
    if (els.deviceFilterMeta) {
      els.deviceFilterMeta.textContent = (visible.length === state.devices.length)
        ? ('共 ' + state.devices.length + ' 台')
        : ('匹配 ' + visible.length + ' / ' + state.devices.length + ' 台');
    }
    if (!visible.length) {
      grid.innerHTML = '';
      empty.classList.remove('hidden');
      empty.innerHTML =
        '<span class="empty-icon">' + svg(ICON.device) + '</span>' +
        '<strong>没有匹配的设备</strong>' +
        '<p>当前筛选条件未命中设备，可清空关键词或切回「全部」。</p>' +
        '<button type="button" class="btn btn-soft btn-sm" id="btn-reset-device-filter">重置筛选</button>';
      var rst = empty.querySelector('#btn-reset-device-filter');
      if (rst) rst.addEventListener('click', resetDeviceFilter);
      updateSelectionUI();
      return;
    }
    empty.classList.add('hidden');
    grid.innerHTML = DEVICE_GROUPS.map(function (group) {
      var list = visible.filter(function (dev) { return deviceInGroup(dev, group.key); });
      if (!list.length) return '';
      return '' +
        '<section class="device-group" data-group="' + group.key + '" aria-label="' + group.label + '">' +
          '<header class="device-group-head">' +
            '<span class="device-group-icon ' + group.icoClass + '" aria-hidden="true">' + svg(ICON[group.icon]) + '</span>' +
            '<h3>' + group.label + '</h3>' +
            '<span class="pill">' + list.length + ' 台</span>' +
            '<span class="device-group-pick" data-group-pick="' + group.key + '"></span>' +
          '</header>' +
          '<div class="device-group-grid">' + list.map(deviceCardHtml).join('') + '</div>' +
        '</section>';
    }).join('');
    bindDeviceCards();
    updateSelectionUI();
  }

  function resetDeviceFilter() {
    state.deviceFilter = 'all';
    state.deviceQuery = '';
    if (els.deviceSearch) els.deviceSearch.value = '';
    if (els.deviceSearchClear) els.deviceSearchClear.classList.add('hidden');
    if (els.deviceFilterChips) {
      Array.prototype.forEach.call(els.deviceFilterChips.querySelectorAll('[data-filter]'), function (b) {
        b.classList.toggle('is-active', b.getAttribute('data-filter') === 'all');
      });
    }
    renderDevices();
  }

  function deviceById(id) {
    for (var i = 0; i < state.devices.length; i++) {
      if (state.devices[i].id === id) return state.devices[i];
    }
    return null;
  }

  function toggleDevice(id) { setDeviceSelected(id, !state.selected.has(id)); }

  // 单选、全选、目录和预设走同一条路径。统一范围未变时保留手调选项。
  var appliedPowerRanges = new Map();
  function addSelectedDevice(id) {
    if (state.selected.has(id)) return;
    state.selected.add(id);
    var u = (state.flasher && state.flasher.unified) || {};
    var mp = String(u.min_power || '1024');
    var xp = String(u.max_power || '1.1');
    var prev = appliedPowerRanges.get(id);
    if (prev ? (prev.min !== mp || prev.max !== xp) : (mp !== '1024' || xp !== '1.1')) {
      applyPowerRangeToDevice(id, mp, xp);
    } else {
      appliedPowerRanges.set(id, { min: mp, max: xp });
    }
  }

  function setDeviceSelected(id, on) {
    if (on) {
      addSelectedDevice(id);
    } else {
      state.selected.delete(id);
    }
    var card = document.querySelector('[data-testid="device-card"][data-device-id="' + id + '"]');
    if (card) {
      card.classList.toggle('is-selected', on);
      card.setAttribute('aria-checked', on ? 'true' : 'false');
      var box = card.querySelector('[data-testid="device-select"]');
      if (box && box.checked !== on) box.checked = on;
    }
    updateSelectionUI();
  }

  function updateSelectionUI() {
    var n = state.selected.size;
    if (els.selectedBadge) els.selectedBadge.textContent = '已选 ' + n + ' 台';
    if (els.sumDevices) {
      els.sumDevices.textContent = n ? (Array.from(state.selected).map(function (id) {
        var d = deviceById(id); return d ? (d.model || d.name) : id;
      }).join(' / ')) : '—';
    }
    if (els.btnGenerate) {
      els.btnGenerate.disabled = !(n > 0 && state.key.valid) || state.generating;
    }
    if (els.btnDirectFlash) {
      els.btnDirectFlash.disabled = !(n >= 1 && state.key.valid) || state.generating;
      var dfLbl = $('direct-flash-label');
      if (dfLbl) {
        dfLbl.textContent = n > 1 ? ('导入自动连刷队列 (' + n + ' 台)') : '免导出 · 一键直刷';
      }
    }
    if (els.generateHint) {
      var autoFetchCnt = 0;
      var manualMissingCnt = 0;
      state.selected.forEach(function (id) {
        var d = deviceById(id);
        var fw = (d && d.firmware) || {};
        if (!fw.matches) {
          if (fw.fetchable) autoFetchCnt += 1;
          else manualMissingCnt += 1;
        }
      });
      if (!n) els.generateHint.textContent = '先选设备';
      else if (!state.key.valid) els.generateHint.textContent = '输入 4 位 HEX 密钥';
      else if (autoFetchCnt > 0) els.generateHint.textContent = n + ' 台（自动拉取 ' + autoFetchCnt + ' 台原版固件）';
      else if (manualMissingCnt > 0) els.generateHint.textContent = n + ' 台（' + manualMissingCnt + ' 台需上传原版固件）';
      else els.generateHint.textContent = n + ' 台就绪';
    }
    if (els.keyTarget) {
      els.keyTarget.textContent = n ? (n + ' 台') : '0 台';
      els.keyTarget.classList.toggle('is-ready', n > 0);
    }
    updateGroupPicks();
    renderDeviceOptions();
    syncWizardGates();
    syncFlowToWizard();
  }

  /* ---------- 动态渲染已选设备的增强选项（DEVICE["options"]） ---------- */
  function optionIdOf(opt) {
    return String(opt.id || opt.key || opt.name || '');
  }

  function optionDefaultOf(opt) {
    if (opt.default !== undefined) return opt.default;
    if (opt.type === 'bool' || opt.type === 'boolean') return false;
    if (Array.isArray(opt.choices) && opt.choices.length) {
      var first = opt.choices[0];
      return (first && typeof first === 'object') ? first.value : first;
    }
    return false;
  }

  function getDeviceOptionValue(devId, opt) {
    var oid = optionIdOf(opt);
    if (oid === 'led_mgr') return state.flasher.unified.led_suite === true;
    var map = state.deviceOptions[devId];
    if (map && Object.prototype.hasOwnProperty.call(map, oid)) return map[oid];
    return optionDefaultOf(opt);
  }

  function setDeviceOptionValue(devId, optId, val) {
    if (!state.deviceOptions[devId]) state.deviceOptions[devId] = {};
    state.deviceOptions[devId][optId] = val;
    updateOptionSummary();
  }

  var NATIVE_512_IDS = {
    ad200proii_mask: true,
    ad300proii: true,
    ad400proii: true,
    ad600proii: true,
    ad600bmii: true,
  };

  function applyPowerRangeToDevice(devId, minP, maxP) {
    var dev = deviceById(devId);
    var opts = normalizeDeviceOptions(dev);
    if (!opts.length) return;
    var mp = String(minP || '1024');
    var xp = String(maxP || '1.1');
    appliedPowerRanges.set(devId, { min: mp, max: xp });
    var has512 = opts.some(function (o) { return optionIdOf(o) === 'unlock_512'; });
    var isNative512 = !!NATIVE_512_IDS[String(devId || '').toLowerCase()];
    if (!state.deviceOptions[devId]) state.deviceOptions[devId] = {};
    opts.forEach(function (opt) {
      var oid = optionIdOf(opt);
      var choices = Array.isArray(opt.choices) ? opt.choices.map(function (c) {
        return String((c && typeof c === 'object') ? c.value : c);
      }) : [];
      if (oid === 'min_power' && choices.length) {
        // 「原版」的落地值按该机型 choices 实际提供的档位决定：
        //   X3 系 / X3 Pro（原版下限 1/512）的 choices 里是 stock，选 stock；
        //   16 款 X2T / XProII（原版下限 1/256）的 choices 只有 256/512/1024..、
        //   没有 stock，必须落到 "256" —— 否则该值会被机型解析层判非法并整单报错。
        var wantMin = mp;
        if (mp === 'stock') {
          wantMin = (choices.indexOf('stock') !== -1) ? 'stock' : '256';
        } else if (mp === '512' && choices.indexOf('512') === -1 && choices.indexOf('stock') !== -1) {
          wantMin = 'stock';
        }
        if (choices.indexOf(wantMin) !== -1) state.deviceOptions[devId][oid] = wantMin;
      } else if (oid === 'unlock_8192') {
        state.deviceOptions[devId][oid] = (mp === '2048' || mp === '4096' || mp === '8192');
      } else if (oid === 'unlock_1024') {
        if (mp === '1024' || mp === '2048' || mp === '4096' || mp === '8192') {
          state.deviceOptions[devId][oid] = true;
        } else if (mp === '512') {
          state.deviceOptions[devId][oid] = (!has512 && !isNative512);
        } else {
          state.deviceOptions[devId][oid] = false;
        }
      } else if (oid === 'unlock_512') {
        if (mp === 'stock') state.deviceOptions[devId][oid] = false;
        else if (mp === '512') state.deviceOptions[devId][oid] = true;
        else state.deviceOptions[devId][oid] = !!optionDefaultOf(opt);
      } else if (oid === 'overdrive_11') {
        state.deviceOptions[devId][oid] = (xp === '1.1' || xp === '1.3');
      } else if (oid === 'overdrive_level' && choices.length) {
        if (xp === 'stock' && choices.indexOf('off') !== -1) {
          state.deviceOptions[devId][oid] = 'off';
        } else {
          var wantLv = (xp === '1.3') ? '1.3' : '1.1';
          if (choices.indexOf(wantLv) !== -1) state.deviceOptions[devId][oid] = wantLv;
        }
      }
    });
  }

  function applyPowerRangeToSelected(minP, maxP) {
    Array.from(state.selected).forEach(function (devId) {
      applyPowerRangeToDevice(devId, minP, maxP);
    });
    renderDeviceOptions();
  }

  /* 按目标机型的 options 声明过滤取值：丢弃该机型不支持/已移除的键值。
     后端 normalize_options 对非法取值是整体抛错（HTTP 400），
     因此下发前必须先本地收敛，避免历史残留值把整次刷写打掉。 */
  function sanitizeDevOptionsForDevice(devId, rawOpts) {
    if (!rawOpts || typeof rawOpts !== 'object') return null;
    var opts = normalizeDeviceOptions(deviceById(devId));
    if (!opts.length) return rawOpts;  // 机型未声明 options：原样透传，交给后端判定
    var specById = {};
    opts.forEach(function (o) {
      var oid = optionIdOf(o);
      if (oid) specById[oid] = o;
    });
    var out = {};
    var kept = 0;
    Object.keys(rawOpts).forEach(function (oid) {
      var spec = specById[oid];
      if (!spec) return;  // 机型不认识的键：丢弃（否则后端 PatchError 400）
      var val = rawOpts[oid];
      var choices = Array.isArray(spec.choices) ? spec.choices.map(function (c) {
        return String((c && typeof c === 'object') ? c.value : c);
      }) : [];
      if (choices.length) {
        if (choices.indexOf(String(val)) === -1) return;  // 非法枚举值：丢弃，由后端补默认
      } else if (typeof optionDefaultOf(spec) === 'boolean') {
        val = !!val;
      }
      out[oid] = val;
      kept += 1;
    });
    return kept ? out : null;
  }

  /* 「原版」最低功率档的显示文案必须按**目标机型**判定，不能全仓写死一个数：
       - X3 系 / X3 Pro（11 款）：choices 含 stock，原版下限 1/512 → '1/512'
       - X2T / XProII（16 款）：choices 只有 256/512/1024..，无 stock，原版下限 1/256 → '1/256'
     多机型混选时没有单一名目可依，返回 '原版' 而不是猜一个数字；
     无选中、或选中的机型都没声明 min_power 时同样返回 '原版'。
     纯函数（只读 state.devices，无 DOM 依赖），供 studio/tests/probe_min_power_ui.mjs 直接校验。 */
  function stockMinLabel(devIds) {
    var ids = Array.isArray(devIds) ? devIds : [];
    var seen = {};
    ids.forEach(function (devId) {
      var opts = normalizeDeviceOptions(deviceById(devId));
      opts.forEach(function (opt) {
        if (optionIdOf(opt) !== 'min_power') return;
        var choices = Array.isArray(opt.choices) ? opt.choices.map(function (c) {
          return String((c && typeof c === 'object') ? c.value : c);
        }) : [];
        if (!choices.length) return;
        if (choices.indexOf('stock') !== -1) seen['512'] = 1;
        else if (choices.indexOf('256') !== -1) seen['256'] = 1;
      });
    });
    var keys = Object.keys(seen);
    if (keys.length !== 1) return '原版';  // 0 个：无可判定机型；2 个：混合
    return keys[0] === '512' ? '1/512' : '1/256';
  }

  function syncPowerRangeDOM() {
    var u = (state.flasher && state.flasher.unified) || {};
    var mp = String(u.min_power || '1024');
    var xp = String(u.max_power || '1.1');
    var isExpMin = (mp === '2048' || mp === '4096' || mp === '8192');
    var minEl = $('opt-min-power');
    var maxEl = $('opt-max-power');
    var badgeEl = $('opt-pwr-range-badge');
    var warn8192 = $('opt-8192-warn');
    if (minEl) {
      if (minEl.value !== mp) minEl.value = mp;
      minEl.classList.toggle('is-danger', isExpMin);
    }
    if (maxEl) {
      if (maxEl.value !== xp) maxEl.value = xp;
      maxEl.classList.toggle('is-danger', xp === '1.3');
    }
    if (badgeEl) {
      // 「原版」的数值按当前选中机型判定（stockMinLabel）：X3 系 1/512、X2T/XProII 1/256，
      // 多机型混选或无选中时只显示「原版」，不猜单一数字。
      var minTxt = (mp === 'stock') ? stockMinLabel(Array.from(state.selected)) : ('1/' + mp);
      var maxTxt = xp === 'stock' ? '1/1' : (xp + '/1');
      badgeEl.textContent = minTxt + ' ~ ' + maxTxt;
      badgeEl.classList.toggle('is-danger', xp === '1.3' || isExpMin);
    }
    if (warn8192) warn8192.classList.toggle('hidden', !isExpMin);
  }

  function setGlobalPowerRange(minP, maxP) {
    if (!state.flasher.unified) state.flasher.unified = {};
    if (minP !== undefined && minP !== null) state.flasher.unified.min_power = String(minP);
    if (maxP !== undefined && maxP !== null) state.flasher.unified.max_power = String(maxP);
    saveFlasherPrefs();
    syncPowerRangeDOM();
    if (typeof syncFlasherUnifiedDOM === 'function') syncFlasherUnifiedDOM();
    applyPowerRangeToSelected(state.flasher.unified.min_power, state.flasher.unified.max_power);
    if (typeof renderFlasherQueue === 'function') renderFlasherQueue();
    if (typeof renderFlasherCompatibility === 'function') renderFlasherCompatibility();
  }

  function collectNonDefaultOptions() {
    var out = {};
    var count = 0;
    Array.from(state.selected).forEach(function (devId) {
      var dev = deviceById(devId);
      var opts = normalizeDeviceOptions(dev);
      if (!opts.length) return;
      var changed = {};
      var hasDiff = false;
      opts.forEach(function (opt) {
        var oid = optionIdOf(opt);
        if (!oid) return;
        var defVal = optionDefaultOf(opt);
        var curVal = getDeviceOptionValue(devId, opt);
        if (curVal !== defVal) {
          changed[oid] = curVal;
          hasDiff = true;
          count += 1;
        }
      });
      if (hasDiff) out[devId] = changed;
    });
    return count > 0 ? out : null;
  }

  function riskBadgeHtml(risk) {
    var r = String(risk || '').toLowerCase();
    if (!r || r === 'none') return '';
    if (r === 'low' || r === 'safe') return '<span class="tag tag-green">低风险</span>';
    if (r === 'high' || r === 'danger') return '<span class="tag tag-bad">高风险</span>';
    if (r === 'experimental' || r === 'beta') return '<span class="tag tag-amber">实验性</span>';
    return '<span class="tag tag-amber">' + esc(risk) + '</span>';
  }

  function formatOptDefault(opt) {
    var d = optionDefaultOf(opt);
    if (typeof d === 'boolean') return d ? '开' : '关';
    return String(d);
  }

  function hasStandaloneLights(dev) {
    return normalizeDeviceOptions(dev).some(function (opt) { return optionIdOf(opt) === 'led_mgr'; });
  }

  function syncStandaloneLights() {
    var box = $('fl-cfg-led');
    if (!box) return;
    var ids = (state.flasher.queue || []).slice();
    var match = flasherSelectedDevice();
    if (match && match.match && match.match.matched_device_id) ids.push(match.match.matched_device_id);
    if (!ids.length && state.flasher.directDeviceId) ids.push(state.flasher.directDeviceId);
    var available = ids.some(function (id) { return hasStandaloneLights(deviceById(id)); });
    box.parentNode.classList.toggle('hidden', !available);
    box.disabled = !available;
    box.checked = available && state.flasher.unified.led_suite === true;
  }

  function renderDeviceOptions() {
    var root = els.deviceOptionsRoot;
    if (!root) return;
    var groups = [];
    var lampTargets = [];
    Array.from(state.selected).forEach(function (devId) {
      var dev = deviceById(devId);
      if (hasStandaloneLights(dev)) lampTargets.push(dev.model || dev.name || devId);
      var opts = normalizeDeviceOptions(dev).filter(function (opt) {
        return ['led_mgr', 'led_flash_mode', 'led_prog'].indexOf(optionIdOf(opt)) < 0;
      });
      if (dev && opts.length) groups.push({ dev: dev, opts: opts });
    });
    if (!groups.length && !lampTargets.length) {
      root.classList.add('hidden');
      root.innerHTML = '';
      updateOptionSummary();
      return;
    }
    root.classList.remove('hidden');
    root.classList.toggle('is-compact', !!state.compactOptions);
    root.innerHTML =
      '<div class="dev-options-head">' +
        '<div class="dev-options-head-left">' +
          '<span class="dev-options-title">设备增强选项</span>' +
          '<span class="dev-options-hint">' + (state.compactOptions ? '简洁样式（悬停看说明）' : '详情模式 · 默认与原版一致') + '</span>' +
        '</div>' +
        '<button type="button" class="dev-options-mode-btn" id="dev-opt-mode-toggle" aria-pressed="' + (state.compactOptions ? 'true' : 'false') + '">' +
          (state.compactOptions ? '显示详情' : '简洁样式') +
        '</button>' +
      '</div>' +
      (lampTargets.length ?
        '<label class="switch-row dev-opt-row" for="dev-standalone-lights">' +
          '<span class="switch-copy"><span class="switch-title">独立常亮灯管理</span>' +
          '<span class="switch-desc">默认关闭。闪光灯自带的造型灯不受影响。适用于 ' +
            esc(lampTargets.join('、')) + '</span></span>' +
          '<input type="checkbox" class="dev-opt-input" id="dev-standalone-lights"' +
          (state.flasher.unified.led_suite === true ? ' checked' : '') + '>' +
          '<span class="switch" aria-hidden="true"></span></label>' : '') +
      groups.map(function (g) {
        var hasOd13 = false;
        var has8192Flash = false;
        var has8192Trig = false;
        var rows = g.opts.map(function (opt) {
          var oid = optionIdOf(opt);
          var label = opt.label || opt.title || opt.name || oid;
          var desc = opt.description || opt.desc || opt.help || '';
          var defVal = optionDefaultOf(opt);
          var curVal = getDeviceOptionValue(g.dev.id, opt);
          if (oid === 'overdrive_level' && String(curVal) === '1.3') hasOd13 = true;
          if (oid === 'unlock_8192' && !!curVal) has8192Flash = true;
          if (oid === 'min_power' && (String(curVal) === '2048' || String(curVal) === '4096' || String(curVal) === '8192')) has8192Trig = true;
          var isChoice = Array.isArray(opt.choices) && opt.choices.length > 0;
          var isBool = !isChoice && (opt.type === 'bool' || opt.type === 'boolean' || typeof defVal === 'boolean');
          var controlHtml = '';
          if (isBool) {
            controlHtml =
              '<input type="checkbox" class="dev-opt-input" data-opt-dev="' + esc(g.dev.id) + '" data-opt-id="' + esc(oid) + '"' +
                (curVal ? ' checked' : '') + '>' +
              '<span class="switch" aria-hidden="true"></span>';
          } else if (isChoice) {
            controlHtml =
              '<select class="dev-opt-select" data-opt-dev="' + esc(g.dev.id) + '" data-opt-id="' + esc(oid) + '">' +
                opt.choices.map(function (c) {
                  var cv = (c && typeof c === 'object') ? c.value : c;
                  var cl = (c && typeof c === 'object') ? (c.label || c.value) : c;
                  return '<option value="' + esc(cv) + '"' + (String(curVal) === String(cv) ? ' selected' : '') + '>' + esc(cl) + '</option>';
                }).join('') +
              '</select>';
          } else {
            controlHtml =
              '<input type="text" class="dev-opt-text mono" data-opt-dev="' + esc(g.dev.id) + '" data-opt-id="' + esc(oid) + '" value="' + esc(curVal) + '">';
          }
          var rowCls = 'switch-row dev-opt-row' + (isChoice ? ' dev-opt-row-choice' : '');
          return '' +
            '<label class="' + rowCls + '"' + (desc ? ' title="' + esc(desc) + '"' : '') + '>' +
              '<span class="switch-copy">' +
                '<span class="switch-title">' + esc(label) + ' ' + riskBadgeHtml(opt.risk) +
                  ' <span class="dev-opt-def">默认:' + esc(formatOptDefault(opt)) + '</span></span>' +
                (desc ? '<span class="switch-desc">' + esc(desc) + '</span>' : '') +
              '</span>' +
              controlHtml +
            '</label>';
        }).join('');
        var od13Warn = hasOd13
          ? '<div class="dev-opt-danger-note" role="alert">' + ico('alert', 13) + ' <strong>1.3/1 娱乐超频提醒：</strong>拉长 IGBT 导通压榨余电，严禁高频连闪，烧机自负。</div>'
          : '';
        var p8192Warn = has8192Flash
          ? '<div class="dev-opt-danger-note" role="alert">' + ico('alert', 13) + ' <strong>1/4096 &amp; 1/8192 实验功能特殊提醒：</strong>极短微脉宽逼近硬件与灯管极限。若刷入后出现黑屏不开机、仅响一声无显示、按键无响应或屏幕背面芯片位置异常发热，请<strong>立即拔出电池彻底断电</strong>（切勿持续通电以防损坏主板），随后改刷关闭 1/8192 的稳定固件或原版固件，风险自担。</div>'
          : (has8192Trig
            ? '<div class="dev-opt-danger-note" role="alert">' + ico('alert', 13) + ' <strong>1/2048~1/8192 实验档位提醒：</strong>需搭配支持对应档位的闪光灯实验固件；灯端试刷如遇黑屏或主板发热请立即拔电池断电并回刷稳定版。</div>'
            : '');
        return '' +
          '<div class="dev-options-card">' +
            '<div class="dev-options-card-head">' +
              '<strong>' + esc(g.dev.model || g.dev.name) + '</strong>' +
              '<span class="mono">' + esc(g.dev.firmware_version || g.dev.id) + '</span>' +
            '</div>' +
            '<div class="switch-list">' + rows + '</div>' +
            od13Warn +
            p8192Warn +
          '</div>';
      }).join('');

    var lightBox = root.querySelector('#dev-standalone-lights');
    if (lightBox) lightBox.addEventListener('change', function () {
      state.flasher.unified.led_suite = !!lightBox.checked;
      saveFlasherPrefs();
      syncStandaloneLights();
      renderFlasherQueue();
      updateOptionSummary();
    });
    var modeBtn = root.querySelector('#dev-opt-mode-toggle');
    if (modeBtn) {
      modeBtn.addEventListener('click', function () {
        state.compactOptions = !state.compactOptions;
        try { window.localStorage.setItem('godox_compact_opts', state.compactOptions ? '1' : '0'); } catch (e) {}
        renderDeviceOptions();
      });
    }

    Array.prototype.forEach.call(root.querySelectorAll('[data-opt-dev]'), function (inp) {
      inp.addEventListener('change', function () {
        var did = inp.getAttribute('data-opt-dev');
        var oid = inp.getAttribute('data-opt-id');
        var val = inp.type === 'checkbox' ? !!inp.checked : inp.value;
        setDeviceOptionValue(did, oid, val);
        var dev = deviceById(did);
        var opts = normalizeDeviceOptions(dev);
        var hasMap = {};
        opts.forEach(function (o) { hasMap[optionIdOf(o)] = o; });
        if (oid === 'overdrive_level' && hasMap.overdrive_11) {
          setDeviceOptionValue(did, 'overdrive_11', String(val) !== 'off');
        } else if (oid === 'overdrive_11' && hasMap.overdrive_level) {
          var curLv = String(getDeviceOptionValue(did, hasMap.overdrive_level));
          if (!val) setDeviceOptionValue(did, 'overdrive_level', 'off');
          else if (curLv === 'off') setDeviceOptionValue(did, 'overdrive_level', '1.1');
        }
        if (oid === 'overdrive_level' || oid === 'overdrive_11' || oid === 'unlock_8192' || oid === 'min_power') {
          renderDeviceOptions();
        }
      });
    });
    updateOptionSummary();
  }

  /* 设备分组头的「已选 x / y」计数 */
  function updateGroupPicks() {
    var nodes = els.devicesGrid ? els.devicesGrid.querySelectorAll('[data-group-pick]') : [];
    Array.prototype.forEach.call(nodes, function (el) {
      var key = el.getAttribute('data-group-pick');
      var total = 0;
      var picked = 0;
      state.devices.forEach(function (dev) {
        if (!deviceInGroup(dev, key)) return;
        total += 1;
        if (state.selected.has(dev.id)) picked += 1;
      });
      el.textContent = '已选 ' + picked + ' / ' + total;
      el.classList.toggle('is-picked', picked > 0);
    });
  }

  /* 顶部流程条：01 选择设备 / 02 设置密钥 / 03 生成固件 */
  function setFlowStep(el, done, active) {
    if (!el) return;
    el.classList.toggle('is-done', !!done);
    el.classList.toggle('is-active', !!active && !done);
  }

  function updateFlow() {
    var n = state.selected.size;
    var keyOk = !!(state.key && state.key.valid);
    var ready = n > 0 && keyOk;
    var built = !!state.build;
    setFlowStep(els.stepDevices, n > 0, n === 0);
    setFlowStep(els.stepKey, keyOk, n > 0 && !keyOk);
    setFlowStep(els.stepBuild, built, ready && !built);
    if (els.stepDevicesNote) els.stepDevicesNote.textContent = n ? ('已选 ' + n + ' 台') : '待勾选';
    if (els.stepKeyNote) {
      els.stepKeyNote.textContent = keyOk
        ? ('0x' + String(state.key.hex || '').replace(/^0x/i, '').toUpperCase())
        : '4 位 HEX';
    }
    if (els.stepBuildNote) {
      els.stepBuildNote.textContent = built ? '可下载' : (ready ? '就绪' : '待生成');
    }
  }

  /* ------------------------------------------------------------ 密钥 */
  function normalizeKeyText(raw) {
    return String(raw || '').toUpperCase().replace(/[^0-9A-F]/g, '').slice(0, 4);
  }

  function colorKeyState(kind) {
    var field = els.keyField;
    if (!field) return;
    field.classList.remove('is-valid', 'is-invalid', 'is-checking', 'has-key');
    if (kind) field.classList.add(kind);
    if (state.key.text) field.classList.add('has-key');
  }

  function setKeyStatus(icon, text, kind) {
    if (els.keyStatusIcon) {
      els.keyStatusIcon.innerHTML = '<span class="status-dot"></span>';
    }
    if (els.keyStatusText) els.keyStatusText.textContent = text;
    colorKeyState(kind);
  }

  /* ---------------------------------------------------- 动效辅助 */
  var _reduceMotion = function () {
    return !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  };

  /* 勾选设备：卡片弹一下 + 绿色对勾入场 */
  function pulseCard(card) {
    if (!card || _reduceMotion()) return;
    card.classList.remove('just-picked');
    /* 强制回流，保证连续勾选也能重播 */
    void card.offsetWidth;
    card.classList.add('just-picked');
    setTimeout(function () { card.classList.remove('just-picked'); }, 560);
  }

  /* 密钥字符逐位跳动（每次输入让最新一位"落定"） */
  var _keyPulseTimer = null;
  function pulseKeyField() {
    if (!els.keyField || _reduceMotion()) return;
    els.keyField.classList.remove('key-typing');
    /* 强制回流，保证连续输入也能重播动画 */
    void els.keyField.offsetWidth;
    els.keyField.classList.add('key-typing');
    /* 清掉上一次的定时器，避免它把这次刚加上的类名移除 */
    if (_keyPulseTimer) clearTimeout(_keyPulseTimer);
    _keyPulseTimer = setTimeout(function () {
      if (els.keyField) els.keyField.classList.remove('key-typing');
      _keyPulseTimer = null;
    }, 420);
  }

  /* 数字翻滚：SYNC1 / SYNC0 变化时滚一下 */
  var _rollTimers = new WeakMap();
  function rollNumber(el, value) {
    if (!el) return;
    var next = (value === null || value === undefined || value === '') ? '—' : String(value);
    if (el.textContent === next) return;
    el.textContent = next;
    if (_reduceMotion()) return;
    el.classList.remove('num-roll');
    void el.offsetWidth;
    el.classList.add('num-roll');
    var old = _rollTimers.get(el);
    if (old) clearTimeout(old);
    _rollTimers.set(el, setTimeout(function () {
      el.classList.remove('num-roll');
      _rollTimers.delete(el);
    }, 420));
  }

  function setKeyStats(hex, decimal, sync1, sync0) {
    rollNumber(els.statSync1, sync1);
    rollNumber(els.statSync0, sync0);
    rollNumber(els.statDecimal, (decimal === null || decimal === undefined) ? null : decimal);
    if (els.sumKey) els.sumKey.textContent = hex || '—';
  }

  function clearKey() {
    state.key = { text: '', hex: '', decimal: null, sync1: '', sync0: '', valid: false, checking: false };
    setKeyStats('', null, '', '');
    showSuggest('');
    updateSelectionUI();
  }

  function showSuggest(suggest) {
    var box = els.keySuggest;
    if (!box) return;
    if (!suggest) { box.classList.add('hidden'); box.innerHTML = ''; return; }
    box.classList.remove('hidden');
    box.innerHTML = '建议改用 <b class="mono">' + esc(suggest) + '</b> ' +
      '<button type="button" class="btn btn-soft btn-xs" id="suggest-apply">应用</button>';
    var btn = box.querySelector('#suggest-apply');
    if (btn) btn.addEventListener('click', function () {
      setKeyInputValue(suggest.replace(/^0x/i, ''));
      validateKey();
    });
  }

  function setKeyInputValue(text) {
    if (!els.keyInput) return;
    els.keyInput.value = text;
    state.key.text = text;
    colorKeyState(state.key.text ? '' : null);
    if (typeof renderKeyPresets === 'function') renderKeyPresets();
  }

  var keyTimer = null;

  function onKeyInput() {
    var text = normalizeKeyText(els.keyInput.value);
    if (els.keyInput.value !== text) els.keyInput.value = text;
    state.key.text = text;
    if (typeof renderKeyPresets === 'function') renderKeyPresets();
    pulseKeyField();
    showSuggest('');
    if (!text) { clearKey(); setKeyStatus(null, '4 位 HEX'); return; }
    if (text.length < 4) {
      state.key.valid = false;
      setKeyStats('', null, '', '');
      setKeyStatus(null, '还需 ' + (4 - text.length) + ' 位', 'is-checking');
      updateSelectionUI();
      return;
    }
    // 本地快速校验（规则来自 /api/devices.key_rules），再请求后端确认
    var local = localValidateKey(text);
    if (local.error) {
      state.key.valid = false;
      setKeyStats('', null, '', '');
      setKeyStatus('error', local.error, 'is-invalid');
      if (local.suggest) showSuggest(local.suggest);
      updateSelectionUI();
      return;
    }
    state.key.valid = false;
    setKeyStatus(null, '正在校验密钥…', 'is-checking');
    clearTimeout(keyTimer);
    keyTimer = setTimeout(function () { validateKey(); }, 220);
  }

  function localValidateKey(text) {
    if (!/^[0-9A-F]{4}$/.test(text)) return { error: '密钥必须是 4 位十六进制（0-9、A-F）' };
    var value = parseInt(text, 16);
    var rules = state.keyRules || {};
    var forbidden = (rules.forbidden || []).map(function (x) { return String(x).toUpperCase(); });
    if (forbidden.indexOf('0X' + text) >= 0) {
      return { error: '0x' + text + ' 是保留/危险同步字', suggest: suggestFor(text) };
    }
    var publicValues = (rules.public_sync_values || []).map(function (x) { return String(x).toUpperCase(); });
    if (publicValues.indexOf('0X' + text) >= 0) {
      return { error: '0x' + text + ' 与原版 ID 同步字冲突，会破坏隔离性', suggest: suggestFor(text) };
    }
    return { value: value };
  }

  function suggestFor(text) {
    var value = parseInt(text, 16);
    if (!isFinite(value)) value = 0xD798;
    var rules = state.keyRules || {};
    var banned = {};
    (rules.forbidden || []).forEach(function (x) { banned[String(x).toUpperCase()] = 1; });
    (rules.public_sync_values || []).forEach(function (x) { banned[String(x).toUpperCase()] = 1; });
    for (var i = 1; i <= 8192; i++) {
      var cand = (value + i) & 0xFFFF;
      var hex = ('000' + cand.toString(16).toUpperCase()).slice(-4);
      if (!banned['0X' + hex]) return '0x' + hex;
    }
    return '0xD798';
  }

  function validateKey() {
    var text = state.key.text;
    if (text.length !== 4) return Promise.resolve();
    var seq = ++state.keySeq;
    state.key.checking = true;
    return apiPost('/api/key/validate', { text: text }).then(function (data) {
      if (seq !== state.keySeq) return;
      state.key.checking = false;
      state.key.valid = true;
      state.key.hex = data.key.hex;
      state.key.decimal = data.key.decimal;
      state.key.sync1 = data.key.sync1;
      state.key.sync0 = data.key.sync0;
      setKeyStats(data.key.hex, data.key.decimal, data.key.sync1, data.key.sync0);
      setKeyStatus('ok', '密钥有效', 'is-valid');
      showSuggest('');
      updateSelectionUI();
    }).catch(function (err) {
      if (seq !== state.keySeq) return;
      state.key.checking = false;
      state.key.valid = false;
      setKeyStats('', null, '', '');
      setKeyStatus('error', err.message || '密钥不合法', 'is-invalid');
      if (err.data && err.data.suggest) showSuggest(err.data.suggest);
      updateSelectionUI();
    });
  }

  function randomKey() {
    if (!els.btnRandom) return;
    els.btnRandom.disabled = true;
    apiPost('/api/key/random', {}).then(function (data) {
      setKeyInputValue(data.key.hex.replace(/^0x/i, ''));
      state.key.valid = true;
      state.key.hex = data.key.hex;
      state.key.decimal = data.key.decimal;
      state.key.sync1 = data.key.sync1;
      state.key.sync0 = data.key.sync0;
      var autoAr = false;
      if (!state.arSecret && data.ar_secret) {
        setArSecret(data.ar_secret);
        autoAr = true;
      }
      setKeyStats(data.key.hex, data.key.decimal, data.key.sync1, data.key.sync0);
      setKeyStatus('ok', autoAr ? '已生成随机密钥 + 128-bit AR 密钥' : '已生成随机密钥 · 请自行保存', 'is-valid');
      updateSelectionUI();
      toast('success', '随机密钥已生成', data.key.hex + (autoAr ? '（已同步启用 128-bit 独立 AR 密钥）' : ('（SYNC1=' + data.key.sync1 + '，SYNC0=' + data.key.sync0 + '）')));
    }).catch(function (err) {
      toast('error', '生成随机密钥失败', err.message);
    }).then(function () { els.btnRandom.disabled = false; });
  }

  function classifyArSecretLocal(raw) {
    var s = String(raw || '').trim();
    if (!s) return { level: 'legacy16', cls: 'is-legacy', label: '兼容 16-bit', shortLabel: '16-bit' };
    if (/^[0-9A-Fa-f]{32}$/.test(s)) {
      return { level: 'hex128', cls: 'is-hex128', label: '128-bit 独立加密', shortLabel: '128-bit' };
    }
    if (s.length >= 8) {
      return { level: 'passphrase', cls: 'is-passphrase', label: 'PBKDF2 口令加密', shortLabel: 'PBKDF2' };
    }
    return { level: 'weak_passphrase', cls: 'is-weak', label: '短口令 (建议 ≥8 位)', shortLabel: '短口令' };
  }

  function arSecretHexFromDigest(buf) {
    var bytes = new Uint8Array(buf);
    var out = '';
    for (var i = 0; i < 16 && i < bytes.length; i++) out += ('0' + bytes[i].toString(16)).slice(-2);
    return out.toUpperCase();
  }

  function deriveArSecretFromBytes(buf) {
    if (!buf || !buf.byteLength) return Promise.reject(new Error('文件为空，无法派生 AR 密钥'));
    if (!(window.crypto && window.crypto.subtle && window.crypto.subtle.digest)) {
      return Promise.reject(new Error('当前浏览器不支持 SHA-256；请改用 localhost/HTTPS 或手动输入 32 位 HEX'));
    }
    return window.crypto.subtle.digest('SHA-256', buf).then(arSecretHexFromDigest);
  }

  function deriveArSecretFromFile(file) {
    if (!file) return Promise.reject(new Error('未选择文件'));
    return file.arrayBuffer().then(deriveArSecretFromBytes);
  }

  function syncArSecretDOM() {
    var val = String(state.arSecret || '');
    var info = classifyArSecretLocal(val);
    var inp1 = $('ar-secret-input');
    var badge1 = $('ar-secret-badge');
    var clear1 = $('btn-ar-secret-clear');
    if (inp1 && inp1.value !== val) inp1.value = val;
    if (badge1) {
      badge1.className = 'ar-sec-badge ' + info.cls + ' mono';
      badge1.textContent = info.label;
    }
    if (clear1) clear1.classList.toggle('hidden', !val);

    var inp2 = $('fl-cfg-arsecret');
    var badge2 = $('fl-cfg-arsecret-badge');
    if (inp2 && inp2.value !== val) inp2.value = val;
    if (badge2) {
      badge2.className = 'ar-sec-badge ' + info.cls + ' mono';
      badge2.textContent = info.shortLabel;
    }
  }

  function setArSecret(raw) {
    var s = String(raw || '').trim();
    if (/^[0-9A-Fa-f]{32}$/.test(s)) s = s.toUpperCase();
    state.arSecret = s;
    try { window.localStorage.setItem('godox_ar_secret', s); } catch (e) {}
    syncArSecretDOM();
    if (typeof renderKeyPresets === 'function') renderKeyPresets();
    if (typeof renderFlasherQueue === 'function') renderFlasherQueue();
  }

  /* ------------------------------------------------------ 固件密钥本地预设 */
  var KEY_PRESETS_STORAGE = 'godox_key_presets_v1';

  function normalizePresetItem(raw) {
    if (!raw || typeof raw !== 'object') return null;
    var name = String(raw.name || '').trim().slice(0, 40);
    var keyHex = normalizeKeyText(String(raw.key || '').replace(/^0x/i, ''));
    if (!name || !keyHex) return null;
    var keyPad = ('0000' + keyHex).slice(-4);
    var arSec = String(raw.ar_secret !== undefined ? raw.ar_secret : (raw.arSecret || '')).trim();
    if (/^[0-9A-Fa-f]{32}$/.test(arSec)) arSec = arSec.toUpperCase();
    var id = String(raw.id || '').trim() || ('kp_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 6));
    return {
      id: id,
      name: name,
      key: keyPad,
      hex: '0x' + keyPad,
      ar_secret: arSec,
      updated_at: String(raw.updated_at || new Date().toISOString())
    };
  }

  function loadKeyPresetsLocal() {
    try {
      var raw = window.localStorage.getItem(KEY_PRESETS_STORAGE);
      if (!raw) return [];
      var arr = JSON.parse(raw);
      if (!Array.isArray(arr)) return [];
      var out = [];
      var seen = {};
      arr.forEach(function (item) {
        var norm = normalizePresetItem(item);
        if (norm && !seen[norm.id]) {
          seen[norm.id] = true;
          out.push(norm);
        }
      });
      return out.slice(0, 32);
    } catch (e) {
      return [];
    }
  }

  function saveKeyPresetsLocal(list) {
    try {
      window.localStorage.setItem(KEY_PRESETS_STORAGE, JSON.stringify((list || []).slice(0, 32)));
    } catch (e) {}
  }

  function currentActiveKeyHex(preferSource) {
    var fromFlasher = normalizeKeyText(state.flasher && state.flasher.directKey);
    var fromStudio = normalizeKeyText(state.key && state.key.text);
    if (preferSource === 'flasher') return fromFlasher || fromStudio;
    if (preferSource === 'studio') return fromStudio || fromFlasher;
    return state.activeView === 'flasher' ? (fromFlasher || fromStudio) : (fromStudio || fromFlasher);
  }

  function isKeyPresetActive(preset, preferSource) {
    if (!preset) return false;
    var curKey = currentActiveKeyHex(preferSource);
    if (!curKey) return false;
    var curPad = ('0000' + curKey).slice(-4);
    var curAr = String(state.arSecret || '').trim();
    var pAr = String(preset.ar_secret || '').trim();
    return curPad === preset.key && curAr === pAr;
  }

  function renderPresetChipsHtml(list, preferSource) {
    if (!list || !list.length) {
      return '<span class="key-presets-empty">暂无已存预设 · 输入密钥后点击「' +
        (preferSource === 'flasher' ? '存当前' : '存为预设') + '」即可缓存到本地</span>';
    }
    return list.map(function (p) {
      var active = isKeyPresetActive(p, preferSource);
      var arInfo = classifyArSecretLocal(p.ar_secret);
      var hasAr = !!String(p.ar_secret || '').trim();
      var tip = p.name + ' · 0x' + p.key + (hasAr ? (' · ' + arInfo.label) : ' · 兼容 16-bit（无独立 AR 密钥）') + '\n点击一键套用';
      return '' +
        '<span class="key-preset-chip' + (active ? ' is-active' : '') + '" data-kp-id="' + esc(p.id) + '">' +
          '<button type="button" class="kp-apply" data-kp-apply="' + esc(p.id) + '" title="' + esc(tip) + '">' +
            '<span class="kp-name">' + esc(p.name) + '</span>' +
            '<span class="kp-hex mono">0x' + esc(p.key) + '</span>' +
            (hasAr ? ('<span class="kp-ar" title="' + esc(arInfo.label) + '">AR</span>') : '') +
          '</button>' +
          '<button type="button" class="kp-del" data-kp-del="' + esc(p.id) + '" title="删除预设「' + esc(p.name) + '」" aria-label="删除预设 ' + esc(p.name) + '">' +
            ico('close', 11) +
          '</button>' +
        '</span>';
    }).join('');
  }

  function renderKeyPresets() {
    var list = state.keyPresets || [];
    var cnt = $('key-presets-count');
    if (cnt) cnt.textContent = list.length + ' 组';
    var root1 = $('key-preset-chips');
    if (root1) root1.innerHTML = renderPresetChipsHtml(list, 'studio');
    var root2 = $('fl-key-preset-chips');
    if (root2) root2.innerHTML = renderPresetChipsHtml(list, 'flasher');
  }

  function syncKeyPresetsFromServer() {
    state.keyPresets = loadKeyPresetsLocal();
    renderKeyPresets();
    if (state.mock) return Promise.resolve(state.keyPresets);
    return apiGet('/api/key/presets').then(function (data) {
      var remote = Array.isArray(data && data.presets) ? data.presets.map(normalizePresetItem).filter(Boolean) : [];
      var local = loadKeyPresetsLocal();
      if (remote.length) {
        // 以后端本机文件为权威源，若本地有尚未同步的旧条目则自动补存到本机文件
        var remoteByName = {};
        var remoteById = {};
        remote.forEach(function (p) { remoteById[p.id] = true; remoteByName[p.name.toLowerCase()] = true; });
        var extraLocal = local.filter(function (p) { return !remoteById[p.id] && !remoteByName[p.name.toLowerCase()]; });
        state.keyPresets = remote.concat(extraLocal).slice(0, 32);
        saveKeyPresetsLocal(state.keyPresets);
        renderKeyPresets();
        extraLocal.forEach(function (p) {
          apiPost('/api/key/presets', { id: p.id, name: p.name, key: p.key, ar_secret: p.ar_secret || '' }).catch(function () {});
        });
      } else if (local.length) {
        // 首次从旧版浏览器缓存迁移到本机持久化文件
        state.keyPresets = local;
        renderKeyPresets();
        local.slice().reverse().forEach(function (p) {
          apiPost('/api/key/presets', { id: p.id, name: p.name, key: p.key, ar_secret: p.ar_secret || '' }).catch(function () {});
        });
      }
      return state.keyPresets;
    }).catch(function () {
      return state.keyPresets;
    });
  }

  function applyKeyPreset(presetId) {
    var list = state.keyPresets || [];
    var hit = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === presetId) { hit = list[i]; break; }
    }
    if (!hit) return;
    // 1) 同步到「固件定制」步骤 02
    setKeyInputValue(hit.key);
    validateKey();
    // 2) 同步到「G1-G3 统一刷机台」
    state.flasher.directKey = hit.key;
    var flInp = $('fl-direct-key');
    if (flInp && flInp.value !== hit.key) flInp.value = hit.key;
    saveFlasherPrefs();
    // 3) 同步共享 AR 独立加密密钥（空串会安全切回兼容 16-bit，杜绝混入他人 AR 密钥）
    setArSecret(hit.ar_secret || '');
    if (typeof renderFlasherDevices === 'function') renderFlasherDevices();
    if (typeof renderFlasherCompatibility === 'function') renderFlasherCompatibility();
    if (typeof evaluateAutoFlash === 'function') evaluateAutoFlash();
    renderKeyPresets();
    var arInfo = classifyArSecretLocal(hit.ar_secret);
    toast(
      'success',
      '已切换密钥预设「' + hit.name + '」',
      '0x' + hit.key + ' · ' + arInfo.label + '（固件定制与刷机台已同步）'
    );
  }

  function deleteKeyPreset(presetId) {
    var list = state.keyPresets || [];
    var hit = null;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === presetId) { hit = list[i]; break; }
    }
    if (!hit) return;
    state.keyPresets = list.filter(function (p) { return p.id !== presetId; });
    saveKeyPresetsLocal(state.keyPresets);
    renderKeyPresets();
    if (!state.mock) {
      apiDelete('/api/key/presets/' + encodeURIComponent(presetId)).then(function (data) {
        if (data && Array.isArray(data.presets)) {
          state.keyPresets = data.presets.map(normalizePresetItem).filter(Boolean);
          saveKeyPresetsLocal(state.keyPresets);
          renderKeyPresets();
        }
      }).catch(function () {});
    }
    toast('info', '已删除密钥预设', '「' + hit.name + '」(0x' + hit.key + ') 已从本地缓存移除');
  }

  function openSaveKeyPresetModal(source) {
    var rawKey = currentActiveKeyHex(source);
    if (!rawKey) {
      toast('warning', '请先输入固件密钥', '请输入 1-4 位十六进制密钥（或点击「随机」）后再存为预设。');
      return;
    }
    var keyPad = ('0000' + rawKey).slice(-4);
    var localChk = localValidateKey(keyPad);
    if (localChk && localChk.error) {
      toast('warning', '当前密钥不可保存', localChk.error);
      return;
    }
    var arSec = String(state.arSecret || '').trim();
    var arInfo = classifyArSecretLocal(arSec);
    var existing = null;
    (state.keyPresets || []).forEach(function (p) {
      if (!existing && p.key === keyPad && String(p.ar_secret || '').trim() === arSec) existing = p;
    });
    var defaultName = existing ? existing.name : '';
    openModal(
      '<div class="modal-head">' +
        '<h3>保存固件密钥预设</h3>' +
        '<p>成对保存到本机与浏览器缓存，后续帮朋友刷机或回刷自己设备时可一键切换。</p>' +
      '</div>' +
      '<div class="modal-body">' +
        '<label class="modal-label" for="kp-name-input">预设名称</label>' +
        '<input class="modal-input" id="kp-name-input" type="text" maxlength="40" placeholder="如：我的主力灯组 / 朋友小王 / 漫展备用…" value="' + esc(defaultName) + '" autocomplete="off">' +
        '<div class="kp-modal-quick">' +
          '<button type="button" class="kp-quick-tag" data-kp-tag="我的主力">我的主力</button>' +
          '<button type="button" class="kp-quick-tag" data-kp-tag="朋友备用">朋友备用</button>' +
          '<button type="button" class="kp-quick-tag" data-kp-tag="漫展专用">漫展专用</button>' +
          '<button type="button" class="kp-quick-tag" data-kp-tag="棚拍团队">棚拍团队</button>' +
        '</div>' +
        '<div class="kp-modal-summary">' +
          '<span>16-bit 密钥：<b class="mono" style="color:#7dd3cf;">0x' + esc(keyPad) + '</b></span>' +
          '<span>AR 加密：<b class="ar-sec-badge ' + esc(arInfo.cls) + ' mono">' + esc(arInfo.label) + '</b></span>' +
        '</div>' +
        '<p class="modal-error hidden" id="kp-error"></p>' +
      '</div>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn btn-ghost" data-close-modal>取消</button>' +
        '<button type="button" class="btn btn-primary" id="kp-save-submit">保存到本地</button>' +
      '</div>'
    );
    var root = els.modalRoot;
    root.querySelector('[data-close-modal]').addEventListener('click', closeModal);
    var nameInp = root.querySelector('#kp-name-input');
    var errEl = root.querySelector('#kp-error');
    var submitBtn = root.querySelector('#kp-save-submit');
    Array.prototype.forEach.call(root.querySelectorAll('[data-kp-tag]'), function (btn) {
      btn.addEventListener('click', function () {
        if (nameInp) {
          nameInp.value = btn.getAttribute('data-kp-tag') || '';
          nameInp.focus();
        }
      });
    });
    function doSave() {
      var name = String((nameInp && nameInp.value) || '').trim();
      if (!name) {
        if (errEl) { errEl.textContent = '请先输入预设名称'; errEl.classList.remove('hidden'); }
        if (nameInp) nameInp.focus();
        return;
      }
      if (submitBtn) submitBtn.disabled = true;
      var payload = {
        id: (existing && existing.name.toLowerCase() === name.toLowerCase()) ? existing.id : undefined,
        name: name,
        key: keyPad,
        ar_secret: arSec
      };
      if (state.mock) {
        var entry = normalizePresetItem(Object.assign({}, payload, { updated_at: new Date().toISOString() }));
        var next = (state.keyPresets || []).filter(function (p) {
          return p.id !== entry.id && p.name.toLowerCase() !== entry.name.toLowerCase();
        });
        next.unshift(entry);
        state.keyPresets = next.slice(0, 32);
        saveKeyPresetsLocal(state.keyPresets);
        renderKeyPresets();
        closeModal();
        toast('success', '已保存密钥预设「' + entry.name + '」', '0x' + entry.key + ' · 已缓存到浏览器本地');
        return;
      }
      apiPost('/api/key/presets', payload).then(function (data) {
        if (data && Array.isArray(data.presets)) {
          state.keyPresets = data.presets.map(normalizePresetItem).filter(Boolean);
        } else if (data && data.preset) {
          var saved = normalizePresetItem(data.preset);
          if (saved) {
            state.keyPresets = [saved].concat((state.keyPresets || []).filter(function (p) { return p.id !== saved.id; })).slice(0, 32);
          }
        }
        saveKeyPresetsLocal(state.keyPresets);
        renderKeyPresets();
        closeModal();
        toast('success', '已保存密钥预设「' + name + '」', '0x' + keyPad + ' · ' + arInfo.label + '（本机与浏览器已双份缓存）');
      }).catch(function (err) {
        if (errEl) { errEl.textContent = err.message || '保存失败'; errEl.classList.remove('hidden'); }
      }).then(function () {
        if (submitBtn) submitBtn.disabled = false;
      });
    }
    if (submitBtn) submitBtn.addEventListener('click', doSave);
    if (nameInp) {
      nameInp.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') doSave(); });
    }
  }

  function bindKeyPresetClicks(containerEl) {
    if (!containerEl) return;
    containerEl.addEventListener('click', function (ev) {
      var delBtn = ev.target.closest && ev.target.closest('[data-kp-del]');
      if (delBtn) {
        ev.stopPropagation();
        deleteKeyPreset(delBtn.getAttribute('data-kp-del'));
        return;
      }
      var applyBtn = ev.target.closest && ev.target.closest('[data-kp-apply]');
      if (applyBtn) {
        applyKeyPreset(applyBtn.getAttribute('data-kp-apply'));
      }
    });
  }

  function requestRandomArSecret() {
    apiPost('/api/key/random-ar', {}).then(function (data) {
      var sec = (data && data.ar_secret) || '';
      if (sec) {
        setArSecret(sec);
        toast('success', '已生成 128-bit 独立 AR 密钥', '所有开启 AR 的灯具与引闪器需刷入同一份 AR 密钥，请妥善保存。');
      }
    }).catch(function (err) {
      toast('error', '生成 AR 密钥失败', err.message || '');
    });
  }

  function openDeriveModal() {
    openModal(
      '<div class="modal-head"><h3>口令派生密钥</h3></div>' +
      '<div class="modal-body">' +
        '<label class="modal-label" for="derive-input">口令</label>' +
        '<input class="modal-input" id="derive-input" type="text" placeholder="输入自定义口令（建议 ≥8 位）…" autocomplete="off">' +
        '<label class="fl-opt-toggle" style="margin-top:10px;"><input type="checkbox" id="derive-ar-sync" checked><span>同时将此口令用于 AR 独立加密（PBKDF2 100,000 轮，防离线破解）</span></label>' +
        '<p class="modal-error hidden" id="derive-error"></p>' +
      '</div>' +
      '<div class="modal-actions"><button type="button" class="btn btn-ghost" data-close-modal>取消</button>' +
        '<button type="button" class="btn btn-primary" id="derive-submit">派生</button></div>'
    );
    var root = els.modalRoot;
    root.querySelector('[data-close-modal]').addEventListener('click', closeModal);
    var input = root.querySelector('#derive-input');
    var arSyncBox = root.querySelector('#derive-ar-sync');
    var errorEl = root.querySelector('#derive-error');
    var submit = root.querySelector('#derive-submit');
    function run() {
      var pass = (input.value || '').trim();
      if (!pass) { errorEl.textContent = '请先输入一句话密码'; errorEl.classList.remove('hidden'); return; }
      submit.disabled = true;
      apiPost('/api/key/derive', { passphrase: pass }).then(function (data) {
        var syncAr = !!(arSyncBox && arSyncBox.checked);
        closeModal();
        setKeyInputValue(data.key.hex.replace(/^0x/i, ''));
        state.key.valid = true;
        state.key.hex = data.key.hex;
        state.key.decimal = data.key.decimal;
        state.key.sync1 = data.key.sync1;
        state.key.sync0 = data.key.sync0;
        if (syncAr) setArSecret(pass);
        setKeyStats(data.key.hex, data.key.decimal, data.key.sync1, data.key.sync0);
        setKeyStatus('ok', '由密码生成 · ' + data.key.hex + (syncAr ? ' + PBKDF2 AR 加密' : ''), 'is-valid');
        updateSelectionUI();
      }).catch(function (err) {
        errorEl.textContent = err.message || '生成失败';
        errorEl.classList.remove('hidden');
      }).then(function () { submit.disabled = false; });
    }
    submit.addEventListener('click', run);
    input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') run(); });
  }

  /* ------------------------------------------------------ 密钥规则面板 */
  function renderKeyRules(rules) {
    if (!rules) return;
    if (els.rulesNote && rules.note) els.rulesNote.textContent = rules.note;
    if (els.forbiddenChips) {
      els.forbiddenChips.innerHTML = (rules.forbidden || []).map(function (v) {
        return '<span class="chip chip-danger mono">' + esc(v) + '</span>';
      }).join('');
    }
    if (els.publicChips) {
      els.publicChips.innerHTML = (rules.public_sync_values || []).map(function (v) {
        return '<span class="chip mono">' + esc(v) + '</span>';
      }).join('');
    }
  }

  /* ----------------------------------------------------------- 固件上传 */
  function openUploadModal(dev) {
    if (!dev) return;
    openModal(
      '<div class="modal-head"><h3>上传 ' + esc(dev.model || dev.name) + ' 原版固件</h3>' +
        '<p>文件会被校验 sha256（只接受原版版本），保存在 <code>' + esc((dev.firmware || {}).path || '') + '</code>。</p></div>' +
      '<div class="modal-body">' +
        '<div class="drop-hint" id="upload-drop"><span>' + svg(ICON.upload) + '</span>' +
          '<strong>点击选择或拖拽 .bin 文件到这里</strong></div>' +
        '<input type="file" id="upload-file" accept=".bin,application/octet-stream" class="sr-only">' +
        '<p class="modal-error hidden" id="upload-error"></p>' +
      '</div>' +
      '<div class="modal-actions"><button type="button" class="btn btn-ghost" data-close-modal>取消</button></div>'
    );
    var root = els.modalRoot;
    root.querySelector('[data-close-modal]').addEventListener('click', closeModal);
    var fileInput = root.querySelector('#upload-file');
    var drop = root.querySelector('#upload-drop');
    var errorEl = root.querySelector('#upload-error');
    drop.addEventListener('click', function () { fileInput.click(); });
    fileInput.addEventListener('change', function () {
      if (fileInput.files && fileInput.files[0]) uploadFirmware(dev, fileInput.files[0]);
    });
    drop.addEventListener('dragover', function (ev) { ev.preventDefault(); drop.classList.add('drop-target'); });
    drop.addEventListener('dragleave', function () { drop.classList.remove('drop-target'); });
    drop.addEventListener('drop', function (ev) {
      ev.preventDefault();
      var file = ev.dataTransfer.files && ev.dataTransfer.files[0];
      if (file) uploadFirmware(dev, file);
    });
    function showError(msg) { errorEl.textContent = msg; errorEl.classList.remove('hidden'); }
    // 供 uploadFirmware 使用
    dev.__showUploadError = showError;
  }

  function uploadFirmware(dev, file) {
    if (!dev) return;
    if (!/\.bin$/i.test(file.name)) {
      if (dev.__showUploadError) dev.__showUploadError('请选择 .bin 原版固件文件');
      else toast('error', '文件类型不正确', '请选择 .bin 原版固件');
      return;
    }
    var reader = new FileReader();
    reader.onload = function () {
      apiFetch('/api/firmware/upload?device=' + encodeURIComponent(dev.id), {
        method: 'POST',
        headers: { 'Content-Type': 'application/octet-stream', 'X-Filename': file.name },
        body: reader.result
      }).then(function () {
        closeModal();
        toast('success', '固件上传成功', (dev.model || dev.id) + ' 已就位，可以生成固件了。');
        loadDevices();
      }).catch(function (err) {
        var msg = err.message || '上传失败';
        if (err.data && err.data.expected) {
          msg += '\n期望 sha256：' + err.data.expected + '\n实际 sha256：' + err.data.actual;
        }
        if (dev.__showUploadError) dev.__showUploadError(msg);
        else toast('error', '固件上传失败', msg);
      });
    };
    reader.onerror = function () {
      toast('error', '读取文件失败', file.name);
    };
    reader.readAsArrayBuffer(file);
  }

  /* --------------------------------------------------------- 自动拉取官网固件 */
  function updateFwSyncStatus(overrideText, kind) {
    var statusEl = els.fwSyncStatus;
    var btn = els.btnAutoFetch;
    var lbl = els.btnAutoFetchLabel;
    var total = state.devices.length;
    var ready = 0;
    var fetchableMissing = 0;
    state.devices.forEach(function (d) {
      var fw = d.firmware || {};
      if (fw.present && fw.matches) ready += 1;
      else if (fw.fetchable) fetchableMissing += 1;
    });
    if (btn) btn.disabled = !!state.fetchingFirmware;
    if (lbl) {
      lbl.textContent = state.fetchingFirmware
        ? '正在拉取…'
        : (fetchableMissing > 0 ? ('拉取官方固件 (' + fetchableMissing + ')') : '拉取官方固件');
    }
    if (!statusEl) return;
    if (!total && !overrideText) {
      statusEl.classList.add('hidden');
      return;
    }
    statusEl.classList.remove('hidden', 'is-ok', 'is-warn', 'is-busy');
    if (overrideText) {
      statusEl.textContent = overrideText;
      statusEl.classList.add(kind === 'ok' ? 'is-ok' : (kind === 'busy' ? 'is-busy' : 'is-warn'));
      return;
    }
    if (ready === total && total > 0) {
      statusEl.textContent = '已就绪 ' + ready + '/' + total;
      statusEl.classList.add('is-ok');
    } else if (fetchableMissing > 0) {
      statusEl.textContent = '已就绪 ' + ready + '/' + total + ' · 可自动拉取 ' + fetchableMissing;
      statusEl.classList.add('is-warn');
    } else {
      statusEl.textContent = '已就绪 ' + ready + '/' + total;
      statusEl.classList.add('is-warn');
    }
  }

  function fetchSingleFirmware(deviceId) {
    if (!deviceId || state.fetchingDeviceIds[deviceId] || state.fetchingFirmware) return;
    state.fetchingDeviceIds[deviceId] = true;
    renderDevices();
    updateFwSyncStatus('正在从Godox官网拉取 ' + deviceId + '...', 'busy');
    apiPost('/api/firmware/fetch', { devices: [deviceId], force: false }).then(function (res) {
      delete state.fetchingDeviceIds[deviceId];
      var okCnt = Number(res.downloaded || 0) + Number(res.already_ready || 0);
      var failCnt = Number(res.failed || 0);
      return loadDevices().then(function () {
        if (failCnt > 0) {
          toast('warning', '固件拉取未完全成功', deviceId + ' 拉取失败，可尝试手动上传 .bin。');
        } else {
          toast('success', '官方固件已就绪', deviceId + (okCnt ? ' 已校验 SHA-256 并写入本地。' : ' 已完成同步。'));
        }
      });
    }).catch(function (err) {
      delete state.fetchingDeviceIds[deviceId];
      renderDevices();
      updateFwSyncStatus();
      toast('error', '拉取官方固件失败', err.message || '请稍后重试或手动上传 .bin');
    });
  }

  function autoFetchFirmware() {
    if (state.fetchingFirmware) return;
    var missingCount = 0;
    var fetchableMissing = 0;
    state.devices.forEach(function (d) {
      var fw = d.firmware || {};
      if (!fw.present || !fw.matches) {
        missingCount += 1;
        if (fw.fetchable) fetchableMissing += 1;
      }
    });
    if (missingCount === 0) {
      state.fetchingFirmware = true;
      updateFwSyncStatus('正在核对固件状态...', 'busy');
      apiGet('/api/firmware/status').then(function (st) {
        state.fetchingFirmware = false;
        state.fwStatus = st;
        var total = st.total != null ? st.total : state.devices.length;
        var ready = st.ready != null ? st.ready : total;
        updateFwSyncStatus('已就绪 ' + ready + '/' + total, ready === total ? 'ok' : 'warn');
        toast('success', '固件已全部就绪', '已就绪 ' + ready + '/' + total + ' 台设备原版固件。');
      }).catch(function () {
        state.fetchingFirmware = false;
        updateFwSyncStatus();
        toast('info', '固件状态同步完成', '当前 ' + state.devices.length + ' 台设备原版固件均已就绪。');
      });
      return;
    }

    state.fetchingFirmware = true;
    updateFwSyncStatus('正在从Godox官网拉取...', 'busy');
    renderDevices();
    apiPost('/api/firmware/fetch', { devices: 'missing', force: false }).then(function (res) {
      state.fetchingFirmware = false;
      var downloaded = Number(res.downloaded || 0);
      var ready = res.ready != null ? res.ready : state.devices.length;
      var total = res.total != null ? res.total : state.devices.length;
      var failed = Number(res.failed || 0);
      return loadDevices().then(function () {
        updateFwSyncStatus('已就绪 ' + ready + '/' + total, failed === 0 && ready === total ? 'ok' : 'warn');
        if (failed > 0) {
          toast('warning', '部分官方固件拉取失败', '本次下载 ' + downloaded + ' 台，失败 ' + failed + ' 台。');
        } else {
          toast('success', '官方固件拉取完成', '新增下载 ' + downloaded + ' 台，当前就绪 ' + ready + '/' + total + '。');
        }
      });
    }).catch(function (err) {
      state.fetchingFirmware = false;
      renderDevices();
      updateFwSyncStatus();
      var hint = fetchableMissing > 0 ? (err.message || '拉取失败') : '后端暂不支持自动拉取或暂无可拉取镜像';
      toast('error', '拉取官方固件失败', hint);
    });
  }

  /* ------------------------------------------------------------- 生成 */
  function setGenerating(on) {
    state.generating = on;
    if (els.generateSpinner) els.generateSpinner.classList.toggle('hidden', !on);
    if (els.btnGenerate) {
      els.btnGenerate.disabled = on || !(state.selected.size > 0 && state.key.valid);
      els.btnGenerate.classList.toggle('spinning', on);
    }
    if (els.btnDirectFlash) {
      els.btnDirectFlash.disabled = on || !(state.selected.size === 1 && state.key.valid);
    }
    if (els.generateLabel) els.generateLabel.textContent = on ? '正在生成…' : '生成并导出';
    syncWizardGates();
  }

  function renderProgress(hasAutoFetch) {
    if (!els.panelResult) return;
    els.panelResult.classList.remove('hidden');
    if (els.resultPill) els.resultPill.textContent = '生成中';
    if (els.resultActions) els.resultActions.innerHTML = '';
    if (els.resultRoot) {
      els.resultRoot.innerHTML =
        '<div class="progress-card">' +
          '<div class="progress-head">' +
            '<span class="spinner-lg spinning" aria-hidden="true"></span>' +
            '<div><h3>正在生成固件…</h3><p class="progress-note">' +
              (hasAutoFetch ? '含缺失原版固件自动从Godox官网拉取、SHA-256 校验、补丁与打包，请稍候。' : '补丁、打包与离线验证在服务端完成，请稍候。') +
            '</p></div>' +
          '</div>' +
          '<ul class="progress-steps" id="progress-steps">' +
            '<li class="progress-step is-done" data-step="0"><span class="step-dot"></span>校验密钥</li>' +
            '<li class="progress-step" data-step="1"><span class="step-dot"></span>' + (hasAutoFetch ? '拉取并校验原版固件' : '读取原版固件') + '</li>' +
            '<li class="progress-step" data-step="2"><span class="step-dot"></span>原位打补丁</li>' +
            '<li class="progress-step" data-step="3"><span class="step-dot"></span>验证并导出</li>' +
          '</ul>' +
        '</div>';
      var steps = els.resultRoot.querySelectorAll('.progress-step');
      var i = 0;
      var timer = setInterval(function () {
        i += 1;
        if (i >= steps.length || !document.body.contains(steps[0])) { clearInterval(timer); return; }
        steps[i].classList.add('is-done');
      }, 900);
      state._progressTimer = timer;
    }
  }

  function generate() {
    if (state.generating) return;
    if (!state.selected.size) { toast('warning', '还没有选择设备', '请至少勾选一台设备。'); return; }
    if (!state.key.valid) { toast('warning', '密钥不合法', '请输入合法的 4 位十六进制密钥。'); return; }
    var hasAutoFetch = Array.from(state.selected).some(function (id) {
      var d = deviceById(id);
      var fw = (d && d.firmware) || {};
      return !fw.matches && !!fw.fetchable;
    });
    setGenerating(true);
    renderProgress(hasAutoFetch);
    gotoStep(3, { silent: true });
    var body = {
      key: state.key.hex,
      ar_secret: state.arSecret || '',
      devices: Array.from(state.selected),
      verify: els.optVerify ? els.optVerify.checked : true,
      container: els.optContainer ? els.optContainer.checked : false,
      auto_fetch: true
    };
    var activeOpts = collectNonDefaultOptions();
    if (activeOpts) body.options = activeOpts;
    apiPost('/api/generate', body).then(function (data) {
      if (state._progressTimer) clearInterval(state._progressTimer);
      var fetchedList = (data && data.fetched) || (data && data.build && data.build.fetched) || [];
      state.build = data.build;
      if (fetchedList.length && state.build) state.build.fetched = fetchedList;
      renderBuild(data.build);
      loadHistory();
      if (fetchedList.length) loadDevices().catch(function () {});
      gotoStep(3);
      var msg = fetchedList.length
        ? ('自动拉取 ' + fetchedList.length + ' 台官网原版固件并生成 ' + data.build.files.length + ' 个文件。')
        : (data.build.files.length + ' 个文件，向下查看下载与刷写步骤。');
      toast('success', '固件生成完成', msg);
    }).catch(function (err) {
      if (state._progressTimer) clearInterval(state._progressTimer);
      renderGenerateError(err);
      toast('error', '生成失败', err.message);
    }).then(function () {
      setGenerating(false);
    });
  }

  function renderGenerateError(err) {
    if (!els.panelResult) return;
    els.panelResult.classList.remove('hidden');
    if (els.resultPill) els.resultPill.textContent = '失败';
    if (els.resultActions) els.resultActions.innerHTML = '';
    if (els.resultRoot) {
      els.resultRoot.innerHTML =
        '<div class="result-error">' +
          '<span class="result-error-icon">' + svg(ICON.alert) + '</span>' +
          '<div><h3>生成失败</h3><p>' + esc(err.message || '未知错误') + '</p>' +
            '<div class="result-error-actions"><button type="button" class="btn btn-soft btn-sm" id="retry-generate">重试</button></div>' +
          '</div>' +
        '</div>';
      var retry = els.resultRoot.querySelector('#retry-generate');
      if (retry) retry.addEventListener('click', generate);
    }
  }

  function patchLogTable(log) {
    if (!log || !log.length) return '<p class="detail-count">无补丁点记录</p>';
    return '<div class="patch-table-wrap"><table class="patch-table"><thead><tr>' +
      '<th>地址</th><th>偏移</th><th>原字节</th><th>新字节</th><th>说明</th></tr></thead><tbody>' +
      log.map(function (p) {
        return '<tr><td>' + esc(p.addr || '') + '</td>' +
          '<td>' + (typeof p.offset === 'number' ? '0x' + p.offset.toString(16).toUpperCase() : '') + '</td>' +
          '<td>' + esc(p.before || '') + '</td><td>' + esc(p.after || '') + '</td>' +
          '<td>' + esc(p.desc || '') + '</td></tr>';
      }).join('') + '</tbody></table></div>';
  }

  function verifyList(results) {
    if (!results || !results.length) return '<p class="detail-count">未执行离线验证</p>';
    return '<ul class="verify-list">' + results.map(function (r) {
      return '<li class="verify-item"><span class="verify-badge ' + (r.ok ? 'pass' : 'fail') + '">' +
        (r.ok ? 'PASS' : 'FAIL') + '</span><span>' + esc(r.msg || '') + '</span></li>';
    }).join('') + '</ul>';
  }

  /* 刷入后使用教程：通用步骤 + 按本次生成设备生成的密钥开关对照表 */
  function usageDeviceCard(file) {
    var dev = deviceById(file.device);
    var name = (dev && (dev.model || dev.name)) || file.name || file.device;
    var isTrigger = !!(dev && dev.kind === 'trigger');
    var usage = getDeviceUsage(dev || file.device);
    return '' +
      '<div class="usage-device">' +
        '<div class="usage-device-head">' +
          '<span class="usage-device-name">' + esc(name) + '</span>' +
          '<span class="kind-tag ' + (isTrigger ? 'kind-trigger' : 'kind-flash') + '">' +
            (isTrigger ? '引闪器' : '闪光灯') + '</span>' +
        '</div>' +
        '<span class="usage-device-switch">' + esc(usage.on) + '</span>' +
        (usage.tip ? '<span class="usage-device-tip">' + esc(usage.tip) + '</span>' : '') +
      '</div>';
  }

  function renderUsageGuide(build) {
    var files = (build.files || []).slice();
    if (!files.length) return '';
    // 引闪器在前、闪光灯在后，与设备选择区顺序一致
    var rank = function (file) {
      var dev = deviceById(file.device);
      return dev && dev.kind === 'trigger' ? 0 : 1;
    };
    files.sort(function (a, b) { return rank(a) - rank(b); });
    return '' +
      '<section class="usage-guide" aria-labelledby="usage-title">' +
        '<header class="usage-head">' +
          '<span class="usage-icon" aria-hidden="true">' + ico('book', 16) + '</span>' +
          '<div class="usage-heading">' +
            '<h3 id="usage-title">实机开关对照</h3>' +
            '<div class="usage-flow-pills mono">' +
              '<span>01 G3 刷入 .bin</span>' +
              '<span>02 开启密钥开关</span>' +
              '<span>03 同 CH 实拍</span>' +
              '<span>04 原版可回滚</span>' +
            '</div>' +
          '</div>' +
        '</header>' +
        '<div class="usage-switch">' +
          '<div class="usage-devices">' + files.map(usageDeviceCard).join('') + '</div>' +
        '</div>' +
      '</section>';
  }

  /* 教程步骤依次点亮：逐个加 is-in，形成「小动画」 */
  function playUsageAnimation() {
    var list = document.querySelector('.usage-steps');
    if (!list) return;
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      list.classList.remove('is-animating');
      Array.prototype.forEach.call(list.children, function (li) { li.classList.add('is-in'); });
      return;
    }
    var items = Array.prototype.slice.call(list.children);
    /* 先挂上动画态（此时才隐藏），再逐个点亮；即使中途出错也保证最终可见 */
    list.classList.add('is-animating');
    items.forEach(function (li) { li.classList.remove('is-in'); });
    items.forEach(function (li, i) {
      setTimeout(function () { li.classList.add('is-in'); }, 140 + i * 190);
    });
    /* 保险：无论如何，动画结束后全部可见并解除隐藏态 */
    setTimeout(function () {
      items.forEach(function (li) { li.classList.add('is-in'); });
      list.classList.remove('is-animating');
    }, 140 + items.length * 190 + 600);
  }

  /* 生成成功的一次性庆祝动画（缩放对勾 + 光环） */
  function playSuccessBurst() {
    var host = els.panelResult;
    if (!host) return;
    var old = host.querySelector('.success-burst');
    if (old) old.parentNode.removeChild(old);
    var el = document.createElement('div');
    el.className = 'success-burst';
    el.setAttribute('aria-hidden', 'true');
    el.innerHTML =
      '<span class="success-ring"></span>' +
      '<span class="success-check">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" ' +
        'stroke-linecap="round" stroke-linejoin="round"><path d="m5 12.5 4.6 4.6L19 7.4"/></svg>' +
      '</span>';
    host.appendChild(el);
    setTimeout(function () {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 1600);
  }

  function renderBuild(build) {
    if (!els.panelResult) return;
    els.panelResult.classList.remove('hidden');
    var verifyAll = [];
    build.files.forEach(function (f) {
      (f.verify_results || []).forEach(function (r) { verifyAll.push(r.ok); });
    });
    var verifyOk = verifyAll.length > 0 && verifyAll.every(Boolean);
    if (els.resultPill) {
      els.resultPill.textContent = build.files.length + ' 个文件';
      els.resultPill.className = 'pill ' + (verifyOk ? 'pill-amber' : '');
    }
    if (els.resultActions) {
      els.resultActions.innerHTML = build.zip
        ? '<a class="btn btn-primary btn-zip-big" href="' + esc(build.zip) + '" download>' +
          svg(ICON.zip) + '<span>下载全部 ZIP</span></a>'
        : '';
    }
    var keyText = build.key && build.key.hex ? build.key.hex : '';
    var filesHtml = build.files.map(function (f) {
      var badge = f.verify_results && f.verify_results.length
        ? (f.verify_results.every(function (r) { return r.ok; })
          ? '<span class="verify-badge pass">PASS</span>'
          : '<span class="verify-badge fail">FAIL</span>')
        : '';
      return '' +
        '<div class="file-card" data-testid="result-file" data-device-id="' + esc(f.device) + '">' +
          '<div class="file-card-head" role="button" tabindex="0" aria-expanded="false" ' +
            'title="点击展开完整信息">' +
            '<div class="file-name-wrap">' +
              '<div class="file-kind">' + esc(f.name || f.device) + '</div>' +
              '<div class="file-name mono">' + esc(f.filename) + '</div>' +
            '</div>' +
            '<div class="file-head-meta">' +
              '<span class="file-size mono">' + esc(fmtSize(f.size)) + '</span>' +
              badge +
              '<span class="file-toggle-hint" aria-hidden="true">展开</span>' +
            '</div>' +
            '<div class="file-actions">' +
              '<button type="button" class="btn btn-primary btn-sm btn-file-flash" data-build-id="' + esc(build.id) + '" data-filename="' + esc(f.filename) + '" title="送入 G1-G3 刷机台直刷">' + ico('usb', 14) + '<span>直刷</span></button>' +
              '<a class="btn btn-soft btn-sm" data-testid="download-link" href="' + esc(f.download || '#') + '"' +
                ' download title="下载固件">' + svg(ICON.download) + '<span>下载固件</span></a>' +
            '</div>' +
          '</div>' +
          '<div class="file-body">' +
          '<div class="file-meta">' +
            '<span class="file-meta-item">大小 <b class="mono">' + esc(fmtSize(f.size)) + '</b></span>' +
            '<span class="file-meta-item">补丁点 <b class="mono">' + esc(f.patch_count || 0) + '</b></span>' +
            '<span class="file-meta-item">验证 ' + badge + '</span>' +
          '</div>' +
          '<div class="file-sha">' +
            '<span class="sha-label">sha256</span><code class="mono">' + esc(f.sha256 || '') + '</code>' +
            '<button type="button" class="copy-btn" data-copy="' + esc(f.sha256 || '') + '">' +
              svg(ICON.copy) + '<span>复制</span></button>' +
          '</div>' +
          '<details class="detail"><summary>补丁点明细（' + esc(f.patch_count || 0) + '）</summary>' +
            patchLogTable(f.patch_log) + '</details>' +
          '<details class="detail"><summary>离线验证（' +
            ((f.verify_results || []).filter(function (r) { return r.ok; }).length) + '/' +
            (f.verify_results || []).length + '）</summary>' + verifyList(f.verify_results) + '</details>' +
          (f.warnings && f.warnings.length
            ? '<ul class="warn-list">' + f.warnings.map(function (w) {
              return '<li>' + esc(w) + '</li>';
            }).join('') + '</ul>'
            : '') +
          (f.extra_files && f.extra_files.length
            ? '<div class="file-meta"><span class="file-meta-item">额外文件：' +
              f.extra_files.map(function (n) {
                return '<a class="file-chip mono" href="/api/builds/' + encodeURIComponent(build.id) + '/' +
                  encodeURIComponent(n) + '" download>' + esc(n) + '</a>';
              }).join(' ') + '</span></div>'
            : '') +
          '</div>' +
        '</div>';
    }).join('');

    els.resultRoot.innerHTML =
      '<div class="build-head">' +
        '<div class="build-head-main">' +
          '<div class="build-title-row"><h3>生成完成</h3><span class="pill mono">' + esc(build.id) + '</span>' +
            (build.ar_security && build.ar_security.fingerprint
              ? ('<span class="badge badge-green">' + ico('shieldCheck', 12) + '<span>AR 加密 · ' + esc(build.ar_security.label) + ' (s' + esc(build.ar_security.fingerprint) + ')</span></span>')
              : '') +
            (build.fetched && build.fetched.length ? ('<span class="badge badge-green">' + ico('cloudDownload', 12) + '<span>自动拉取 ' + esc(build.fetched.length) + ' 台原版固件</span></span>') : '') +
          '</div>' +
          '<p class="build-meta">密钥 <b class="mono">' + esc(keyText) + '</b> · ' +
            esc(build.files.length) + ' 个文件 · <span class="build-time">' + esc(fmtDateTime(build.created)) + '</span></p>' +
        '</div>' +
        '<div class="build-head-tools">' +
          '<button type="button" class="btn btn-soft btn-sm" id="btn-build-to-catalog">' + ico('shieldCheck', 14) + '<span>查看功能与影响</span></button>' +
        '</div>' +
      '</div>' +
      '<div class="file-list">' + filesHtml + '</div>' +
      renderUsageGuide(build);

    var btnCatalog = els.resultRoot.querySelector('#btn-build-to-catalog');
    if (btnCatalog) btnCatalog.addEventListener('click', function () {
      setView('catalog');
    });

    Array.prototype.forEach.call(els.resultRoot.querySelectorAll('.copy-btn'), function (btn) {
      btn.addEventListener('click', function () {
        copyText(btn.getAttribute('data-copy') || '', btn);
      });
    });
    /* 固件卡片缩略：点标题行展开/收起完整信息（下载按钮不触发） */
    Array.prototype.forEach.call(els.resultRoot.querySelectorAll('.file-card'), function (card) {
      var head = card.querySelector('.file-card-head');
      if (!head) return;
      function toggle() {
        var open = card.classList.toggle('is-open');
        head.setAttribute('aria-expanded', open ? 'true' : 'false');
        var hint = head.querySelector('.file-toggle-hint');
        if (hint) hint.textContent = open ? '收起' : '展开';
      }
      head.addEventListener('click', function (ev) {
        if (ev.target.closest && ev.target.closest('a[href], button')) return;
        toggle();
      });
      head.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); toggle(); }
      });
    });
    Array.prototype.forEach.call(els.resultRoot.querySelectorAll('.btn-file-flash'), function (btn) {
      btn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        var bid = btn.getAttribute('data-build-id') || '';
        var fn = btn.getAttribute('data-filename') || '';
        if (bid && fn) openFlasherWithBuild(bid, fn);
      });
    });
    // 演示模式下拦截下载
    if (state.mock) {
      Array.prototype.forEach.call(els.resultRoot.querySelectorAll('a[download]'), function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          toast('info', '演示模式', '启动后端服务后即可下载真实固件。');
        });
      });
    }
    updateFlow();
    playSuccessBurst();
    playUsageAnimation();
    els.panelResult.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  function copyText(text, btn) {
    function done() {
      var old = btn.innerHTML;
      btn.innerHTML = svg(ICON.check) + '<span>已复制</span>';
      setTimeout(function () { btn.innerHTML = old; }, 1500);
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(function () { fallback(); });
    } else fallback();
    function fallback() {
      try {
        var ta = document.createElement('textarea');
        ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
        document.body.appendChild(ta); ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
        done();
      } catch (e) { toast('error', '复制失败', '请手动选择文本复制'); }
    }
  }

  /* ------------------------------------------------------------- 历史 */
  var HISTORY_PREVIEW = 6;

  function historyFileChip(build, file) {
    var href = build.id ? '/api/builds/' + encodeURIComponent(build.id) + '/' + encodeURIComponent(file.filename) : '#';
    return '<a class="file-chip" href="' + esc(href) + '" download data-mock-link="' + (state.mock ? '1' : '') + '">' +
      '<span>' + esc(file.device || '') + '</span><span class="mono">' + esc(file.filename || '') + '</span></a>';
  }

  function historyItemHtml(b) {
    var chips = (b.files || []).map(function (f) { return historyFileChip(b, f); }).join('');
    return '' +
      '<div class="history-item" data-testid="history-item">' +
        '<span class="history-dot" aria-hidden="true"></span>' +
        '<span class="history-time mono">' + esc(shortClock(b.created)) + '</span>' +
        '<div class="history-main">' +
          '<div class="history-top">' +
            '<span class="history-key mono">' + esc(b.key || '') + '</span>' +
            '<span class="history-id mono">' + esc(b.id || '') + '</span>' +
          '</div>' +
          '<div class="history-files">' + chips + '</div>' +
        '</div>' +
        '<div class="history-actions">' +
          (b.zip ? '<a class="btn btn-ghost btn-xs" href="' + esc(b.zip) + '" download>ZIP</a>' : '') +
        '</div>' +
      '</div>';
  }

  function renderHistory() {
    if (!els.historyRoot) return;
    var builds = state.history || [];
    if (els.historyCount) els.historyCount.textContent = builds.length + ' 条';
    if (!builds.length) {
      els.historyRoot.innerHTML =
        '<div class="empty"><span class="empty-icon">' + svg(ICON.clock) + '</span>' +
        '<strong>还没有生成记录</strong><p>生成一次固件后，历史会出现在这里。</p></div>';
      return;
    }

    var expanded = !!state.historyExpanded;
    var shown = expanded ? builds : builds.slice(0, HISTORY_PREVIEW);
    var fileTotal = builds.reduce(function (sum, b) { return sum + ((b.files || []).length); }, 0);
    var today = shortDay(new Date().toISOString());

    // 按日期分组，形成轻量时间线
    var days = [];
    var byDay = {};
    shown.forEach(function (b) {
      var key = shortDay(b.created);
      if (!byDay[key]) { byDay[key] = { key: key, items: [] }; days.push(byDay[key]); }
      byDay[key].items.push(b);
    });

    var html = '' +
      '<div class="history-overview">' +
        '<span>共 <b>' + builds.length + '</b> 次生成</span>' +
        '<span class="sep" aria-hidden="true"></span>' +
        '<span>涉及 <b>' + fileTotal + '</b> 个固件</span>' +
        '<span class="sep" aria-hidden="true"></span>' +
        '<span>最近一次 <b>' + esc(shortTime(builds[0].created)) + '</b></span>' +
      '</div>' +
      '<div class="history-list">' + days.map(function (day) {
        var label = day.key === today ? ('今天 · ' + day.key) : day.key;
        return '' +
          '<section class="history-day" aria-label="' + esc(label) + '">' +
            '<div class="history-day-head">' + esc(label) +
              '<span class="count">' + day.items.length + ' 条</span></div>' +
            '<div class="history-rows">' + day.items.map(historyItemHtml).join('') + '</div>' +
          '</section>';
      }).join('') + '</div>';

    if (builds.length > HISTORY_PREVIEW) {
      html += '<button type="button" class="history-more" id="history-more">' +
        (expanded ? '收起历史记录' : '显示全部 ' + builds.length + ' 条记录') + '</button>';
    }
    els.historyRoot.innerHTML = html;

    var more = els.historyRoot.querySelector('#history-more');
    if (more) more.addEventListener('click', function () {
      state.historyExpanded = !state.historyExpanded;
      renderHistory();
    });
    if (state.mock) {
      Array.prototype.forEach.call(els.historyRoot.querySelectorAll('a[download]'), function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          toast('info', '演示模式', '启动后端服务后即可下载真实固件。');
        });
      });
    }
  }

  /* -------------------------------------------------------- 数据加载 */
  function loadDevices() {
    state.loading = true;
    if (els.devicesGrid) {
      els.devicesGrid.innerHTML =
        '<div class="device-group"><div class="device-group-grid">' +
        '<div class="skeleton-card"></div><div class="skeleton-card"></div><div class="skeleton-card"></div>' +
        '</div></div>';
    }
    return apiGet('/api/devices').then(function (data) {
      state.devices = data.devices || [];
      state.keyRules = data.key_rules || null;
      var ids = {};
      state.devices.forEach(function (d) { ids[d.id] = true; });
      state.selected.forEach(function (id) { if (!ids[id]) state.selected.delete(id); });
      state.flasher.queue = (state.flasher.queue || []).filter(function (id) { return !!ids[id]; });
      state.flasher.done = (state.flasher.done || []).filter(function (id) { return !!ids[id]; });
      renderKeyRules(state.keyRules);
      renderDevices();
      renderFlasherDirectOptions();
      renderFlasherQueue();
      if (els.deviceCount) els.deviceCount.textContent = String(state.devices.length);
      updateFwSyncStatus();
      setStatus('online', '服务已连接');
      setStatusMeta();
      state.loading = false;
      return state.devices;
    }).catch(function (err) {
      state.loading = false;
      state.devices = [];
      if (els.devicesGrid) els.devicesGrid.innerHTML = '';
      if (els.devicesEmpty) {
        els.devicesEmpty.classList.remove('hidden');
        els.devicesEmpty.innerHTML =
          '<span class="empty-icon">' + svg(ICON.alert) + '</span><strong>无法连接服务</strong>' +
          '<p>' + esc(err.message || '请确认后端服务已启动') + '</p>' +
          '<button type="button" class="btn btn-soft btn-sm" id="retry-load">重新连接</button>';
        var retry = els.devicesEmpty.querySelector('#retry-load');
        if (retry) retry.addEventListener('click', function () { bootData(); });
      }
      if (els.deviceCount) els.deviceCount.textContent = '—';
      setStatus('offline', '服务未连接');
      renderHistoryEmptyOffline();
      throw err;
    });
  }

  function renderHistoryEmptyOffline() {
    if (!els.historyRoot) return;
    if (els.historyCount) els.historyCount.textContent = '—';
    els.historyRoot.innerHTML =
      '<div class="empty"><span class="empty-icon">' + svg(ICON.alert) + '</span>' +
      '<strong>历史暂不可用</strong><p>连接服务后自动加载。</p></div>';
  }

  function setStatusMeta() {
    if (!els.statusChip) return;
    if (state.mock) {
      setStatus('online', '演示模式 · 内置数据');
    }
  }

  function loadHistory() {
    return apiGet('/api/builds').then(function (data) {
      state.history = (data.builds || []).slice(0, 20);
      renderHistory();
    }).catch(function () {
      if (!state.mock) renderHistoryEmptyOffline();
    });
  }

  function bootData() {
    loadDevices().then(function () { loadHistory(); }).catch(function () { /* handled */ });
  }

  /* ------------------------------------------------------------ 事件 */
  /* ------------------------------------------------------- 分步向导 */
  /* 一次只显示当前步骤：
       1 选择设备 → 2 设置密钥与选项 → 3 导出与刷写
     步骤是「显示层」的切换，所有 data-testid 元素始终存在于 DOM，
     只是被 hidden 隐藏，便于自动化测试与无障碍读屏。 */
  var WIZ_TOTAL = 3;

  function wizStepEl(n) { return document.querySelector('[data-wiz-step="' + n + '"]'); }

  function gotoStep(n, opts) {
    opts = opts || {};
    n = Math.max(1, Math.min(WIZ_TOTAL, Number(n) || 1));
    state.wizardStep = n;
    for (var i = 1; i <= WIZ_TOTAL; i += 1) {
      var el = wizStepEl(i);
      if (!el) continue;
      var isCur = i === n;
      el.hidden = !isCur;
      el.classList.toggle('is-current', isCur);
    }
    syncWizardGates();
    syncFlowToWizard();
    if (!opts.silent) {
      var cur = wizStepEl(n);
      if (cur && cur.scrollIntoView) {
        try { cur.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { cur.scrollIntoView(); }
      }
    }
    if (n === 2 && els.keyInput && opts.focusKey) {
      try { els.keyInput.focus(); } catch (e) { /* noop */ }
    }
  }

  /* 每步的前进条件：不满足时禁用「下一步」 */
  function syncWizardGates() {
    var n = state.selected.size;
    var keyOk = !!(state.key && state.key.valid);
    var next1 = document.querySelector('[data-wiz-next="1"]');
    if (next1) {
      next1.disabled = n === 0;
      next1.innerHTML = n === 0
        ? '<span>请先勾选设备</span>'
        : ('<span>下一步：设置密钥（已选 ' + n + ' 台）</span>' + ico('arrowRight', 15));
    }
    var hint2 = $('wiz2-hint');
    if (hint2) {
      if (state.generating) hint2.textContent = '正在生成…';
      else if (!keyOk) hint2.textContent = '待输入合法 4 位十六进制密钥';
      else if (n === 0) hint2.textContent = '待勾选设备';
      else hint2.textContent = '就绪 · 点击「生成并导出」';
    }
  }

  /* 顶部流程条跟随当前步骤 */
  function syncFlowToWizard() {
    var s = state.wizardStep || 1;
    setFlowStep(els.stepDevices, s > 1, s === 1);
    setFlowStep(els.stepKey, s > 2, s === 2);
    setFlowStep(els.stepBuild, s === 3 && !!state.build, s === 3 && !state.build);
  }

  function bindWizard() {
    document.addEventListener('click', function (ev) {
      var t = ev.target;
      if (!t || !t.closest) return;
      var jump = t.closest('[data-wiz-jump]');
      if (jump) {
        ev.preventDefault();
        var targetStep = Number(jump.getAttribute('data-wiz-jump')) || 1;
        if (targetStep === 1) {
          gotoStep(1);
        } else if (targetStep === 2) {
          if (!state.selected.size) { toast('warning', '请先选择设备', ''); return; }
          gotoStep(2, { focusKey: true });
        } else if (targetStep === 3) {
          if (!state.build) { toast('info', '尚未生成固件', ''); return; }
          gotoStep(3);
        }
        return;
      }
      var next = t.closest('[data-wiz-next]');
      if (next) {
        ev.preventDefault();
        gotoStep(Number(next.getAttribute('data-wiz-next')) + 1, { focusKey: true });
        return;
      }
      var back = t.closest('[data-wiz-back]');
      if (back) {
        ev.preventDefault();
        gotoStep(Number(back.getAttribute('data-wiz-back')));
        return;
      }
      var restart = t.closest('[data-wiz-restart]');
      if (restart) {
        ev.preventDefault();
        state.build = null;
        gotoStep(1);
        toast('info', '已重新开始', '可以重新选择设备与密钥。');
      }
    });
  }

  function bindEvents() {
    if (els.btnRefresh) els.btnRefresh.addEventListener('click', function () {
      els.btnRefresh.classList.add('spinning');
      bootData();
      if (state.activeView === 'synergy') loadSynergy(true);
      setTimeout(function () { els.btnRefresh.classList.remove('spinning'); }, 800);
      toast('info', '已刷新', '');
    });
    if (els.btnSelectAll) els.btnSelectAll.addEventListener('click', function () {
      var list = state.devices.filter(matchesDeviceFilter);
      list.forEach(function (d) {
        if (d.firmware && d.firmware.matches) addSelectedDevice(d.id);
      });
      renderDevices();
      toast('info', '已全选', '仅勾选当前视图中固件已就位的设备。');
    });
    if (els.btnClearSelect) els.btnClearSelect.addEventListener('click', function () {
      state.selected.clear();
      renderDevices();
    });
    if (els.btnAutoFetch) els.btnAutoFetch.addEventListener('click', function () {
      autoFetchFirmware();
    });
    if (els.deviceSearch) {
      els.deviceSearch.addEventListener('input', function () {
        state.deviceQuery = els.deviceSearch.value || '';
        if (els.deviceSearchClear) els.deviceSearchClear.classList.toggle('hidden', !state.deviceQuery);
        renderDevices();
      });
    }
    if (els.deviceSearchClear) {
      els.deviceSearchClear.addEventListener('click', function () {
        state.deviceQuery = '';
        if (els.deviceSearch) els.deviceSearch.value = '';
        els.deviceSearchClear.classList.add('hidden');
        renderDevices();
      });
    }
    if (els.deviceFilterChips) {
      els.deviceFilterChips.addEventListener('click', function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest('[data-filter]') : null;
        if (!btn) return;
        state.deviceFilter = btn.getAttribute('data-filter') || 'all';
        Array.prototype.forEach.call(els.deviceFilterChips.querySelectorAll('[data-filter]'), function (b) {
          b.classList.toggle('is-active', b === btn);
        });
        renderDevices();
      });
    }
    if (els.modeNav) {
      els.modeNav.addEventListener('click', function (ev) {
        var tab = ev.target && ev.target.closest ? ev.target.closest('[data-view]') : null;
        if (!tab) return;
        setView(tab.getAttribute('data-view'));
      });
    }
    if (els.keyInput) {
      els.keyInput.addEventListener('input', onKeyInput);
      els.keyInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') { ev.preventDefault(); generate(); }
      });
    }
    if (els.btnRandom) els.btnRandom.addEventListener('click', randomKey);
    if (els.btnDerive) els.btnDerive.addEventListener('click', openDeriveModal);
    var arInp = $('ar-secret-input');
    if (arInp) {
      arInp.addEventListener('input', function () { setArSecret(arInp.value); });
    }
    var btnArRand = $('btn-ar-secret-rand');
    if (btnArRand) btnArRand.addEventListener('click', requestRandomArSecret);
    var btnArClear = $('btn-ar-secret-clear');
    if (btnArClear) btnArClear.addEventListener('click', function () { setArSecret(''); });
    var btnArFile = $('btn-ar-secret-file');
    var arFileInput = $('ar-secret-file');
    if (btnArFile && arFileInput) {
      btnArFile.addEventListener('click', function () { arFileInput.value = ''; arFileInput.click(); });
      arFileInput.addEventListener('change', function () {
        var file = arFileInput.files && arFileInput.files[0];
        if (!file) return;
        deriveArSecretFromFile(file).then(function (sec) {
          setArSecret(sec);
          toast('success', '已从文件派生 128-bit AR 密钥', file.name + ' → SHA-256 前 128 位已填入（同一文件在 Studio / Android / CLI 得到同一密钥）');
        }).catch(function (err) {
          toast('error', '文件派生 AR 密钥失败', (err && err.message) || '');
        });
      });
    }
    var btnSavePreset = $('btn-save-key-preset');
    if (btnSavePreset) btnSavePreset.addEventListener('click', function () { openSaveKeyPresetModal('studio'); });
    bindKeyPresetClicks($('key-preset-chips'));
    var btnFlSavePreset = $('btn-fl-save-preset');
    if (btnFlSavePreset) btnFlSavePreset.addEventListener('click', function () { openSaveKeyPresetModal('flasher'); });
    bindKeyPresetClicks($('fl-key-preset-chips'));
    if (els.btnGenerate) els.btnGenerate.addEventListener('click', generate);
    if (els.btnDirectFlash) els.btnDirectFlash.addEventListener('click', directFlashFromWizard);
    if (els.optVerify) els.optVerify.addEventListener('change', updateOptionSummary);
    if (els.optContainer) els.optContainer.addEventListener('change', updateOptionSummary);
    var optMinPwr = $('opt-min-power');
    var optMaxPwr = $('opt-max-power');
    if (optMinPwr) {
      optMinPwr.addEventListener('change', function () {
        setGlobalPowerRange(optMinPwr.value, undefined);
      });
    }
    if (optMaxPwr) {
      optMaxPwr.addEventListener('change', function () {
        setGlobalPowerRange(undefined, optMaxPwr.value);
      });
    }
    if (els.btnRefreshHistory) els.btnRefreshHistory.addEventListener('click', function () {
      loadHistory();
      toast('info', '历史已刷新', '');
    });
    var jumpHist = $('btn-jump-history');
    if (jumpHist) jumpHist.addEventListener('click', function () {
      var drawer = $('history-drawer');
      if (drawer) drawer.open = true;
    });
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape') { closeModal(); return; }
      if (ev.key === 'Enter' && !isTypingTarget(document.activeElement) && !state.generating) {
        if (state.activeView === 'studio' && state.wizardStep === 2 && state.selected.size > 0 && state.key.valid) {
          ev.preventDefault();
          generate();
        }
      }
    });
    updateOptionSummary();
  }

  var catalogState = { query: '', filter: 'all', bound: false };

  function fallbackFeatureSummary(dev) {
    if (dev && dev.feature_summary && Array.isArray(dev.feature_summary.added_features)) {
      return dev.feature_summary;
    }
    var usage = getDeviceUsage(dev) || {};
    var side = (usage.side_effect || '').trim() || '无（采用独立新增菜单槽位，原版全部功能 100% 保留）';
    return {
      added_features: [
        { name: '独立 KEY 私有同步字 (KEY^ID)', effect: '防现场陌生引闪器误触，保留 CH+ID 双维度隔离，随时切回原版。' },
        { name: '三层抗重放 / 功率与分组增强 (V9.1.2)', effect: (dev && dev.notes) ? String(dev.notes) : '支持独立抗重放开关、16 分组与功率扩展。' }
      ],
      original_impact: side,
      zero_impact: side.indexOf('无') === 0 || (side.indexOf('100% 保留') !== -1 && side.indexOf('禁用') === -1),
      toggle: usage.toggle || '',
      persistence: usage.persistence || ''
    };
  }

  function bindCatalogControls() {
    if (catalogState.bound) return;
    catalogState.bound = true;
    var searchEl = $('catalog-search');
    var chipsEl = $('catalog-filter-chips');
    var backBtn = $('btn-catalog-to-studio');
    if (searchEl) {
      searchEl.addEventListener('input', function () {
        catalogState.query = (searchEl.value || '').trim().toLowerCase();
        renderCatalog();
      });
    }
    if (chipsEl) {
      chipsEl.addEventListener('click', function (ev) {
        var btn = ev.target.closest('[data-cfilter]');
        if (!btn) return;
        catalogState.filter = btn.getAttribute('data-cfilter') || 'all';
        Array.prototype.forEach.call(chipsEl.querySelectorAll('[data-cfilter]'), function (el) {
          el.classList.toggle('is-active', el === btn);
        });
        renderCatalog();
      });
    }
    if (backBtn) {
      backBtn.addEventListener('click', function () { setView('studio'); });
    }
  }

  function renderCatalog() {
    bindCatalogControls();
    var root = $('catalog-root');
    var statsEl = $('catalog-stats');
    var countEl = $('catalog-count');
    if (!root) return;

    var all = state.devices || [];
    var flashes = 0, triggers = 0, zeroCount = 0;
    all.forEach(function (d) {
      if (d.kind === 'flash') flashes += 1; else triggers += 1;
      if (fallbackFeatureSummary(d).zero_impact) zeroCount += 1;
    });
    if (statsEl) {
      statsEl.innerHTML =
        '<div class="cat-stat"><span>全系支持</span><b>' + all.length + ' 款</b></div>' +
        '<div class="cat-stat"><span>闪光灯</span><b>' + flashes + ' 款</b></div>' +
        '<div class="cat-stat"><span>引闪器 / 接收器</span><b>' + triggers + ' 款</b></div>' +
        '<div class="cat-stat is-ok"><span>原版功能零占用</span><b>' + zeroCount + ' 款</b></div>';
    }

    var q = catalogState.query;
    var f = catalogState.filter;
    var list = all.filter(function (d) {
      var fs = fallbackFeatureSummary(d);
      if (f === 'flash' && d.kind !== 'flash') return false;
      if (f === 'trigger' && d.kind === 'flash') return false;
      if (f === 'zero' && !fs.zero_impact) return false;
      if (f === 'caveat' && fs.zero_impact) return false;
      if (!q) return true;
      var hay = [
        d.id, d.name, d.model, d.firmware_version, d.contributor, d.notes,
        fs.original_impact, fs.toggle,
        fs.added_features.map(function (x) { return x.name + ' ' + x.effect; }).join(' ')
      ].join(' ').toLowerCase();
      return hay.indexOf(q) !== -1;
    });

    if (countEl) countEl.textContent = list.length + ' / ' + all.length + ' 款';
    if (!list.length) {
      root.innerHTML = '<div class="empty">没有匹配当前筛选条件的设备。</div>';
      return;
    }

    root.innerHTML = list.map(function (d) {
      var fs = fallbackFeatureSummary(d);
      var kindLabel = d.kind === 'flash' ? '闪光灯' : '引闪器 / 接收器';
      var impactBadge = fs.zero_impact
        ? '<span class="badge badge-green">原版功能零占用</span>'
        : '<span class="badge badge-amber">含硬件/功能说明</span>';
      var featHtml = fs.added_features.map(function (item) {
        return '<li><b>' + esc(item.name) + '</b><span>' + esc(item.effect) + '</span></li>';
      }).join('');
      return (
        '<article class="cat-card">' +
          '<header class="cat-card-head">' +
            '<div class="cat-card-title">' +
              '<h3>' + esc(d.name || d.id) + '</h3>' +
              '<span class="pill mono">' + esc(d.id) + '</span>' +
              '<span class="pill">' + esc(kindLabel) + '</span>' +
              (d.firmware_version ? '<span class="pill mono">' + esc(d.firmware_version) + ' -> V9.1.2</span>' : '') +
              contribBadgeHtml(d, false) +
              impactBadge +
            '</div>' +
            '<button type="button" class="btn btn-soft btn-xs cat-pick-btn" data-pick-id="' + esc(d.id) + '">去定制此设备</button>' +
          '</header>' +
          (d.danger_warning
            ? '<div class="device-danger-banner cat-danger-banner" role="alert"><strong>' + ico('alert', 13) + ' 变砖警示：</strong>' + esc(d.danger_warning) + '</div>'
            : '') +
          '<div class="cat-card-grid">' +
            '<div class="cat-col">' +
              '<h4>新增功能与作用</h4>' +
              '<ul class="cat-feat-list">' + featHtml + '</ul>' +
            '</div>' +
            '<div class="cat-col cat-col-impact">' +
              '<h4>原始功能影响与机内开关</h4>' +
              '<p class="cat-impact-text ' + (fs.zero_impact ? 'is-safe' : 'is-warn') + '">' + esc(fs.original_impact) + '</p>' +
              (fs.toggle ? '<p class="cat-meta-line"><b>开关方式：</b>' + esc(fs.toggle) + '</p>' : '') +
              (fs.persistence ? '<p class="cat-meta-line"><b>掉电记忆：</b>' + esc(fs.persistence) + '</p>' : '') +
            '</div>' +
          '</div>' +
        '</article>'
      );
    }).join('');

    Array.prototype.forEach.call(root.querySelectorAll('.cat-pick-btn'), function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.getAttribute('data-pick-id');
        if (id && deviceById(id)) {
          addSelectedDevice(id);
          renderDevices();
          updateSelectionUI();
        }
        setView('studio');
        gotoStep(1);
        toast('success', '已选入定制清单', '已将 ' + id + ' 加入固件定制列表，可继续勾选或进入下一步。');
      });
    });
  }

  function setView(viewName) {
    var next = (viewName === 'catalog' || viewName === 'synergy' || viewName === 'flasher') ? viewName : 'studio';
    state.activeView = next;
    var views = {
      studio: $('view-studio'),
      flasher: $('view-flasher'),
      synergy: $('view-synergy'),
      catalog: $('view-catalog')
    };
    Object.keys(views).forEach(function (k) {
      if (views[k]) views[k].hidden = (k !== next);
    });
    if (els.modeNav) {
      Array.prototype.forEach.call(els.modeNav.querySelectorAll('[data-view]'), function (tab) {
        var on = tab.getAttribute('data-view') === next;
        tab.classList.toggle('is-active', on);
        tab.setAttribute('aria-selected', on ? 'true' : 'false');
      });
    }
    if (next !== 'flasher') {
      stopFlasherWatch();
      cancelFlasherCountdown();
    }
    if (next === 'catalog') {
      renderCatalog();
    } else if (next === 'synergy') {
      loadSynergy(false);
    } else if (next === 'flasher') {
      renderFlasherDirectOptions();
      renderFlasherQueue();
      renderFlasherQuickBuilds();
      flasherScanDevices(false, null, true);
      startFlasherWatch();
    }
    try { window.scrollTo({ top: 0, behavior: 'smooth' }); } catch (e) { window.scrollTo(0, 0); }
  }

  function applyProfileToWizard(profile) {
    if (!profile) return;
    setView('studio');
    if (Array.isArray(profile.devices) && profile.devices.length) {
      state.selected.clear();
      profile.devices.forEach(function (id) {
        if (deviceById(id)) addSelectedDevice(id);
      });
      renderDevices();
    }
    var hex = normalizeKeyText(String(profile.key || '').replace(/^0x/i, ''));
    if (hex.length === 4) {
      gotoStep(2);
      setKeyInputValue(hex);
      validateKey();
    } else {
      gotoStep(1);
    }
    toast('success', '已应用方案「' + (profile.name || '未命名') + '」', '密钥 0x' + hex + '，已同步到固件定制向导。');
  }

  function updateOptionSummary() {
    if (els.sumVerify) els.sumVerify.textContent = els.optVerify && els.optVerify.checked ? '开' : '关';
    if (els.sumContainer) {
      var nonDef = collectNonDefaultOptions();
      var extraCount = 0;
      if (nonDef) {
        Object.keys(nonDef).forEach(function (did) { extraCount += Object.keys(nonDef[did]).length; });
      }
      els.sumContainer.textContent = (els.optContainer && els.optContainer.checked ? '开' : '关') +
        (extraCount > 0 ? (' · 含 ' + extraCount + ' 项增强') : '');
    }
  }

  /* ------------------------------------------------------------ 演示数据 */
  var MOCK_MODELS = [
    {
      id: 'x3c', name: 'Godox X3-C', kind: 'trigger', model: 'X3-C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08004800', notes: 'V9.1.2 · 快捷面板独立 KEY 磁贴 + 5 槽位预设 + 双发兼容 · 16 分组 A-F/0-9 · ID锁 00–99 (KEY^ID) · 1/512..1/8192 & 1/1..1.3/1',
      out_name: 'X3_C_v1.38_app_key{key:04X}.bin',
      original_sha256: '45fdd9522c432f4be60a470741d3e5c12a7ee629eb2b277aed5187639f85ef62',
      firmware: { present: true, size: 1021468, matches: true, path: 'devices/x3c/firmware/X3_C_v1.38_app.bin' }
    },
    {
      id: 'x3pros', name: 'Godox X3 Pro (S)', kind: 'trigger', model: 'X3 Pro S', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08020000', notes: 'V9.1.2 · 独立菜单 KEY 开关 + 双发兼容 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/512..1/8192 & 1/1..1.3/1',
      out_name: 'X3pro_S_v1.11_app_key{key:04X}.bin',
      original_sha256: '4b3465cab7975749dd3d109aa1b6f60ee065402869aa88d7b007325def90e103',
      firmware: { present: true, size: 1931868, matches: true, path: 'devices/x3pros/firmware/X3pro_S_v1.11_app.bin' }
    },
    {
      id: 'x3s', name: 'Godox X3-S', kind: 'trigger', model: 'X3-S', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08004800', notes: 'V9.1.2 · 独立 KEY 磁贴 / 长按拨轮 + 5 槽位预设 + 双发兼容 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/512..1/8192 & 1/1..1.3/1',
      out_name: 'X3_S_v1.25_app_key{key:04X}.bin',
      original_sha256: '3cd40ef3f91369d3147c538cf6745f9308d82e14ad94c9bad9c8f129e0753e4d',
      firmware: { present: true, size: 1012268, matches: true, path: 'devices/x3s/firmware/X3_S_v1.25_app.bin' }
    },
    {
      id: 'x2ts', name: 'Godox X2T-S (Z01 / CM4)', kind: 'trigger', model: 'X2T-S Z01', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · X2T-S Z01 (CM4) · C.Fn 新增独立 KEY 项 + 5 槽位预设（原版 BEEP 100% 保留）· 16 分组 A-F/0-9 · ID锁 00–99 · 1/256..1/8192 & 1/1..1.3/1',
      out_name: 'X2T-S_V1.4_key{key:04X}.bin',
      original_sha256: '478476447ff8d55496180facf578662dcbf9a1af0cf21f79df048b7df0a76efc',
      firmware: { present: true, size: 58628, matches: true, path: 'devices/x2ts/firmware/X2T-S_V1.4.bin' }
    },
    {
      id: 'x2ts_v1', name: 'Godox X2T-S (标准版 / 非 Z01 · CM0)', kind: 'trigger', model: 'X2T-S', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · X2T-S 标准版 (非 Z01 · CM0) · C.Fn 独立 KEY 项 + 5 槽位预设 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/256..1/8192 & 1/1..1.3/1',
      out_name: 'X2T-S_V1.4_noZ01_key{key:04X}.bin',
      original_sha256: '5ef99293fb2182bd2b686e49b767b96384935efbd7a5a0323eae293d85f35c98',
      firmware: { present: true, size: 62576, matches: true, path: 'devices/x2ts_v1/firmware/X2T-S_V1.4.bin' }
    },
    {
      id: 'x2tc', name: 'Godox X2T-C (Z02)', kind: 'trigger', model: 'X2T-C Z02', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08005000', notes: 'V9.1.2 · X2T-C Z02 · C.Fn 新增独立 KEY 项 + 5 槽位预设（原版 LIGHT 背光 100% 保留）· 16 分组 A-F/0-9 · ID锁 00–99 · 1/256..1/8192 & 1/1..1.3/1',
      out_name: 'X2TC_Z02_V1.01_key{key:04X}.bin',
      original_sha256: 'd185e4101ad61422f2ac2bc9ee7ade1e6c245c6002361dfd50ed5f9e7b90210b',
      firmware: { present: true, size: 79748, matches: true, path: 'devices/x2tc/firmware/X2TC_Z02_V1.01.bin' }
    },
    {
      id: 'ad100', name: 'Godox AD100 Pro', kind: 'flash', model: 'AD100 Pro', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 独立 KEY 开关 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/1024..1/1..1.1/1',
      out_name: 'AD100pro_V1.2_key{key:04X}.bin',
      original_sha256: '3a3d3b917615bb20339f6c355ebe66d8d94e8199509c1e820007542c1ebf4e7c',
      firmware: { present: true, size: 50248, matches: true, path: 'devices/ad100pro/firmware/AD100pro_V1.2.bin' }
    },
    {
      id: 'ad200', name: 'Godox AD200 Pro', kind: 'flash', model: 'AD200 Pro', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 独立 KEY 开关 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/1024..1/1..1.1/1',
      out_name: 'AD200pro_V1.60_key{key:04X}.bin',
      original_sha256: 'fc0f77f1eb1c9f9d6f1f96d15daa5722ae33a57fceffe1da02739530dd798bd0',
      firmware: { present: true, size: 46380, matches: true, path: 'devices/ad200pro/firmware/AD200pro_V1.60.bin' }
    },
    {
      id: 'v1c', name: 'Godox V1C', kind: 'flash', model: 'V1C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 新增独立 KEY 项 + 屏蔽光控（原版 LIGHT 保留）· TX/RX 标识 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组',
      out_name: 'V1C_V2.0_key{key:04X}.bin',
      original_sha256: '4435dda84903cb97cfaf34f7eeb15ecb6168771d60b57da1c346e6a9ca36edfb',
      firmware: { present: true, size: 88032, matches: true, path: 'devices/v1c/firmware/V1C_V2.0.bin' }
    },
    {
      id: 'v1s', name: 'Godox V1S', kind: 'flash', model: 'V1S', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 新增独立 KEY 项 + 屏蔽光控（原版 LIGHT 保留）· TX/RX 标识 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组',
      out_name: 'V1S_V1.8_key{key:04X}.bin',
      original_sha256: '87a0600046e1b7c2198a7ac8fac15959bb3a5d582edf44d8e0df38706dcb917a',
      firmware: { present: true, size: 78500, matches: true, path: 'devices/v1s/firmware/V1S_V1.8.bin' }
    },
    {
      id: 'v860iiis', name: 'Godox V860III-S', kind: 'flash', model: 'V860III-S', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 新增独立 KEY 项 + 屏蔽光控（原版 LIGHT 保留）· TX/RX 标识 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组',
      out_name: 'V860IIIS_V1.1_key{key:04X}.bin',
      original_sha256: 'bdc8f3547808d121f15a6c58b9363c5792c957c2dce2a16b203276ab078d0b20',
      firmware: { present: true, size: 79300, matches: true, path: 'devices/v860iiis/firmware/V860IIIS_V1.1.bin' }
    },
    {
      id: 'v860iiic', name: 'Godox V860III-C', kind: 'flash', model: 'V860III-C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · C.Fn 新增独立 KEY 项 + 屏蔽光控（原版 LIGHT 保留）· TX/RX 标识 · 正常/RX 双模式 1/1024..1.1/1 · 16 分组',
      out_name: 'V860IIIC_V1.3_key{key:04X}.bin',
      original_sha256: '8530a7e85ce1098d64d72d7ea4a28f3fdfb489e3d39da49be1ffa166f6ba270d',
      firmware: { present: true, size: 87612, matches: true, fetchable: true, path: 'devices/v860iiic/firmware/V860IIIC_V1.3.bin' }
    },
    {
      id: 'v100c', name: 'Godox V100 C', kind: 'flash', model: 'V100 C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08020000', notes: 'V9.1.2 · AMOLED 触控热靴灯 · 16 分组 A-F/0-9 · ID锁 00–99 · TX/RX · 屏蔽光控 · 正常/RX 双模式 1/1024..1.1/1',
      out_name: 'V100C_V1.0_key{key:04X}.bin',
      original_sha256: 'a1b2c3d4e5f60718293a4b5c6d7e8f90123456789abcdef0123456789abcdef0',
      firmware: {
        present: false, size: null, matches: false, fetchable: true,
        official_url: 'https://www.godox.com/firmware-flash/',
        path: 'devices/v100c/firmware/V100C_V1.0.bin'
      }
    },
    {
      id: 'ad300proii', name: 'Godox AD300Pro II', kind: 'flash', model: 'AD300Pro II', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08020000', notes: 'V9.1.2 · TFT 彩屏外拍灯 · 独立 KEY 项 · 16 分组 A-F/0-9 · ID锁 00–99 · 1/1024..1.1/1 · 蓝牙常亮同步',
      out_name: 'AD300ProII_App_V1_05_key{key:04X}.bin',
      original_sha256: 'b2c3d4e5f60718293a4b5c6d7e8f90123456789abcdef0123456789abcdef01',
      firmware: { present: true, size: 131072, matches: true, fetchable: true, path: 'devices/ad300proii/firmware/AD300ProII_App_V1_05.bin' }
    },
    {
      id: 'xpro2c', name: 'Godox XProII-C', kind: 'trigger', model: 'XProII-C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08005000', notes: 'V9.1.2 · 独立 C.Fn KEY 项 + 原生预设保护 · 16 分组 A-F/0-9 全控 · ID锁 00–99 · 1/256..1/8192 & 1/1..1.3/1 · 蓝牙同步',
      out_name: 'XProIIC_V1.52_key{key:04X}.bin',
      original_sha256: 'c3d4e5f60718293a4b5c6d7e8f90123456789abcdef0123456789abcdef012',
      firmware: { present: true, size: 98304, matches: true, fetchable: true, path: 'devices/xpro2c/firmware/XProIIC_V1.52.bin' }
    },
    {
      id: 'x1rc', name: 'Godox X1R-C (G3)', kind: 'receiver', model: 'X1R-C', firmware_version: 'V9.1.2', patched_fw_version: 'V9.1.2',
      base: '0x08003000', notes: 'V9.1.2 · 微型接收器 · 按住 CH 开机切换 KEY · 16 分组 A-F/0-9 · 新增无线 ID 锁 00–99 · 1/1024..1.1/1',
      out_name: 'X1R-C_V26_key{key:04X}.bin',
      original_sha256: 'caceafa3695ecb6ca02743c80350d5d852974fde5c0556ef4985a9f89bc95559',
      firmware: { present: true, size: 24024, matches: true, fetchable: true, path: 'devices/x1rc/firmware/X1R-C_V26.bin' }
    }
  ];

  function mockRules() {
    var forbidden = ['0x0000', '0xFFFF', '0xAAAA', '0x5555', '0x8000'];
    var seen = {};
    var publicValues = [];
    for (var i = 0; i < 100; i++) {
      var v = Math.floor(50024 / (i + 1));
      var hex = '0x' + ('000' + v.toString(16).toUpperCase()).slice(-4);
      if (!seen[hex]) { seen[hex] = 1; publicValues.push(hex); }
    }
    return {
      width: 4, forbidden: forbidden, public_sync_values: publicValues,
      note: '密钥必须是 16 位值（4 位十六进制），且不能等于原版 ID 能产生的同步字或保留值。'
    };
  }

  function fakeSha(seed) {
    var h = 2166136261 >>> 0;
    var out = '';
    var s = String(seed);
    for (var i = 0; i < 64; i++) {
      h ^= s.charCodeAt(i % s.length);
      h = Math.imul(h, 16777619) >>> 0;
      out += ((h >>> 28) & 0xF).toString(16);
    }
    return out;
  }

  function mockKeyObj(hexText) {
    var v = parseInt(hexText.replace(/^0x/i, ''), 16);
    return {
      hex: '0x' + ('000' + v.toString(16).toUpperCase()).slice(-4),
      decimal: v,
      sync1: '0x' + ('0' + ((v >> 8) & 0xFF).toString(16).toUpperCase()).slice(-2),
      sync0: '0x' + ('0' + (v & 0xFF).toString(16).toUpperCase()).slice(-2)
    };
  }

  function mockValidate(text) {
    var t = String(text || '').toUpperCase().replace(/^0X/, '');
    if (!/^[0-9A-F]{4}$/.test(t)) return { ok: false, error: '密钥必须是 4 位十六进制（0-9、A-F）' };
    var keyObj = mockKeyObj(t);
    var rules = mockRules();
    if (rules.forbidden.indexOf('0x' + t) >= 0) {
      return { ok: false, error: '0x' + t + ' 是保留/危险同步字', suggest: suggestFor(t) };
    }
    if (rules.public_sync_values.indexOf('0x' + t) >= 0) {
      return { ok: false, error: '0x' + t + ' 与原版 ID 同步字冲突', suggest: suggestFor(t) };
    }
    return { ok: true, key: keyObj };
  }

  function mockFwStatus() {
    var total = MOCK_MODELS.length;
    var ready = 0;
    var missing = 0;
    var fetchable = 0;
    var devices = MOCK_MODELS.map(function (m) {
      var fw = m.firmware || {};
      var ok = !!(fw.present && fw.matches);
      if (ok) ready += 1;
      else missing += 1;
      if (fw.fetchable) fetchable += 1;
      return { id: m.id, present: !!fw.present, matches: !!fw.matches, fetchable: !!fw.fetchable, official_url: fw.official_url || null };
    });
    return { ok: true, total: total, ready: ready, missing: missing, fetchable: fetchable, devices: devices };
  }

  function mockFwFetch(body) {
    var target = body && body.devices;
    var list = [];
    if (target === 'all') {
      list = MOCK_MODELS.slice();
    } else if (Array.isArray(target)) {
      list = MOCK_MODELS.filter(function (m) { return target.indexOf(m.id) >= 0; });
    } else {
      list = MOCK_MODELS.filter(function (m) { return !(m.firmware && m.firmware.present && m.firmware.matches); });
    }
    var downloaded = 0;
    var alreadyReady = 0;
    var failed = 0;
    var results = list.map(function (m) {
      var fw = m.firmware || {};
      if (fw.present && fw.matches && !body.force) {
        alreadyReady += 1;
        return { device: m.id, status: 'already_ready', ok: true };
      }
      if (fw.fetchable) {
        fw.present = true;
        fw.matches = true;
        fw.size = fw.size || 262144;
        fw.sha256 = m.original_sha256;
        downloaded += 1;
        return { device: m.id, status: 'downloaded', ok: true, size: fw.size };
      }
      failed += 1;
      return { device: m.id, status: 'failed', ok: false, error: '未配置官方下载源' };
    });
    var st = mockFwStatus();
    return {
      ok: true,
      requested: list.length,
      total: st.total,
      ready: st.ready,
      downloaded: downloaded,
      already_ready: alreadyReady,
      failed: failed,
      results: results
    };
  }

  function mockGenerate(body) {
    var keyObj = mockKeyObj(body.key || 'D798');
    var verify = body.verify !== false;
    var fetched = [];
    var files = (body.devices || []).map(function (id) {
      var d = null;
      MOCK_MODELS.forEach(function (m) { if (m.id === id) d = m; });
      if (!d) return null;
      if (!(d.firmware.present && d.firmware.matches) && body.auto_fetch && d.firmware.fetchable) {
        d.firmware.present = true;
        d.firmware.matches = true;
        d.firmware.size = d.firmware.size || 262144;
        d.firmware.sha256 = d.original_sha256;
        fetched.push(d.id);
      }
      var fsize = d.firmware.size || 262144;
      var filename = d.out_name.replace('{key:04X}', keyObj.hex.replace(/^0x/i, ''));
      return {
        device: d.id, name: d.name, filename: filename, size: fsize,
        sha256: fakeSha(d.id + keyObj.hex),
        original_sha256: d.original_sha256,
        patch_count: d.id === 'x3c' ? 15 : (d.id === 'x3pros' ? 4 : 6),
        patch_log: [
          { addr: d.base, offset: 0x100, before: '41 1c', after: '01 21', desc: '同步字设置：改为私有 KEY' },
          { addr: '0x' + (parseInt(d.base, 16) + 0x404).toString(16).toUpperCase(), offset: 0x404, before: '00 00', after: '96 02', desc: '补丁注入入口' },
          { addr: '0x' + (parseInt(d.base, 16) + 0x7A0).toString(16).toUpperCase(), offset: 0x7A0, before: '00 00 00 00', after: '70 47 00 00', desc: '菜单开关跳板' }
        ],
        verify_results: verify ? [
          { ok: true, msg: '固件长度 ' + fsize + ' 字节，原位补丁保持不变' },
          { ok: true, msg: '补丁点逐字节比对通过' },
          { ok: true, msg: 'Unicorn 调用级测试：SYNC1=' + keyObj.sync1 + ' SYNC0=' + keyObj.sync0 },
          { ok: true, msg: '整机回归：与原版镜像运行路径一致' }
        ] : [],
        warnings: [],
        extra_files: body.container ? [d.id.toUpperCase().replace('X3C', 'X3C') + '_container.bin'] : [],
        download: '/api/builds/demo/' + filename
      };
    }).filter(Boolean);
    var build = {
      id: 'demo-' + keyObj.hex.replace(/^0x/i, ''),
      created: new Date().toISOString(),
      key: keyObj, verify: verify, container: !!body.container, files: files,
      fetched: fetched,
      zip: '/api/builds/demo/all.zip'
    };
    state.mockBuilds.unshift({
      id: build.id, created: build.created, key: keyObj.hex, verify: verify, container: !!body.container,
      files: files.map(function (f) {
        return { device: f.device, name: f.name, filename: f.filename, size: f.size, sha256: f.sha256, download: f.download };
      }),
      zip: build.zip
    });
    return { ok: true, build: build, fetched: fetched };
  }

  function mockFetch(path, init) {
    var body = {};
    try { body = init && init.body ? JSON.parse(init.body) : {}; } catch (e) { body = {}; }
    var p = path.split('?')[0];
    var delay = 350;
    return new Promise(function (resolve, reject) {
      setTimeout(function () {
        try {
          if (p === '/api/health') {
            resolve({ ok: true, version: 'mock', python: 'demo', devices: MOCK_MODELS.length });
          } else if (p === '/api/devices') {
            resolve({ ok: true, devices: MOCK_MODELS, key_rules: mockRules() });
          } else if (p === '/api/firmware/status') {
            resolve(mockFwStatus());
          } else if (p === '/api/firmware/fetch') {
            resolve(mockFwFetch(body));
          } else if (p === '/api/key/random') {
            var v = 0;
            do { v = Math.floor(Math.random() * 0xFFFE) + 1; } while (!mockValidate(('000' + v.toString(16)).slice(-4)).ok);
            resolve({ ok: true, key: mockKeyObj(v.toString(16)) });
          } else if (p === '/api/key/random-ar') {
            var hex32 = '';
            for (var rbi = 0; rbi < 32; rbi++) hex32 += Math.floor(Math.random() * 16).toString(16).toUpperCase();
            resolve({ ok: true, ar_secret: hex32, ar_security: { level: 'hex128', label: '128-bit 独立加密', fingerprint: hex32.slice(0, 4) } });
          } else if (p === '/api/key/derive') {
            var pass = body.passphrase || '';
            if (!pass) {
              var e1 = new Error('口令不能为空');
              e1.data = { ok: false, error: '口令不能为空' };
              reject(e1); return;
            }
            var h = 0;
            for (var i = 0; i < pass.length; i++) h = (h * 31 + pass.charCodeAt(i)) & 0xFFFF;
            var tries = 0;
            while (!mockValidate(('000' + h.toString(16)).slice(-4)).ok && tries++ < 5000) h = (h + 1) & 0xFFFF;
            resolve({ ok: true, key: mockKeyObj(h.toString(16)) });
          } else if (p === '/api/key/validate') {
            var r = mockValidate(body.text);
            if (r.ok) resolve({ ok: true, key: r.key });
            else {
              var e2 = new Error(r.error || '密钥不合法');
              e2.data = { ok: false, error: r.error, suggest: r.suggest };
              reject(e2);
            }
          } else if (p === '/api/generate') {
            resolve(mockGenerate(body));
          } else if (p === '/api/builds') {
            resolve({ ok: true, builds: state.mockBuilds });
          } else if (p === '/api/firmware/upload') {
            var devId = (path.split('device=')[1] || '').split('&')[0];
            MOCK_MODELS.forEach(function (m) {
              if (m.id === devId) { m.firmware.present = true; m.firmware.matches = true; }
            });
            resolve({ ok: true, device: devId, matches: true, sha256: 'mock', size: 0 });
          } else if (p === '/api/android-trigger/info') {
            resolve({
              ok: true, available: true, version: '3.0.0', filename: 'GodoxX3FloatingTrigger-debug.apk',
              size: 5684120, sha256: fakeSha('apk-3.0.0'), download: '/api/android-trigger/apk',
              supports: [
                'X3 / X2T / XProII 全系 (Type-C USB HID 亚毫秒手机直连引闪)',
                'X3 Pro 全系 (BLE 蓝牙直连引闪)',
                'Godox BLE Mesh / 智云 ZYBL / 斯丹德 SIS & Nor_Photo',
                'Group A-F 绑定 + 闪光同步 + 16 步编程'
              ]
            });
          } else if (p === '/api/x3-usb/list') {
            var x3ms = ['x3c', 'x3s', 'x3n', 'x3f', 'x3o', 'x3l'];
            resolve({
              ok: true, proto_version: 1,
              items: x3ms.map(function (m) {
                return {
                  model: m, label: m.toUpperCase().replace('X3', 'X3-'),
                  filename: m.toUpperCase() + '_usb_trigger.bin',
                  available: true, size: 1021468, sha256: fakeSha('x3usb-' + m),
                  download: '/api/x3-usb/download/' + m
                };
              })
            });
          } else if (p === '/api/ble/status') {
            resolve({
              ok: true, bleak_available: false, pyserial_available: false,
              group_colors: { A: '#EF4444', B: '#22C55E', C: '#3B82F6', D: '#EAB308', E: '#A855F7', F: '#06B6D4', ALL: '#94A3B8' },
              lights: state.mockLights || []
            });
          } else if (p === '/api/ble/scan') {
            resolve({
              ok: true, mode: 'simulated', bleak_available: false,
              devices: [
                { name: 'Godox UL60Bi (Mesh)', address: 'FA:11:22:33:44:01', brand: 'godox_mesh', rssi: -46, recommended_group: 'A' },
                { name: 'Zhiyun MOLUS G60', address: 'FA:11:22:33:44:02', brand: 'zhiyun_zybl', rssi: -51, recommended_group: 'B' },
                { name: 'Sidande RGB-Pro (SIS)', address: 'FA:11:22:33:44:03', brand: 'sidande_sis', rssi: -56, recommended_group: 'C' },
                { name: 'amaran Pano 60c', address: 'A4:C1:38:60:C0:01', brand: 'amaran_mesh', rssi: -49, recommended_group: 'E' },
                { name: 'INKEE Gold Crow GC60', address: '4E:00:12:34:56:01', brand: 'inkee_gc', rssi: -50, recommended_group: 'F' }
              ]
            });
          } else if (p === '/api/ble/lights') {
            state.mockLights = state.mockLights || [];
            var brandNames = {
              godox_mesh: 'Godox UL60Bi (Mesh)',
              zhiyun_zybl: 'Zhiyun MOLUS G60',
              sidande_sis: 'Sidande RGB-Pro (SIS)',
              sidande_nor: 'Nor_Photo RGB',
              amaran_mesh: 'amaran Pano 60c',
              inkee_gc: 'INKEE Gold Crow GC60'
            };
            var lid = (body.brand || 'godox_mesh') + '-' + (state.mockLights.length + 1);
            var item = {
              id: lid, name: body.name || brandNames[body.brand] || 'BLE Light',
              address: body.address || 'FA:11:22:33:44:0' + (state.mockLights.length + 1),
              brand: body.brand || 'godox_mesh', brand_label: body.brand || 'godox_mesh',
              group: body.group || 'A', on: body.on !== false, dim: body.flash_mode ? 0 : (body.dim || 80),
              saved_dim: body.saved_dim || body.dim || 80, cct: body.cct || 5600,
              flash_mode: !!body.flash_mode, pulse_ms: 180, connected: true,
              pulse_count: 0, last_frame_hex: '55 AA 03 01 00 04 50 15 E0 00'
            };
            state.mockLights.push(item);
            resolve({ ok: true, light: item, encoded_frames: [] });
          } else if (p.indexOf('/api/ble/lights/') === 0) {
            state.mockLights = state.mockLights || [];
            var segs = p.split('/');
            var tid = segs[4];
            if ((init && init.method === 'DELETE') || segs[5] === 'delete') {
              state.mockLights = state.mockLights.filter(function (x) { return x.id !== tid; });
              resolve({ ok: true, deleted: tid });
            } else {
              var found = null;
              state.mockLights.forEach(function (x) {
                if (x.id !== tid) return;
                if (body.group) x.group = body.group;
                if (typeof body.on === 'boolean') x.on = body.on;
                if (typeof body.flash_mode === 'boolean') x.flash_mode = body.flash_mode;
                if (typeof body.dim === 'number') { x.dim = body.dim; if (body.dim > 0) x.saved_dim = body.dim; }
                if (typeof body.saved_dim === 'number') x.saved_dim = body.saved_dim;
                if (typeof body.cct === 'number') x.cct = body.cct;
                found = x;
              });
              resolve({ ok: true, light: found, encoded_frames: [] });
            }
          } else if (p === '/api/ble/flash_pulse') {
            var grp = body.group || 'ALL';
            var pulses = [];
            (state.mockLights || []).forEach(function (x) {
              if (x.flash_mode && (grp === 'ALL' || x.group === grp)) {
                x.pulse_count = (x.pulse_count || 0) + 1;
                pulses.push({ light_id: x.id, name: x.name, group: x.group, peak_dim: x.saved_dim || 80 });
              }
            });
            resolve({
              ok: true, group: grp, triggered_count: pulses.length, pulses: pulses,
              lights: state.mockLights || [],
              x3pro_b8_frames: { rising_hex: 'F0 B8 19 01 0F 50 50 38 12 01 A4', falling_hex: 'F0 B8 19 00 0F 50 00 38 12 00 39' }
            });
          } else {
            resolve({ ok: true });
          }
        } catch (err) {
          reject(err);
        }
      }, delay);
    });
  }

  /* -------------------------------------------------- 工作区 2：协同中控 */
  var SYN_GROUPS = ['A', 'B', 'C', 'D', 'E', 'F'];
  var SYN_GROUP_COLORS = {
    A: '#EF4444', B: '#22C55E', C: '#3B82F6',
    D: '#EAB308', E: '#A855F7', F: '#06B6D4'
  };
  var SYN_BRAND_SHORT = {
    godox_mesh: 'Godox Mesh',
    godox_24g: 'Godox 2.4G',
    zhiyun_zybl: 'Zhiyun ZYBL',
    sidande_sis: 'Sidande SIS',
    sidande_nor: 'Sidande Nor',
    amaran_mesh: 'Amaran Mesh',
    inkee_gc: 'INKEE 影器'
  };
  var synSliderTimers = {};

  function bindSynergyEvents() {
    if (state.synergy.bound) return;
    state.synergy.bound = true;

    var btnX3 = $('btn-syn-custom-x3');
    if (btnX3) {
      btnX3.addEventListener('click', function () {
        setView('studio');
        gotoStep(1);
        state.deviceQuery = '';
        if (els.deviceSearch) els.deviceSearch.value = '';
        if (els.deviceSearchClear) els.deviceSearchClear.classList.add('hidden');
        var x3Btn = document.querySelector('#device-filter-chips [data-filter="x3"]');
        if (x3Btn) x3Btn.click();
      });
    }
    var btnX3Pro = $('btn-syn-custom-x3pro');
    if (btnX3Pro) {
      btnX3Pro.addEventListener('click', function () {
        setView('studio');
        gotoStep(1);
        var x3Btn = document.querySelector('#device-filter-chips [data-filter="x3"]');
        if (x3Btn) x3Btn.click();
        state.deviceQuery = 'Pro';
        if (els.deviceSearch) els.deviceSearch.value = 'Pro';
        if (els.deviceSearchClear) els.deviceSearchClear.classList.remove('hidden');
        renderDevices();
      });
    }
    var btnScan = $('btn-syn-scan');
    if (btnScan) btnScan.addEventListener('click', synergyScan);

    var btnPulse = $('btn-syn-pulse');
    if (btnPulse) btnPulse.addEventListener('click', synergyFlashPulse);

    var bleCard = $('synergy-ble-card');
    if (bleCard) {
      bleCard.addEventListener('click', function (ev) {
        var addBtn = ev.target && ev.target.closest ? ev.target.closest('[data-add-brand]') : null;
        if (addBtn) {
          synergyAddLight({ brand: addBtn.getAttribute('data-add-brand') });
          return;
        }
        var tile = ev.target && ev.target.closest ? ev.target.closest('[data-syn-grp-tile]') : null;
        if (tile) {
          var g = tile.getAttribute('data-syn-grp-tile');
          state.synergy.activeGroup = (state.synergy.activeGroup === g) ? 'ALL' : g;
          renderSynergyBle();
          return;
        }
        var scanPick = ev.target && ev.target.closest ? ev.target.closest('[data-syn-scan-idx]') : null;
        if (scanPick) {
          var idx = Number(scanPick.getAttribute('data-syn-scan-idx'));
          var dev = state.synergy.scanDevices[idx];
          if (dev) {
            synergyAddLight({
              brand: dev.brand,
              name: dev.name,
              address: dev.address,
              group: state.synergy.activeGroup !== 'ALL' ? state.synergy.activeGroup : (dev.recommended_group || 'A')
            });
          }
          return;
        }
        var grpBtn = ev.target && ev.target.closest ? ev.target.closest('[data-syn-group]') : null;
        if (grpBtn) {
          var card1 = grpBtn.closest('[data-light-id]');
          if (card1) synergyUpdateLight(card1.getAttribute('data-light-id'), { group: grpBtn.getAttribute('data-syn-group') }, true);
          return;
        }
        var actBtn = ev.target && ev.target.closest ? ev.target.closest('[data-syn-act]') : null;
        if (actBtn) {
          var card2 = actBtn.closest('[data-light-id]');
          if (!card2) return;
          var lid = card2.getAttribute('data-light-id');
          var act = actBtn.getAttribute('data-syn-act');
          var light = synergyFindLight(lid);
          if (!light) return;
          if (act === 'toggle-flash') {
            synergyUpdateLight(lid, { flash_mode: !light.flash_mode }, true);
          } else if (act === 'toggle-power') {
            synergyUpdateLight(lid, { on: !light.on }, true);
          } else if (act === 'delete') {
            synergyDeleteLight(lid);
          }
        }
      });

      bleCard.addEventListener('input', function (ev) {
        var inp = ev.target;
        if (!inp || !inp.getAttribute) return;
        var kind = inp.getAttribute('data-syn-slider');
        if (!kind) return;
        var card = inp.closest('[data-light-id]');
        if (!card) return;
        var lid = card.getAttribute('data-light-id');
        var val = Number(inp.value);
        var out = card.querySelector('[data-syn-out="' + kind + '"]');
        if (out) out.textContent = kind === 'cct' ? (val + 'K') : (val + '%');
        var light = synergyFindLight(lid);
        var payload = {};
        if (kind === 'cct') {
          payload.cct = val;
        } else if (light && light.flash_mode) {
          payload.saved_dim = Math.max(1, val);
        } else {
          payload.dim = val;
        }
        var tkey = lid + ':' + kind;
        if (synSliderTimers[tkey]) clearTimeout(synSliderTimers[tkey]);
        synSliderTimers[tkey] = setTimeout(function () {
          delete synSliderTimers[tkey];
          synergyUpdateLight(lid, payload, false);
        }, 90);
      });
    }
  }

  function synergyFindLight(id) {
    var lights = (state.synergy.ble && state.synergy.ble.lights) || [];
    for (var i = 0; i < lights.length; i++) {
      if (lights[i].id === id) return lights[i];
    }
    return null;
  }

  function loadSynergy(force) {
    bindSynergyEvents();
    if (state.synergy.loading) return Promise.resolve();
    if (state.synergy.loaded && !force) {
      renderSynergyApk();
      renderSynergyX3();
      renderSynergyBle();
      return Promise.resolve();
    }
    state.synergy.loading = true;
    return Promise.all([
      apiGet('/api/android-trigger/info').catch(function () { return { ok: false }; }),
      apiGet('/api/x3-usb/list').catch(function () { return { ok: false, items: [] }; }),
      apiGet('/api/ble/status').catch(function () { return { ok: false, lights: [] }; })
    ]).then(function (res) {
      state.synergy.apk = res[0] || {};
      state.synergy.x3usb = res[1] || { items: [] };
      state.synergy.ble = res[2] || { lights: [] };
      state.synergy.loaded = true;
      state.synergy.loading = false;
      renderSynergyApk();
      renderSynergyX3();
      renderSynergyBle();
    }).catch(function () {
      state.synergy.loading = false;
    });
  }

  function renderSynergyApk() {
    var apk = state.synergy.apk || {};
    var ver = apk.version || '3.0.0';
    var verEl = $('syn-apk-ver');
    var dlEl = $('syn-apk-dl');
    var sizeEl = $('syn-apk-size');
    var shaEl = $('syn-apk-sha');
    var capsEl = $('syn-apk-caps');
    if (verEl) verEl.textContent = 'v' + ver;
    if (dlEl) {
      dlEl.href = apk.download || '/api/android-trigger/apk';
      dlEl.setAttribute('download', 'GodoxX3FloatingTrigger-v' + ver + '.apk');
      dlEl.classList.toggle('hidden', apk.available === false);
      if (state.mock && !dlEl.dataset.mockBound) {
        dlEl.dataset.mockBound = '1';
        dlEl.addEventListener('click', function (ev) {
          ev.preventDefault();
          toast('info', '演示模式', '启动本地服务后可下载真实 APK');
        });
      }
    }
    if (sizeEl) sizeEl.textContent = apk.available ? fmtSize(apk.size) : '未编译';
    if (shaEl) shaEl.textContent = apk.available ? ('SHA256 ' + shortSha(apk.sha256, 10, 8)) : '—';
    if (capsEl) {
      var list = apk.supports || [];
      capsEl.innerHTML = list.map(function (c) {
        return '<span class="hub-badge">' + ico('checkCircle', 12) + '<span>' + esc(c) + '</span></span>';
      }).join('');
    }
  }

  function renderSynergyX3() {
    var x3u = state.synergy.x3usb || {};
    var verEl = $('syn-x3-ver');
    var gridEl = $('syn-x3-grid');
    if (verEl) verEl.textContent = 'v' + (x3u.proto_version || 1);
    if (!gridEl) return;
    var items = x3u.items || [];
    if (!items.length) {
      gridEl.innerHTML = '<div class="syn-empty">暂无 X3 固件列表</div>';
      return;
    }
    gridEl.innerHTML = items.map(function (it) {
      return '<a class="x3-dl-item" href="' + esc(it.download) + '" download="' + esc(it.filename) + '">' +
        '<strong>' + esc(it.label) + '</strong>' +
        '<span>' + esc(it.available ? shortSha(it.sha256, 6, 4) : '即时生成') + ico('download', 13) + '</span>' +
      '</a>';
    }).join('');
    if (state.mock) {
      Array.prototype.forEach.call(gridEl.querySelectorAll('a'), function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          toast('info', '演示模式', '启动本地服务后可下载真实固件');
        });
      });
    }
  }

  function renderSynergyGroups() {
    var bar = $('syn-groups-bar');
    if (!bar) return;
    var lights = (state.synergy.ble && state.synergy.ble.lights) || [];
    var colors = (state.synergy.ble && state.synergy.ble.group_colors) || SYN_GROUP_COLORS;
    bar.innerHTML = SYN_GROUPS.map(function (g) {
      var inG = lights.filter(function (l) { return l.group === g; });
      var active = state.synergy.activeGroup === g;
      var meta = '空闲';
      if (inG.length) {
        var first = inG[0];
        var flashCnt = inG.filter(function (l) { return l.flash_mode; }).length;
        meta = flashCnt > 0
          ? ('闪光待命 · ' + (first.saved_dim || first.dim || 80) + '%')
          : ((first.on ? (first.dim + '%') : 'OFF') + ' · ' + first.cct + 'K');
      }
      return '<button type="button" class="syn-grp-tile' + (active ? ' is-active' : '') + '" data-syn-grp-tile="' + g + '">' +
        '<div class="g-top">' +
          '<span class="g-id"><i class="syn-grp-dot" style="background:' + esc(colors[g] || '#6fa8a5') + '"></i>' + g + '</span>' +
          '<span class="g-cnt">' + inG.length + ' 灯</span>' +
        '</div>' +
        '<div class="g-meta">' + esc(meta) + '</div>' +
      '</button>';
    }).join('');
  }

  function renderSynergyScan() {
    var box = $('syn-scan-bar');
    if (!box) return;
    var devs = state.synergy.scanDevices || [];
    if (!devs.length) {
      box.classList.add('hidden');
      box.innerHTML = '';
      return;
    }
    box.classList.remove('hidden');
    box.innerHTML = '<span class="syn-scan-label">发现 ' + devs.length + ' 台 · 点击接入</span>' +
      devs.map(function (d, i) {
        return '<button type="button" class="syn-scan-item" data-syn-scan-idx="' + i + '">' +
          ico('plus', 12) + '<span>' + esc(d.name) + '</span><small>' + esc(d.rssi) + 'dBm</small>' +
        '</button>';
      }).join('');
  }

  function renderSynergyPulseBanner() {
    var el = $('syn-pulse-banner');
    if (!el) return;
    var p = state.synergy.lastPulse;
    if (!p) {
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    var b8 = p.x3pro_b8_frames || {};
    el.classList.remove('hidden');
    el.innerHTML =
      '<span><b>脉冲完成</b> · 组 ' + esc(p.group) + ' · 触发 ' + esc(p.triggered_count) + ' 盏灯</span>' +
      (b8.rising_hex ? '<span>B8 ↑ <b>' + esc(b8.rising_hex) + '</b></span>' : '');
  }

  function renderSynergyLights() {
    var grid = $('syn-lights-grid');
    if (!grid) return;
    var lights = (state.synergy.ble && state.synergy.ble.lights) || [];
    var grp = state.synergy.activeGroup || 'ALL';
    var shown = grp === 'ALL' ? lights : lights.filter(function (l) { return l.group === grp; });
    if (!shown.length) {
      grid.innerHTML =
        '<div class="syn-empty">' +
          '<strong>' + (grp === 'ALL' ? '尚未接入常亮灯' : ('组 ' + grp + ' 暂无绑定灯具')) + '</strong>' +
          '<span>点击上方「扫描」或品牌按钮添加灯具并绑定至 Group A–F</span>' +
        '</div>';
      return;
    }
    grid.innerHTML = shown.map(function (l) {
      var dimVal = l.flash_mode ? (l.saved_dim || 80) : (l.dim || 0);
      var dimLabel = l.flash_mode ? '峰值' : '亮度';
      var bShort = SYN_BRAND_SHORT[l.brand] || l.brand;
      var grpBtns = SYN_GROUPS.map(function (g) {
        return '<button type="button" class="syn-gbtn' + (l.group === g ? ' is-active' : '') + '" data-syn-group="' + g + '">' + g + '</button>';
      }).join('');
      return '' +
        '<article class="syn-light-card' + (!l.on ? ' is-off' : '') + '" data-light-id="' + esc(l.id) + '">' +
          '<div class="syn-light-head">' +
            '<div class="syn-light-ident">' +
              '<b>' + esc(l.name) + '</b>' +
              '<span class="syn-light-sub">' + esc(bShort) + ' · ' + esc(l.address) + '</span>' +
            '</div>' +
            '<div class="syn-light-ctrls">' +
              '<button type="button" class="syn-chip-btn' + (l.flash_mode ? ' is-on' : '') + '" data-syn-act="toggle-flash" title="闪光同步模式">' +
                ico('bolt', 11) + '<span>' + (l.flash_mode ? '闪光同步' : '常亮') + '</span>' +
              '</button>' +
              '<button type="button" class="syn-chip-btn' + (l.on ? ' is-power-on' : '') + '" data-syn-act="toggle-power">' +
                (l.on ? 'ON' : 'OFF') +
              '</button>' +
              '<button type="button" class="syn-chip-btn is-del" data-syn-act="delete" aria-label="移除">' +
                ico('trash', 12) +
              '</button>' +
            '</div>' +
          '</div>' +
          '<div class="syn-light-grps" role="group" aria-label="绑定分组">' + grpBtns + '</div>' +
          '<label class="syn-slider-row">' +
            '<span>' + dimLabel + '</span>' +
            '<input type="range" min="' + (l.flash_mode ? 1 : 0) + '" max="100" step="1" value="' + esc(dimVal) + '" data-syn-slider="dim">' +
            '<output data-syn-out="dim">' + esc(dimVal) + '%</output>' +
          '</label>' +
          '<label class="syn-slider-row">' +
            '<span>色温</span>' +
            '<input type="range" min="2500" max="10000" step="100" value="' + esc(l.cct || 5600) + '" data-syn-slider="cct">' +
            '<output data-syn-out="cct">' + esc(l.cct || 5600) + 'K</output>' +
          '</label>' +
          '<div class="syn-hex-line">' +
            '<span class="syn-hex-code" title="' + esc(l.last_frame_hex || '') + '">' + esc(l.last_frame_hex || '—') + '</span>' +
            '<span class="syn-pulse-cnt">×' + esc(l.pulse_count || 0) + '</span>' +
          '</div>' +
        '</article>';
    }).join('');
  }

  function renderSynergyBle() {
    var ble = state.synergy.ble || {};
    var lights = ble.lights || [];
    var modeEl = $('syn-ble-mode');
    if (modeEl) {
      modeEl.textContent = (ble.bleak_available ? 'BLE 实时' : '协议仿真') + ' · ' + lights.length + ' 灯';
    }
    var pulseBtn = $('btn-syn-pulse');
    if (pulseBtn) {
      var lbl = state.synergy.activeGroup === 'ALL' ? '联合爆闪' : ('联合爆闪 · 组 ' + state.synergy.activeGroup);
      pulseBtn.innerHTML = ico('bolt', 14) + '<span>' + esc(lbl) + '</span>';
    }
    renderSynergyGroups();
    renderSynergyScan();
    renderSynergyPulseBanner();
    renderSynergyLights();
  }

  function synergyScan() {
    if (state.synergy.scanning) return;
    state.synergy.scanning = true;
    var btn = $('btn-syn-scan');
    if (btn) btn.disabled = true;
    apiPost('/api/ble/scan', { timeout: 3.0, brand: 'all' }).then(function (res) {
      state.synergy.scanDevices = res.devices || [];
      renderSynergyScan();
      toast('success', '扫描完成', '发现 ' + state.synergy.scanDevices.length + ' 台设备');
    }).catch(function (err) {
      toast('error', '扫描失败', err.message || '');
    }).then(function () {
      state.synergy.scanning = false;
      if (btn) btn.disabled = false;
    });
  }

  function synergyAddLight(spec) {
    var grp = spec.group;
    if (!grp) {
      if (state.synergy.activeGroup && state.synergy.activeGroup !== 'ALL') {
        grp = state.synergy.activeGroup;
      } else {
        grp = SYN_GROUPS[state.synergy.brandCounter % SYN_GROUPS.length];
        state.synergy.brandCounter += 1;
      }
    }
    var payload = Object.assign({
      brand: 'godox_mesh',
      group: grp,
      on: true,
      dim: 80,
      saved_dim: 80,
      cct: 5600,
      flash_mode: true
    }, spec, { group: grp });
    apiPost('/api/ble/lights', payload).then(function (res) {
      if (!state.synergy.ble) state.synergy.ble = { lights: [] };
      var lights = state.synergy.ble.lights || [];
      var nl = res.light;
      if (nl) {
        var idx = -1;
        for (var i = 0; i < lights.length; i++) if (lights[i].id === nl.id) idx = i;
        if (idx >= 0) lights[idx] = nl; else lights.push(nl);
        state.synergy.ble.lights = lights;
      }
      renderSynergyBle();
    }).catch(function (err) {
      toast('error', '添加失败', err.message || '');
    });
  }

  function synergyUpdateLight(lightId, patch, fullRender) {
    apiPost('/api/ble/lights/' + encodeURIComponent(lightId) + '/config', patch).then(function (res) {
      var nl = res.light;
      if (nl && state.synergy.ble && Array.isArray(state.synergy.ble.lights)) {
        for (var i = 0; i < state.synergy.ble.lights.length; i++) {
          if (state.synergy.ble.lights[i].id === nl.id) {
            state.synergy.ble.lights[i] = nl;
            break;
          }
        }
      }
      if (fullRender) {
        renderSynergyBle();
      } else if (nl) {
        renderSynergyGroups();
        var card = document.querySelector('.syn-light-card[data-light-id="' + lightId + '"]');
        if (card) {
          var hexEl = card.querySelector('.syn-hex-code');
          if (hexEl) {
            hexEl.textContent = nl.last_frame_hex || '—';
            hexEl.title = nl.last_frame_hex || '';
          }
        }
      }
    }).catch(function (err) {
      toast('error', '调参失败', err.message || '');
    });
  }

  function synergyDeleteLight(lightId) {
    apiDelete('/api/ble/lights/' + encodeURIComponent(lightId)).then(function () {
      if (state.synergy.ble && Array.isArray(state.synergy.ble.lights)) {
        state.synergy.ble.lights = state.synergy.ble.lights.filter(function (l) { return l.id !== lightId; });
      }
      renderSynergyBle();
    }).catch(function (err) {
      toast('error', '移除失败', err.message || '');
    });
  }

  function synergyFlashPulse() {
    var grp = state.synergy.activeGroup || 'ALL';
    apiPost('/api/ble/flash_pulse', { group: grp, fire_cmd: 'shutter_fire' }).then(function (res) {
      state.synergy.lastPulse = res;
      if (Array.isArray(res.lights) && state.synergy.ble) {
        state.synergy.ble.lights = res.lights;
      }
      renderSynergyBle();
      var pulses = res.pulses || [];
      if (!pulses.length) {
        toast('info', '未命中闪光待命灯具', '请先添加灯具并开启「闪光同步」');
        return;
      }
      pulses.forEach(function (p) {
        var card = document.querySelector('.syn-light-card[data-light-id="' + p.light_id + '"]');
        if (card) {
          card.classList.add('is-flashing');
          setTimeout(function () { card.classList.remove('is-flashing'); }, 460);
        }
      });
    }).catch(function (err) {
      toast('error', '爆闪失败', err.message || '');
    });
  }

  /* ------------------------------------------------------ G1-G3 统一刷机台 */
  var FL_PREFS_KEY = 'godox_flasher_cfg_v2';
  var FL_STAGE_LABELS = {
    idle: '待命',
    init: '初始化',
    erase: '擦除中',
    write: '写入中',
    verify: '校验中',
    reset: '重启中',
    done: '完成',
    error: '失败',
    cancelled: '已中止'
  };

  function deviceExpectedProtocol(dev) {
    if (!dev) return 'G3';
    var img = String((dev.firmware && dev.firmware.path) || dev.image || dev.out_name || '').toLowerCase();
    if (img.endsWith('.fri')) return 'G1';
    if (img.endsWith('.dfu')) return 'G2';
    return 'G3';
  }

  function flasherIsJobActive() {
    var j = state.flasher.job;
    return !!state.flasher.starting || !!(j && (j.status === 'running' || j.status === 'queued'));
  }

  function isFlasherUnifiedReady() {
    if (state.flasher.directKind === 'stock') return true;
    return /^[0-9A-Fa-f]{1,4}$/.test((state.flasher.directKey || '').trim());
  }

  function loadFlasherPrefs() {
    try {
      var raw = window.localStorage.getItem(FL_PREFS_KEY);
      if (!raw) return;
      var saved = JSON.parse(raw);
      if (!saved || typeof saved !== 'object') return;
      if (saved.directKind === 'stock' || saved.directKind === 'patch') {
        state.flasher.directKind = saved.directKind;
      }
      if (typeof saved.directKey === 'string') {
        state.flasher.directKey = saved.directKey.replace(/[^0-9a-fA-F]/g, '').toUpperCase().slice(0, 4);
      }
      if (typeof saved.watchUsb === 'boolean') state.flasher.watchUsb = saved.watchUsb;
      if (typeof saved.autoFlash === 'boolean') state.flasher.autoFlash = saved.autoFlash;
      if (saved.unified && typeof saved.unified === 'object') {
        var legacyPwr = saved.unified.power_ext !== false;
        var minP = String(saved.unified.min_power || (legacyPwr ? '1024' : 'stock'));
        // 统一配置保留 512，落实到各机型时再按其 choices 映射。
        if (['stock', '512', '1024', '2048', '4096', '8192'].indexOf(minP) === -1) minP = '1024';
        var maxP = String(saved.unified.max_power || (legacyPwr ? '1.1' : 'stock'));
        if (['stock', '1.1', '1.3'].indexOf(maxP) === -1) maxP = '1.1';
        state.flasher.unified = {
          min_power: minP,
          max_power: maxP,
          anti_replay: saved.unified.anti_replay !== false,
          touch_ui: saved.unified.touch_ui !== false,
          led_suite: saved.lightScope === "standalone" && saved.unified.led_suite === true,
          usb_trigger: saved.unified.usb_trigger !== false,
          tx_id: String(saved.unified.tx_id || '0')
        };
      }
      if (Array.isArray(saved.queue)) {
        var seen = {};
        state.flasher.queue = saved.queue.filter(function (id) {
          var s = String(id || '');
          if (!s || seen[s]) return false;
          seen[s] = true;
          return true;
        });
      }
    } catch (e) {}
  }

  function saveFlasherPrefs() {
    try {
      window.localStorage.setItem(FL_PREFS_KEY, JSON.stringify({
        directKind: state.flasher.directKind,
        directKey: state.flasher.directKey,
        watchUsb: state.flasher.watchUsb,
        autoFlash: state.flasher.autoFlash,
        lightScope: "standalone",
        unified: state.flasher.unified,
        queue: state.flasher.queue
      }));
    } catch (e) {}
  }

  function syncFlasherUnifiedDOM() {
    var watchEl = $('fl-opt-watch');
    var autoEl = $('fl-opt-autoflash');
    var keyEl = $('fl-direct-key');
    var minPwrEl = $('fl-cfg-minpwr');
    var maxPwrEl = $('fl-cfg-maxpwr');
    var txEl = $('fl-cfg-txid');
    var arEl = $('fl-cfg-ar');
    var touchEl = $('fl-cfg-touch');
    var usbTrigEl = $('fl-cfg-usbtrig');
    var keyRow = $('fl-direct-key-row');
    var chips = $('fl-feature-chips');
    var odWarn = $('fl-cfg-od-warn');
    var p8192Warn = $('fl-cfg-8192-warn');

    if (watchEl) watchEl.checked = !!state.flasher.watchUsb;
    if (autoEl) autoEl.checked = !!state.flasher.autoFlash;
    if (keyEl && keyEl.value !== (state.flasher.directKey || '')) keyEl.value = state.flasher.directKey || '';
    var u = state.flasher.unified || {};
    var curMin = String(u.min_power || '1024');
    var isExpMin = (curMin === '2048' || curMin === '4096' || curMin === '8192');
    if (minPwrEl) {
      minPwrEl.value = curMin;
      minPwrEl.classList.toggle('is-danger', isExpMin);
    }
    if (maxPwrEl) {
      maxPwrEl.value = String(u.max_power || '1.1');
      maxPwrEl.classList.toggle('is-danger', u.max_power === '1.3');
    }
    if (txEl) txEl.value = String(u.tx_id || '0');
    if (arEl) arEl.checked = u.anti_replay !== false;
    if (touchEl) touchEl.checked = u.touch_ui !== false;
    syncStandaloneLights();
    if (usbTrigEl) usbTrigEl.checked = u.usb_trigger !== false;

    var isStock = state.flasher.directKind === 'stock';
    if (keyRow) keyRow.classList.toggle('hidden', isStock);
    var flPresetBar = $('fl-key-presets-bar');
    if (flPresetBar) flPresetBar.classList.toggle('hidden', isStock);
    if (chips) chips.classList.toggle('hidden', isStock);
    if (odWarn) odWarn.classList.toggle('hidden', isStock || u.max_power !== '1.3');
    if (p8192Warn) p8192Warn.classList.toggle('hidden', isStock || !isExpMin);
    Array.prototype.forEach.call(document.querySelectorAll('[data-fl-kind]'), function (b) {
      b.classList.toggle('is-active', b.getAttribute('data-fl-kind') === state.flasher.directKind);
    });
    syncPowerRangeDOM();
    updateFlasherWatchPill();
  }

  function updateFlasherWatchPill() {
    var pill = $('fl-watch-pill');
    if (!pill) return;
    if (state.mock) {
      pill.textContent = '演示模式';
    } else if (flasherIsJobActive()) {
      pill.textContent = '刷写中暂停侦测';
    } else if (!state.flasher.watchUsb) {
      pill.textContent = '手动扫描';
    } else if (state.flasher.autoFlash) {
      pill.textContent = '自动侦测 · 识别即刷';
    } else {
      pill.textContent = '自动侦测中';
    }
  }

  function startFlasherWatch() {
    stopFlasherWatch();
    updateFlasherWatchPill();
    if (state.mock || !state.flasher.watchUsb || state.activeView !== 'flasher') return;
    state.flasher.watchTimer = setInterval(function () {
      if (state.activeView !== 'flasher' || !state.flasher.watchUsb) {
        stopFlasherWatch();
        return;
      }
      if (flasherIsJobActive() || state.flasher.scanning) return;
      flasherScanDevices(false, null, true);
    }, 2000);
  }

  function stopFlasherWatch() {
    if (state.flasher.watchTimer) {
      clearInterval(state.flasher.watchTimer);
      state.flasher.watchTimer = null;
    }
    updateFlasherWatchPill();
  }

  function cancelFlasherCountdown(markSkipped) {
    if (state.flasher.countdownTimer) {
      clearInterval(state.flasher.countdownTimer);
      state.flasher.countdownTimer = null;
    }
    var target = state.flasher.countdownTarget;
    if (markSkipped && target && target.hwKey) {
      if (!state.flasher.skippedAutoHwKeys) state.flasher.skippedAutoHwKeys = {};
      state.flasher.skippedAutoHwKeys[target.hwKey] = true;
    }
    state.flasher.countdownTarget = null;
    renderFlasherCountdownBanner();
  }

  function renderFlasherCountdownBanner() {
    var el = $('fl-countdown-banner');
    if (!el) return;
    var t = state.flasher.countdownTarget;
    if (!t) {
      el.classList.add('hidden');
      el.innerHTML = '';
      return;
    }
    var modeTxt = state.flasher.directKind === 'stock'
      ? '原版恢复'
      : ('0x' + (state.flasher.directKey || '').toUpperCase());
    el.classList.remove('hidden');
    el.innerHTML =
      '<span>' + ico('bolt', 14) + ' 识别到 <b>' + esc(t.model) + '</b>（' + esc(t.protocol) + ' · ' + esc(modeTxt) + '），' +
        t.remaining + ' 秒后自动刷入</span>' +
      '<div class="fl-match-actions">' +
        '<button type="button" class="btn btn-primary btn-xs" id="btn-fl-cd-now">立即开刷</button>' +
        '<button type="button" class="btn btn-ghost btn-xs" id="btn-fl-cd-cancel">取消</button>' +
      '</div>';
    var btnNow = el.querySelector('#btn-fl-cd-now');
    var btnCan = el.querySelector('#btn-fl-cd-cancel');
    if (btnNow) {
      btnNow.addEventListener('click', function () {
        var cur = state.flasher.countdownTarget;
        cancelFlasherCountdown(false);
        if (cur) flasherRunDirect(cur.deviceId, cur.usbId);
      });
    }
    if (btnCan) {
      btnCan.addEventListener('click', function () {
        cancelFlasherCountdown(true);
        toast('info', '已取消本次自动开刷', '可点击设备卡中的按钮手动刷入，或重新插拔数据线。');
      });
    }
  }

  function pauseAutoFlash() {
    cancelFlasherCountdown(false);
    if (!state.flasher.autoFlash) return;
    state.flasher.autoFlash = false;
    var toggle = $('fl-opt-autoflash');
    if (toggle) toggle.checked = false;
    saveFlasherPrefs();
    updateFlasherWatchPill();
    toast('warning', '自动刷写已暂停', '请先检查连接和任务记录。如需继续，请重新勾选自动刷写。');
  }

  function evaluateAutoFlash() {
    if (state.activeView !== 'flasher' || state.flasher.sourceMode !== 'direct' || !state.flasher.autoFlash || flasherIsJobActive() || !isFlasherUnifiedReady()) {
      if (state.flasher.countdownTarget) cancelFlasherCountdown(false);
      return;
    }
    var devs = state.flasher.devices || [];
    var flashedMap = state.flasher.flashedHwKeys || {};
    var skippedMap = state.flasher.skippedAutoHwKeys || {};
    var candidate = null;
    for (var i = 0; i < devs.length; i++) {
      var d = devs[i];
      var m = d.match;
      var hwKey = d.hardware_key || d.id;
      // 防变砖硬规则：仅允许硬件自报唯一型号的 G3 V2.0 设备 (hardware_exact) 自动倒计时开刷！
      // G1 / G2 / G3 Legacy 底层协议不上报型号，严禁自动开刷！
      if (
        d.driver_status !== 'ready' ||
        !m ||
        m.confidence !== 'hardware_exact' ||
        !m.hardware_verified ||
        !m.auto_flash_safe ||
        !m.matched_device_id
      ) continue;
      if (m.already_done || flashedMap[hwKey] || skippedMap[hwKey]) continue;
      candidate = {
        deviceId: m.matched_device_id,
        model: m.matched_model || m.matched_device_id,
        protocol: d.protocol,
        usbId: d.id,
        hwKey: hwKey
      };
      break;
    }
    if (!candidate) {
      if (state.flasher.countdownTarget) cancelFlasherCountdown(false);
      return;
    }
    var cur = state.flasher.countdownTarget;
    if (cur && cur.hwKey === candidate.hwKey && cur.deviceId === candidate.deviceId) {
      return;
    }
    cancelFlasherCountdown(false);
    state.flasher.countdownTarget = {
      deviceId: candidate.deviceId,
      model: candidate.model,
      protocol: candidate.protocol,
      usbId: candidate.usbId,
      hwKey: candidate.hwKey,
      remaining: 2
    };
    renderFlasherCountdownBanner();
    state.flasher.countdownTimer = setInterval(function () {
      var t = state.flasher.countdownTarget;
      if (!t || state.activeView !== 'flasher' || !state.flasher.autoFlash || flasherIsJobActive()) {
        cancelFlasherCountdown(false);
        return;
      }
      t.remaining -= 1;
      if (t.remaining <= 0) {
        var runTarget = { deviceId: t.deviceId, usbId: t.usbId };
        cancelFlasherCountdown(false);
        flasherRunDirect(runTarget.deviceId, runTarget.usbId);
      } else {
        renderFlasherCountdownBanner();
      }
    }, 1000);
  }

  function setFlasherSourceMode(mode) {
    state.flasher.sourceMode = (mode === 'file') ? 'file' : 'direct';
    var isDirect = state.flasher.sourceMode === 'direct';
    var dp = $('fl-direct-panel');
    var fp = $('fl-file-panel');
    if (dp) dp.classList.toggle('hidden', !isDirect);
    if (fp) fp.classList.toggle('hidden', isDirect);
    Array.prototype.forEach.call(document.querySelectorAll('[data-fl-src]'), function (b) {
      b.classList.toggle('is-active', b.getAttribute('data-fl-src') === state.flasher.sourceMode);
    });
    if (!isDirect) cancelFlasherCountdown(false);
    renderFlasherDevices();
    renderFlasherFirmware();
    renderFlasherCompatibility();
  }

  function setFlasherDirectKind(kind) {
    state.flasher.directKind = (kind === 'stock') ? 'stock' : 'patch';
    saveFlasherPrefs();
    syncFlasherUnifiedDOM();
    renderFlasherDevices();
    renderFlasherQueue();
    renderFlasherCompatibility();
    evaluateAutoFlash();
  }

  function flasherAddToQueue(devId, quiet) {
    if (!devId || !deviceById(devId)) return false;
    if (state.flasher.queue.indexOf(devId) !== -1) {
      if (!quiet) toast('info', '已在待刷队列', (deviceById(devId).model || devId) + ' 已在队列中');
      return false;
    }
    state.flasher.queue.push(devId);
    saveFlasherPrefs();
    renderFlasherPicker();
    renderFlasherQueue();
    if (!quiet) flasherScanDevices(false, null, true);
    return true;
  }

  function flasherRemoveFromQueue(devId) {
    state.flasher.queue = state.flasher.queue.filter(function (id) { return id !== devId; });
    state.flasher.done = state.flasher.done.filter(function (id) { return id !== devId; });
    saveFlasherPrefs();
    renderFlasherPicker();
    renderFlasherQueue();
    flasherScanDevices(false, null, true);
  }

  function flasherToggleInQueue(devId) {
    if (!devId) return;
    if (state.flasher.queue.indexOf(devId) !== -1) {
      flasherRemoveFromQueue(devId);
    } else {
      flasherAddToQueue(devId, false);
    }
  }

  /* 推算当前统一配置在该机型上实际生效的精简参数标（用于队列卡片实时透视） */
  function flasherEffectiveCapsForDevice(dev) {
    if (!dev) return [];
    if (state.flasher.directKind === 'stock') {
      return [{ text: '原版恢复', cls: '' }];
    }
    var u = state.flasher.unified || {};
    var opts = normalizeDeviceOptions(dev);
    var has = {};
    opts.forEach(function (o) { has[optionIdOf(o)] = o; });
    var caps = [];

    // 最低功率
    var minP = u.min_power || '1024';
    if (has.min_power) {
      // 「原版」档的数值按机型实际 choices 决定：声明 stock 的机型原版下限是 1/512。
      // 兜底值保留 256 仅用于 choices 里既无 stock、也无从判定的极端情况。
      var hasStockChoice = Array.isArray(has.min_power.choices) && has.min_power.choices.some(function (c) {
        return String((c && typeof c === 'object') ? c.value : c) === 'stock';
      });
      var x3Min = (minP === 'stock') ? (hasStockChoice ? '512' : '256') : minP;
      var x3Cls = (x3Min === '2048' || x3Min === '4096' || x3Min === '8192') ? 'is-hot' : ((x3Min === '256' || x3Min === '512') ? '' : 'is-pwr');
      caps.push({ text: '1/' + x3Min + ((minP === 'stock') ? ' 原版' : ''), cls: x3Cls });
    } else if ((minP === '2048' || minP === '4096' || minP === '8192') && has.unlock_8192) {
      caps.push({ text: '1/8192 实验', cls: 'is-hot' });
    } else if ((minP === '2048' || minP === '4096' || minP === '8192' || minP === '1024') && has.unlock_1024) {
      caps.push({ text: '1/1024', cls: 'is-pwr' });
    } else if (minP === '512' && has.unlock_512) {
      caps.push({ text: '1/512', cls: 'is-pwr' });
    } else if (minP === '512' && NATIVE_512_IDS[String(dev.id || '').toLowerCase()]) {
      caps.push({ text: '1/512 原生', cls: 'is-pwr' });
    } else if (minP === '512' && has.unlock_1024) {
      caps.push({ text: '1/1024 (含512)', cls: 'is-pwr' });
    } else if (has.unlock_1024 || has.unlock_512 || has.unlock_8192) {
      caps.push({ text: '原版最低', cls: '' });
    }

    // 最高功率
    var maxP = u.max_power || '1.1';
    if (maxP === '1.3' && has.overdrive_level) {
      caps.push({ text: '1.3/1', cls: 'is-hot' });
    } else if (maxP === 'stock' && (has.overdrive_level || has.overdrive_11)) {
      caps.push({ text: '1/1', cls: '' });
    } else if ((maxP === '1.3' || maxP === '1.1') && (has.overdrive_11 || has.overdrive_level)) {
      caps.push({ text: '1.1/1', cls: 'is-pwr' });
    }

    // 抗重放 + TX_ID
    if (has.anti_replay && u.anti_replay !== false) {
      var secInfo = classifyArSecretLocal(state.arSecret);
      var arTag = has.tx_id ? ('AR·TX' + (u.tx_id || '0')) : 'AR';
      if (secInfo.level === 'hex128') arTag += '·128b';
      else if (secInfo.level === 'passphrase') arTag += '·口令';
      caps.push({ text: arTag, cls: secInfo.level === 'hex128' ? 'is-pwr' : '' });
    }
    if (has.led_flash_mode && optionDefaultOf(has.led_flash_mode)) caps.push({ text: '造型灯', cls: '' });
    if (has.led_mgr && u.led_suite === true) {
      caps.push({ text: '独立常亮灯', cls: '' });
    }
    if (has.usb_trigger && u.usb_trigger !== false) {
      caps.push({ text: 'USB触发', cls: '' });
    }
    return caps;
  }

  function flasherFilteredPickerDevices() {
    var q = (state.flasher.directSearch || '').trim().toLowerCase();
    var series = state.flasher.pickerSeries || 'all';
    return (state.devices || []).filter(function (d) {
      if (!q && series !== 'all' && !deviceSeriesMatch(d, series)) return false;
      if (!q) return true;
      var hay = ((d.id || '') + ' ' + (d.model || '') + ' ' + (d.name || '') + ' ' + (d.contributor || '') + ' ' + deviceExpectedProtocol(d)).toLowerCase();
      return q.split(/\s+/).every(function (tok) { return hay.indexOf(tok) !== -1; });
    });
  }

  function renderFlasherPicker() {
    var drawer = $('fl-picker-drawer');
    var grid = $('fl-picker-grid');
    var clearBtn = $('btn-fl-search-clear');
    var toggleBtn = $('btn-fl-picker-toggle');
    var q = (state.flasher.directSearch || '').trim();
    var show = !!state.flasher.pickerOpen || q.length > 0;

    if (clearBtn) clearBtn.classList.toggle('hidden', q.length === 0);
    if (toggleBtn) {
      toggleBtn.setAttribute('aria-expanded', show ? 'true' : 'false');
      toggleBtn.classList.toggle('is-active', !!state.flasher.pickerOpen);
    }
    if (!drawer || !grid) return;
    drawer.classList.toggle('hidden', !show);
    if (!show) return;

    var seriesBar = $('fl-picker-series');
    if (seriesBar) {
      seriesBar.classList.toggle('hidden', q.length > 0);
      Array.prototype.forEach.call(seriesBar.querySelectorAll('[data-fl-series]'), function (b) {
        b.classList.toggle('is-active', b.getAttribute('data-fl-series') === state.flasher.pickerSeries);
      });
    }

    var list = flasherFilteredPickerDevices();
    if (!list.length) {
      grid.innerHTML = '<div class="fl-picker-empty">未找到匹配机型，可换个关键词（如 X3 / AD200 / V1）</div>';
      return;
    }
    var qSet = {};
    (state.flasher.queue || []).forEach(function (id) { qSet[id] = true; });
    grid.innerHTML = list.slice(0, 60).map(function (d) {
      var proto = deviceExpectedProtocol(d);
      var protoCls = proto === 'G2' ? 'is-g2' : proto === 'G3' ? 'is-g3' : '';
      var inQ = !!qSet[d.id];
      return '' +
        '<button type="button" class="fl-pick-item' + (inQ ? ' is-queued' : '') + '" data-pick-dev="' + esc(d.id) + '" title="' + esc((d.name || d.model) + (inQ ? '（点击移出队列）' : '（点击加入队列）')) + '">' +
          '<span class="fl-proto-tag ' + protoCls + '">' + esc(proto) + '</span>' +
          '<span class="fl-pick-body">' +
            '<span class="fl-pick-name-row"><span class="fl-pick-name">' + esc(d.model || d.name || d.id) + '</span>' + contribBadgeHtml(d, true) + '</span>' +
            '<span class="fl-pick-sub">' + esc((d.firmware_version || '') + (d.firmware && d.firmware.matches ? ' · 就绪' : ' · 自动拉取')) + '</span>' +
          '</span>' +
          '<span class="fl-pick-mark">' + ico(inQ ? 'check' : 'plus', 12) + '</span>' +
        '</button>';
    }).join('');
  }

  function renderFlasherQueue() {
    syncStandaloneLights();
    var listEl = $('fl-queue-list');
    var protoEl = $('fl-fw-proto');
    var barEl = $('fl-queue-bar');
    var barTitle = $('fl-queue-bar-title');
    var q = state.flasher.queue || [];
    var doneSet = {};
    (state.flasher.done || []).forEach(function (id) { doneSet[id] = true; });
    var matchedSet = {};
    (state.flasher.devices || []).forEach(function (d) {
      if (d.match && d.match.matched_device_id) matchedSet[d.match.matched_device_id] = d;
    });

    var doneCount = 0;
    q.forEach(function (id) { if (doneSet[id]) doneCount += 1; });
    if (state.flasher.sourceMode === 'direct' && protoEl) {
      protoEl.textContent = q.length ? (doneCount + ' / ' + q.length) : '0 台';
    }
    if (barEl) barEl.classList.toggle('hidden', q.length === 0);
    if (barTitle) barTitle.textContent = '待刷清单 · ' + q.length + ' 台（已完成 ' + doneCount + '）';
    if (!listEl) return;

    if (!q.length) {
      listEl.innerHTML =
        '<div class="syn-empty">' +
          '<strong>队列为空</strong>' +
          '<span>在上方搜索机型点击加入，或点「选机型 / 导入已选」；G3 V2.0 新机可直接插线识别</span>' +
        '</div>';
      return;
    }

    listEl.innerHTML = q.map(function (id) {
      var dev = deviceById(id);
      if (!dev) return '';
      var proto = deviceExpectedProtocol(dev);
      var protoCls = proto === 'G2' ? 'is-g2' : proto === 'G3' ? 'is-g3' : '';
      var isDone = !!doneSet[id];
      var matchUsb = matchedSet[id] || null;
      var ready = dev.firmware && dev.firmware.matches;
      var verTxt = (dev.firmware_version || '') + (ready ? '' : ' · 自动拉取');
      var caps = flasherEffectiveCapsForDevice(dev);
      var capsHtml = caps.length
        ? ('<div class="fl-q-caps">' + caps.map(function (c) {
            return '<span class="fl-q-cap ' + esc(c.cls) + '">' + esc(c.text) + '</span>';
          }).join('') + '</div>')
        : '';
      var hwExact = !!(matchUsb && matchUsb.match && matchUsb.match.confidence === 'hardware_exact' && matchUsb.match.hardware_verified);
      var badgeCls = isDone ? 'is-done' : (hwExact ? 'is-matched' : (matchUsb ? 'is-confirm' : ''));
      var badgeTxt = isDone ? '已刷完' : (hwExact ? '硬件核验' : (matchUsb ? '需核对型号' : '待接入'));
      return '' +
        '<div class="fl-q-item' + (isDone ? ' is-done' : (hwExact ? ' is-matched' : '')) + '" data-q-id="' + esc(id) + '">' +
          '<span class="fl-proto-tag ' + protoCls + '">' + esc(proto) + '</span>' +
          '<div class="fl-q-info">' +
            '<div class="fl-q-head">' +
              '<span class="fl-q-name">' + esc(dev.model || dev.name || id) + '</span>' +
              contribBadgeHtml(dev, true) +
              '<span class="fl-q-ver">' + esc(verTxt) + '</span>' +
            '</div>' +
            capsHtml +
          '</div>' +
          '<span class="fl-q-badge ' + badgeCls + '">' + esc(badgeTxt) + '</span>' +
          '<div class="fl-q-actions">' +
            '<button type="button" class="btn btn-soft btn-xs" data-q-flash="' + esc(id) + '"' + (matchUsb ? (' data-q-usb="' + esc(matchUsb.id) + '"') : '') + ' title="按当前统一配置直刷此机型">直刷</button>' +
            '<button type="button" class="btn btn-ghost btn-xs" data-q-remove="' + esc(id) + '" aria-label="从队列移除">' + ico('close', 12) + '</button>' +
          '</div>' +
        '</div>';
    }).join('');
  }

  function renderFlasherDirectOptions() {
    var keyInput = $('fl-direct-key');
    if (keyInput && !state.flasher.directKey && state.key && state.key.hex) {
      state.flasher.directKey = state.key.hex.replace(/^0x/i, '');
      keyInput.value = state.flasher.directKey;
    }
    renderFlasherPicker();
    renderFlasherQueue();
    renderFlasherCompatibility();
  }

  function updateFlasherDirectMeta() {
    // 队列计数与生效参数已直接内联在队列卡中呈现
  }

  function directFlashFromWizard() {
    if (state.selected.size < 1 || !state.key.valid) return;
    var pickedIds = Array.from(state.selected);
    state.flasher.directKind = 'patch';
    state.flasher.directKey = (state.key.hex || '').replace(/^0x/i, '');
    state.flasher.directDeviceId = pickedIds[0];

    // 将定制页勾选的设备同步到刷机队列
    if (pickedIds.length > 1) {
      state.flasher.queue = pickedIds.slice();
      state.flasher.done = [];
      state.flasher.flashedHwKeys = {};
      state.flasher.skippedAutoHwKeys = {};
    } else {
      if (state.flasher.queue.indexOf(pickedIds[0]) === -1) {
        state.flasher.queue.unshift(pickedIds[0]);
      }
      state.flasher.done = state.flasher.done.filter(function (id) { return id !== pickedIds[0]; });
    }
    saveFlasherPrefs();
    syncFlasherUnifiedDOM();
    setFlasherSourceMode('direct');
    setView('flasher');
    renderFlasherQueue();

    if (pickedIds.length > 1) {
      toast('success', '已导入 ' + pickedIds.length + ' 台设备到连刷队列', '统一密钥 0x' + state.flasher.directKey + ' 已同步，依次接入设备即可自动识别刷写。');
      flasherScanDevices(false);
      return;
    }

    var singleId = pickedIds[0];
    var singleModel = (deviceById(singleId) && (deviceById(singleId).model || deviceById(singleId).name)) || singleId;
    // 防变砖铁律：从定制页跳转刷机台绝不静默盲刷，先扫描 USB 并在界面展示识别/核对状态由用户确认触发
    flasherScanDevices(false, function () {
      var devs = state.flasher.devices || [];
      if (devs.length) {
        toast('info', '已载入 ' + singleModel + ' 至刷机台', '请先核对左侧已连接硬件信息与机身型号完全一致后，再点击刷入。');
      } else {
        toast('info', '已就绪 · 等待接入设备', '请将 ' + singleModel + ' 进入升级模式连接 USB（自动侦测已开启）。');
      }
    });
  }

  function bindFlasherEvents() {
    if (state.flasher.bound) return;
    state.flasher.bound = true;

    loadFlasherPrefs();
    syncFlasherUnifiedDOM();

    var btnScan = $('btn-fl-scan');
    if (btnScan) btnScan.addEventListener('click', function () { flasherScanDevices(true); });

    var optWatch = $('fl-opt-watch');
    if (optWatch) {
      optWatch.addEventListener('change', function () {
        state.flasher.watchUsb = !!optWatch.checked;
        saveFlasherPrefs();
        if (state.flasher.watchUsb) startFlasherWatch();
        else stopFlasherWatch();
      });
    }
    var optAuto = $('fl-opt-autoflash');
    if (optAuto) {
      optAuto.addEventListener('change', function () {
        state.flasher.autoFlash = !!optAuto.checked;
        saveFlasherPrefs();
        updateFlasherWatchPill();
        if (state.flasher.autoFlash) {
          state.flasher.skippedAutoHwKeys = {};
          evaluateAutoFlash();
        } else {
          cancelFlasherCountdown(false);
        }
      });
    }

    var unifiedBindings = [
      ['fl-cfg-minpwr', 'min_power', 'val'],
      ['fl-cfg-maxpwr', 'max_power', 'val'],
      ['fl-cfg-txid', 'tx_id', 'val'],
      ['fl-cfg-ar', 'anti_replay', 'bool'],
      ['fl-cfg-touch', 'touch_ui', 'bool'],
      ['fl-cfg-led', 'led_suite', 'bool'],
      ['fl-cfg-usbtrig', 'usb_trigger', 'bool']
    ];
    unifiedBindings.forEach(function (item) {
      var el = $(item[0]);
      if (!el) return;
      el.addEventListener('change', function () {
        state.flasher.unified[item[1]] = item[2] === 'bool' ? !!el.checked : String(el.value || '');
        saveFlasherPrefs();
        syncFlasherUnifiedDOM();
        if (item[1] === 'led_suite') renderDeviceOptions();
        if (item[1] === 'min_power' || item[1] === 'max_power') {
          applyPowerRangeToSelected(state.flasher.unified.min_power, state.flasher.unified.max_power);
        }
        renderFlasherQueue();
        renderFlasherCompatibility();
      });
    });

    Array.prototype.forEach.call(document.querySelectorAll('[data-fl-src]'), function (btn) {
      btn.addEventListener('click', function () {
        setFlasherSourceMode(btn.getAttribute('data-fl-src'));
      });
    });
    Array.prototype.forEach.call(document.querySelectorAll('[data-fl-kind]'), function (btn) {
      btn.addEventListener('click', function () {
        setFlasherDirectKind(btn.getAttribute('data-fl-kind'));
      });
    });

    var directSearch = $('fl-direct-search');
    if (directSearch) {
      directSearch.addEventListener('input', function () {
        state.flasher.directSearch = directSearch.value || '';
        renderFlasherPicker();
      });
      directSearch.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          var hits = flasherFilteredPickerDevices();
          var nextHit = hits.find(function (d) { return state.flasher.queue.indexOf(d.id) === -1; }) || hits[0];
          if (nextHit) {
            flasherAddToQueue(nextHit.id, false);
            state.flasher.directSearch = '';
            directSearch.value = '';
            renderFlasherPicker();
          }
        } else if (ev.key === 'Escape') {
          state.flasher.directSearch = '';
          state.flasher.pickerOpen = false;
          directSearch.value = '';
          renderFlasherPicker();
        }
      });
    }
    var btnSearchClear = $('btn-fl-search-clear');
    if (btnSearchClear) {
      btnSearchClear.addEventListener('click', function () {
        state.flasher.directSearch = '';
        if (directSearch) directSearch.value = '';
        renderFlasherPicker();
      });
    }
    var btnPickerToggle = $('btn-fl-picker-toggle');
    if (btnPickerToggle) {
      btnPickerToggle.addEventListener('click', function () {
        state.flasher.pickerOpen = !state.flasher.pickerOpen;
        renderFlasherPicker();
      });
    }
    var seriesBar = $('fl-picker-series');
    if (seriesBar) {
      seriesBar.addEventListener('click', function (ev) {
        var chip = ev.target.closest && ev.target.closest('[data-fl-series]');
        if (!chip) return;
        state.flasher.pickerSeries = chip.getAttribute('data-fl-series') || 'all';
        renderFlasherPicker();
      });
    }
    var pickerGrid = $('fl-picker-grid');
    if (pickerGrid) {
      pickerGrid.addEventListener('click', function (ev) {
        var btn = ev.target.closest && ev.target.closest('[data-pick-dev]');
        if (!btn) return;
        var did = btn.getAttribute('data-pick-dev');
        flasherToggleInQueue(did);
      });
    }
    var btnQImport = $('btn-fl-q-import');
    if (btnQImport) {
      btnQImport.addEventListener('click', function () {
        if (!state.selected || state.selected.size === 0) {
          toast('info', '定制页未勾选设备', '请先在「固件定制」页勾选灯具或引闪器后再导入。');
          return;
        }
        var added = 0;
        Array.from(state.selected).forEach(function (id) {
          if (flasherAddToQueue(id, true)) added += 1;
        });
        if (state.key && state.key.hex && !state.flasher.directKey) {
          state.flasher.directKey = state.key.hex.replace(/^0x/i, '');
          syncFlasherUnifiedDOM();
          saveFlasherPrefs();
        }
        renderFlasherQueue();
        flasherScanDevices(false, null, true);
        toast('success', '已导入定制页设备', added ? ('新增 ' + added + ' 台到待刷队列') : '定制页已选设备均已在队列中');
      });
    }
    var btnQReset = $('btn-fl-q-reset');
    if (btnQReset) {
      btnQReset.addEventListener('click', function () {
        state.flasher.done = [];
        state.flasher.flashedHwKeys = {};
        state.flasher.skippedAutoHwKeys = {};
        renderFlasherQueue();
        flasherScanDevices(false, null, true);
        toast('info', '队列状态已重置', '所有队列设备已恢复为待刷状态。');
      });
    }
    var btnQClear = $('btn-fl-q-clear');
    if (btnQClear) {
      btnQClear.addEventListener('click', function () {
        cancelFlasherCountdown(false);
        state.flasher.queue = [];
        state.flasher.done = [];
        state.flasher.flashedHwKeys = {};
        state.flasher.skippedAutoHwKeys = {};
        saveFlasherPrefs();
        renderFlasherPicker();
        renderFlasherQueue();
        flasherScanDevices(false, null, true);
      });
    }

    var queueList = $('fl-queue-list');
    if (queueList) {
      queueList.addEventListener('click', function (ev) {
        var rm = ev.target.closest && ev.target.closest('[data-q-remove]');
        if (rm) {
          ev.stopPropagation();
          flasherRemoveFromQueue(rm.getAttribute('data-q-remove'));
          return;
        }
        var fl = ev.target.closest && ev.target.closest('[data-q-flash]');
        if (fl) {
          ev.stopPropagation();
          cancelFlasherCountdown(false);
          var did = fl.getAttribute('data-q-flash');
          var uid = fl.getAttribute('data-q-usb') || '';
          state.flasher.directDeviceId = did;
          flasherRunDirect(did, uid);
        }
      });
    }

    var directKey = $('fl-direct-key');
    if (directKey) {
      directKey.addEventListener('input', function () {
        var clean = (directKey.value || '').replace(/[^0-9a-fA-F]/g, '').toUpperCase().slice(0, 4);
        if (directKey.value !== clean) directKey.value = clean;
        state.flasher.directKey = clean;
        saveFlasherPrefs();
        renderKeyPresets();
        renderFlasherDevices();
        renderFlasherCompatibility();
        evaluateAutoFlash();
      });
    }
    var btnDirectRand = $('btn-fl-direct-rand');
    if (btnDirectRand) {
      btnDirectRand.addEventListener('click', function () {
        apiPost('/api/key/random', {}).then(function (res) {
          var hx = ((res && res.key && res.key.hex) || '').replace(/^0x/i, '');
          if (hx) {
            state.flasher.directKey = hx;
            if (directKey) directKey.value = hx;
            if (!state.arSecret && res.ar_secret) {
              setArSecret(res.ar_secret);
            }
            saveFlasherPrefs();
            renderKeyPresets();
            renderFlasherDevices();
            renderFlasherCompatibility();
            evaluateAutoFlash();
          }
        }).catch(function () {});
      });
    }

    var flArInp = $('fl-cfg-arsecret');
    if (flArInp) {
      flArInp.addEventListener('input', function () { setArSecret(flArInp.value); });
    }
    var btnFlArRand = $('btn-fl-ar-rand');
    if (btnFlArRand) {
      btnFlArRand.addEventListener('click', requestRandomArSecret);
    }

    var fileInput = $('fl-file-input');
    var dropzone = $('fl-dropzone');
    if (dropzone && fileInput) {
      dropzone.addEventListener('click', function () { fileInput.click(); });
      dropzone.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); fileInput.click(); }
      });
      dropzone.addEventListener('dragover', function (ev) {
        ev.preventDefault();
        dropzone.classList.add('is-dragover');
      });
      dropzone.addEventListener('dragleave', function () {
        dropzone.classList.remove('is-dragover');
      });
      dropzone.addEventListener('drop', function (ev) {
        ev.preventDefault();
        dropzone.classList.remove('is-dragover');
        var files = ev.dataTransfer && ev.dataTransfer.files;
        if (files && files.length) flasherUploadFile(files[0]);
      });
    }
    if (fileInput) {
      fileInput.addEventListener('change', function () {
        if (fileInput.files && fileInput.files.length) {
          flasherUploadFile(fileInput.files[0]);
          fileInput.value = '';
        }
      });
    }

    var devList = $('fl-dev-list');
    if (devList) {
      devList.addEventListener('click', function (ev) {
        var dact = ev.target.closest && ev.target.closest('[data-fl-driver-action]');
        if (dact) {
          ev.stopPropagation();
          var act = dact.getAttribute('data-fl-driver-action');
          if (act === 'install') installG1Driver();
          else if (act === 'zadig') openZadigDriver();
          return;
        }
        var qf = ev.target.closest && ev.target.closest('[data-fl-quick-flash]');
        if (qf) {
          ev.stopPropagation();
          cancelFlasherCountdown(false);
          var devId = qf.getAttribute('data-fl-quick-flash');
          var usbId = qf.getAttribute('data-fl-usb') || '';
          state.flasher.selectedDeviceId = usbId || state.flasher.selectedDeviceId;
          state.flasher.directDeviceId = devId;
          flasherRunDirect(devId, usbId);
          return;
        }
        var item = ev.target.closest && ev.target.closest('.fl-dev-item[data-dev-id]');
        if (!item) return;
        state.flasher.selectedDeviceId = item.getAttribute('data-dev-id') || '';
        renderFlasherDevices();
        renderFlasherCompatibility();
      });
    }

    var quickRoot = $('fl-quick-builds');
    if (quickRoot) {
      quickRoot.addEventListener('click', function (ev) {
        var chip = ev.target.closest && ev.target.closest('.fl-quick-chip[data-build-id]');
        if (!chip) return;
        flasherInspectBuild(chip.getAttribute('data-build-id'), chip.getAttribute('data-filename'));
      });
    }

    ['fl-opt-verify', 'fl-opt-dryrun', 'fl-opt-force'].forEach(function (id) {
      var box = $(id);
      if (box) box.addEventListener('change', renderFlasherCompatibility);
    });

    var btnStart = $('btn-fl-start');
    if (btnStart) btnStart.addEventListener('click', function () { flasherStartJob(); });

    var btnCancel = $('btn-fl-cancel');
    if (btnCancel) btnCancel.addEventListener('click', flasherCancelJob);

    var btnPackV2 = $('btn-fl-pack-v2');
    if (btnPackV2) btnPackV2.addEventListener('click', flasherPackV2);

    renderFlasherDevices();
    renderFlasherDirectOptions();
    renderFlasherQueue();
    renderFlasherFirmware();
    renderFlasherJob();
  }

  function openFlasherWithBuild(buildId, filename) {
    setFlasherSourceMode('file');
    setView('flasher');
    flasherInspectBuild(buildId, filename);
  }

  function flasherSelectedDevice() {
    var id = state.flasher.selectedDeviceId;
    var devs = state.flasher.devices || [];
    for (var i = 0; i < devs.length; i++) {
      if (devs[i].id === id) return devs[i];
    }
    return null;
  }

  function flasherTargetProtocol() {
    if (state.flasher.sourceMode === 'direct') {
      var d = deviceById(state.flasher.directDeviceId);
      return d ? deviceExpectedProtocol(d) : '';
    }
    return (state.flasher.firmware && state.flasher.firmware.protocol) || '';
  }

  function flasherAutoSelectDevice() {
    var devs = state.flasher.devices || [];
    if (!devs.length) { state.flasher.selectedDeviceId = ''; return; }
    // 优先保持已选且仍在线的设备，或者优先选已精确匹配的设备
    var cur = flasherSelectedDevice();
    if (cur) return;
    for (var j = 0; j < devs.length; j++) {
      if (devs[j].match && devs[j].match.matched_device_id) {
        state.flasher.selectedDeviceId = devs[j].id;
        return;
      }
    }
    var wantProto = flasherTargetProtocol();
    if (wantProto) {
      for (var i = 0; i < devs.length; i++) {
        if (devs[i].protocol === wantProto) {
          state.flasher.selectedDeviceId = devs[i].id;
          return;
        }
      }
    }
    state.flasher.selectedDeviceId = devs[0].id;
  }

  function flasherScanDevices(showToast, onDone, silent) {
    if (state.flasher.scanning) { if (onDone) onDone(); return; }
    if (silent && flasherIsJobActive()) { if (onDone) onDone(); return; }
    if (state.mock) {
      state.flasher.devices = [];
      renderFlasherDevices();
      renderFlasherQueue();
      renderFlasherCompatibility();
      if (showToast) toast('info', '演示模式', '启动本地引擎后可扫描真实 G1/G2/G3 USB 设备。');
      if (onDone) onDone();
      return;
    }
    state.flasher.scanning = true;
    var btn = $('btn-fl-scan');
    if (btn && !silent) btn.disabled = true;
    apiPost('/api/flasher/scan-match', {
      probe: true,
      force_probe: !silent,
      queue: state.flasher.queue || [],
      done: state.flasher.done || []
    }).then(function (res) {
      var devs = (res && res.devices) || [];
      state.flasher.devices = devs;
      state.flasher.scanWarnings = res.scan_warnings || [];
      state.flasher.driver = res.driver || state.flasher.driver || null;

      // 设备拔出后自动解除本次插入的防复刷/跳过锁定
      var presentHw = {};
      devs.forEach(function (d) { presentHw[d.hardware_key || d.id] = true; });
      Object.keys(state.flasher.flashedHwKeys || {}).forEach(function (k) {
        if (!presentHw[k]) delete state.flasher.flashedHwKeys[k];
      });
      Object.keys(state.flasher.skippedAutoHwKeys || {}).forEach(function (k) {
        if (!presentHw[k]) delete state.flasher.skippedAutoHwKeys[k];
      });

      flasherAutoSelectDevice();
      renderFlasherDevices();
      renderFlasherQueue();
      renderFlasherCompatibility();
      if (res.busy) cancelFlasherCountdown(false);
      else evaluateAutoFlash();
      if (showToast) {
        toast(
          devs.length ? 'success' : 'info',
          'USB 扫描完成',
          devs.length
            ? ('检测到 ' + devs.length + ' 台Godox升级设备')
            : '未发现处于升级模式的 G1/G2/G3 设备'
        );
      }
    }).catch(function (err) {
      cancelFlasherCountdown(false);
      if (showToast) toast('error', '扫描失败', err.message || '');
    }).then(function () {
      state.flasher.scanning = false;
      if (btn) btn.disabled = false;
      if (onDone) onDone();
    });
  }

  function renderFlasherDriverPanel() {
    var d = state.flasher.driver;
    if (!d || !d.ok) return '';
    var pkg = d.package || {};
    var g1 = d.g1_devices || [];
    var other = d.pending_other || [];
    if (!pkg.available && !g1.length) return '';
    var busy = !!state.flasher.driverBusy;
    var cls = d.needs_driver ? ' is-warn' : (pkg.installed ? ' is-ok' : '');
    var title = d.needs_driver ? 'G1 驱动未就绪（需安装）' : (pkg.installed ? 'G1 驱动已就绪' : 'G1 驱动未安装');
    var desc = '';
    if (d.needs_driver) {
      var pend = g1.filter(function (x) { return x.needs_driver; }).map(function (x) {
        return x.pid_hex + '（' + (x.description || 'G1') + '，当前 ' + (x.driver_service || '无驱动') + '）';
      }).join('；');
      desc = '检测到 G1 设备：' + esc(pend) + '。V860II 等 G1 升级模式必须使用 libusb-win32 / WinUSB 驱动，Windows 默认驱动无法直连。';
    } else if (pkg.installed) {
      desc = '内置 libusb-win32 驱动包（2FED / V860II 全系等）已安装。将 V860II 置于 G1 升级模式并连接，点击「立即扫描」即可自动识别。';
    } else {
      desc = 'V860II 等 G1 (.fri) 设备需要 libusb-win32 驱动；可一键预装（会弹出 UAC 管理员授权，无需先连接设备）。';
    }
    var html = '<div class="fl-driver-panel' + cls + '">' +
      '<div class="fl-driver-head">' +
        '<span class="fl-driver-ico">' + ico(d.needs_driver ? 'alert' : 'shieldCheck', 16) + '</span>' +
        '<div class="fl-driver-copy"><b>' + title + '</b><span>' + desc + '</span></div>' +
      '</div>';
    if (other.length) {
      html += '<div class="fl-driver-note">' + ico('info', 13) + ' 除 2FED 外，还检测到需驱动的 G1 型号：' + esc(other.join('、')) + '。一键包仅覆盖 2FED；其它型号请点「打开 Zadig」，在列表中选择对应设备并安装 WinUSB 驱动。</div>';
    }
    html += '<div class="fl-driver-actions">';
    if (d.can_install) {
      html += '<button type="button" class="btn btn-primary btn-sm" data-fl-driver-action="install"' + (busy ? ' disabled' : '') + '>' +
        ico('download', 13) + '<span>' + (busy ? '正在安装（请在 UAC 中允许）…' : (pkg.installed ? '重新安装 G1 驱动' : '一键安装 G1 驱动')) + '</span></button>';
    }
    if (d.zadig_available) {
      html += '<button type="button" class="btn btn-ghost btn-sm" data-fl-driver-action="zadig"' + (busy ? ' disabled' : '') + '>' +
        ico('usb', 13) + '<span>打开 Zadig（其它 G1 型号 / 手动 WinUSB）</span></button>';
    }
    html += '</div>';
    if (g1.length && !d.needs_driver) {
      html += '<div class="fl-driver-note">' + g1.map(function (x) {
        return esc(x.pid_hex + ' · ' + (x.description || 'G1') + ' · ' + (x.backend || 'ready'));
      }).join('；') + '</div>';
    }
    html += '</div>';
    return html;
  }

  function installG1Driver() {
    if (state.flasher.driverBusy) return;
    state.flasher.driverBusy = true;
    renderFlasherDevices();
    toast('info', '正在安装 G1 驱动', '即将弹出 UAC 管理员授权，请点击「是」。安装完成后会自动重新扫描设备。');
    apiPost('/api/flasher/drivers/install', {}).then(function (res) {
      state.flasher.driverBusy = false;
      if (res && res.driver) state.flasher.driver = res.driver;
      if (res && res.ok) {
        toast('success', 'G1 驱动安装完成', res.installed ? '驱动已就绪，正在重新扫描设备…' : '安装器已执行；请重新插拔 V860II 后扫描。');
      } else {
        toast('error', 'G1 驱动安装失败', (res && res.error) || '请重试，或使用内置 Zadig 手动安装 WinUSB');
      }
      renderFlasherDevices();
      flasherScanDevices(false, null, true);
    }).catch(function (err) {
      state.flasher.driverBusy = false;
      toast('error', 'G1 驱动安装失败', (err && err.message) || '');
      renderFlasherDevices();
    });
  }

  function openZadigDriver() {
    toast('info', '正在打开 Zadig', '请选择 03EB:2FEA 设备 → 驱动类型 WinUSB → 点击 Install Driver；完成后回到这里点「立即扫描」。');
    apiPost('/api/flasher/drivers/zadig', {}).then(function (res) {
      if (!res || !res.ok) toast('error', '无法打开 Zadig', (res && res.error) || '');
    }).catch(function (err) {
      toast('error', '无法打开 Zadig', (err && err.message) || '');
    });
  }

  function renderFlasherDevices() {
    syncStandaloneLights();
    var listEl = $('fl-dev-list');
    var countEl = $('fl-dev-count');
    var devs = state.flasher.devices || [];
    if (countEl) countEl.textContent = devs.length + ' 台';
    if (!listEl) return;

    var driverHtml = renderFlasherDriverPanel();
    var warnings = (state.flasher.scanWarnings || []).map(function (msg) {
      return '<div class="fl-dev-drv is-warn">' + esc(msg) + '</div>';
    }).join('');
    if (!devs.length) {
      listEl.innerHTML = driverHtml + warnings +
        '<div class="syn-empty">' +
          '<strong>等待 USB 接入</strong>' +
          '<span>请确认设备处于升级模式，用数据线连接固件升级口。未开始刷写时可翻转 USB-C 插头或换 USB-A 转 C 数据线。</span>' +
        '</div>';
      return;
    }

    var cfgReady = isFlasherUnifiedReady();
    var running = flasherIsJobActive();
    var flashedMap = state.flasher.flashedHwKeys || {};

    listEl.innerHTML = driverHtml + warnings + devs.map(function (d) {
      var sel = d.id === state.flasher.selectedDeviceId;
      var protoCls = d.protocol === 'G2' ? 'is-g2' : d.protocol === 'G3' ? 'is-g3' : '';
      var protoLabel = d.protocol === 'G3' ? (d.g3_v2 ? 'G3 V2.0' : 'G3 Legacy') : d.protocol;
      var ready = d.driver_status === 'ready';
      var drvCls = ready ? 'is-ready' : (d.driver_status === 'missing_driver' ? 'is-warn' : 'is-err');
      var hwKey = d.hardware_key || d.id;
      var flashedThisPlug = flashedMap[hwKey] || '';

      var matchHtml = '';
      if (state.flasher.sourceMode === 'direct' && d.match) {
        var m = d.match;
        if (flashedThisPlug) {
          var fDev = deviceById(flashedThisPlug);
          var fName = (fDev && (fDev.model || fDev.name)) || flashedThisPlug;
          matchHtml =
            '<div class="fl-match-box is-exact">' +
              '<div class="fl-match-reason">' + ico('checkCircle', 13) + ' 本次接入已刷完 <b>' + esc(fName) + '</b>，请拔线换下一台设备</div>' +
              '<div class="fl-match-actions">' +
                '<button type="button" class="btn btn-ghost btn-xs" data-fl-quick-flash="' + esc(flashedThisPlug) + '" data-fl-usb="' + esc(d.id) + '"' + (running || !cfgReady ? ' disabled' : '') + '>再刷一次</button>' +
              '</div>' +
            '</div>';
        } else if (m.confidence === 'hardware_exact' && m.hardware_verified) {
          var actionTxt = state.flasher.directKind === 'stock'
            ? ('恢复原版 ' + m.matched_model)
            : ('立即刷入 ' + m.matched_model);
          matchHtml =
            '<div class="fl-match-box is-exact">' +
              '<div class="fl-match-reason">' + ico('shieldCheck', 13) + ' ' + esc(m.reason) + '</div>' +
              '<div class="fl-match-actions">' +
                '<button type="button" class="btn btn-primary btn-xs" data-fl-quick-flash="' + esc(m.matched_device_id) + '" data-fl-usb="' + esc(d.id) + '"' + (running || !ready || !cfgReady ? ' disabled' : '') + '>' +
                  ico('bolt', 12) + '<span>' + esc(cfgReady ? actionTxt : '请先在上方填写密钥') + '</span>' +
                '</button>' +
              '</div>' +
            '</div>';
        } else if (m.confidence === 'hardware_mismatch') {
          matchHtml =
            '<div class="fl-match-box is-danger">' +
              '<div class="fl-match-reason">' + ico('alert', 13) + ' ' + esc(m.reason) + '</div>' +
            '</div>';
        } else if (m.confidence === 'queue_exact' && m.matched_device_id) {
          var qActionTxt = state.flasher.directKind === 'stock'
            ? ('核对并恢复原版 ' + m.matched_model)
            : ('核对型号并刷入 ' + m.matched_model);
          matchHtml =
            '<div class="fl-match-box is-confirm">' +
              '<div class="fl-match-reason">' + ico('alert', 13) + ' ' + esc(m.reason) + '</div>' +
              '<div class="fl-match-actions">' +
                '<button type="button" class="btn btn-soft btn-xs" data-fl-quick-flash="' + esc(m.matched_device_id) + '" data-fl-usb="' + esc(d.id) + '"' + (running || !ready || !cfgReady ? ' disabled' : '') + '>' +
                  ico('shield', 12) + '<span>' + esc(cfgReady ? qActionTxt : '请先在上方填写密钥') + '</span>' +
                '</button>' +
              '</div>' +
            '</div>';
        } else if ((m.confidence === 'queue_ambiguous' || m.confidence === 'hardware_ambiguous') && Array.isArray(m.candidates) && m.candidates.length) {
          var candBtns = m.candidates.map(function (cid) {
            var cd = deviceById(cid);
            var cname = (cd && (cd.model || cd.name)) || cid;
            return '<button type="button" class="btn btn-soft btn-xs" data-fl-quick-flash="' + esc(cid) + '" data-fl-usb="' + esc(d.id) + '"' + (running || !ready || !cfgReady ? ' disabled' : '') + '>核对并刷入 ' + esc(cname) + '</button>';
          }).join('');
          matchHtml =
            '<div class="fl-match-box is-ambiguous">' +
              '<div class="fl-match-reason">' + ico('alert', 13) + ' ' + esc(m.reason) + '</div>' +
              '<div class="fl-match-actions">' + candBtns + '</div>' +
            '</div>';
        } else {
          matchHtml =
            '<div class="fl-match-box' + (m.blocked ? ' is-danger' : '') + '">' +
              '<div class="fl-match-reason">' + ico(m.blocked ? 'alert' : 'info', 13) + ' ' + esc(m.reason) + '</div>' +
            '</div>';
        }
      }

      return '' +
        '<div class="fl-dev-item' + (sel ? ' is-selected' : '') + '" data-dev-id="' + esc(d.id) + '" role="button" tabindex="0">' +
          '<span class="fl-dev-state-dot ' + (ready ? 'is-ready' : 'is-err') + '" aria-hidden="true"></span>' +
          '<div class="fl-dev-main">' +
            '<div class="fl-dev-title">' +
              '<span class="fl-proto-tag ' + protoCls + '">' + esc(protoLabel) + '</span>' +
              '<span>' + esc(d.description) + '</span>' +
            '</div>' +
            '<div class="fl-dev-meta">' +
              '<span>' + esc(d.vid) + ':' + esc(d.pid) + '</span>' +
              '<span>' + esc(d.backend) + '</span>' +
              (d.g3_device_id ? ('<span>ID: ' + esc(d.g3_device_id) + '</span>') : '') +
              (d.product_string && d.product_string !== d.description ? ('<span>' + esc(d.product_string) + '</span>') : '') +
              (d.mcu_hint ? ('<span>' + esc(d.mcu_hint) + '</span>') : '') +
            '</div>' +
            '<div class="fl-dev-drv ' + drvCls + '">' + esc(d.driver_message || d.driver_status) + '</div>' +
            matchHtml +
          '</div>' +
        '</div>';
    }).join('');
  }

  function renderFlasherQuickBuilds() {
    var root = $('fl-quick-builds');
    if (!root) return;
    var items = [];
    if (state.build && Array.isArray(state.build.files)) {
      state.build.files.forEach(function (f) {
        items.push({ buildId: state.build.id, filename: f.filename, label: f.filename });
      });
    }
    if (!items.length && Array.isArray(state.history) && state.history.length) {
      var latest = state.history[0];
      if (latest && Array.isArray(latest.files)) {
        latest.files.slice(0, 4).forEach(function (f) {
          var fn = typeof f === 'string' ? f : f.filename;
          if (fn) items.push({ buildId: latest.id, filename: fn, label: fn });
        });
      }
    }
    if (!items.length) {
      root.classList.add('hidden');
      root.innerHTML = '';
      return;
    }
    root.classList.remove('hidden');
    root.innerHTML = '<span class="fl-quick-label">最近生成</span>' + items.slice(0, 6).map(function (it) {
      return '<button type="button" class="fl-quick-chip" data-build-id="' + esc(it.buildId) +
        '" data-filename="' + esc(it.filename) + '">' + ico('bolt', 11) + '<span>' + esc(it.label) + '</span></button>';
    }).join('');
  }

  function flasherApplyInspectResult(res) {
    state.flasher.token = res.token || '';
    state.flasher.source = res.source || '';
    state.flasher.firmware = res.firmware || null;
    state.flasher.compatibility = res.compatibility || {};
    flasherAutoSelectDevice();
    renderFlasherDevices();
    renderFlasherFirmware();
    renderFlasherCompatibility();
  }

  function flasherInspectBuild(buildId, filename) {
    if (state.mock) {
      toast('info', '演示模式', '启动本地引擎后可直接载入并刷写固件。');
      return;
    }
    apiPost('/api/flasher/inspect', { build_id: buildId, filename: filename }).then(function (res) {
      flasherApplyInspectResult(res);
      toast('success', '已载入刷机台', (res.firmware && res.firmware.filename) || filename);
    }).catch(function (err) {
      toast('error', '固件解析失败', err.message || '');
    });
  }

  function flasherUploadFile(file) {
    if (!file) return;
    if (state.mock) {
      toast('info', '演示模式', '启动本地引擎后可解析并刷写本地固件。');
      return;
    }
    file.arrayBuffer().then(function (buf) {
      return fetch('/api/flasher/inspect', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/octet-stream',
          'X-Filename': encodeURIComponent(file.name)
        },
        body: buf
      });
    }).then(function (res) {
      return res.json().then(function (data) {
        if (!res.ok || data.ok === false) throw new Error((data && data.error) || ('HTTP ' + res.status));
        return data;
      });
    }).then(function (data) {
      flasherApplyInspectResult(data);
      toast('success', '固件校验完成', data.firmware.filename + ' · ' + data.firmware.protocol);
    }).catch(function (err) {
      toast('error', '固件解析失败', err.message || '');
    });
  }

  function renderFlasherFirmware() {
    var protoEl = $('fl-fw-proto');
    var infoEl = $('fl-fw-info');
    var packBtn = $('btn-fl-pack-v2');
    if (state.flasher.sourceMode === 'direct') {
      updateFlasherDirectMeta();
      renderFlasherQueue();
      if (packBtn) packBtn.classList.add('hidden');
      return;
    }
    var fw = state.flasher.firmware;
    if (!fw) {
      if (protoEl) protoEl.textContent = '未载入';
      if (infoEl) { infoEl.classList.add('hidden'); infoEl.innerHTML = ''; }
      if (packBtn) packBtn.classList.add('hidden');
      return;
    }
    if (protoEl) protoEl.textContent = fw.protocol + ' · ' + fw.format_id;
    if (packBtn) packBtn.classList.toggle('hidden', fw.protocol !== 'G3' || !fw.valid);
    if (infoEl) {
      infoEl.classList.remove('hidden');
      infoEl.innerHTML =
        '<div class="fl-fw-kv"><span>文件名</span><b class="mono" title="' + esc(fw.filename) + '">' + esc(fw.filename) + '</b></div>' +
        '<div class="fl-fw-kv"><span>协议 / 芯片</span><b class="mono">' + esc(fw.protocol + ' · ' + (fw.target_mcu || '—')) + '</b></div>' +
        '<div class="fl-fw-kv"><span>净负载 / 文件</span><b class="mono">' + esc(fmtSize(fw.payload_size) + ' / ' + fmtSize(fw.file_size)) + '</b></div>' +
        '<div class="fl-fw-kv"><span>期望 USB / 起始</span><b class="mono">' + esc((fw.expected_vid || '—') + ':' + (fw.expected_pid || '—') + (fw.base_addr ? (' · ' + fw.base_addr) : '')) + '</b></div>' +
        (fw.g3_is_v2_container ? ('<div class="fl-fw-kv"><span>V2.0 嵌入名</span><b class="mono">' + esc(fw.g3_container_name) + '</b></div>') : '') +
        '<div class="fl-fw-kv"><span>SHA-256</span><b class="mono" title="' + esc(fw.sha256) + '">' + esc(shortSha(fw.sha256, 10, 8)) + '</b></div>';
    }
  }

  function resolveDirectPrimaryTarget() {
    var dev = flasherSelectedDevice();
    var dryRun = !!($('fl-opt-dryrun') && $('fl-opt-dryrun').checked);
    // 1. 优先使用当前连接设备的防变砖识别结果
    if (dev && dev.match) {
      if (dev.match.confidence === 'hardware_mismatch' || dev.match.blocked) {
        return {
          kind: 'mismatch',
          deviceId: '',
          usbDev: dev,
          reason: dev.match.reason
        };
      }
      if (dev.match.confidence === 'hardware_exact' && dev.match.hardware_verified && dev.match.matched_device_id) {
        return {
          kind: 'hardware_exact',
          deviceId: dev.match.matched_device_id,
          usbDev: dev,
          reason: dev.match.reason
        };
      }
      if (dev.match.confidence === 'queue_exact' && dev.match.matched_device_id) {
        return {
          kind: 'queue_confirm',
          deviceId: dev.match.matched_device_id,
          usbDev: dev,
          reason: dev.match.reason
        };
      }
      if (dev.match.confidence === 'queue_ambiguous' || dev.match.confidence === 'hardware_ambiguous') {
        return {
          kind: 'ambiguous',
          deviceId: '',
          usbDev: dev,
          reason: dev.match.reason
        };
      }
    }
    // 2. 演练模式下允许直接试跑队列第一台未刷设备（若空则默认第一台就绪机型）
    if (!dev && dryRun) {
      var doneSet = {};
      (state.flasher.done || []).forEach(function (x) { doneSet[x] = true; });
      var nextInQ = (state.flasher.queue || []).find(function (id) { return !doneSet[id]; });
      var pick = nextInQ || (state.flasher.queue && state.flasher.queue[0]) || 'x3pro';
      return { kind: 'dry', deviceId: pick, usbDev: null, reason: '' };
    }
    // 3. 已连接设备但队列未命中（需要加入待刷队列）
    if (dev) {
      return {
        kind: 'need_queue',
        deviceId: '',
        usbDev: dev,
        reason: (dev.match && dev.match.reason) || ('检测到 ' + dev.protocol + ' 设备，请在上方搜索并点选对应机型加入队列')
      };
    }
    return {
      kind: 'waiting',
      deviceId: (state.flasher.queue && state.flasher.queue[0]) || '',
      usbDev: null,
      reason: ''
    };
  }

  function renderFlasherCompatibility() {
    var box = $('fl-compat-box');
    var btnStart = $('btn-fl-start');
    var startLbl = $('fl-start-label');
    var dev = flasherSelectedDevice();
    var dryRun = !!($('fl-opt-dryrun') && $('fl-opt-dryrun').checked);
    var force = !!($('fl-opt-force') && $('fl-opt-force').checked);
    var running = flasherIsJobActive();

    if (!box || !btnStart) return;

    // 模式 A：统一配置 + 防变砖核验直刷
    if (state.flasher.sourceMode === 'direct') {
      var res = resolveDirectPrimaryTarget();
      var modelDev = res.deviceId ? deviceById(res.deviceId) : null;
      var keyRaw = (state.flasher.directKey || '').trim();
      var isPatch = state.flasher.directKind === 'patch';
      var level = 'ok';
      var lines = [];
      var canStart = true;
      var btnText = '一键直刷';

      if (isPatch && !isFlasherUnifiedReady()) {
        level = 'warning';
        canStart = false;
        lines.push('请先在顶部输入 1-4 位十六进制密钥（或点「随机」），或切换为「原版固件恢复」');
        btnText = '请先填写密钥';
      } else if (res.kind === 'mismatch') {
        level = 'error';
        canStart = false;
        lines.push(res.reason || '硬件型号不匹配，已强制拦截防变砖');
        btnText = '型号不匹配 · 已拦截';
      } else if (res.kind === 'ambiguous') {
        level = 'warning';
        canStart = false;
        lines.push(res.reason || '检测到多台待刷候选设备，请在左侧设备卡中核对并点选对应机型');
        btnText = '请在左侧点选确认防误刷';
      } else if ((res.kind === 'hardware_exact' || res.kind === 'queue_confirm') && modelDev && res.usbDev) {
        if (res.usbDev.driver_status !== 'ready' && !dryRun) {
          level = 'error';
          canStart = false;
          lines.push(res.usbDev.driver_message || '设备 USB 驱动未就绪');
        } else if (res.kind === 'hardware_exact') {
          lines.push(
            '硬件直报核验通过 · ' + modelDev.model + ' (' + res.usbDev.protocol + ' V2.0 · ' +
            (isPatch ? ('密钥 0x' + keyRaw.toUpperCase()) : '原版恢复') + ')'
          );
          btnText = isPatch ? ('一键直刷 ' + modelDev.model) : ('恢复原版 ' + modelDev.model);
        } else {
          level = 'warning';
          lines.push(
            '协议匹配（' + res.usbDev.protocol + ' 硬件不上报具体机型）· 目标：' + modelDev.model +
            ' · 点击下方按钮后将弹窗核对机身铭牌型号与卡口防变砖'
          );
          btnText = isPatch ? ('核对型号并刷入 ' + modelDev.model) : ('核对并恢复原版 ' + modelDev.model);
        }
      } else if (res.kind === 'dry' && modelDev) {
        var dryProto = deviceExpectedProtocol(modelDev);
        level = 'warning';
        lines.push('演练模式：将按统一配置模拟 ' + modelDev.model + ' (' + dryProto + ') 内存打补丁与直刷（不触碰硬件）');
        btnText = '演练直刷 ' + modelDev.model;
      } else if (res.kind === 'need_queue') {
        level = 'warning';
        canStart = false;
        lines.push(res.reason || '检测到 USB 设备，请先在上方搜索并点选对应机型加入队列');
        btnText = '请先将机型加入队列';
      } else {
        level = 'warning';
        canStart = false;
        lines.push('等待 USB 设备进入升级模式接入电脑（可勾选顶部「演练模式」无硬件试跑）');
        btnText = '等待设备接入';
      }

      box.className = 'fl-compat-box' + (level === 'ok' ? '' : (' is-' + level));
      box.classList.remove('hidden');
      var icA = level === 'error' ? 'alert' : (level === 'warning' ? 'info' : 'shieldCheck');
      box.innerHTML = '<span>' + ico(icA, 15) + '</span><div>' + lines.map(esc).join('<br>') + '</div>';
      btnStart.disabled = running || !canStart;
      if (startLbl) {
        startLbl.textContent = running ? '刷写进行中…' : btnText;
      }
      return;
    }

    // 模式 B：本地固件文件刷写
    var fw = state.flasher.firmware;
    if (!fw) {
      box.classList.add('hidden');
      btnStart.disabled = true;
      if (startLbl) startLbl.textContent = '开始刷写';
      return;
    }

    var level = 'ok';
    var lines = [];
    var canStart = true;

    if (!fw.valid) {
      level = 'error';
      canStart = false;
      lines = fw.errors && fw.errors.length ? fw.errors.slice() : ['固件校验未通过'];
    } else if (!dev) {
      if (dryRun) {
        level = 'warning';
        lines.push('演练模式：将使用虚拟 ' + fw.protocol + ' 设备模拟校验与写入（不操作真实硬件）');
      } else {
        level = 'warning';
        canStart = false;
        lines.push('等待连接 ' + fw.protocol + ' 设备（或勾选「演练模式」试跑）');
      }
    } else {
      if (fw.protocol !== dev.protocol) {
        level = 'error';
        canStart = false;
        lines.push('跨代协议冲突：固件为 ' + fw.protocol + '，当前选中设备为 ' + dev.protocol + '，禁止刷入');
      } else if (dev.driver_status !== 'ready' && !dryRun) {
        level = 'error';
        canStart = false;
        lines.push(dev.driver_message || '设备 USB 驱动未就绪');
      } else {
        if (fw.protocol === 'G1' && fw.expected_pid && fw.expected_pid !== dev.pid && !force) {
          level = 'error';
          canStart = false;
          lines.push('G1 芯片不匹配：固件目标 ' + fw.expected_pid + '，连接设备 ' + dev.pid);
        } else if (fw.protocol === 'G3' && fw.g3_is_v2_container && !dev.g3_v2 && !force) {
          level = 'error';
          canStart = false;
          lines.push('固件为 G3 V2.0 容器，但当前设备未响应 V2.0 握手（表现为 G3 Legacy），已禁止降级写入防变砖');
        }
        if (canStart) {
          if ((fw.warnings && fw.warnings.length) || dryRun || force || !(dev.protocol === 'G3' && dev.g3_v2)) {
            level = 'warning';
            if (dryRun) lines.push('演练模式已开启（不向硬件写入数据）');
            else if (!(dev.protocol === 'G3' && dev.g3_v2)) {
              lines.push('该 ' + dev.protocol + ' 设备不上报具体型号，开刷前将弹窗确认机身型号与卡口');
            }
            (fw.warnings || []).forEach(function (w) { lines.push(w); });
          } else {
            lines.push('安全预检通过 · ' + fw.protocol + ' V2.0 协议匹配，可以开始刷写');
          }
        }
      }
    }

    box.className = 'fl-compat-box' + (level === 'ok' ? '' : (' is-' + level));
    box.classList.remove('hidden');
    var ic = level === 'error' ? 'alert' : (level === 'warning' ? 'info' : 'shieldCheck');
    box.innerHTML = '<span>' + ico(ic, 15) + '</span><div>' + lines.map(esc).join('<br>') + '</div>';

    btnStart.disabled = running || !canStart;
    if (startLbl) {
      startLbl.textContent = running ? '刷写进行中…' : (dryRun ? '开始演练' : ('核对并刷入 ' + fw.protocol + ' 设备'));
    }
  }

  function flasherFindUsbById(usbId) {
    var devs = state.flasher.devices || [];
    if (usbId) {
      for (var i = 0; i < devs.length; i++) {
        if (devs[i].id === usbId) return devs[i];
      }
    }
    return flasherSelectedDevice();
  }

  function openFlasherConfirmModal(info, onConfirm) {
    var usb = info.usbDev;
    var protoTag = usb
      ? (usb.protocol === 'G3' ? (usb.g3_v2 ? 'G3 V2.0' : 'G3 Legacy') : usb.protocol)
      : (info.protocol || 'USB');
    var hwMetaLines = [];
    if (usb) {
      hwMetaLines.push('USB：' + usb.vid + ':' + usb.pid + ' · ' + (usb.backend || ''));
      if (usb.g3_device_id) hwMetaLines.push('硬件直报 ID：' + usb.g3_device_id);
      if (usb.mcu_hint) hwMetaLines.push('芯片提示：' + usb.mcu_hint);
      if (usb.flash_layout) hwMetaLines.push('Flash 分区：' + usb.flash_layout);
      if (!usb.g3_v2) hwMetaLines.push('注意：底层协议无法读取机身型号与卡口');
    } else {
      hwMetaLines.push('将在刷写前实时重新扫描并锁紧 USB 硬件');
    }

    openModal(
      '<div class="modal-head">' +
        '<h3>防变砖刷前型号核对</h3>' +
        '<p>该设备底层协议无法自动证明具体机型或相机卡口，请逐项核对后确认写入。</p>' +
      '</div>' +
      '<div class="modal-body">' +
        '<div class="fl-confirm-grid">' +
          '<div class="fl-confirm-pane">' +
            '<div class="fl-confirm-lbl">当前已连接 USB 硬件</div>' +
            '<div class="fl-confirm-main">' + esc((usb && usb.description) || protoTag) + '</div>' +
            '<div class="fl-confirm-meta mono">' + hwMetaLines.map(esc).join('<br>') + '</div>' +
          '</div>' +
          '<div class="fl-confirm-pane is-target">' +
            '<div class="fl-confirm-lbl">即将写入的目标固件</div>' +
            '<div class="fl-confirm-main">' + esc(info.targetTitle) + '</div>' +
            '<div class="fl-confirm-meta">' + (info.targetMetaLines || []).map(esc).join('<br>') + '</div>' +
          '</div>' +
        '</div>' +
        '<div class="fl-confirm-warn">' +
          '<span>' + ico('alert', 16) + '</span>' +
          '<div><strong>严防刷砖警告：</strong>请亲眼核对闪光灯/引闪器<strong>机身铭牌印刷型号与卡口（C Canon / N Nikon / S Sony / F Fujifilm / O Olympus / L 徕卡）</strong>，以及硬件版本（如 Z01 / Z02 / VerA），确保与右侧目标固件 100% 完全一致！刷错型号或卡口将直接导致设备变砖。</div>' +
        '</div>' +
        '<div class="modal-actions">' +
          '<button type="button" class="btn btn-ghost" data-close-modal>取消</button>' +
          '<button type="button" class="btn btn-primary" id="btn-fl-confirm-go">' + ico('shieldCheck', 14) + '<span>我已核对型号与卡口完全一致，立即刷入</span></button>' +
        '</div>' +
      '</div>'
    );
    var root = els.modalRoot;
    var btnClose = root.querySelector('[data-close-modal]');
    if (btnClose) btnClose.addEventListener('click', closeModal);
    var btnGo = root.querySelector('#btn-fl-confirm-go');
    if (btnGo) {
      btnGo.addEventListener('click', function () {
        closeModal();
        if (typeof onConfirm === 'function') onConfirm();
      });
    }
  }

  function flasherRunDirect(explicitDeviceId, explicitUsbId, devOpts, userConfirmed) {
    if (flasherIsJobActive()) return;
    if (!isFlasherUnifiedReady()) {
      toast('warning', '请先配置统一密钥', '请输入 1-4 位十六进制密钥，或切换为「原版固件恢复」。');
      return;
    }
    cancelFlasherCountdown(false);
    var resTarget = resolveDirectPrimaryTarget();
    var devId = explicitDeviceId || resTarget.deviceId || state.flasher.directDeviceId;
    var usbDev = flasherFindUsbById(explicitUsbId || (resTarget.usbDev && resTarget.usbDev.id) || '');
    var usbId = explicitUsbId || (usbDev && usbDev.id) || '';
    if (!devId) return;

    // 工坊「设备增强选项」面板的改动必须一并带入直刷请求：
    // 该面板写入 state.deviceOptions，此前只有导出路径（collectNonDefaultOptions）会读取，
    // 导致最低功率 / 1.1/1 等设备级选项在免导出直刷时被整体丢弃。
    if (!devOpts) {
      var panelOpts = (state.deviceOptions && state.deviceOptions[devId]) || null;
      if (panelOpts && Object.keys(panelOpts).length) devOpts = Object.assign({}, panelOpts);
    }
    // 下发前按目标机型 choices 交叉校验：历史残留（如已移除的 '512'/'256'）或跨机型
    // 复用的面板值若原样上送，后端 normalize_options 会判非法并整体 400。
    // 这里直接丢弃机型不支持的取值，让后端按默认值补全，避免整单失败。
    if (devOpts) devOpts = sanitizeDevOptionsForDevice(devId, devOpts);

    var dryRun = !!($('fl-opt-dryrun') && $('fl-opt-dryrun').checked);
    var isHwExact = !!(
      usbDev &&
      usbDev.match &&
      usbDev.match.confidence === 'hardware_exact' &&
      usbDev.match.hardware_verified &&
      usbDev.match.matched_device_id === devId
    );

    // 防变砖核心交互：非演练且非 V2.0 硬件自报唯一核验时，强制弹窗人工核对机身型号与卡口
    if (!dryRun && !isHwExact && !userConfirmed) {
      var catDev = deviceById(devId);
      var modeTxt = state.flasher.directKind === 'stock'
        ? '原版固件恢复'
        : ('私有密钥补丁 · 0x' + (state.flasher.directKey || '').toUpperCase());
      openFlasherConfirmModal(
        {
          usbDev: usbDev,
          protocol: catDev ? deviceExpectedProtocol(catDev) : '',
          targetTitle: (catDev && (catDev.model || catDev.name)) || devId,
          targetMetaLines: [
            '设备 ID：' + devId + (catDev && catDev.firmware_version ? (' · ' + catDev.firmware_version) : ''),
            '刷写模式：' + modeTxt,
            '目标协议：' + (catDev ? deviceExpectedProtocol(catDev) : '—')
          ]
        },
        function () {
          flasherRunDirect(devId, usbId, devOpts, true);
        }
      );
      return;
    }

    var body = {
      device_id: devId,
      mode: state.flasher.directKind || 'patch',
      key: state.flasher.directKind === 'patch' ? ('0x' + (state.flasher.directKey || '').trim()) : '',
      ar_secret: state.flasher.directKind === 'patch' ? (state.arSecret || '') : '',
      usb_device_id: usbId,
      expected_hardware_key: (usbDev && usbDev.hardware_key) || '',
      user_confirmed_model: userConfirmed === true,
      unified_config: state.flasher.directKind === 'patch' ? Object.assign({}, state.flasher.unified) : undefined,
      queue: state.flasher.queue || [],
      done: state.flasher.done || [],
      verify: !!($('fl-opt-verify') && $('fl-opt-verify').checked),
      dry_run: dryRun,
      force: !!($('fl-opt-force') && $('fl-opt-force').checked),
      auto_fetch: true
    };
    if (devOpts) body.options = devOpts;
    var btnStart = $('btn-fl-start');
    if (btnStart) btnStart.disabled = true;
    var startLbl = $('fl-start-label');
    if (startLbl) startLbl.textContent = '实时复核硬件并准备固件…';
    state.flasher.starting = true;
    apiPost('/api/flasher/direct-flash', body).then(function (res) {
      state.flasher.starting = false;
      state.flasher.token = res.token || '';
      state.flasher.firmware = res.firmware || null;
      state.flasher.activeFlashTarget = {
        deviceId: res.device_id || devId,
        usbId: usbId,
        hwKey: res.usb_hardware_key || ''
      };
      flasherApplyJob(res.job);
      if (res.fetched && res.fetched.length) {
        loadDevices().catch(function () {});
      }
    }).catch(function (err) {
      state.flasher.starting = false;
      pauseAutoFlash();
      flasherStartError(err);
    });
  }

  function flasherStartJob(userConfirmed) {
    if (flasherIsJobActive()) return;
    if (state.flasher.sourceMode === 'direct') {
      var resTarget = resolveDirectPrimaryTarget();
      if (resTarget.kind === 'mismatch') {
        toast('error', '型号不匹配已拦截', resTarget.reason || '硬件直报型号与目标不一致。');
        return;
      }
      if (resTarget.kind === 'ambiguous') {
        toast('warning', '请手动确认设备型号', resTarget.reason || '请在左侧设备卡中点选对应机型。');
        return;
      }
      flasherRunDirect(resTarget.deviceId, resTarget.usbDev ? resTarget.usbDev.id : '');
      return;
    }
    var fw = state.flasher.firmware;
    if (!fw || !state.flasher.token) return;
    var dev = flasherSelectedDevice();
    var dryRun = !!($('fl-opt-dryrun') && $('fl-opt-dryrun').checked);
    var hwVerifiedFile = !!(dev && dev.protocol === 'G3' && dev.g3_v2 && dev.g3_device_id);

    if (!dryRun && !dev) {
      toast('warning', '未选中 USB 设备', '请重新扫描并选择目标设备。');
      return;
    }
    if (!dryRun && !hwVerifiedFile && userConfirmed !== true) {
      var token = state.flasher.token;
      openFlasherConfirmModal(
        {
          usbDev: dev,
          protocol: fw.protocol,
          targetTitle: fw.filename,
          targetMetaLines: [
            '协议 / 格式：' + fw.protocol + ' · ' + fw.format_id,
            '净负载大小：' + fmtSize(fw.payload_size),
            fw.model_hint ? ('文件名型号线索：' + fw.model_hint) : '本地手动载入固件'
          ]
        },
        function () {
          var current = flasherSelectedDevice();
          if (!current || current.id !== dev.id || current.hardware_key !== dev.hardware_key ||
              state.flasher.token !== token || state.flasher.sourceMode !== 'file') {
            toast('warning', '固件或目标已变更', '请重新选择并核对。');
            return;
          }
          flasherStartJob(true);
        }
      );
      return;
    }

    var body = {
      token: state.flasher.token,
      usb_device_id: dev ? dev.id : '',
      expected_hardware_key: (dev && dev.hardware_key) || '',
      user_confirmed_model: userConfirmed === true,
      verify: !!($('fl-opt-verify') && $('fl-opt-verify').checked),
      dry_run: dryRun,
      force: !!($('fl-opt-force') && $('fl-opt-force').checked)
    };
    state.flasher.starting = true;
    apiPost('/api/flasher/start', body).then(function (res) {
      state.flasher.starting = false;
      state.flasher.activeFlashTarget = null;
      flasherApplyJob(res.job);
    }).catch(function (err) {
      state.flasher.starting = false;
      pauseAutoFlash();
      flasherStartError(err);
    });
  }

  function flasherStartError(err) {
    if (err.network) {
      toast('warning', '无法确认任务是否启动', '请勿拔线或重复提交，先检查本地服务和设备状态。');
    } else {
      toast('error', '无法启动刷写', err.message || '');
      flasherScanDevices(false, null, true);
    }
    renderFlasherCompatibility();
  }

  function flasherApplyJob(job) {
    var first = !state.flasher.job || state.flasher.job.job_id !== job.job_id;
    state.flasher.job = job;
    renderFlasherJob();
    if (job.status === 'running' || job.status === 'queued') {
      if (first) {
        updateFlasherWatchPill();
        renderFlasherDevices();
        renderFlasherCompatibility();
      }
      flasherSchedulePoll();
    } else {
      updateFlasherWatchPill();
      var target = state.flasher.activeFlashTarget;
      var isDry = !!(job.result && job.result.dry_run);
      if (job.status === 'done') {
        // 自动演练也只执行一次。保留手动刷写入口，不把演练计入已刷队列。
        if (isDry && target && target.hwKey) {
          state.flasher.skippedAutoHwKeys[target.hwKey] = true;
        }
        if (!isDry && target) {
          if (target.deviceId && state.flasher.done.indexOf(target.deviceId) === -1) {
            state.flasher.done.push(target.deviceId);
          }
          if (target.hwKey) {
            state.flasher.flashedHwKeys[target.hwKey] = target.deviceId || 'done';
          }
          renderFlasherQueue();
        }
        var tDev = target && target.deviceId ? deviceById(target.deviceId) : null;
        var tName = (tDev && (tDev.model || tDev.name)) || (target && target.deviceId) || '';
        toast(
          'success',
          tName ? (tName + ' 刷写完成') : '刷写完成',
          isDry ? '演练通过（未写入硬件）' : '请拔线重启设备，并直接接入下一台待刷设备'
        );
        renderFlasherDevices();
        renderFlasherCompatibility();
        if (!isDry) {
          setTimeout(function () { flasherScanDevices(false, null, true); }, 650);
        }
      } else {
        pauseAutoFlash();
        renderFlasherDevices();
        renderFlasherCompatibility();
        if (job.status === 'error') {
          toast('error', '刷写失败', job.error || '');
        }
      }
    }
  }

  function flasherSchedulePoll(failures) {
    failures = failures || 0;
    if (state.flasher.pollTimer) clearTimeout(state.flasher.pollTimer);
    var job = state.flasher.job;
    if (!job || (job.status !== 'running' && job.status !== 'queued')) return;
    state.flasher.pollTimer = setTimeout(function () {
      apiGet('/api/flasher/status/' + encodeURIComponent(job.job_id)).then(function (res) {
        if (state.flasher.job !== job) return;
        if (res && res.job) flasherApplyJob(res.job);
        else flasherSchedulePoll(failures + 1);
      }, function (err) {
        if (state.flasher.job !== job) return;
        if (err && err.status === 404) {
          flasherApplyJob(Object.assign({}, job, {
            status: 'error', error: '服务端已找不到此任务，刷写结果未知。请先核实设备状态。'
          }));
          return;
        }
        // HTTP 中断不代表 USB 写入失败。仅重查同一个任务，绝不再次提交刷写请求。
        if (!failures) {
          toast('warning', '任务状态暂时不可用', '正在重新查询进度，请勿断开 USB。');
        }
        flasherSchedulePoll(failures + 1);
      });
    }, failures ? Math.min(5000, 500 * failures) : 240);
  }

  function flasherCancelJob() {
    var job = state.flasher.job;
    if (!job) return;
    apiPost('/api/flasher/cancel/' + encodeURIComponent(job.job_id), {}).catch(function () {});
  }

  function flasherPackV2() {
    var fw = state.flasher.firmware;
    if (!fw || !state.flasher.token) return;
    // 重新封装时保留原嵌入名，不能用当前插入的设备给另一份固件改型号。
    var suggested = fw.g3_container_name || fw.filename;
    fetch('/api/flasher/pack-v2', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: state.flasher.token })
    }).then(function (res) {
      if (!res.ok) throw new Error('HTTP ' + res.status);
      return res.blob();
    }).then(function (blob) {
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = suggested.replace(/\.bin$/i, '') + '_v2_container.bin';
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 600);
      toast('success', '已封装 G3 V2.0 容器', '内嵌名: ' + suggested);
    }).catch(function (err) {
      toast('error', '封装失败', err.message || '');
    });
  }

  function renderFlasherJob() {
    var stageEl = $('fl-job-stage');
    var pctEl = $('fl-job-pct');
    var trackEl = $('fl-progress-track');
    var fillEl = $('fl-progress-fill');
    var msgEl = $('fl-job-msg');
    var bytesEl = $('fl-job-bytes');
    var logEl = $('fl-log-terminal');
    var cancelBtn = $('btn-fl-cancel');

    var job = state.flasher.job;
    if (!job) {
      if (stageEl) stageEl.textContent = '待命';
      if (pctEl) pctEl.textContent = '0.0%';
      if (fillEl) { fillEl.style.width = '0%'; fillEl.classList.remove('is-error'); }
      if (cancelBtn) cancelBtn.classList.add('hidden');
      return;
    }

    var p = job.progress || {};
    var pct = typeof p.percent === 'number' ? p.percent : 0;
    var st = job.status === 'done' ? 'done' : job.status === 'error' ? 'error' : job.status === 'cancelled' ? 'cancelled' : (p.stage || 'init');
    if (stageEl) stageEl.textContent = FL_STAGE_LABELS[st] || st;
    if (pctEl) pctEl.textContent = pct.toFixed(1) + '%';
    if (trackEl) trackEl.setAttribute('aria-valuenow', String(Math.round(pct)));
    if (fillEl) {
      fillEl.style.width = Math.max(0, Math.min(100, pct)) + '%';
      fillEl.classList.toggle('is-error', job.status === 'error');
    }
    if (msgEl) msgEl.textContent = job.error || p.message || '—';
    if (bytesEl) {
      bytesEl.textContent = p.total_bytes
        ? (fmtSize(p.done_bytes || 0) + ' / ' + fmtSize(p.total_bytes) + ' · ' + (p.elapsed_sec || 0) + 's')
        : '—';
    }
    if (logEl) {
      var lines = job.logs || [];
      logEl.textContent = lines.length ? lines.join('\n') : '准备执行刷写…';
      logEl.scrollTop = logEl.scrollHeight;
    }
    if (cancelBtn) {
      cancelBtn.classList.toggle('hidden', job.status !== 'running' && job.status !== 'queued');
    }
  }

  /* --------------------------------------------------------------- 启动 */
  function boot() {
    els = {
      statusChip: $('status-chip'), statusText: $('status-text'),
      modeNav: $('mode-nav'),
      deviceCount: $('device-count'), deviceCountChip: $('device-count-chip'),
      devicesGrid: $('devices-grid'), devicesEmpty: $('devices-empty'),
      deviceSearch: $('device-search'), deviceSearchClear: $('device-search-clear'),
      deviceFilterChips: $('device-filter-chips'), deviceFilterMeta: $('device-filter-meta'),
      deviceOptionsRoot: $('device-options-root'),
      selectedBadge: $('selected-badge'), btnSelectAll: $('btn-select-all'),
      btnClearSelect: $('btn-clear-select'), btnRefresh: $('btn-refresh'),
      btnAutoFetch: $('btn-auto-fetch-fw'), btnAutoFetchLabel: $('btn-auto-fetch-label'), fwSyncStatus: $('fw-sync-status'),
      keyField: $('key-field'), keyInput: $('key-input'), keyTarget: $('key-target'),
      keyStatus: $('key-status'), keyStatusIcon: $('key-status-icon'), keyStatusText: $('key-status-text'),
      keySuggest: $('key-suggest'), statSync1: $('stat-sync1'), statSync0: $('stat-sync0'),
      statDecimal: $('stat-decimal'), btnRandom: $('btn-random'), btnDerive: $('btn-derive'),
      rulesNote: $('rules-note'), forbiddenChips: $('forbidden-chips'), publicChips: $('public-chips'),
      optVerify: $('opt-verify'), optContainer: $('opt-container'),
      sumDevices: $('sum-devices'), sumKey: $('sum-key'), sumVerify: $('sum-verify'), sumContainer: $('sum-container'),
      btnGenerate: $('btn-generate'), btnDirectFlash: $('btn-direct-flash'), generateSpinner: $('generate-spinner'),
      generateLabel: $('generate-label'), generateHint: $('generate-hint'),
      panelResult: $('panel-result'), resultPill: $('result-pill'), resultActions: $('result-actions'),
      resultRoot: $('result-root'), historyRoot: $('history-root'), historyCount: $('history-count'),
      btnRefreshHistory: $('btn-refresh-history'), toastRoot: $('toast-root'), modalRoot: $('modal-root'),
      stepDevices: $('step-devices'), stepKey: $('step-key'), stepBuild: $('step-build'),
      stepDevicesNote: $('step-devices-note'), stepKeyNote: $('step-key-note'), stepBuildNote: $('step-build-note'),
      mockBadge: $('mock-badge'), mockBanner: $('mock-banner')
    };

    bindEvents();
    bindWizard();
    bindSynergyEvents();
    bindFlasherEvents();
    syncArSecretDOM();
    syncKeyPresetsFromServer();
    if (window.StudioIcons && typeof window.StudioIcons.hydrate === 'function') {
      window.StudioIcons.hydrate(document);
    }
    gotoStep(1, { silent: true });
    document.documentElement.classList.remove('booting');
    renderKeyRules(mockRules());

    if (state.mock) {
      if (els.mockBadge) els.mockBadge.classList.remove('hidden');
      if (els.mockBanner) els.mockBanner.classList.remove('hidden');
      setStatus('online', '演示模式');
    } else {
      setStatus('loading', '连接中');
    }

    bootData();
    updateSelectionUI();
    var viewParam = '';
    try { viewParam = new URLSearchParams(window.location.search).get('view') || ''; } catch (e) {}
    if (!viewParam && window.location.hash) viewParam = window.location.hash.replace(/^#/, '');
    if (viewParam === 'flasher' || viewParam === 'synergy' || viewParam === 'catalog') {
      setView(viewParam);
    }
    if (/(?:^|[?&])desktop=1(?:&|$)/.test(window.location.search)) {
      var pingDesktop = function () { fetch('/api/app/ping', { cache: 'no-store' }).catch(function () {}); };
      pingDesktop();
      setInterval(pingDesktop, 5000);
      document.addEventListener('visibilitychange', pingDesktop);
      window.addEventListener('focus', pingDesktop);
      window.addEventListener('pagehide', function () {
        try { navigator.sendBeacon('/api/app/bye', ''); } catch (e) {}
      });
    }
  }

  window.StudioApp = {
    boot: boot,
    apiFetch: apiFetch,
    apiGet: apiGet,
    apiPost: apiPost,
    apiDelete: apiDelete,
    esc: esc,
    ico: ico,
    fmtSize: fmtSize,
    fmtDateTime: fmtDateTime,
    shortSha: shortSha,
    toast: toast,
    copyText: copyText,
    openModal: openModal,
    closeModal: closeModal,
    setView: setView,
    loadSynergy: loadSynergy,
    deviceById: deviceById,
    getDeviceUsage: getDeviceUsage,
    renderCatalog: renderCatalog,
    applyProfileToWizard: applyProfileToWizard,
    getState: function () { return state; },
    /* 测试钩子（只读）：供 studio/tests/probe_min_power_ui.mjs 在 Node 无 DOM 环境下
       校验「原版下限文案按机型区分」的纯函数与两张演示/提示表，不参与运行时逻辑。 */
    stockMinLabel: stockMinLabel,
    deriveArSecretFromBytes: deriveArSecretFromBytes,
    deriveArSecretFromFile: deriveArSecretFromFile,
    __usageSwitch: USAGE_SWITCH,
    __mockModels: MOCK_MODELS,
    __debug: function () {
      return {
        selected: Array.from(state.selected),
        key: state.key,
        generating: state.generating,
        devices: state.devices.length,
        activeView: state.activeView,
        deviceOptions: collectNonDefaultOptions(),
        buttonDisabled: els.btnGenerate ? els.btnGenerate.disabled : null,
        buttonId: els.btnGenerate ? els.btnGenerate.id : null
      };
    }
  };
})();
