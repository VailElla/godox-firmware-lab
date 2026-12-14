#!/usr/bin/env node
/**
 * studio/tests/probe_x3_series_consistency.mjs
 *
 * X3 系列「跨机型一致性」探针。
 *
 * 背景：两项改动必须在**全部 X3 机型**上同时成立，不能只改被用户当场点名的 x3s：
 *   1) 最低功率下限：删除错误的 1/256「原厂」标注，原厂档改为 1/512（值 `stock`）
 *   2) 预设 P1-P8 开关：从硬开关改为受 options 控制，默认开
 *
 * 难点：x3n / x3f / x3o / x3l 仓库里**没有原厂固件**，无法 end-to-end 跑 apply。
 * 因此这里退一步做**结构性验证**（不需要固件）：
 *   - 每台机型的 DEVICE["options"] 声明是否一致（choices / 默认值 / 是否声明 preset）
 *   - 预设开关在 _patched_regions 层是否真的改变补丁区域（有固件无非是喂字节，区域清单与字节无关）
 *   - X3 Pro 的 min_power 反查值与 choices 是否语义等价（512 ⇔ stock）
 *
 * 这些检查能抓住「改了 family 却漏了某个机型」「改了 choices 却没同步反查表」这类
 * 只有在没固件的机型上才会暴露的漏改。
 *
 * 用法：node studio/tests/probe_x3_series_consistency.mjs
 */
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, '../..');
const KEYPATCH = path.join(REPO, 'keypatch');
const PY = process.env.PYTHON || path.join(REPO, '.venv', 'bin', 'python');

/* 后端一次性把全部事实 dump 成 JSON（避免在 JS 里重写业务判断） */
const DUMP_PY = `
import json, sys
sys.path.insert(0, ${JSON.stringify(KEYPATCH)})
import devices, x3_preset, ext_8192
from families import x3_family as XF, x3pro_family as XP

X3_FAMILY = ["x3s", "x3c", "x3n", "x3f", "x3o", "x3l"]
X3_PRO    = ["x3pros", "x3pro", "x3prof", "x3pron", "x3proo"]

def opt_of(info, oid):
    for o in (info.get("options") or []):
        if str(o.get("id")) == oid:
            return o
    return None

def choices_of(o):
    if not o:
        return []
    return [str(c.get("value") if isinstance(c, dict) else c) for c in (o.get("choices") or [])]


def _e2e_preset_off(did, m, spec):
    """端到端：apply(options.preset=False) 后，verify 必须自洽通过。

    这补的是 _patched_regions 的结构比对抓不到的缺口——后者只证明「区域清单少了」，
    不证明 apply() 真的把这个开关透传下去（apply 里写死 preset=True 也能让区域清单一致）。
    无固件的机型直接返回 None（跳过）。
    """
    import glob as _glob, os as _os
    have = (_glob.glob("devices/%s/firmware/*.bin" % did)
            or _glob.glob("devices/%s/firmware/*.dfu" % did))
    if not have or not x3_preset.has_preset(spec):
        return None
    src = open(_os.path.join("devices", did, "firmware", _os.path.basename(have[0])), "rb").read()
    try:
        out, _log = m.apply(src, 0xD798, options={"preset": False})
        res = m.verify(out, 0xD798, options={"preset": False})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": "%s: %s" % (type(exc).__name__, exc)}
    bad = [msg for ok, msg in res if not ok]
    return {"ok": not bad, "failed": bad[:3], "total": len(res)}

out = {"family": {}, "pro": {}, "min_power_table": {}, "pro_reverse": {}}

for did in X3_FAMILY:
    m = devices.load(did)
    spec = getattr(m, "UI_SPEC", None) or getattr(m, "SPEC", None)
    info = m.DEVICE
    pres = opt_of(info, "preset")
    mp = opt_of(info, "min_power")
    on  = [(r[0], r[3]) for r in XF._patched_regions(spec, 0xD798, preset=True)]
    off = [(r[0], r[3]) for r in XF._patched_regions(spec, 0xD798, preset=False)]
    on_addrs, off_addrs = {a for a, _ in on}, {a for a, _ in off}
    out["family"][did] = {
        "engine": bool(x3_preset.has_preset(spec)),
        "preset_declared": pres is not None,
        "preset_type": (pres or {}).get("type"),
        "preset_default": (pres or {}).get("default"),
        "preset_tag_false": ((pres or {}).get("filename_tag") or {}).get(False),
        "min_power_choices": choices_of(mp),
        "min_power_default": (mp or {}).get("default"),
        "regions_on": len(on),
        "regions_off": len(off),
        "only_on": len(on_addrs - off_addrs),
        "only_off": len(off_addrs - on_addrs),
        # 期望值直接取引擎自己声明的区域数：上游 x3_preset 追加过区域
        # （AMOLED 预设大圆钮、独立中文字库），写死数字会让探针随上游漂移而假失败。
        "preset_engine_regions": len(x3_preset.preset_patched_regions(spec)),
        # 有固件时额外做端到端验证：上面比对的是 _patched_regions 的结构，
        # 它绕过了 apply()，所以抓不到「apply 忽略 preset 透传」这类缺陷。
        # 这里真跑 apply+verify，确认关掉预设后验证链自己也能过（即镜像确实没注入）。
        "e2e_preset_off_verify": _e2e_preset_off(did, m, spec),
        "has_firmware": bool(__import__("glob").glob("devices/%s/firmware/*.bin" % did)
                             or __import__("glob").glob("devices/%s/firmware/*.dfu" % did)),
    }

for did in X3_PRO:
    m = devices.load(did)
    info = m.DEVICE
    pres = opt_of(info, "preset")
    mp = opt_of(info, "min_power")
    out["pro"][did] = {
        "preset_declared": pres is not None,
        "min_power_choices": choices_of(mp),
        "min_power_default": (mp or {}).get("default"),
    }

out["min_power_table"] = {k: list(v) for k, v in ext_8192.X3_MIN_POWER_STOPS.items()}
out["pro_reverse"] = {str(k): v for k, v in XP._X3PRO_NSTOPS_TO_MINP.items()}
out["pro_map"] = {k: list(v) for k, v in XP._X3PRO_MIN_POWER_MAP.items()}
print(json.dumps(out, ensure_ascii=False))
`;

