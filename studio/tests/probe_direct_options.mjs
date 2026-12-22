#!/usr/bin/env node
/**
 * studio/tests/probe_direct_options.mjs
 *
 * 直刷链路「设备增强选项」接线探针。
 *
 * 背景：工坊页「设备增强选项」面板写入 state.deviceOptions，而免导出直刷
 * （flasherRunDirect → /api/flasher/direct-flash）此前只带 unified_config，
 * 导致 min_power / overdrive_level 等设备级选项在直刷时被整体丢弃。
 *
 * 做法：从 app.js 源码中抽出 flasherRunDirect 的真实函数体，注入最小桩后执行，
 *       断言 apiPost 实际收到的请求体。直接跑真实源码，不重写副本。
 *
 * 用法：node studio/tests/probe_direct_options.mjs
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

const fnSrc = extractFn('inputLabel') + '\n' + extractFn('flasherRunDirect');
// 真实依赖：下发前的机型 choices 交叉校验（三层防御的第三层），直接抽源码而非打桩，
// 这样探针能同时验证「接线」与「非法值收敛」两件事。
const sanitizeSrc = extractFn('sanitizeDevOptionsForDevice');
const optionIdSrc = extractFn('optionIdOf');
const optionDefaultSrc = extractFn('optionDefaultOf');
const normalizeOptSrc = extractFn('normalizeDeviceOptions');
const DEVICE_OPTIONS = {
  // 机型声明，供 normalizeDeviceOptions 的桩使用
  x3s: [
    { id: 'min_power', type: 'enum', default: '1024',
      choices: [{ value: 'stock' }, { value: '1024' }, { value: '2048' },
                { value: '4096' }, { value: '8192' }] },
    { id: 'overdrive_level', type: 'enum', default: '1.1',
      choices: [{ value: 'off' }, { value: '1.1' }, { value: '1.3' }] },
    { id: 'preset', type: 'bool', default: true }
  ]
};

/* ---------- 最小桩环境 ---------- */
function makeHarness({ deviceOptions, unified, directKind = 'patch' }) {
  const sent = [];
  const state = {
    deviceOptions,
    flasher: {
      directKind,
      directKey: 'D798',
      directDeviceId: 'x3s',
      unified,
      queue: ['x3s'],
      done: [],
      sourceMode: 'direct'
    },
    arSecret: ''
  };
  const sandbox = {
    state,
    sent,
    $: () => ({ checked: false }),
    toast: () => {},
    cancelFlasherCountdown: () => {},
    resolveDirectPrimaryTarget: () => ({ deviceId: 'x3s', usbDev: { id: 'usb-1' } }),
    flasherFindUsbById: () => ({ id: 'usb-1', hardware_key: 'HK1' }),
    flasherIsJobActive: () => false,
    isFlasherUnifiedReady: () => true,
    deviceById: (id) => ({
      id,
      model: 'X3-S',
      firmware_version: 'V9.1.2',
      options: DEVICE_OPTIONS[id] || []
    }),
    deviceExpectedProtocol: () => 'G3',
    // 真实抽出并注入的四个辅助函数（含相互依赖），见下方 new Function 参数表
    sanitizeDevOptionsForDevice: undefined,
    optionIdOf: undefined,
    optionDefaultOf: undefined,
    normalizeDeviceOptions: undefined,
    openFlasherConfirmModal: (_info, onConfirm) => onConfirm(),
    apiPost: (url, body) => {
      sent.push({ url, body });
      return { then: () => ({ catch: () => {} }) };
    },
    updateFlasherWatchPill: () => {},
    renderFlasherJob: () => {},
    renderFlasherDevices: () => {},
    renderFlasherCompatibility: () => {},
    flasherSchedulePoll: () => {},
    flasherScanDevices: () => {},
    loadDevices: () => ({ catch: () => {} }),
    Object,
    console
  };
  const keys = Object.keys(sandbox);
  // 先在一个作用域里装出四个辅助函数（它们彼此依赖），再把引用塞回 sandbox
  const helpersPrelude =
    optionIdSrc + '\n' + optionDefaultSrc + '\n' + normalizeOptSrc + '\n' + sanitizeSrc + '\n' +
    'return { optionIdOf, optionDefaultOf, normalizeDeviceOptions, sanitizeDevOptionsForDevice };';
  const helpers = new Function('deviceById', helpersPrelude)(sandbox.deviceById);
  sandbox.optionIdOf = helpers.optionIdOf;
  sandbox.optionDefaultOf = helpers.optionDefaultOf;
  sandbox.normalizeDeviceOptions = helpers.normalizeDeviceOptions;
  sandbox.sanitizeDevOptionsForDevice = helpers.sanitizeDevOptionsForDevice;
  const fn = new Function(...keys, fnSrc + '\nreturn flasherRunDirect;');
  const fnReal = fn(...keys.map((k) => sandbox[k]));
  return { fnReal, sent };
}

