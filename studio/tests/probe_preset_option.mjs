#!/usr/bin/env node
/**
 * studio/tests/probe_preset_option.mjs
 *
 * 「预设（P1-P8）」设备选项渲染探针。
 *
 * 背景：X3 系列刷入后固件自带 8 槽位预设页，用户要求工坊能给个开关关掉它。
 *       后端已把 preset 从硬开关改成受 DEVICE["options"] 控制，前端必须
 *       真的把它渲染成可用开关（而不是当成文本输入框或干脆不渲染）。
 *
 * 做法：从 app.js 源码抽出 renderDeviceOptions 及它依赖的真实辅助函数
 *       （esc / riskBadgeHtml / formatOptDefault / optionIdOf / optionDefaultOf /
 *        normalizeDeviceOptions / getDeviceOptionValue），用最小 DOM 桩执行，
 *       然后断言生成的 HTML。
 *
 * 注意：本探针不复制任何业务逻辑，只执行 app.js 的真实函数体。
 *
 * 用法：node studio/tests/probe_preset_option.mjs
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const APP_JS = path.resolve(HERE, '../static/app.js');
const src = fs.readFileSync(APP_JS, 'utf8');

function extractFn(name) {
  const start = src.indexOf('function ' + name + '(');
  if (start < 0) throw new Error('未找到函数 ' + name);
  let i = src.indexOf('{', start);
  let depth = 0;
  for (; i < src.length; i += 1) {
    const ch = src[i];
    if (ch === '{') depth += 1;
    else if (ch === '}') {
      depth -= 1;
      if (depth === 0) return src.slice(start, i + 1);
    }
  }
  throw new Error('函数 ' + name + ' 大括号不平衡');
}

const HELPERS = [
  'inputLabel', 'panelSummary', 'esc', 'riskBadgeHtml', 'formatOptDefault', 'optionIdOf', 'optionDefaultOf',
  'normalizeDeviceOptions', 'getDeviceOptionValue', 'hasStandaloneLights', 'collectNonDefaultOptions',
  'loadFlasherPrefs', 'saveFlasherPrefs', 'syncStandaloneLights',
];

const prelude =
  HELPERS.map(extractFn).join('\n') + '\n' +
  extractFn('renderDeviceOptions') + '\n' +
  'return { renderDeviceOptions, normalizeDeviceOptions, getDeviceOptionValue, collectNonDefaultOptions, loadFlasherPrefs, saveFlasherPrefs, syncStandaloneLights, state };';

/* ------------------------------------------------------------------ 断言 */
let passed = 0;
let failed = 0;
function check(desc, cond, extra) {
  if (cond) {
    passed += 1;
    console.log('  PASS  ' + desc);
  } else {
    failed += 1;
    console.log('  FAIL  ' + desc + (extra ? ('  <-- ' + extra) : ''));
  }
}

/* ------------------------------------------------------- 设备注册表（真实后端契约） */
/*
 * 关键：夹具不从测试里手抄，而是直接向 keypatch 后端要真实 DEVICE["options"]。
 * 否则前端渲染得再对，也可能只是跟一份写错的副本对上了。
 */
import { execFileSync } from 'node:child_process';

const REPO = path.resolve(HERE, '../..');
const KEYPATCH = path.join(REPO, 'keypatch');
const PY = process.env.PYTHON || path.join(REPO, '.venv', 'bin', 'python');

const DUMP_PY = `
import json, sys
sys.path.insert(0, ${JSON.stringify(KEYPATCH)})
import devices, x3_preset, feature_config
out = {}
for did in ("x2tc_v1", "x2tc_z01", "v100s", "it32_wz", "v480s", "ad200proii_mask", "x3s", "x3c", "x3pros", "x3n", "x3f", "x3o", "x3l"):
    m = devices.load(did)
    spec = getattr(m, "UI_SPEC", None) or getattr(m, "SPEC", None)
    projected = feature_config.project(m.DEVICE)
    out[did] = {
        "identity": projected["identity"],
        "capabilities": projected["capabilities"],
        "id": did,
        "model": m.DEVICE.get("model") or did,
        "firmware_version": m.DEVICE.get("firmware_version") or "",
        "options": m.DEVICE.get("options") or [],
        "has_preset_engine": bool(did.startswith("x3") and spec is not None and x3_preset.has_preset(spec)),
    }
print(json.dumps(out, ensure_ascii=True))
`;