let D;
try {
  const raw = execFileSync(PY, ['-c', DUMP_PY], { cwd: REPO, encoding: 'utf8' });
  D = JSON.parse(raw.trim().split('\n').pop());
} catch (err) {
  console.error('[ERROR] 无法从后端取事实（需要 .venv/bin/python 与 keypatch 可用）');
  console.error(String((err && err.message) || err).split('\n').slice(0, 6).join('\n'));
  process.exit(2);
}

let pass = 0;
let fail = 0;
function check(desc, cond, extra) {
  if (cond) {
    pass += 1;
    console.log('  PASS  ' + desc);
  } else {
    fail += 1;
    console.log('  FAIL  ' + desc + (extra ? ('  <-- ' + extra) : ''));
  }
}

const FAMILY = Object.keys(D.family);
const PRO = Object.keys(D.pro);
const EXPECT_CHOICES = ['stock', '1024', '2048', '4096', '8192'];

/* ------------------------------------------------ [1] 最低功率：原厂档必须是 1/512 */
console.log('[1] 最低功率 choices：全部 X3 系列必须一致，且不再出现 256 / 512');
for (const id of FAMILY.concat(PRO)) {
  const row = D.family[id] || D.pro[id];
  const ch = row.min_power_choices;
  check(id + ' choices = ' + EXPECT_CHOICES.join('/'),
    JSON.stringify(ch) === JSON.stringify(EXPECT_CHOICES), JSON.stringify(ch));
  check(id + ' 已删除错误的 256 档', ch.indexOf('256') === -1, JSON.stringify(ch));
  check(id + ' 已删除 512 档（原厂由 stock 表示）', ch.indexOf('512') === -1, JSON.stringify(ch));
  check(id + ' 默认值仍为 1024', String(row.min_power_default) === '1024', String(row.min_power_default));
}

console.log('\n[2] 原厂档的物理语义：stock 必须真的是 3 档（1/128~1/512）');
for (const [k, v] of Object.entries(D.min_power_table)) {
  const nStops = v[0];
  const clamp = v[2];
  if (k === 'stock') {
    check('stock -> n_stops=3（三档滚轮）', nStops === 3, String(nStops));
    check('stock -> boot_clamp=0x3B（原厂字节，零补丁）', clamp === 0x3b, '0x' + clamp.toString(16));
  }
  if (k === '512') {
    check('512 -> n_stops 也为 3，但与 stock 靠 clamp 区分（0x1E）', nStops === 3 && clamp === 0x1e,
      'n=' + nStops + ' clamp=0x' + clamp.toString(16));
  }
  if (k === '256') {
    check('256 必须已从表中删除（旧的错误「原厂」）', false, '仍存在');
  }
}