/* ---------- 断言 ---------- */
let pass = 0;
let fail = 0;
function check(name, cond, detail) {
  if (cond) {
    pass += 1;
    console.log('  PASS  ' + name);
  } else {
    fail += 1;
    console.log('  FAIL  ' + name + (detail ? ('  <-- ' + detail) : ''));
  }
}

console.log('[1] 面板设了设备选项 → 必须进入 body.options');
{
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { min_power: 'stock', overdrive_level: 'off' } },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1');
  check('发起了直刷请求', sent.length === 1, '实际 ' + sent.length);
  const body = sent[0] && sent[0].body;
  check('body.options 存在', !!(body && body.options), JSON.stringify(body && body.options));
  check('min_power=stock 已透传', body && body.options && body.options.min_power === 'stock',
    JSON.stringify(body && body.options));
  check('overdrive_level=off 已透传', body && body.options && body.options.overdrive_level === 'off',
    JSON.stringify(body && body.options));
}

console.log('[2] 面板未改（空）→ 不得凭空塞 options');
{
  const { fnReal, sent } = makeHarness({
    deviceOptions: {},
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1');
  const body = sent[0] && sent[0].body;
  check('body.options 未出现', !(body && body.options), JSON.stringify(body && body.options));
  check('unified_config 照常带上', body && body.unified_config && body.unified_config.min_power === '1024');
}

console.log('[3] 非法/已移除的取值必须被本地收敛（否则后端整体 400）');
{
  // '512' 已从 X3 系列 choices 移除。若原样上送，后端 normalize_options 抛
  // PatchError -> HTTP 400，整次刷写失败。第三层防御必须在本地丢弃。
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { min_power: '512' } },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1', { min_power: '512' }, true);
  const body = sent[0] && sent[0].body;
  check('已移除的 512 未被上送', !(body && body.options && 'min_power' in body.options),
    JSON.stringify(body && body.options));
  check('整单未被打断（仍发出请求）', sent.length === 1);
}

console.log('[3b] 合法取值仍须原样透传');
{
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { min_power: 'stock' } },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1', { min_power: '2048', overdrive_level: 'off' }, true);
  const body = sent[0] && sent[0].body;
  check('min_power=2048 透传', body && body.options && body.options.min_power === '2048',
    JSON.stringify(body && body.options));
  check('overdrive_level=off 透传', body && body.options && body.options.overdrive_level === 'off',
    JSON.stringify(body && body.options));
}

console.log('[3c] 机型不认识的键必须被丢弃');
{
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { unlock_1024: true, min_power: 'stock' } },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1');
  const body = sent[0] && sent[0].body;
  check('unlock_1024（X3 无此键）被丢弃', !(body && body.options && 'unlock_1024' in body.options),
    JSON.stringify(body && body.options));
  check('合法的 min_power 保留', body && body.options && body.options.min_power === 'stock');
}

console.log('[3d] 合法但为 false 的布尔值必须保留（不能把假值当成「没设」）');
{
  // ★ 陷阱：preset=false 是「用户明确要关预设」，与「面板没填」在语义上完全不同。
  //   任何「if (!val) continue」式的写法都会把它悄悄吞掉，用户会以为开关失效。
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { preset: false } },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1');
  const body = sent[0] && sent[0].body;
  check('options 存在', !!(body && body.options), JSON.stringify(body && body.options));
  check('preset=false 被原样上送', body && body.options && body.options.preset === false,
    JSON.stringify(body && body.options));
  check('false 未被当成缺省丢弃', body && body.options && 'preset' in body.options,
    JSON.stringify(body && body.options));
}

console.log('[4] 面板对象不得被引用污染');
{
  const panel = { min_power: 'stock' };
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: panel },
    unified: { min_power: '1024', max_power: '1.1' }
  });
  fnReal('x3s', 'usb-1');
  const body = sent[0] && sent[0].body;
  check('请求体是副本', body && body.options !== panel);
  check('原面板未被改写', panel.min_power === 'stock' && Object.keys(panel).length === 1,
    JSON.stringify(panel));
}

console.log('[5] 恢复原版时不带 options');
{
  const { fnReal, sent } = makeHarness({
    deviceOptions: { x3s: { min_power: 'stock' } },
    unified: { min_power: '1024', max_power: '1.1' },
    directKind: 'stock'
  });
  fnReal('x3s', 'usb-1');
  const body = sent[0] && sent[0].body;
  check('mode=stock', body && body.mode === 'stock');
  check('unified_config 不下发', body && body.unified_config === undefined);
}

console.log('');
console.log('结果: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail === 0 ? 0 : 1);