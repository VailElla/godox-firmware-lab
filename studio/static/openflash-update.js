/* OpenFlash Studio 更新中心（桌面端内嵌） — 自动检查公告 / 固件内容包 / Core 安装包 */
(function () {
  'use strict';
  if (window.__ofsUpdateLoaded) return;
  window.__ofsUpdateLoaded = true;
  const STYLE = `
  .ofs-upd-fab{position:fixed;right:18px;bottom:18px;z-index:9998;display:flex;align-items:center;gap:8px;padding:10px 14px;border-radius:999px;border:1px solid rgba(111,168,165,.45);background:linear-gradient(135deg,rgba(18,28,38,.96),rgba(10,16,23,.96));color:#84c5c1;font:700 12px/1 ui-sans-serif,system-ui,"Microsoft YaHei",sans-serif;cursor:pointer;box-shadow:0 10px 30px rgba(0,0,0,.45);backdrop-filter:blur(10px)}
  .ofs-upd-fab:hover{border-color:#84c5c1;color:#d7f4f1}
  .ofs-upd-dot{width:7px;height:7px;border-radius:99px;background:#fbbf24;box-shadow:0 0 8px rgba(251,191,36,.8);display:none}
  .ofs-upd-fab.has .ofs-upd-dot{display:block}
  .ofs-upd-mask{position:fixed;inset:0;background:rgba(2,6,10,.66);backdrop-filter:blur(4px);z-index:9999;display:none;align-items:center;justify-content:center;padding:18px}
  .ofs-upd-mask.on{display:flex}
  .ofs-upd-modal{width:min(640px,96vw);max-height:86vh;overflow:auto;background:linear-gradient(180deg,#121b25,#0b1118);border:1px solid rgba(255,255,255,.1);border-radius:20px;box-shadow:0 24px 80px rgba(0,0,0,.6);color:#e8eef5;font:13px/1.65 ui-sans-serif,system-ui,"Microsoft YaHei",sans-serif}
  .ofs-upd-head{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:16px 18px;border-bottom:1px solid rgba(255,255,255,.08)}
  .ofs-upd-head b{font-size:15px}.ofs-upd-close{border:0;background:transparent;color:#8b92a5;font-size:20px;cursor:pointer;line-height:1}
  .ofs-upd-body{padding:14px 18px 18px}
  .ofs-upd-sec{padding:11px 12px;border:1px solid rgba(255,255,255,.07);border-radius:14px;background:rgba(255,255,255,.025);margin-bottom:10px}
  .ofs-upd-sec .k{font-size:11px;color:#8b92a5;letter-spacing:.04em}
  .ofs-upd-sec .v{font-weight:700;margin-top:2px;word-break:break-all}
  .ofs-upd-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px}
  .ofs-upd-btn{border:1px solid rgba(111,168,165,.45);background:rgba(111,168,165,.15);color:#84c5c1;padding:7px 12px;border-radius:9px;font:700 12px/1.2 inherit;cursor:pointer}
  .ofs-upd-btn:hover{background:rgba(111,168,165,.26)}
  .ofs-upd-btn.primary{background:#6fa8a5;color:#081016;border-color:#6fa8a5}
  .ofs-upd-btn.ghost{border-color:rgba(255,255,255,.12);background:transparent;color:#aab3c0}
  .ofs-upd-btn:disabled{opacity:.45;cursor:not-allowed}
  .ofs-upd-ann{padding:10px 12px;border-radius:12px;border:1px solid rgba(255,255,255,.08);margin-bottom:8px;background:rgba(255,255,255,.025)}
  .ofs-upd-ann.critical{border-color:rgba(248,113,113,.45);background:rgba(248,113,113,.08)}
  .ofs-upd-ann.important{border-color:rgba(251,191,36,.4);background:rgba(251,191,36,.06)}
  .ofs-upd-ann b{font-size:13px}.ofs-upd-ann .meta{font-size:11px;color:#8b92a5;margin:3px 0 6px}
  .ofs-upd-ann .txt{white-space:pre-wrap;color:#c8d1dc;font-size:12px}
  .ofs-upd-msg{font-size:12px;color:#8b92a5;margin-top:8px;white-space:pre-wrap}
  .ofs-upd-msg.ok{color:#34d399}.ofs-upd-msg.err{color:#fca5a5}
  .ofs-upd-sev{display:inline-block;padding:1px 7px;border-radius:999px;font-size:10px;border:1px solid rgba(255,255,255,.15);margin-left:6px;color:#c4c698}
  .ofs-upd-sev.critical{color:#fca5a5;border-color:rgba(248,113,113,.4)}
  .ofs-upd-sev.important{color:#fbbf24;border-color:rgba(251,191,36,.4)}
  `;
  const style = document.createElement('style'); style.textContent = STYLE; document.head.appendChild(style);
  const fab = document.createElement('button');
  fab.className = 'ofs-upd-fab'; fab.title = '检查更新与公告';
  fab.innerHTML = '<span class="ofs-upd-dot"></span><span>更新</span>';
  document.body.appendChild(fab);
  const mask = document.createElement('div'); mask.className = 'ofs-upd-mask';
  mask.innerHTML = '<div class="ofs-upd-modal"><div class="ofs-upd-head"><b>OpenFlash Studio 更新中心</b><button class="ofs-upd-close" aria-label="关闭">×</button></div><div class="ofs-upd-body"></div></div>';
  document.body.appendChild(mask);
  const body = mask.querySelector('.ofs-upd-body');
  mask.querySelector('.ofs-upd-close').onclick = () => mask.classList.remove('on');
  mask.addEventListener('click', (e) => { if (e.target === mask) mask.classList.remove('on'); });
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const seenKey = (id) => 'ofs_ann_seen_' + id;
  let state = { res: null, installing: false, installingCore: false, contentInstalled: false, msg: '', msgKind: '', lastCheck: 0 };

  async function call(path, opts) {
    const r = await fetch(path, Object.assign({credentials: 'same-origin'}, opts || {}));
    let d = {};
    try { d = await r.json(); } catch (e) {}
    if (!r.ok || d.ok === false) throw new Error(d.error || d.detail || ('HTTP ' + r.status));
    return d;
  }

  function unreadAnnouncements(res) {
    const anns = (res && res.announcements) || [];
    return anns.filter((a) => {
      try { return localStorage.getItem(seenKey(a.id)) !== '1'; } catch (e) { return true; }
    });
  }

  function showAnnouncements() {
    const res = state.res;
    const unread = unreadAnnouncements(res);
    const all = (res && res.announcements) || [];
    const list = unread.length ? unread : all;
    if (!list.length) return;
    const items = list.map((a) => {
      const sev = a.severity === 'critical' ? 'critical' : (a.severity === 'important' ? 'important' : '');
      const sevLabel = a.severity === 'critical' ? '紧急' : (a.severity === 'important' ? '重要' : '通知');
      return '<div class="ofs-upd-ann ' + sev + '"><b>' + esc(a.title) + '</b><span class="ofs-upd-sev ' + sev + '">' + sevLabel + '</span>' +
        (a.pinned ? '<span class="ofs-upd-sev">置顶</span>' : '') +
        '<div class="meta">' + esc(a.created_at || a.updated_at || '') + '</div><div class="txt">' + esc(a.body || '') + '</div></div>';
    }).join('');
    const isUpdate = !unread.length && all.length;
    body.innerHTML = '<div class="ofs-upd-sec"><div class="k">' + (isUpdate ? '历史更新公告' : '更新公告') + '</div>' + items + '</div>' +
      '<div class="ofs-upd-row"><button class="ofs-upd-btn primary" id="ofsAnnOk">' + (unread.length ? '知道了' : '关闭') + '</button></div>';
    mask.classList.add('on');
    const btn = document.getElementById('ofsAnnOk');
    if (btn) btn.onclick = () => {
      if (unread.length) { try { list.forEach((a) => localStorage.setItem(seenKey(a.id), '1')); } catch (e) {} }
      renderPanel();
    };
  }

  function renderPanel() {
    const res = state.res;
    if (!res) { body.innerHTML = '<div class="ofs-upd-msg">正在检查更新...</div>'; return; }
    if (!res.ok) {
      body.innerHTML = '<div class="ofs-upd-sec"><div class="k">检查失败</div><div class="v">' + esc(res.error || '无法连接更新服务器') + '</div></div><div class="ofs-upd-row"><button class="ofs-upd-btn primary" id="ofsCheckBtn">重试</button></div>';
      bindCheck(); return;
    }
    const anns = res.announcements || [];
    const annHtml = anns.length ? anns.map((a) => {
      const sev = a.severity === 'critical' ? 'critical' : (a.severity === 'important' ? 'important' : '');
      const sevLabel = a.severity === 'critical' ? '紧急' : (a.severity === 'important' ? '重要' : '通知');
      return '<div class="ofs-upd-ann ' + sev + '"><b>' + esc(a.title) + '</b><span class="ofs-upd-sev ' + sev + '">' + sevLabel + '</span>' +
        (a.pinned ? '<span class="ofs-upd-sev">置顶</span>' : '') +
        '<div class="meta">' + esc(a.created_at || a.updated_at || '') + '</div><div class="txt">' + esc(a.body || '') + '</div></div>';
    }).join('') : '<div class="ofs-upd-msg">暂无更新公告</div>';
    let contentHtml = '';
    if (res.content_update) {
      contentHtml = '<div class="ofs-upd-sec"><div class="k">固件内容包更新</div><div class="v">v' + esc(res.content_update.version) + '</div>' +
        '<div class="ofs-upd-msg">' + esc(res.content_update.notes || '') + '</div>' +
        '<div class="ofs-upd-row"><button class="ofs-upd-btn primary" id="ofsInstallContent"' + (state.installing ? ' disabled' : '') + '>' + (state.installing ? '安装中...' : '安装内容包') + '</button></div></div>';
    } else {
      contentHtml = '<div class="ofs-upd-sec"><div class="k">固件内容包</div><div class="v">' + esc(res.current_content ? ('v' + res.current_content + '（已是最新）') : '未安装内容包，使用内置版本') + '</div></div>';
    }
    if (state.contentInstalled) {
      contentHtml += '<div class="ofs-upd-sec"><div class="k">内容包已安装</div><div class="v">v' + esc(state.installedVersion || '') + ' · 下次启动生效</div><div class="ofs-upd-row"><button class="ofs-upd-btn primary" id="ofsRestartBtn">立即重启应用</button><button class="ofs-upd-btn ghost" id="ofsLaterBtn">稍后手动重启</button></div></div>';
    }
    let coreHtml = '';
    if (res.core_update) {
      coreHtml = '<div class="ofs-upd-sec"><div class="k">核心程序更新</div><div class="v">v' + esc(res.core_update.version) + '</div><div class="ofs-upd-msg">' + esc(res.core_update.notes || '') + '</div>' +
        '<div class="ofs-upd-row"><button class="ofs-upd-btn primary" id="ofsInstallCore"' + (state.installingCore ? ' disabled' : '') + '>' + (state.installingCore ? '下载中...' : '下载并安装') + '</button></div></div>';
    } else {
      coreHtml = '<div class="ofs-upd-sec"><div class="k">核心程序</div><div class="v">v' + esc(res.core_version || '') + '（已是最新）</div></div>';
    }
    body.innerHTML = '<div class="ofs-upd-sec"><div class="k">当前状态</div><div class="v">桌面端 v' + esc(res.core_version || '') + ' · 内容包 ' + esc(res.current_content ? ('v' + res.current_content) : '内置') + '</div><div class="ofs-upd-msg">最近检查：' + esc(res.checked_at || '') + '</div></div>' +
      contentHtml + coreHtml +
      '<div class="ofs-upd-sec"><div class="k">更新公告</div>' + annHtml + '</div>' +
      (state.msg ? '<div class="ofs-upd-msg ' + state.msgKind + '">' + esc(state.msg) + '</div>' : '') +
      '<div class="ofs-upd-row"><button class="ofs-upd-btn ghost" id="ofsCheckBtn">重新检查</button><span class="ofs-upd-msg">固件内容包自动更新；核心程序更新需你确认。</span></div>';
    bindCheck();
    const ic = document.getElementById('ofsInstallContent'); if (ic) ic.onclick = installContent;
    const cc = document.getElementById('ofsInstallCore'); if (cc) cc.onclick = installCore;
    const rr = document.getElementById('ofsRestartBtn'); if (rr) rr.onclick = restartApp;
    const lb = document.getElementById('ofsLaterBtn'); if (lb) lb.onclick = () => { body.querySelector('.ofs-upd-sec:nth-last-child(1)'); renderPanel(); };
  }

  function bindCheck() {
    const b = document.getElementById('ofsCheckBtn');
    if (b) b.onclick = () => check(true);
  }

  async function check(manual) {
    if (manual) { state.msg = ''; state.msgKind = ''; state.lastCheck = 0; }
    state.res = null;
    if (manual) { renderPanel(); mask.classList.add('on'); }
    try {
      const res = await call('/api/update/check' + (manual ? '?force=1' : ''));
      state.res = res;
      if (res.content_update && !state.contentInstalled && !state.installing) {
        await installContent(true);
      }
      if (res.ok) fab.classList.toggle('has', !!(res.content_update || res.core_update || unreadAnnouncements(res).length));
      if (manual) { renderPanel(); mask.classList.add('on'); }
      const unread = unreadAnnouncements(res);
      if (!manual && unread.length) showAnnouncements();
    } catch (e) {
      state.res = { ok: false, error: e.message };
      if (manual) { renderPanel(); mask.classList.add('on'); }
    }
  }

  async function installContent(silent) {
    if (state.installing) return;
    state.installing = true; state.msg = '正在下载并校验固件内容包...'; state.msgKind = '';
    if (!silent) renderPanel();
    try {
      const out = await call('/api/update/install-content', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
      if (out.updated) {
        state.contentInstalled = true; state.installedVersion = out.version;
        state.msg = '固件内容包 v' + out.version + ' 已安装并校验通过，重启应用后生效。'; state.msgKind = 'ok';
      } else {
        state.msg = '固件内容包已是最新。'; state.msgKind = 'ok';
      }
    } catch (e) {
      state.msg = '内容包更新失败: ' + e.message; state.msgKind = 'err';
    } finally {
      state.installing = false;
      if (mask.classList.contains('on')) renderPanel();
      if (!silent && state.msgKind === 'err') { mask.classList.add('on'); renderPanel(); }
    }
  }

  async function installCore() {
    if (state.installingCore) return;
    if (!confirm('将下载并安装新版本核心程序，应用会短暂退出并自动重启。继续？')) return;
    state.installingCore = true; state.msg = '正在下载核心程序更新...'; state.msgKind = ''; renderPanel();
    try {
      const out = await call('/api/update/install-core', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
      if (out.started) {
        state.msg = '安装程序已启动，OpenFlashStudio 即将退出并自动重启。'; state.msgKind = 'ok';
      } else if (out.downloaded) {
        state.msg = '更新包已下载到：' + out.path + (out.note ? '\n' + out.note : ''); state.msgKind = 'ok';
      } else {
        state.msg = '核心程序已是最新。'; state.msgKind = 'ok';
      }
    } catch (e) {
      state.msg = '核心更新失败: ' + e.message; state.msgKind = 'err';
    } finally {
      state.installingCore = false; renderPanel();
    }
  }

  async function restartApp() {
    try {
      const out = await call('/api/update/restart', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
      if (out.restarting) {
        state.msg = '正在重启应用...'; state.msgKind = 'ok'; renderPanel();
      } else {
        state.msg = out.error || '请手动关闭并重新打开 OpenFlashStudio。'; state.msgKind = 'err'; renderPanel();
      }
    } catch (e) {
      state.msg = '重启失败: ' + e.message + '；请手动重新打开应用。'; state.msgKind = 'err'; renderPanel();
    }
  }

  fab.onclick = () => { mask.classList.add('on'); renderPanel(); check(false); };
  document.addEventListener('DOMContentLoaded', () => { setTimeout(() => check(false), 1200); });
  if (document.readyState !== 'loading') setTimeout(() => check(false), 1200);
})();