/* ------------------------------------------------ [3] 预设开关：全 6 台行为一致 */
console.log('\n[3] 预设开关：每台有引擎的机型都必须声明、默认开、且关掉后确实少补丁');
for (const id of FAMILY) {
  const r = D.family[id];
  const tag = id + '（' + (r.has_firmware ? '有固件' : '无固件·仅结构验证') + '）';
  check(tag + ' 引擎支持=' + r.engine + ' ⇔ 选项声明=' + r.preset_declared,
    r.engine === r.preset_declared, 'engine=' + r.engine + ' declared=' + r.preset_declared);
  if (!r.preset_declared) continue;
  check(tag + ' 类型 bool', r.preset_type === 'bool', String(r.preset_type));
  check(tag + ' 默认 true', r.preset_default === true, String(r.preset_default));
  check(tag + ' 关闭时文件名带 nopreset', r.preset_tag_false === 'nopreset', String(r.preset_tag_false));
  check(tag + ' 开→关 减少的区域数 = 预设引擎声明的区域数（' + r.preset_engine_regions + '）',
    r.only_on === r.preset_engine_regions,
    'on=' + r.regions_on + ' off=' + r.regions_off + ' 仅开=' + r.only_on
      + ' 引擎=' + r.preset_engine_regions);
  check(tag + ' 关闭后不得多出任何补丁区域', r.only_off === 0, '仅关=' + r.only_off);
  if (r.e2e_preset_off_verify) {
    const e = r.e2e_preset_off_verify;
    check(tag + ' 端到端：apply(preset=false) 后 verify 自洽通过（' + e.total + ' 项）',
      e.ok === true, e.ok ? '' : (e.reason || (e.failed || []).join(' | ')));
  }
}

console.log('\n[4] X3 Pro 无预设引擎 → 不得声明 preset（避免关不掉的假开关）');
for (const id of PRO) {
  check(id + ' 未声明 preset', D.pro[id].preset_declared === false,
    String(D.pro[id].preset_declared));
}

/* ------------------------------------------------ [5] Pro 反查表与 choices 语义等价 */
console.log('\n[5] X3 Pro 的 min_power 反查值与 choices 必须语义等价（512 ⇔ stock）');
for (const id of PRO) {
  const ch = D.pro[id].min_power_choices;
  for (const [nStops, key] of Object.entries(D.pro_reverse)) {
    // 反查值是内部 n_stops -> key 的表示。它要么直接出现在 choices 里，
    // 要么必须存在一个 choices 项，其 (n_stops) 与该反查值完全相同（即语义等价）。
    // 只断言「存在某个等价项」是不够的：任何键只要 n_stops 对得上都会放行。
    const inChoices = ch.indexOf(key) !== -1;
    const equiv = ch.filter((c) => ((D.pro_map[c === 'stock' ? '512' : c] || [])[0] === Number(nStops)));
    const okExact = inChoices || equiv.length > 0;
    check(id + ' 反查 n_stops=' + nStops + ' → ' + key + '（' +
      (inChoices ? '直接命中 choices' : '与 ' + equiv.join('/') + ' 语义等价') + '）',
      okExact, 'key=' + key + ' choices=' + ch.join(','));
  }
  // 反查表由 dict 推导 {v[0]: k}：n_stops 撞车时会**静默覆盖**，后写的键顶掉先写的，
  // 被顶掉的键从此在 REVERSE 里彻底消失（不是留下重复项）。所以必须直接检查 MAP
  // 自身的 n_stops 是否一一对应，只看 REVERSE 是抓不到的。
  const nStopsToKeys = {};
  for (const [k, v] of Object.entries(D.pro_map)) {
    const ns = v[0];
    (nStopsToKeys[ns] = nStopsToKeys[ns] || []).push(k);
  }
  for (const [ns, keys] of Object.entries(nStopsToKeys)) {
    check(id + ' 映射表 n_stops=' + ns + ' 只能对应一个键（否则反查静默丢键）',
      keys.length === 1, '实际对应: ' + keys.join(', '));
  }
  // 反向也查一次：MAP 里每个键都必须能在 REVERSE 里找回来，否则等于该档位不可反查。
  for (const k of Object.keys(D.pro_map)) {
    const ns = D.pro_map[k][0];
    check(id + ' 键 ' + k + '（n_stops=' + ns + '）必须能反查回来',
      D.pro_reverse[String(ns)] === k,
      '反查得到 ' + D.pro_reverse[String(ns)] + '，期望 ' + k);
  }
}

console.log('\n[6] 覆盖度：6 台 family 机型必须全部纳入本次改动');
check('family 机型数 = 6', FAMILY.length === 6, FAMILY.join(','));
check('pro 机型数 = 5', PRO.length === 5, PRO.join(','));
const withFirmware = FAMILY.filter((id) => D.family[id].has_firmware);
console.log('  提示：有原厂固件可做端到端验证的仅 ' + withFirmware.length + ' 台（' +
  withFirmware.join(',') + '），其余靠本探针的结构性验证兜底');

console.log('\n结果: ' + pass + ' passed, ' + fail + ' failed');
process.exit(fail ? 1 : 0);