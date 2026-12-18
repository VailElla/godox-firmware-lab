#!/usr/bin/env node
/**
 * studio/tests/probe_min_power_ui.mjs
 *
 * 「原厂最低功率」文案的**按机型区分**探针。
 *
 * 背景：`ext_8192.X3_MIN_POWER_OPTION` 是共享选项对象，但它只在 11 款 X3 / X3 Pro 上
 * 表示 1/512（值 `stock`）；16 款 X2T / XProII 走 `trigger_cm0_m4` 自己的声明，
 * 原厂档仍是 1/256（choices 无 `stock`）。代码路径已经分开，但**文案层**曾把 1/512
 * 一律写给 27 款，于是这 16 款在「刷入后开关说明」「机型简介」「概览徽标」「功能摘要」
 * 里都被写成了 1/512。本探针把这些文案与判定逻辑一起钉住。
 *
 * 覆盖：
 *   [1] app.js USAGE_SWITCH：3 条 trigger 必须 1/256、4 条 X3 必须 1/512
 *   [2] app.js MOCK_MODELS：4 条 trigger 必须 1/256、3 条 X3 必须 1/512
 *   [3] app.js stockMinLabel 纯函数：单选/多选一致/多选混合/空选/未知 id
 *   [4] index.html 批量下拉：中性文案「原厂（按机型）」，不得写成 X3 专属
 *   [5] server.py _build_feature_summary：x3s 与 x2tc 都用「随机型不同」的通用表述
 *
 * 做法：app.js 是零依赖 IIFE，末尾把 `window.StudioApp` 挂出来，因此这里在 Node 里
 * 提供最小 `window` 后直接 eval，再用 Python 侧 dump 的真实 DEVICE 声明填充
 * `state.devices`（不手抄 id、不手抄 choices），最后调用无需 DOM 的纯函数。
 *
 * 用法：node studio/tests/probe_min_power_ui.mjs
 */
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STUDIO = path.resolve(HERE, '..');
const REPO = path.resolve(STUDIO, '..');
const KEYPATCH = path.join(REPO, 'keypatch');
// 解释器解析顺序：显式 PYTHON > 仓库内 .venv > 上一级仓库 .venv（git worktree 场景，
// 例如 .fix3-work 这类工作树本身不带 .venv）> PATH 里的 python3。
const PY = (function resolvePython() {
  const candidates = [
    process.env.PYTHON,
    path.join(REPO, '.venv', 'bin', 'python'),
    path.resolve(REPO, '..', '.venv', 'bin', 'python'),
  ].filter(Boolean);
  for (const c of candidates) {
    try { if (fs.statSync(c).isFile()) return c; } catch (e) { /* 继续找下一个 */ }
  }
  return 'python3';
})();

let pass = 0;
let fail = 0;
function check(name, cond, detail) {
  if (cond) {
    pass += 1;
    console.log('  [PASS] ' + name);
  } else {
    fail += 1;
    console.log('  [FAIL] ' + name + (detail ? '  → ' + detail : ''));
  }
}

/* ---------------------------------------------- 后端一次性 dump 真实声明 */
const DUMP_PY = `
import json, sys
sys.path.insert(0, ${JSON.stringify(KEYPATCH)})
sys.path.insert(0, ${JSON.stringify(STUDIO)})
import devices
import server


def opt_of(info, oid):
    for o in (info.get("options") or []):
        if isinstance(o, dict) and str(o.get("id")) == oid:
            return o
    return None


def choices_of(o):
    return [str(c.get("value") if isinstance(c, dict) else c)
            for c in ((o or {}).get("choices") or [])]


devs, trig, x3 = {}, [], []
for did in devices.DEVICE_IDS:
    dev = devices.get(did).DEVICE
    if dev.get("kind") != "trigger":
        continue
    mp = opt_of(dev, "min_power")
    if not mp:
        continue
    ch = choices_of(mp)
    devs[did] = {"id": did, "kind": dev.get("kind"), "options": dev.get("options") or [],
                 "choices": ch}
    (x3 if "stock" in ch else trig).append(did)


def power_card(did):
    dev = devices.get(did).DEVICE
    res = server._build_feature_summary(did, str(dev.get("kind") or ""), dev)
    return [f for f in (res.get("added_features") or []) if "功率" in str(f.get("name"))]


print(json.dumps({
    "devices": devs,
    "g3": [devices.get(d).DEVICE for d in ("v860iin_g3", "ad600bm_g3")],
    "trigger": sorted(trig),
    "x3": sorted(x3),
    "feature": {"x3s": power_card("x3s"), "x2tc": power_card("x2tc")},
}, ensure_ascii=True))
`;

const D = JSON.parse(execFileSync(PY, ['-c', DUMP_PY], {
  cwd: REPO, encoding: 'utf8', maxBuffer: 32 * 1024 * 1024,
}));

const TRIGGER = ['x2tc', 'x2tn', 'x2tf', 'x2to', 'x2tp', 'x2ts', 'x2tc_z01', 'x2tn_z01',
  'x2tc_v1', 'x2ts_v1', 'xpro2c', 'xpro2n', 'xpro2s', 'xpro2f', 'xpro2o', 'xpro2l'];
