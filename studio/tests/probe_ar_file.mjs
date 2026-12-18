#!/usr/bin/env node
/**
 * studio/tests/probe_ar_file.mjs
 *
 * 「从文件派生 128-bit AR 密钥」前端纯函数回归：
 *   - 对文件原始字节做 SHA-256，取前 128 位（32 位大写 HEX）；
 *   - 与 Python antireplay.derive_ar_secret_from_file / Android FirmwarePatcher 同一规则；
 *   - 换行变化必须改变结果；空文件必须拒绝。
 *
 * 用法：node studio/tests/probe_ar_file.mjs
 */
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STUDIO = path.resolve(HERE, '..');
const APP_JS = path.join(STUDIO, 'static', 'app.js');

globalThis.window = globalThis;
globalThis.location = { search: '', hash: '', href: 'http://127.0.0.1/', pathname: '/' };
const appSrc = fs.readFileSync(APP_JS, 'utf8');
const App = new Function('window', appSrc + '\nreturn window.StudioApp;\n')(globalThis);

let pass = 0;
function check(name, cond, detail) {
  if (cond) {
    pass += 1;
    console.log('  [PASS] ' + name);
  } else {
    console.log('  [FAIL] ' + name + (detail ? '  → ' + detail : ''));
    process.exitCode = 1;
  }
}

const enc = (s) => new TextEncoder().encode(s).buffer;
const expected = '8D969EEF6ECAD3C29A3A629280E686CF'; // SHA-256("123456") 前 16 字节

const got = await App.deriveArSecretFromBytes(enc('123456'));
check('SHA-256 前 128 位派生（"123456"）', got === expected, got);
check('输出为 32 位大写 HEX', /^[0-9A-F]{32}$/.test(got), got);

const file = new File(['123456'], 'ar-passphrase.txt', { type: 'text/plain' });
const fromFile = await App.deriveArSecretFromFile(file);
check('File.arrayBuffer 路径与字节路径一致', fromFile === expected, fromFile);

const withNewline = await App.deriveArSecretFromBytes(enc('123456\n'));
check('换行/字节变化会改变结果（按原始字节，不做换行规范化）',
  withNewline !== expected && /^[0-9A-F]{32}$/.test(withNewline), withNewline);

let emptyRejected = false;
try {
  await App.deriveArSecretFromBytes(new ArrayBuffer(0));
} catch (e) {
  emptyRejected = /空|empty/i.test(String(e && e.message));
}
check('空文件被拒绝', emptyRejected);

console.log(`\n结果: ${pass} passed, ${process.exitCode ? 1 : 0} failed`);
if (process.exitCode) process.exit(process.exitCode);
