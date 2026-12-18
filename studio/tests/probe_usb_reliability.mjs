// node studio/tests/probe_usb_reliability.mjs
// 在可控的计时器和 HTTP 响应下运行刷机台的实际任务处理函数。
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const src = fs.readFileSync(new URL('../static/app.js', import.meta.url), 'utf8');
const names = ['flasherIsJobActive', 'pauseAutoFlash', 'flasherSchedulePoll', 'flasherApplyJob',
  'flasherStartJob', 'flasherStartError', 'flasherRunDirect'];
const code = names.map(name => {
  const start = src.indexOf('  function ' + name + '(');
  assert.ok(start >= 0, name);
  return src.slice(start, src.indexOf('\n  }', start) + 4);
}).join('\n');

const noop = () => {};
const toggle = { checked: true };
const flasher = { autoFlash: true, done: [], flashedHwKeys: {} };
let timer, saved;
const gets = [];
const replies = [];
const ui = vm.createContext({
  state: { flasher }, $: () => toggle,
  cancelFlasherCountdown: noop, updateFlasherWatchPill: noop,
  renderFlasherJob: noop, renderFlasherQueue: noop, renderFlasherDevices: noop,
  renderFlasherCompatibility: noop, toast: noop, deviceById: () => null,
  saveFlasherPrefs: () => { saved = flasher.autoFlash; },
  clearTimeout: () => { timer = null; },
  setTimeout: (fn, delay) => (timer = { fn, delay }),
  apiPost: () => assert.fail('不应重新提交刷写请求'),
  apiGet: async path => {
    gets.push(path);
    const result = replies.shift();
    if (result instanceof Error) throw result;
    return { job: result };
  }
});
vm.runInContext(code, ui);

async function tick(delay) {
  assert.equal(timer.delay, delay);
  const current = timer;
  timer = null;
  current.fn();
  await new Promise(resolve => setImmediate(resolve));
}

flasher.starting = true;
ui.flasherStartJob(true);
ui.flasherRunDirect();
flasher.starting = false;

// DOM click 传入的事件不能代替用户确认，确认期间切换设备或文件也不能沿用旧授权。
let confirm, submitted;
let selected = { id: 'g2:a', protocol: 'G2', hardware_key: 'a' };
Object.assign(flasher, { sourceMode: 'file', token: 'file1', firmware: { protocol: 'G2' } });
const originalPost = ui.apiPost;
Object.assign(ui, {
  $: () => ({ checked: false }), fmtSize: () => '1 KiB',
  flasherSelectedDevice: () => selected,
  openFlasherConfirmModal: (_, callback) => { confirm = callback; },
  apiPost: (_, body) => { submitted = body; return new Promise(() => {}); }
});
ui.flasherStartJob({ type: 'click' });
assert.equal(submitted, undefined);
selected = { ...selected, id: 'g2:b', hardware_key: 'b' };
confirm();
assert.equal(submitted, undefined);
ui.flasherStartJob();
flasher.token = 'file2';
confirm();
assert.equal(submitted, undefined);
ui.flasherStartJob();
confirm();
assert.equal(submitted.user_confirmed_model, true);
assert.equal(submitted.usb_device_id, 'g2:b');
flasher.starting = false;
ui.apiPost = originalPost;
ui.$ = () => toggle;

const running = { job_id: 'flash1', status: 'running' };
replies.push(new Error('offline'), new Error('offline'), running, { ...running, status: 'error' });
ui.flasherApplyJob(running);
await tick(240);
await tick(500);
assert.ok(ui.flasherIsJobActive());
assert.equal(flasher.autoFlash, true);
await tick(1000);
await tick(240);
assert.deepEqual(gets, Array(4).fill('/api/flasher/status/flash1'));
assert.equal(flasher.autoFlash, false);
assert.equal(toggle.checked, false);
assert.equal(saved, false);
assert.equal(timer, null);

flasher.autoFlash = true;
replies.push(Object.assign(new Error('missing'), { status: 404 }));
ui.flasherApplyJob({ job_id: 'lost', status: 'queued' });
await tick(240);
assert.match(flasher.job.error, /结果未知/);
assert.equal(flasher.autoFlash, false);
assert.equal(timer, null);

// POST 返回时后台线程可能已结束，不能依赖后续轮询处理终态。
for (const status of ['error', 'cancelled']) {
  flasher.autoFlash = true;
  ui.flasherApplyJob({ job_id: 'instant', status });
  assert.equal(flasher.autoFlash, false);
  assert.equal(timer, null);
}
flasher.autoFlash = true;
flasher.activeFlashTarget = { deviceId: 'x3s', hwKey: 'usb1' };
flasher.skippedAutoHwKeys = {};
ui.flasherApplyJob({ job_id: 'dry', status: 'done', result: { dry_run: true } });
assert.equal(flasher.skippedAutoHwKeys.usb1, true);
assert.deepEqual(flasher.done, []);
assert.equal(flasher.flashedHwKeys.usb1, undefined);
ui.flasherApplyJob({ job_id: 'ok', status: 'done' });
assert.equal(flasher.autoFlash, true);
assert.equal(flasher.flashedHwKeys.usb1, 'x3s');
assert.deepEqual(flasher.done, ['x3s']);
console.log('PASS USB 刷机台任务状态、断线重查、暂停与成功去重');