const X3 = ['x3c', 'x3s', 'x3n', 'x3f', 'x3o', 'x3l',
  'x3pro', 'x3pros', 'x3pron', 'x3prof', 'x3proo'];

/* ---------------------------------------------- 在 Node 里加载前端 IIFE */
const APP_JS = path.join(STUDIO, 'static', 'app.js');
const appSrc = fs.readFileSync(APP_JS, 'utf8');
globalThis.window = globalThis;
// app.js 顶层只读取 window.location.search（用于 ?mock=1 演示模式）并声明变量，
// 其余 DOM / localStorage / fetch 调用都在函数体内（由 index.html 的 boot() 触发），
// 因此这里给最小 stub 即可，不需要真正的 DOM。
globalThis.location = { search: '', hash: '', href: 'http://127.0.0.1/', pathname: '/' };
// 只在探针里暴露内部方法，避免改变实际页面的公共接口。
const instrumented = appSrc.replace('window.StudioApp = {',
  'window.StudioApp = {flasherEffectiveCapsForDevice, syncPowerRangeDOM,');
const App = new Function('window', instrumented + '\nreturn window.StudioApp;\n')(globalThis);
// 用真实 DEVICE 声明填充前端 state，使 deviceById / normalizeDeviceOptions 可用
App.getState().devices = Object.keys(D.devices).map((k) => D.devices[k]);

const USAGE = App.__usageSwitch;
const MODELS = App.__mockModels;

/* --------------------------------------------------------- 覆盖度前置守卫 */
console.log('[0] 覆盖度：16 款 trigger + 11 款 X3 / X3 Pro');
check('后端声明 min_power 的 trigger 机型 = 16 款',
  JSON.stringify(D.trigger) === JSON.stringify(TRIGGER.slice().sort()),
  D.trigger.join(','));
check('后端声明 min_power 的 X3 机型 = 11 款',
  JSON.stringify(D.x3) === JSON.stringify(X3.slice().sort()),
  D.x3.join(','));

/* ------------------------------------------- [1] USAGE_SWITCH 提示文案 */
console.log('\n[1] app.js USAGE_SWITCH：trigger 必须 1/256、X3 必须 1/512');
const USAGE_KEYS = ['x2tc', 'x2ts', 'x2ts_v1', 'x3c', 'x3pro', 'x3pros', 'x3s'];
// USAGE_SWITCH 还包含若干闪光灯条目（ad100/ad200/v1c/...），这里只钉住 min_power 机型：
// 已收录的 trigger 侧机型必须恰好是这 7 款（3 款 X2T + 4 款 X3 系），漏收或多收都会红。
const minPowerIds = TRIGGER.concat(X3);
const usageTriggerKeys = Object.keys(USAGE).filter((k) => minPowerIds.indexOf(k) !== -1).sort();
check('USAGE_SWITCH 覆盖的 min_power 机型 = 7 款已知条目',
  JSON.stringify(usageTriggerKeys) === JSON.stringify(USAGE_KEYS),
  usageTriggerKeys.join(','));
for (const id of ['x2ts', 'x2ts_v1', 'x2tc']) {
  const tip = String((USAGE[id] || {}).tip || '');
  check(id + ' tip 含 1/256..1/8192', tip.indexOf('1/256..1/8192') !== -1, tip);
  check(id + ' tip 不得含 1/512..', tip.indexOf('1/512..') === -1, tip);
}
for (const id of ['x3c', 'x3s', 'x3pro', 'x3pros']) {
  const tip = String((USAGE[id] || {}).tip || '');
  check(id + ' tip 含 1/512..1/8192', tip.indexOf('1/512..1/8192') !== -1, tip);
  check(id + ' tip 不得含 1/256..', tip.indexOf('1/256..') === -1, tip);
}

/* ------------------------------------------- [2] MOCK_MODELS 简介文案 */
console.log('\n[2] app.js MOCK_MODELS：4 条 trigger 必须 1/256、3 条 X3 必须 1/512');
const byId = {};
for (const m of MODELS) byId[m.id] = m;
for (const id of ['x2ts', 'x2ts_v1', 'x2tc', 'xpro2c', 'x3c', 'x3pros', 'x3s']) {
  check('MOCK_MODELS 含 ' + id, !!byId[id], Object.keys(byId).join(','));
}
for (const id of ['x2ts', 'x2ts_v1', 'x2tc', 'xpro2c']) {
  const notes = String((byId[id] || {}).notes || '');
  check(id + ' notes 含 1/256..', notes.indexOf('1/256..') !== -1, notes);
  check(id + ' notes 不得含 1/512..', notes.indexOf('1/512..') === -1, notes);
}
for (const id of ['x3c', 'x3pros', 'x3s']) {
  const notes = String((byId[id] || {}).notes || '');
  check(id + ' notes 含 1/512..', notes.indexOf('1/512..') !== -1, notes);
  check(id + ' notes 不得含 1/256..', notes.indexOf('1/256..') === -1, notes);
}

