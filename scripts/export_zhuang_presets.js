const fs = require('fs');
const path = require('path');

// 本地素材路径不入库：运行前请设置 ZHUANG_AI_LUMINA_DIR 指向 ZHUANG-AI-Desktop/renderer/lumina
const srcDir = process.env.ZHUANG_AI_LUMINA_DIR;
if (!srcDir) {
  console.error('请设置环境变量 ZHUANG_AI_LUMINA_DIR=<...>/ZHUANG-AI-Desktop/renderer/lumina');
  process.exit(1);
}
const dstDir = path.resolve(__dirname, '../android_trigger/app/src/main/assets');

const nb3Path = path.join(srcDir, 'nb3-presets-data.js');
const nb3 = require(nb3Path);

// Copy literal nb3-presets-data.js so Android can execute exact compileNb3Prompt(id, params, fields)
fs.copyFileSync(nb3Path, path.join(dstDir, 'nb3-presets-data.js'));

function parseParamsFromTemplate(tpl) {
  const s = String(tpl || '');
  const labelMap = {};
  const descMap = {};
  const rangeMap = {};
  const params = [];
  const seen = new Set();
  const re = /"?@param:([^"\s:]+?)"?\s*:\s*("[^"]*"|[-\d.]+)/g;
  let m;
  while ((m = re.exec(s)) !== null) {
    const raw = m[1];
    const val = m[2];
    const str = val.startsWith('"') ? val.slice(1, -1) : val;
    if (raw.endsWith('_desc')) { descMap[raw.slice(0, -5)] = str; continue; }
    if (raw.endsWith('_label')) { labelMap[raw.slice(0, -6)] = str; continue; }
    if (raw.endsWith('_range')) { rangeMap[raw.slice(0, -6)] = str; continue; }
    if (raw.endsWith('_note')) continue;
    const num = parseFloat(val);
    if (!Number.isFinite(num) || seen.has(raw)) continue;
    seen.add(raw);
    params.push({ key: raw, defaultValue: num });
  }
  return params.map(p => ({
    key: p.key,
    label: labelMap[p.key] || p.key,
    desc: descMap[p.key] || '',
    range: rangeMap[p.key] || '',
    defaultValue: p.defaultValue
  }));
}

const out = {
  categories: nb3.CATEGORIES,
  presets: nb3.PRESETS.map(p => {
    const params = parseParamsFromTemplate(p.defaultUserPrompt);
    const fields = (p.fieldDefs || []).map(f => ({
      name: f.name || '',
      defaultValue: f.defaultValue || '',
      hint: f.hint || '',
      options: (f.options || []).map(o => ({ label: o.label || o.value || '', value: o.value || o.label || '' }))
    }));
    const defParams = {};
    params.forEach(x => { defParams[x.key] = x.defaultValue; });
    const defFields = {};
    fields.forEach(f => { defFields[f.name] = f.defaultValue; });
    const compiled = typeof nb3.compileNb3Prompt === 'function'
      ? nb3.compileNb3Prompt(p.id, defParams, defFields)
      : (p.defaultUserPrompt || '');
    return {
      id: p.id,
      name: p.name,
      category: p.category,
      summary: p.shortDesc || '',
      verified: !!p.nb3Verified,
      prompt: compiled || '',
      params,
      fields
    };
  })
};

fs.writeFileSync(path.join(dstDir, 'zhuang_quick_presets.json'), JSON.stringify(out, null, 2), 'utf8');
const pCnt = out.presets.filter(x => x.params.length > 0).length;
const fCnt = out.presets.filter(x => x.fields.length > 0).length;
console.log(`Exported ${out.presets.length} NB3 presets (${pCnt} with sliders, ${fCnt} with fields) + nb3-presets-data.js (${fs.statSync(nb3Path).size} B)`);
console.log('Sample params of preset[0]:', JSON.stringify(out.presets[0].params));
console.log('Sample fields of preset[0]:', JSON.stringify(out.presets[0].fields));