let DEVICES;
try {
  const raw = execFileSync(PY, ['-c', DUMP_PY], { cwd: REPO, encoding: 'utf8' });
  DEVICES = JSON.parse(raw.trim().split('\n').pop());
} catch (err) {
  console.error('[ERROR] 无法从后端取真实 options（需要 .venv/bin/python 与 keypatch 可用）');
  console.error(String(err && err.message || err).split('\n').slice(0, 6).join('\n'));
  process.exit(2);
}

/* --------------------------------------------------------------- DOM 桩 */
function makeRoot() {
  const rec = { html: '' };
  const root = {
    classList: { add() {}, remove() {}, toggle() {} },
    get innerHTML() { return rec.html; },
    set innerHTML(v) { rec.html = v; },
    querySelector() { return null; },
    querySelectorAll() { return []; },
  };
  return { root, rec };
}

function makeApi(devId, devOptionsMap) {
  const { root, rec } = makeRoot();
  const state = {
    selected: new Set(Array.isArray(devId) ? devId : [devId]),
    flasher: {unified: {led_suite: false}, queue: []},
    deviceOptions: devOptionsMap || {},
    compactOptions: false,
    devices: [DEVICES[devId]],
    deviceFilter: 'all',
    deviceQuery: '',
  };
  let cache;
  const box = {parentNode: {classList: {toggle: (_, flag) => { box.hidden = flag; }}}};
  const api = new Function(
    'deviceById', 'state', 'els', 'updateOptionSummary', 'ico', 'window', 'FL_PREFS_KEY', '$', 'flasherSelectedDevice',
    prelude
  )((id) => DEVICES[id] || null, state, { deviceOptionsRoot: root },
    () => {}, () => '', {localStorage: {
      getItem: () => cache, setItem: (_, v) => { cache = v; }
    }}, 'studio', () => box, () => null);
  api.saved = (value) => { cache = JSON.stringify(value); };
  api.box = box;
  api.getRendered = () => rec.html;
  return api;
}

function run(devId, devOptionsMap) {
  const api = makeApi(devId, devOptionsMap);
  api.renderDeviceOptions();
  return api.getRendered();
}

/* ------------------------------------------------------------- 用例 */
console.log('[1] X3-S（支持预设）必须渲染出 preset 开关，默认勾选');
const htmlX3s = run('x3s');
check('X3-S 有四槽', htmlX3s.includes('布光预设 P1–P4'));
const v100Panel = run('v100s', {v100s: {tx_gr_scroll: false}}).match(/data-panel-summary>([^<]*)/)[1];
check('V100 关闭 Gr 后无可写槽，保留收发选择', v100Panel.includes('布光预设需开启')
    && !v100Panel.includes('P1–P4') && v100Panel.includes('TTL 发射内置') && v100Panel.includes('TTL 接收内置'));
check('X2T-C 同版异板在选项页可区分', run('x2tc_v1').includes('V1.4 · 早期无标')
    && run('x2tc_z01').includes('V1.4 · Z01') && run('x2tc_z01').includes('P1–P3'));
const wzOff = run('it32_wz', {it32_wz: {native_ttl: false}});
check('WZ 关闭共用依赖后两项都不可用', wzOff.includes('TTL 发射需开启') && wzOff.includes('TTL 接收需开启'));
check('V480 接收和造型灯独立于发射', run('v480s', {v480s: {native_ttl: false}}).includes('TTL 接收内置')
    && run('v480s').includes('造型灯色温遥控内置'));
check('渲染出了 preset 控件', htmlX3s.indexOf('data-opt-id="preset"') !== -1);
check('preset 是 checkbox（开关），不是文本/下拉',
  /<input[^>]*type="checkbox"[^>]*data-opt-id="preset"/.test(htmlX3s) ||
  /<input[^>]*data-opt-id="preset"[^>]*type="checkbox"/.test(htmlX3s),
  htmlX3s.match(/<input[^>]*preset[^>]*>/));
check('默认（未改面板）勾选为 checked',
  /data-opt-id="preset"[^>]*checked/.test(htmlX3s) || /checked[^>]*data-opt-id="preset"/.test(htmlX3s));
check('默认值提示显示「开」', htmlX3s.indexOf('默认:开') !== -1);
check('说明文案带掉电原子保护字样', htmlX3s.indexOf('掉电原子') !== -1);