/* ------------------------------------------- [3] stockMinLabel 纯函数 */
console.log('\n[3] stockMinLabel 纯函数：按选中机型判定，混合/空选不猜数字');
const cases = [
  [['x3s'], '1/512', 'X3 单选'],
  [['x3pros'], '1/512', 'X3 Pro 单选'],
  [['x2tc'], '1/256', 'X2T 单选'],
  [['xpro2c'], '1/256', 'XProII 单选'],
  [['x3s', 'x3c'], '1/512', 'X3 多选（一致）'],
  [['x2tc', 'x2ts'], '1/256', 'trigger 多选（一致）'],
  [['x3s', 'x2tc'], '原厂', '混合多选不猜数字'],
  [[], '原厂', '无选中'],
  [['nope'], '原厂', '未知 id（无 min_power 声明）'],
];
for (const [ids, want, why] of cases) {
  const got = App.stockMinLabel(ids);
  check('stockMinLabel(' + JSON.stringify(ids) + ') = ' + want + '（' + why + '）',
    got === want, '实际 ' + JSON.stringify(got));
}
// 反向守卫：拉一遍全部 16 款 trigger 与 11 款 X3，确认没有任何一款落错档
for (const id of TRIGGER) {
  const got = App.stockMinLabel([id]);
  check('全量 stockMinLabel(' + id + ') = 1/256', got === '1/256', '实际 ' + got);
}
for (const id of X3) {
  const got = App.stockMinLabel([id]);
  check('全量 stockMinLabel(' + id + ') = 1/512', got === '1/512', '实际 ' + got);
}

/* ------------------------------------------- [4] index.html 批量下拉文案 */
console.log('\n[4] index.html：批量下拉的原厂选项必须是中性文案');
const html = fs.readFileSync(path.join(STUDIO, 'static', 'index.html'), 'utf8');
const state = App.getState();
const prevDocument = globalThis.document;
const badge = { classList: {remove() {}, toggle() {}} };
globalThis.document = { getElementById: (id) => id === 'opt-pwr-range-badge' ? badge : null };
const prevSelection = state.selected;
state.selected = new Set(['v860iin_g3']);
App.syncPowerRangeDOM();
check('V860II-N G3 单选不显示统一扩展功率', badge.textContent === '原厂 M 1/128 ~ 1/1', badge.textContent);
state.selected.add('x3pros');
App.syncPowerRangeDOM();
check('混选恢复统一范围', !badge.textContent.includes('1/128'), badge.textContent);
state.selected = prevSelection;
globalThis.document = prevDocument;
const [nikon, ad600bm] = D.g3;
const caps = (dev) => App.flasherEffectiveCapsForDevice(dev).map(c => c.text).join(' ');
check('V860II-N G3 默认原厂范围与机内 KEY', caps(nikon).includes('1/128 ~ 1/1') && !caps(nikon).includes('固定'), caps(nikon));
check('AD600BM G3 缺省保持菜单', !caps(ad600bm).includes('固定'), caps(ad600bm));
state.deviceOptions[nikon.id] = {stock_cfn: true};
check('保留设置页时固定 AR', caps(nikon).includes('固定 AR'), caps(nikon));
state.deviceOptions[nikon.id] = {stock_cfn: true, anti_replay: false};
check('机型面板覆盖统一 AR 选项', caps(nikon).includes('固定 ON') && !caps(nikon).includes('AR'), caps(nikon));
state.deviceOptions[nikon.id] = {stock_cfn: false};
check('扩展菜单不标记为固定模式', !caps(nikon).includes('固定'), caps(nikon));
delete state.deviceOptions[nikon.id];
const stockOptions = (html.match(/<option value="stock">([^<]*)<\/option>/g) || []);
check('存在 value="stock" 的选项', stockOptions.length > 0, String(stockOptions.length));
check('批量下拉的 stock 选项文案含「按机型」',
  stockOptions.some((s) => s.indexOf('按机型') !== -1), stockOptions.join(' | '));
check('index.html 不得再出现「X3 系列 1/512」这种机型专属写法',
  html.indexOf('X3 系列 1/512') === -1, '仍存在');

/* ------------------------------------------- [5] server 功能摘要通用表述 */
console.log('\n[5] server.py _build_feature_summary：不猜单一原厂下限');
for (const id of ['x3s', 'x2tc']) {
  const cards = D.feature[id] || [];
  const card = cards[0] || {};
  const text = String(card.name || '') + ' ' + String(card.effect || '');
  check(id + ' 有「超低功率解锁」功能卡', cards.length === 1,
    '实际 ' + cards.length + ' 张：' + JSON.stringify(cards.map((c) => c.name)));
  check(id + ' 摘要含「随机型不同」的通用表述', text.indexOf('随机型不同') !== -1, text);
  check(id + ' 摘要不得把原厂下限写死为单一数字',
    text.indexOf('原厂下限 1/512，滚轮仅') === -1 && text.indexOf('原厂下限 1/256，滚轮仅') === -1,
    text);
}

console.log('\n结果: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail ? 1 : 0);