console.log('\n[2] 面板把 preset 关掉 → 控件必须变为未勾选');
const htmlOff = run('x3s', { x3s: { preset: false } });
check('关闭预设后不再显示可写槽', !htmlOff.includes('布光预设 P1–P4'));
check('preset 控件不再 checked',
  !/data-opt-id="preset"[^>]*checked/.test(htmlOff) && !/checked[^>]*data-opt-id="preset"/.test(htmlOff));
check('其它选项仍正常渲染（min_power 下拉在）', htmlOff.indexOf('data-opt-id="min_power"') !== -1);

console.log('\n[3] X3 Pro（预设内置）不得凭空出现 preset 控件');
const htmlPro = run('x3pros');
check('兼容模式不承诺线性发射', run('x3pros', {x3pros: {mode: 'id99'}}).includes('TTL 发射需选择独立 KEY 模式'));
check('X3 Pro 内置八槽且标明底包版本', htmlPro.includes('布光预设 P1–P8') && htmlPro.includes('V1.11'));
check('无 preset 控件', htmlPro.indexOf('data-opt-id="preset"') === -1);
check('编程随独立灯具总开关启用', !htmlPro.includes('data-opt-id="led_prog"'));
const mixed = makeApi(['x3s', 'x3pros', 'ad200proii_mask']);
mixed.renderDeviceOptions();
check('混选只显示一个独立常亮灯管理开关', (mixed.getRendered().match(/id="dev-standalone-lights"/g) || []).length === 1);
check('默认关闭且不改变造型灯', !/id="dev-standalone-lights" checked/.test(mixed.getRendered()) && mixed.collectNonDefaultOptions() === null);
check('仅造型灯不显示独立灯具总开关', !run('ad200proii_mask').includes('dev-standalone-lights'));
mixed.saved({unified: {led_suite: true}});
mixed.loadFlasherPrefs();
check('旧缓存不自动启用', mixed.state.flasher.unified.led_suite === false);
mixed.state.flasher.unified.led_suite = true;
mixed.saveFlasherPrefs();
mixed.state.flasher.unified.led_suite = false;
mixed.loadFlasherPrefs();
mixed.renderDeviceOptions();
check('显式选择可恢复', /id="dev-standalone-lights" checked/.test(mixed.getRendered()));
check('仅支持独立灯具的目标接收增强', JSON.stringify(mixed.collectNonDefaultOptions()) ===
  JSON.stringify({x3s: {led_mgr: true}, x3pros: {led_mgr: true}}));
mixed.state.flasher.queue = ['ad200proii_mask'];
mixed.syncStandaloneLights();
check('无适用设备的刷写队列隐藏并停用选项', mixed.box.hidden && mixed.box.disabled);
mixed.state.flasher.queue.push('x3s');
mixed.syncStandaloneLights();
check('混合刷写队列使用相同选择', !mixed.box.hidden && !mixed.box.disabled && mixed.box.checked);

console.log('\n[4] 取值读取走 getDeviceOptionValue（面板值优先于默认值）');
const PRESET_SPEC = { id: 'preset', type: 'bool', default: true };
const apiDefault = makeApi('x3s', {});
check('面板为空 → 取默认值 true', apiDefault.getDeviceOptionValue('x3s', PRESET_SPEC) === true);
const apiOff = makeApi('x3s', { x3s: { preset: false } });
check('面板设 false → 取 false', apiOff.getDeviceOptionValue('x3s', PRESET_SPEC) === false);

console.log('\n[5] 仅可选的 X3 预设引擎显示构建开关');
const allIds = Object.keys(DEVICES);
for (const did of allIds) {
  const row = DEVICES[did];
  const hasOpt = (row.options || []).some((o) => o && o.id === 'preset');
  const rendered = run(did).indexOf('data-opt-id="preset"') !== -1;
  const label = did + (row.has_preset_engine ? '（可选预设）' : '（无独立预设开关）');
  check(label + ' → 选项声明=' + hasOpt + ' 渲染=' + rendered,
    hasOpt === row.has_preset_engine && rendered === hasOpt,
    '引擎=' + row.has_preset_engine + ' 声明=' + hasOpt + ' 渲染=' + rendered);
}

console.log('\n结果: ' + passed + ' passed, ' + failed + ' failed');
process.exit(failed ? 1 : 0);