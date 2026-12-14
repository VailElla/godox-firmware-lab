
/* ============================================================================
 * nb3-presets-data.js — Nano Banana 3 纯净原子化预设库（38 条 · 9 大实修分类）
 *
 * 设计原则（对齐 PS 单步蒙版精修直觉 + Nano Banana 3 实测规律）：
 *   1. 严格「一件事一条」：37 条原子单项（零重叠、零捆绑）+ 1 条独立隔离的「组合」一键套餐
 *   2. 9 个 2 字短分类按 PS 修图顺序排列：背景 → 毛发 → 面部 → 皮肤 → 体态 → 服装 → 画质 → 光影 → 组合
 *   3. 全部去掉冗余「NB3」前缀，采用 4~7 字直白动词短名；实测验收项以 nb3Verified 标记绿星
 *   4. 发送前由 NB3 纯净编译器实时编译为高信噪比纯英文指令，剥离注释/@param/填空外壳，
 *      全程采用正向光学与材质锚点，避免负向词“粉红大象效应”与像素锁定
 * ============================================================================ */
(function (root, factory) {
    'use strict';
    var data = factory();
    if (typeof module === 'object' && module.exports) module.exports = data;
    if (root) root.LuminaNb3PresetsData = data;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
    'use strict';

    var NB3_MARKER = '// [NB3_AUTO_COMPILE]';

    var NB3_CATEGORIES = [
        { id: 'bg',    name: '背景' },
        { id: 'hair',  name: '毛发' },
        { id: 'face',  name: '面部' },
        { id: 'skin',  name: '皮肤' },
        { id: 'body',  name: '体态' },
        { id: 'cloth', name: '服装' },
        { id: 'qual',  name: '画质' },
        { id: 'vfx',   name: '光影' },
        { id: 'combo', name: '组合' }
    ];

    var NB3_GROUP_TO_CAT = {
        '背景': 'bg',
        '毛发': 'hair',
        '面部': 'face',
        '皮肤': 'skin',
        '体态': 'body',
        '服装': 'cloth',
        '画质': 'qual',
        '光影': 'vfx',
        '组合': 'combo'
    };

    function clamp01(v, fallback) {
        var n = parseFloat(v);
        if (!isFinite(n)) return fallback;
        return Math.max(0, Math.min(1, n));
    }

    /** 将 0~1 滑块数值映射为 NB3 敏感的三档视觉表达 */
    function tier(v, lowText, midText, highText) {
        if (v <= 0) return '';
        if (v <= 0.42) return lowText;
        if (v <= 0.74) return midText;
        return highText;
    }

    function cleanField(v, fallback) {
        var s = String(v == null ? '' : v).replace(/[\r\n]+/g, ' ').trim();
        return s || fallback;
    }

    /** 剥离填空默认值里带括号的“（也可填...）”使用提示，避免正则误触发隐藏分支 */
    function cleanFieldCore(v, fallback) {
        var s = cleanField(v, fallback);
        var core = s.replace(/[（(][^）)]*[）)]/g, '').trim();
        return core || s;
    }

    function joinParts(arr) {
        return arr.filter(Boolean).join(' ').replace(/\s{2,}/g, ' ').trim();
    }

    function buildUiTemplate(spec) {
        var lines = [NB3_MARKER];
        if (spec.summary) lines.push('// ' + spec.summary);
        if (Array.isArray(spec.fields)) {
            for (var i = 0; i < spec.fields.length; i++) {
                var f = spec.fields[i];
                lines.push(f.name + '：【填空:' + f.name + '=' + f.defaultValue + '】');
            }
        }
        if (Array.isArray(spec.params)) {
            for (var j = 0; j < spec.params.length; j++) {
                var p = spec.params[j];
                lines.push('"@param:' + p.key + '": ' + p.defaultValue.toFixed(2));
                lines.push('"@param:' + p.key + '_label": "' + p.label + '"');
                if (p.range) lines.push('"@param:' + p.key + '_range": "' + p.range + '"');
                lines.push('"@param:' + p.key + '_desc": "' + p.desc + '"');
            }
        }
        lines.push('// 发送时自动编译为纯净英文 NB3 指令（不含注释与参数代码）');
        return lines.join('\n');
    }

    function normalizeFieldDefs(fields) {
        if (!Array.isArray(fields) || !fields.length) return [];
        return fields.map(function (f) {
            var opts = Array.isArray(f.options)
                ? f.options.map(function (o) {
                    if (typeof o === 'string') {
                        var s = o.trim();
                        return { label: s, value: s };
                    }
                    return {
                        label: String(o && (o.label || o.value) || '').trim(),
                        value: String(o && (o.value != null ? o.value : o.label) || '').trim()
                    };
                }).filter(function (o) { return !!o.label && !!o.value; })
                : [];
            return {
                name: String(f.name || '').trim(),
                defaultValue: String(f.defaultValue != null ? f.defaultValue : ''),
                hint: String(f.hint || '').trim(),
                options: opts
            };
        });
    }

    function makePreset(spec) {
        var defaults = Object.assign({
            fitMode: 'smart',
            maskMode: 'revealAll',
            colorMatchEnabled: false,
            colorMatchMethod: 'wavelet',
            colorMatchStrength: 70
        }, spec.defaults || {});

        return {
            id: spec.id,
            name: spec.name,
            category: NB3_GROUP_TO_CAT[spec.nb3Group] || 'bg',
            nb3Group: spec.nb3Group,
            nb3Verified: !!spec.nb3Verified,
            shortDesc: spec.shortDesc,
            defaultUserPrompt: buildUiTemplate(spec),
            fieldDefs: normalizeFieldDefs(spec.fields),
            rawContent: true,
            builtin: true,
            nb3Engine: true,
            defaults: defaults,
            compileNb3: spec.compile
        };
    }

    /* ---------------- 中文填空语义映射 ---------------- */
    function mapBloodlineMale(val) {
        var s = cleanField(val, '欧亚混血');
        if (/欧美|硬朗|西欧|western|europe|runway/i.test(s)) {
            return 'a striking masculine high-fashion runway sculptural aesthetic—a strongly projected brow ridge casting crisp shadow into deep-set eye sockets, sharp narrow eyes, a tall straight strong nose bridge, defined angular cheekbones, a clear masseter plane break, a structured square angular jaw corner, and a broad chiseled chin';
        }
        if (/日系|少年|清爽|japanese/i.test(s)) {
            return 'a crisp, clean, airy Japanese handsome young-man editorial aesthetic—sharp clear narrow eyes, clean defined natural brows preserving real brow-bone structure, a straight slender strong nose bridge, neat flat mid-face planes, and a crisp clean angular masculine jawline';
        }
        if (/韩系|精致|贵气|korean/i.test(s)) {
            return 'a polished high-fashion Korean luxury menswear editorial aesthetic—crisp defined natural brows, sharp expressive eyes, a tall straight refined nose bridge, clean sculpted cheekbone-to-masseter plane break, natural masculine lip thickness, and a sharp defined angular masculine jawline';
        }
        if (/欧亚|混血|eurasian|mixed/i.test(s)) {
            return 'a striking high-fashion masculine East-meets-West editorial aesthetic—a sculpted forward brow ridge casting crisp shadow into deep eye sockets, sharp expressive eyes, a tall straight refined nose bridge, defined angular cheekbones, a clear masseter contour, and a crisp chiseled angular masculine jawline';
        }
        return 'a refined masculine facial bone-structure aesthetic inspired by (' + s + ')—emphasizing clear brow-ridge projection, straight strong nose bridge, angular cheekbones, clear masseter contour, and a crisp angular masculine jawline';
    }

    function mapWindDirection(val) {
        var s = cleanField(val, '从左向右吹');
        if (/右向?左|往左|向左|right to left|leftward/i.test(s)) {
            return { fromTo: 'from right to left', sweepTo: 'to the left' };
        }
        if (/从下向上|向上|往上|upward|below/i.test(s)) {
            return { fromTo: 'upward from below', sweepTo: 'upward and outward in buoyant floating curves' };
        }
        if (/正面|迎风|向后|front|backward/i.test(s)) {
            return { fromTo: 'from the front blowing backward', sweepTo: 'gracefully backward away from the face' };
        }
        if (/左向?右|往右|向右|left to right|rightward/i.test(s)) {
            return { fromTo: 'from left to right', sweepTo: 'to the right' };
        }
        return { fromTo: 'following the wind direction (' + s + ')', sweepTo: 'in the exact wind direction (' + s + ')' };
    }

    function mapSupportTarget(val) {
        var s = cleanField(val, '');
        if (!s) return 'the assistant holding the subject, the folding step ladder underneath, and nearby bags or equipment';
        if (s === '辅助人与扶手、身体下方的折叠梯子以及边缘拉杆箱') {
            return 'the supporting assistant and gripping hands, the folding step ladder underneath, and edge rolling suitcases';
        }
        if (s === '身体和脚下的折叠梯子与增高凳') {
            return 'the folding step ladder and step stool underneath the body and feet';
        }
        if (s === '托举或扶住人物的辅助人与手部') {
            return 'the supporting assistant and gripping hands holding up the subject';
        }
        if (s === '画面边缘的拉杆箱、背包与灯架杂物') {
            return 'rolling suitcases, backpacks, light stands, and clutter along the edges of the frame';
        }
        return s;
    }

    function mapGlassArch(val) {
        var s = cleanFieldCore(val, '');
        if (!s) return 'soft overcast diffused daylight sky beyond slim architectural mullions';
        if (/落地玻璃幕墙配阴天柔和漫射天光/.test(s)) {
            return 'soft diffused overcast daylight sky through soaring slim-mullion glass curtain windows';
        }
        if (/高挑落地玻璃幕墙配柔和日落暖调天光/.test(s)) {
            return 'soft warm golden sunset sky light through soaring slim-mullion glass curtain windows';
        }
        return s;
    }

    function mapExpressionTarget(val) {
        var s = cleanField(val, '');
        if (!s) return 'a calm, poised, confident gaze with softly relaxed natural lips';
        if (s === '清冷淡然、眼神笃定专注、唇角极轻微收紧') {
            return 'a cool, serene, poised and focused gaze with subtly composed natural lips';
        }
        if (s === '眼神柔和明亮、唇角自然微微上扬浅笑') {
            return 'a soft, warm, luminous gaze with a subtle, natural gentle smile at the lip corners';
        }
        if (s === '微扬眉眼、清傲疏离的冷艳自信神态') {
            return 'subtly lifted brows and a cool, aloof, poised tsundere-chic confident gaze';
        }
        if (s === '目光锐利威严、沉静克制的强大气场') {
            return 'a sharp, commanding, dignified gaze with calm, restrained sovereign presence';
        }
        return s;
    }

    function mapRimTint(val) {
        var s = cleanField(val, '');
        if (!s) return 'clean soft neutral-warm cinematic light';
        if (s === '自然微暖白光') return 'clean soft neutral-warm white light';
        if (s === '清冷青蓝光') return 'clean crisp cool cyan-blue light';
        if (s === '暖琥珀金边') return 'warm cinematic amber-gold edge light';
        if (s === '纯净冷白光') return 'pure crisp cool-white studio rim light';
        return s;
    }

    function mapMagicVfx(val) {
        var s = cleanField(val, '');
        if (!s) return 'luminous translucent emerald energy wisps and fine glowing light particles';
        if (s === '沿武器与指尖缠绕的清冷翠绿色超能力能量丝带与细腻漂浮光尘') {
            return 'cool luminous emerald-green psychic energy ribbons and fine floating light dust spiraling cleanly along the weapon and fingertips';
        }
        if (s === '沿武器刃缘流转的冰蓝色细碎电弧与冷调微光粒子') {
            return 'crisp ice-blue micro lightning arcs and cool luminous particles flowing cleanly along the weapon blade edges';
        }
        if (s === '环绕武器与周身的淡金色神圣光尘与柔和体积星辉') {
            return 'delicate pale-gold sacred light dust and soft volumetric starlight wisps drifting around the weapon and subject';
        }
        if (s === '从武器边缘飘散的炽热绯红能量流与细腻电影火星') {
            return 'incandescent crimson energy streams and fine cinematic embers drifting off the weapon edges';
        }
        return s;
    }

    function mapStockingType(val) {
        var s = cleanField(val, '半透明奶白色20D丝袜');
        if (/白丝|白色|奶白|white/i.test(s)) {
            return 'sheer 15-20 denier milky-white nylon pantyhose showing warm natural skin tone subtly through the fine even weave, with soft satin anisotropic highlight bands along the front of the thighs and calves';
        }
        if (/肉丝|裸感|肤色|nude|sheer skin/i.test(s)) {
            return 'ultra-sheer 10-15 denier natural skin-tone luxury nylon hosiery that unifies leg complexion with a delicate silky semi-matte sheen and soft elongated highlights along the leg contours';
        }
        if (/渔网|网袜|fishnet/i.test(s)) {
            return 'crisp, evenly patterned black fishnet tights conforming seamlessly to the 3D curvature of the legs with subtle micro-shadows on the skin underneath and clean elastic fit';
        }
        return 'high-end hosiery styled as (' + s + ') with uniform fine textile weave, natural 3D leg conformity, and realistic soft anisotropic sheen matching the scene lighting';
    }

    /* ========================================================================
     * 38 条 Nano Banana 3 纯净原子化预设（37 条单项 + 1 条组合套餐）
     * ======================================================================== */
    var NB3_PRESETS = [

        /* ==================== 1. 背景（5 条 · 只动背景，严锁人物） ==================== */
        makePreset({
            id: 'nb3-bg-remove-helper',
            name: '去辅助人/梯子',
            nb3Group: '背景',
            nb3Verified: true,
            shortDesc: '只清辅助人、扶手、梯子与箱子，自然释放悬空手五指，严锁原背景饱和度',
            fields: [
                {
                    name: '需清除支撑物',
                    defaultValue: '辅助人与扶手、身体下方的折叠梯子以及边缘拉杆箱',
                    options: [
                        { label: '辅助人+梯子+箱子', value: '辅助人与扶手、身体下方的折叠梯子以及边缘拉杆箱' },
                        { label: '仅去折叠梯/凳子', value: '身体和脚下的折叠梯子与增高凳' },
                        { label: '仅去托举/扶手人', value: '托举或扶住人物的辅助人与手部' },
                        { label: '去拉杆箱/灯架包', value: '画面边缘的拉杆箱、背包与灯架杂物' }
                    ]
                }
            ],
            params: [
                { key: 'clean_strength', label: '去支撑与悬空还原', defaultValue: 0.90, desc: '彻底抹除辅助人与梯子，修复坐压平痕并释放自然悬空五指与垂坠衣摆' }
            ],
            summary: '实测通过 · 单步专攻悬空/跳跃照去支撑物，不改动人物面容与原图色调饱和度',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 45 },
            compile: function (p, f) {
                var s = clamp01(p.clean_strength, 0.90);
                var props = mapSupportTarget(f['需清除支撑物']);
                return joinParts([
                    'Edit this cosplay photograph strictly to remove physical supports (' + props + ') so the subject appears cleanly suspended in mid-air while keeping the exact original background color saturation and lighting.',
                    tier(s,
                        'Cleanly erase the supporting assistant and props, naturally freeing any held hand with relaxed anatomically accurate five fingers and restoring the original background behind them.',
                        'Completely erase every supporting assistant, gripping hand, ladder, stool, and bag; reconstruct any freed hand floating gracefully in open air with delicately poised, anatomically accurate five fingers, restore natural rounded curves under the thighs and shoes, and let loose dress hems hang naturally.',
                        'Completely erase every trace of the supporting assistant, gripping hands, folding ladder, stool, suitcase, and rigging; seamlessly re-render any freed hand floating gracefully in mid-air with slender, anatomically accurate five fingers, restore smooth natural fullness under the thighs and shoes, and let loose fabric tails float freely in open air.'
                    ),
                    'Seamlessly reconstruct the original background, bokeh softness, darkness, color saturation, and grain across vacated areas. Keep the subject\'s exact face, hair, expression, torso pose, costume, skin tone, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-bg-clear-crowd',
            name: '去路人/杂物',
            nb3Group: '背景',
            nb3Verified: true,
            shortDesc: '只扫净背景里的路人、箱子、灯架与展台杂影，人物主体与原饱和度 100% 不动',
            params: [
                { key: 'clear_clutter', label: '路人杂物清空力度', defaultValue: 0.90, desc: '彻底清除远景散景与边缘里的虚化路人、拉杆箱、背包、灯架与杂乱展台' },
                { key: 'bokeh_clean', label: '背景虚化纯净度', defaultValue: 0.65, desc: '整理杂乱散景边缘为更干净通透的浅景深背景，不改变原场馆色调与饱和度' }
            ],
            summary: '实测通过 · 纯粹清场：只删背景杂人杂物，绝不碰人物五官、服装与调色基准',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 45 },
            compile: function (p) {
                var clean = clamp01(p.clear_clutter, 0.90);
                var bokeh = clamp01(p.bokeh_clean, 0.65);
                return joinParts([
                    'Edit strictly the background of this photograph to remove distracting crowds and clutter while keeping the subject 100% untouched.',
                    tier(clean,
                        'Remove obvious bystanders, bags, and stray objects in the lower and side background.',
                        'Completely remove all blurred background passersby, crowds, rolling suitcases, backpacks, light stands, and exhibition booth clutter, replacing them seamlessly with clean, empty, continuous out-of-focus background space.',
                        'Completely clear every single bystander, crowd silhouette, rolling suitcase, studio stand, exit sign, trash bin, and distracting background clutter across the entire frame, replacing all vacated regions with spotless, empty, deep out-of-focus background space.'
                    ),
                    tier(bokeh,
                        'Keep the natural lens blur smooth and clean across the cleared background.',
                        'Render creamy, clean, distraction-free optical shallow-depth-of-field bokeh across the cleared background while preserving authentic architectural structure.',
                        'Render lush, ultra-clean large-aperture optical bokeh across the empty background with pure round specular lights and seamless depth transition.'
                    ),
                    'Strictly preserve the exact original background color saturation, exposure, and color grade. Keep the subject\'s exact face, hair, hands, pose, costume, legs, shoes, and framing 100% frozen.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-bg-dehaze-glare',
            name: '压冲光/去灰雾',
            nb3Group: '背景',
            nb3Verified: true,
            shortDesc: '压净逆光/顶灯造成的满屏起雾泛灰与穿帮灯具，还原通透扎实黑位',
            params: [
                { key: 'dehaze', label: '去冲光灰雾通透度', defaultValue: 0.85, desc: '清除强逆光/顶灯直射镜头引起的发灰起雾感，拉出通透干净的黑位与反差' },
                { key: 'remove_lamp', label: '穿帮灯具/灯牌清理', defaultValue: 0.72, desc: '擦掉闯入画面的刺眼柔光箱、惨绿安全出口牌与凌乱日光灯管（0.00则仅去灰不拆灯）' }
            ],
            summary: '实测通过 · 专治漫展与棚拍逆光冲光起雾发灰、以及头顶穿帮灯具/出口牌',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 45 },
            compile: function (p) {
                var dehaze = clamp01(p.dehaze, 0.85);
                var lamp = clamp01(p.remove_lamp, 0.72);
                return joinParts([
                    'Perform clean photographic glare removal and dehazing on this photograph while preserving genuine full-frame camera realism and keeping the subject\'s identity, pose, and costume intact.',
                    tier(dehaze,
                        'Gently clear mild lens-flare washout haze to recover cleaner shadow depth and natural tonal clarity.',
                        'Clearly strip away milky veiling lens-flare fog and washed-out grey glare across the background and dark areas, restoring crisp photographic contrast, clean rich blacks, and clear tonal readability without artificial HDR oversharpening.',
                        'Completely eliminate heavy milky lens-flare fog and blinding glare washout across the entire frame, restoring crystal-clear photographic micro-contrast, deep clean velvety blacks, and crisp natural lighting separation with authentic camera grain.'
                    ),
                    tier(lamp,
                        'Subdue distracting bright exit signs and stray harsh background lamps cleanly.',
                        'Cleanly erase protruding studio light fixtures, distracting ceiling strip tubes, harsh green exit signs, and blown-out light reflections, replacing them seamlessly with clean, quiet, matching dark architectural background.',
                        'Completely paint out intruding overhead softboxes, light stands, chaotic fluorescent tubes, glowing green exit signs, and harsh glare reflections on nearby surfaces, seamlessly extending the clean, natural dark studio or hall architecture behind them while preserving natural directional rim light.'
                    ),
                    'Keep the subject\'s exact face, identity, expression, hairstyle, pose, costume design, original background color tone, and exact framing unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-bg-glass-wall',
            name: '场馆加玻璃窗',
            nb3Group: '背景',
            nb3Verified: true,
            shortDesc: '实测 10/10 · 保原场馆钢架透视不变，将闷黑顶棚/墙面升级为通透建筑采光玻璃天窗或幕墙',
            fields: [
                {
                    name: '采光结构与天光',
                    defaultValue: '左上角钢架通透磨砂采光玻璃天窗',
                    options: [
                        { label: '钢架磨砂天窗', value: '左上角钢架通透磨砂采光玻璃天窗' },
                        { label: '落地幕墙·阴天光', value: '落地玻璃幕墙配阴天柔和漫射天光' },
                        { label: '落地幕墙·日落光', value: '高挑落地玻璃幕墙配柔和日落暖调天光' },
                        { label: '挑高玻璃顶棚', value: '挑高钢架玻璃顶棚配清冷通透自然天光' }
                    ]
                }
            ],
            params: [
                { key: 'glass_area', label: '建筑玻璃窗通透感', defaultValue: 0.80, desc: '在原场馆钢架立柱/桁架间置入通透建筑玻璃天窗或幕墙，消除死闷黑棚压抑感' },
                { key: 'edge_kiss', label: '窗光发丝边缘轻吻', defaultValue: 0.48, desc: '在人物肩背与发丝外缘轻吻自然冷调天光，让主体与升级后的空间自然融为一体' }
            ],
            summary: '实测 100% 通过 · 只升级场馆通透建筑结构（钢架玻璃天窗/落地幕墙），保留原透视与圆光斑，绝不瞎换假背景、不动人物',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 45 },
            compile: function (p, f) {
                var glass = clamp01(p.glass_area, 0.80);
                var kiss = clamp01(p.edge_kiss, 0.48);
                var rawSky = cleanFieldCore(f['采光结构与天光'], 'clean architectural cool-toned frosted skylight glass panels framed by dark steel trusses');
                var isSkylight = /天窗|顶棚|桁架|左上角|skylight|ceiling/i.test(rawSky);
                var archDesc = isSkylight
                    ? 'replacing the upper ceiling/background zone with clean architectural cool-toned frosted skylight glass panels framed by dark steel trusses for airy museum-grade depth while keeping the surrounding circular ceiling bokeh lights cohesive'
                    : 'replacing heavy opaque background walls between existing columns with expansive floor-to-ceiling architectural glass curtain windows looking out onto ' + mapGlassArch(rawSky);
                return joinParts([
                    'Edit strictly the background architecture of this indoor convention photograph: strictly preserve the venue\'s overall steel-truss geometry, structural columns, perspective, and floor while ' + archDesc + '.',
                    tier(glass,
                        'Introduce subtle frosted architectural glass bays between the existing dark steel trusses or pillars to open up airy museum-grade background depth.',
                        'Transform the targeted solid ceiling or wall bays between the existing dark steel trusses and structural pillars into clean, architectural cool-toned frosted glass skylight panels or slim-mullion glass curtain walls, letting soft out-of-focus daylight transparency breathe naturally into the dark venue.',
                        'Transform the targeted venue ceiling or wall zone into breathtaking, museum-grade architectural cool-toned frosted glass skylights or soaring glass curtain walls framed cleanly by the existing dark steel trusses and columns, infusing luminous airy depth and realistic optical bokeh while keeping the rest of the hall cohesive.'
                    ),
                    tier(kiss,
                        'Add a whisper-thin natural cool-daylight edge reflection on the outer hair silhouette matching the glass direction.',
                        'Add a delicate, physically accurate soft cool-daylight rim kiss strictly along the outer edge of the subject\'s hair and shoulders so she sits naturally inside the airy space without changing her face lighting.',
                        'Add a crisp, airy soft cool-daylight rim light hugging the outer contours of her hair and shoulders plus subtle bright reflections on the dark glossy venue floor beneath.'
                    ),
                    'Keep the subject\'s exact face, identity, hair shape, body pose, costume, skin tone, and exact camera framing 100% untouched.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-bg-studio-floor',
            name: '棚拍刷地清理',
            nb3Group: '背景',
            shortDesc: '纯色棚/白棚专用：只擦掉鞋印、地胶缝、背景纸折痕与边缘灯架',
            params: [
                { key: 'floor_clean', label: '地面脏印与接缝清理', defaultValue: 0.88, desc: '彻底清除背景纸脚印、灰尘、地胶接缝与折痕，保留真实脚下投影' },
                { key: 'rig_remove', label: '边缘灯架与穿帮移除', defaultValue: 0.80, desc: '清除画面边缘露出的灯脚、电线、沙袋与杂物，延展干净纯色背景' }
            ],
            summary: '棚拍基础清场单步：彻底刷净背景纸和地面，严格保留人物脚下真实投影与反光',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 40 },
            compile: function (p) {
                var fl = clamp01(p.floor_clean, 0.88);
                var rig = clamp01(p.rig_remove, 0.80);
                return joinParts([
                    'Clean up strictly the photography studio cyclorama background and floor in this portrait while keeping the subject completely untouched.',
                    tier(fl,
                        'Remove obvious shoe scuffs, dust specs, and dark smudges on the studio floor while keeping real contact shadows.',
                        'Completely remove all shoe marks, dirt scuffs, floor tape seams, and paper backdrop wrinkles across the studio floor and wall, restoring a smooth, spotless seamless studio gradient while strictly preserving authentic soft contact shadows beneath the shoes.',
                        'Transform the entire studio backdrop and floor into an immaculate, spotless high-fashion commercial studio sweep—zero scuffs, zero seams, zero wrinkles, smooth continuous lighting falloff, with crisp realistic grounded shadows under the feet.'
                    ),
                    tier(rig,
                        'Cleanly erase stray cables or tripod edges near the frame border.',
                        'Completely erase all studio light stands, C-stands, power cables, sandbags, and backdrop clamps visible near the edges, extending the seamless studio backdrop cleanly to every border.',
                        'Completely erase every studio stand, cable, wall corner, and off-set clutter across the entire frame, extending the spotless studio seamless sweep cleanly to all four edges.'
                    ),
                    'Keep the subject\'s exact face, identity, hair, pose, costume, shoes, lighting on the body, and framing 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 2. 毛发（4 条 · 严格单步只动头发） ==================== */
        makePreset({
            id: 'nb3-hair-defrizz',
            name: '假发去爆毛',
            nb3Group: '毛发',
            nb3Verified: true,
            shortDesc: 'v6 实测定稿：保角色反重力/外翘大骨架，爆毛棉絮升级高定平行真丝发簇',
            params: [
                { key: 'defrizz_cluster', label: '爆毛清理与发簇成型', defaultValue: 0.88, desc: '把倒梳炸开的棉絮毛团整合成轻盈分明发簇，清净外缘静电毛刺' },
                { key: 'silk_sheen', label: '平行真丝发丝与高光', defaultValue: 0.82, desc: '每簇内部呈现高密度平行真丝微发丝与流动丝缎高光，绝不变塑料壳' }
            ],
            summary: '实测 100% 局部放大定稿 · 只修假发：角色发型大骨架（反重力/外翘/卷发）原样锁死，微观全换真丝发簇',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 65 },
            compile: function (p) {
                var clean = clamp01(p.defrizz_cluster, 0.88);
                var silk = clamp01(p.silk_sheen, 0.82);
                if (clean <= 0 && silk <= 0) return '';
                return joinParts([
                    'Completely repaint and clean the subject\'s cosplay wig into immaculate, salon-smooth top-tier Chinese Cosplay editorial & Unreal Engine 5 XGen CG silk hair—keep the core character hairstyle concept and volume (including intentional lifted curls or anti-gravity hair clusters) while aggressively erasing EVERY stray spiderweb hair and messy frizz fiber.',
                    tier(clean,
                        'Paint out obvious loose stray flyaway hairs and frizzy backcombed fuzz along the crown, sides, and flying hair edges, replacing removed strays with clean background.',
                        'Aggressively erase and paint out ALL messy spiderweb flyaway strands, scattered floating halo wisps, frayed split ends, and exploded cotton-like backcombed fuzz sticking out above, below, and around the crown, bangs, sides, and flying hair tails—replacing every single removed stray hair cleanly with spotless empty background and bokeh right up to sleek, tightly unified hair cluster contours.',
                        'Ruthlessly erase and completely paint out EVERY SINGLE loose spiderweb flyaway strand, chaotic floating wisp above and below flying locks, fuzzy static halo, split frayed end, and exploded cotton-like backcombed tuft across the crown, bangs, sides, and long flying tails—replacing 100% of removed flyaways and gaps cleanly with spotless uninterrupted dark/original background and bokeh right up to razor-clean, tightly bundled, sleek cohesive hair contours.'
                    ),
                    tier(silk,
                        'Inside each hair cluster, render smooth, cleanly combed individual silky hair strands with neat tapered tips.',
                        'Repaint every hair cluster into thick, cohesive, ultra-smooth parallel-aligned UE5 XGen CG silk strands—never dry fuzzy fibers—with vivid glossy silk-satin angel-ring highlight bands, deep 3D shadow separation between locks, and sleek unified tapered tips.',
                        'Completely repaint every hair cluster and flying ribbon into thick, lush, ultra-glossy, razor-crisp parallel-aligned UE5 XGen 3D CGI silk hair locks with vivid luminous anisotropic angel-ring specular sheen, rich 3D depth separation between clean locks, and sleek unified feathered tips.'
                    ),
                    'Keep the original hair color, face, pose, costume, and background intact.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-hair-cg-silk',
            name: '长发CG丝滑',
            nb3Group: '毛发',
            nb3Verified: true,
            shortDesc: '只升级长直发/大波浪质感：去化纤塑料反光，换电影级 XGen 天使环柔顺发丝',
            params: [
                { key: 'strand_detail', label: 'XGen发丝精细度', defaultValue: 0.85, desc: '把扁平毛躁化纤长假发重绘为根根清晰、立体分层的电影级柔顺发丝' },
                { key: 'halo_gloss', label: '天使环丝缎高光', defaultValue: 0.78, desc: '沿发流呈现清亮顺滑的天使环高光带与层间深邃体积阴影' }
            ],
            summary: '实测通过 · 专攻长假发质感升级，只动头发材质与高光，绝不改发型轮廓与人脸',
            compile: function (p) {
                var detail = clamp01(p.strand_detail, 0.85);
                var gloss = clamp01(p.halo_gloss, 0.78);
                if (detail <= 0 && gloss <= 0) return '';
                return joinParts([
                    'Dramatically repaint and transform the subject\'s hair into breathtaking, ultra-glossy AAA 3D CGI cinematic silk hair rendered with Unreal Engine 5 XGen hair shading (shampoo-commercial glossy CG hero hair, visibly upgrading dull dry wig hair into lustrous liquid-silk CG locks).',
                    tier(detail,
                        'Erase stray dry flyaways and repaint synthetic wig fibers into clean, sleek, individually defined silky hair strands with neat layered locks.',
                        'Completely erase messy stray flyaway wisps and replace dull, dry synthetic wig texture with thick, lush, razor-crisp, ultra-silky parallel hair strands flowing in cleanly sculpted volumetric ribbon locks with sleek tapered ends.',
                        'Aggressively erase EVERY stray wispy flyaway hair into clean background, and completely replace 100% of dull dry synthetic wig texture with ultra-dense, razor-crisp, liquid-silky parallel XGen hair fibers bundled into thick, lush, sculpted 3D CGI layered ribbon locks with immaculate sleek tapered ends.'
                    ),
                    tier(gloss,
                        'Add clean glossy silk sheen and rich 3D shadow depth between overlapping locks.',
                        'Paint vivid, unmistakable glossy anisotropic angel-ring specular highlight ribbons sweeping across the crown, bangs, and long locks, paired with deep sculptural 3D shadows between overlapping hair layers.',
                        'Paint dazzling, unmistakable, liquid-glossy anisotropic angel-ring specular highlight ribbons and crisp silky sheen sweeping boldly across the crown, bangs, and flowing locks, paired with rich deep 3D volumetric shadows between layers and luminous backlit rim glow.'
                    ),
                    'Keep the original hair color, core hair direction, face, pose, costume, and background intact.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-hair-blow',
            name: '吹头发',
            nb3Group: '毛发',
            nb3Verified: true,
            shortDesc: 'v3 全层联动吹飞：先彻底擦除旧垂落/旧翘弯僵硬发轨（长尾+短发鬓角刘海同风联动），绝不重复添发 + UE5 XGen 真丝零毛躁',
            fields: [
                {
                    name: '风向',
                    defaultValue: '从左向右吹',
                    options: ['从左向右吹', '从右向左吹', '从下向上吹', '正面迎风向后']
                }
            ],
            params: [
                { key: 'hair_wind', label: '全层原发量吹飞力度', defaultValue: 0.85, range: '← 0.00关闭（头发不动） | 1.00全层擦旧+强风联动大幅吹飞 →', desc: '← 0.00关闭 | 0.4微风轻扬 | 0.8+彻底擦除旧垂落、旧反翘钩弯和僵硬贴脸发轨并还原背景衣服，让后长发与脸侧短发/鬓角/刘海沿同一风向整体吹飞（严格位移不加双层假发） →' },
                { key: 'cg_silk', label: '吹飞发丝CG真丝质感', defaultValue: 0.85, range: '← 0.00关闭（保原假发质感） | 1.00UE5 XGen真丝零毛躁 →', desc: '← 0.00关闭 | 0.5去静电碎毛理顺发束 | 0.8+全部吹飞发束重绘为平行高光 UE5 XGen 3D CG 真丝发缎，彻底消除干枯毛躁飞毛 →' }
            ],
            summary: 'v3 实测 10/10 · 彻底解决旧版吹不动原发/反翘长发/僵硬短发层的问题：全层统一风场位移 + UE5 XGen 平行真丝零毛躁，建议思考选「中(推荐)」',
            compile: function (p, f) {
                var hw = clamp01(p.hair_wind, 0.85);
                var cg = clamp01(p.cg_silk, 0.85);
                if (hw <= 0 && cg <= 0) return '';
                var dir = mapWindDirection(f['风向']);
                var windStrength = hw >= 0.72 ? 'a strong, unified cinematic wind' : (hw >= 0.40 ? 'a graceful, unified breeze' : 'a soft, gentle breeze');
                var movePart = hw > 0
                    ? joinParts([
                        'Apply ' + windStrength + ' blowing strictly ' + dir.fromTo + ' across ALL layers of the subject\'s existing hair—DISPLACEMENT ONLY, NEVER ADDING NEW OR EXTRA HAIR.',
                        tier(hw,
                            'Lift and shift the outer hair ends and cheek-framing tips slightly ' + dir.sweepTo + ' from their resting position—cleanly revealing the clothing, skin, and background behind the moved strands without adding extra hair volume.',
                            'First, ERASE old static, hanging, or awkwardly hooked hair trajectories from their previous positions (both back hair and shoulder/cheek-framing locks), seamlessly reconstructing clean original background, clothing, neck, and skin behind them. Then sweep and relocate 100% of THAT EXISTING HAIR MASS (same total volume, length, and color—zero duplicate hair layers) cohesively ' + dir.sweepTo + ' in dynamic S-curve waves while visibly blowing and feathering shorter side locks and front bangs ' + dir.sweepTo + '.',
                            'First, COMPLETELY ERASE all old static, hanging, or awkwardly hooked/curled hair trajectories from their previous positions (both the long back hair tail AND the cheek/shoulder-framing bob locks), seamlessly reconstructing clean original background, clothing, neck, and skin behind them. Then sweep and relocate 100% of THAT EXISTING HAIR MASS (exact same total hair volume, length, and color—zero duplicate hair layers, zero newly invented hair) cohesively ' + dir.fromTo + ' in one unified aerodynamic gale: un-hook and stream the long back hair far ' + dir.sweepTo + ' in dramatic, sweeping horizontal S-curve silk ribbons, AND visibly blow, lift, and feather the shorter bob layers, cheek-framing side locks, and front bangs dynamically ' + dir.sweepTo + ' in the exact same wind flow so head hair and long tail obey one real physical wind.'
                        )
                    ])
                    : 'Keep the hair position steady while refining only its strand silkiness.';
                var silkPart = cg > 0
                    ? tier(cg,
                        'Keep all displaced hair strands tidy, cleanly combed, and free of messy stray fuzz.',
                        'Render all lifted and blown hair locks in sleek, glossy UE5 XGen CG silk hair quality—tightly bundled smooth parallel silk ribbons with crisp angel-ring highlights, clean tapered tips, and zero messy frizz or spiderweb flyaways.',
                        'Render 100% of the blown hair in breathtaking AAA 3D CGI Unreal Engine 5 XGen silk hair quality—tightly bundled razor-clean parallel silk ribbons with luminous angel-ring sheen, rich 3D layered shadow depth, sleek tapered tips, and zero frizz or stray flyaways.'
                    )
                    : 'Maintain the same hair color and natural strand finish.';
                return joinParts([
                    movePart,
                    silkPart,
                    'Keep her exact face, gaze, pose, hands, costume, props, lighting, and background pixel-locked.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-hair-bangs',
            name: '清挡眼碎发',
            nb3Group: '毛发',
            shortDesc: '只移开遮挡瞳孔、睫毛与眉毛的杂乱碎发，理顺空气刘海并还原完整眼妆',
            params: [
                { key: 'clear_eyes', label: '挡眼碎发清理', defaultValue: 0.88, desc: '精准移开压在瞳孔、眼白与睫毛上的乱发，完整还原清晰眼眸与妆容' },
                { key: 'bangs_order', label: '空气刘海规整度', defaultValue: 0.72, desc: '理顺打结或分叉的刘海束，让额前发簇轻盈自然有呼吸感' }
            ],
            summary: '局部修颜单步 · 专治外景/风吹导致碎发横穿眼睛毁图，不改原有发型与五官',
            compile: function (p) {
                var eyes = clamp01(p.clear_eyes, 0.88);
                var bangs = clamp01(p.bangs_order, 0.72);
                return joinParts([
                    'Edit strictly the front bangs and stray hair strands near the eyes and cheeks in this portrait.',
                    tier(eyes,
                        'Move away the single most distracting stray hair strand crossing over the eyes and cleanly restore the eye and lash detail beneath it.',
                        'Completely remove all unruly stray hair strands crossing over the pupils, irises, eyelashes, and eyebrows, seamlessly restoring clean intact eye makeup, crisp eyelashes, and clear skin underneath.',
                        'Completely clear every single stray hair fiber obscuring the eyes, eyelashes, eyebrows, nose bridge, and lips, seamlessly reconstructing crystal-clear eyes, intact cosplay eye makeup, and smooth skin beneath.'
                    ),
                    tier(bangs,
                        'Gently neaten uneven clumps in the front bangs while keeping natural airy separation.',
                        'Gently comb and refine the front bangs into clean, airy, well-spaced feathered hair clusters with graceful natural curvature that frame the eyes cleanly.',
                        'Refine the front bangs and face-framing side locks into pristine, airy, razor-clean salon-styled feathered strands framing the face harmoniously.'
                    ),
                    'Keep the exact hair color, overall hairstyle, facial features, expression, pose, costume, background, and lighting 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 3. 面部（5 条 · 只动五官与面妆） ==================== */
        makePreset({
            id: 'nb3-face-contour',
            name: '保液化立体修容',
            nb3Group: '面部',
            nb3Verified: true,
            shortDesc: '液化后专用：绝不回弹脸型轮廓，只做高级眉骨、鼻梁、眼窝与唇部立体光影修容',
            params: [
                { key: 'bone_contour', label: '立体骨相光影修容', defaultValue: 0.78, desc: '沿鼻梁、鼻尖、眉骨、苹果肌与眼窝做商业级微光影修容，绝不拉宽脸型' },
                { key: 'eye_lip_pop', label: '眼眸清澈与水润唇彩', defaultValue: 0.72, desc: '提亮清澈眼神光、理顺睫毛并提升唇部饱满细腻质感' }
            ],
            summary: '实测通过 · 专为 PS 手动液化后使用，像素级锁死外轮廓、只做面部光影与精妆升级',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 65 },
            compile: function (p) {
                var contour = clamp01(p.bone_contour, 0.78);
                var pop = clamp01(p.eye_lip_pop, 0.72);
                return joinParts([
                    'Perform high-end commercial beauty contour and makeup shading strictly INSIDE the subject\'s existing face boundaries—strictly freeze the exact liquefied jawline, cheek contour, chin silhouette, and face outline without widening or shifting a single pixel of face shape.',
                    tier(contour,
                        'Add subtle clean highlight along the nose bridge and soft cheek contour shading matching the existing key light.',
                        'Apply refined commercial dodge-and-burn facial contouring—crisp soft highlight along the nose bridge, refined nose tip, brow bone, and upper cheekbones, paired with gentle dimensional hollow shading along the nose sides and eye sockets.',
                        'Apply master-level luxury editorial sculpting makeup—luminous sculpted highlights on the nose bridge, petite nose tip, inner eye corners, and cheekbones, with refined airy contour shading along the nose sides, eye sockets, and under-lip for breathtaking 3D facial depth.'
                    ),
                    tier(pop,
                        'Clean up the eyes slightly with clearer catchlights and neater natural lip finish.',
                        'Brighten the irises with crisp clear catchlights, refine clean separated feathery lashes and neat eyeliner, and upgrade the lips into smooth, sculpted, naturally luminous beauty-editorial lips.',
                        'Render crystal-clear jewel-like luminous irises with crisp catchlights, whisper-fine separated cosplay lashes, delicate subtle under-eye shimmer, and refined plush softly glossy lips.'
                    ),
                    'Strictly keep the exact face outline, personal identity, gaze, expression, hair, body, costume, and background 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-face-bloodline-f',
            name: '商业精修修容',
            nb3Group: '面部',
            nb3Verified: true,
            shortDesc: 'v7 200%放大零毛孔双频版：眼睫毛发丝锐利不糊 + 脸颈皮肤100%陶瓷CG无纹路 + 极轻自然原腮红（已砍掉多余风格选项）',
            params: [
                { key: 'keep_original', label: '1. 保护全局原本样貌', defaultValue: 0.75, range: '← 0.00关闭（基于原貌精雕完美五官·绝不放大眼） | 1.00全局锁死原脸型轮廓零回弹 →', desc: '← 0.00关闭保护：在本人真实样貌上自然精雕秀气窄翼小直鼻、流畅鹅蛋V颌与和谐五官比例（严格守住真人眼型尺寸，绝不变迪士尼大眼） | 0.75+开启保护：锁死原脸型轮廓、原眼型/眼神/唇钉泪痣，专注无毛孔CG磨皮与干净修容理妆 →' },
                { key: 'matte_skin', label: '2. 零毛孔陶瓷CG肌（锐利不糊）', defaultValue: 0.95, range: '← 0.00关闭（原肤质不动） | 1.00 200%放大零纹路陶瓷CG肌 →', desc: '← 0.00关闭 | 0.5中度平滑去油光 | 0.85+双频处理：眼妆睫毛头发保持高清锐利零模糊，脸颈手皮肤 100% 重绘为无凹凸无微点的冷白光滑陶瓷 3D CG 瓷肌（+1.5档通透冷白，压净油光） →' },
                { key: 'contour_clean', label: '3. 去泪沟法令纹与干净修容', defaultValue: 0.85, range: '← 0.00关闭（原光影不动） | 1.00全清纹影+干净立体（绝不加重腮红） →', desc: '← 0.00关闭 | 0.5轻清泪沟与下颌暗影 | 0.8+彻底清除黑眼圈、泪沟、法令纹与下颌脏影，提亮面中与哑光鼻梁，腮红保持极轻自然原妆感（严禁大片红粉重腮红） →' },
                { key: 'makeup_clean', label: '4. 锐利眼妆睫毛与无纹唇妆', defaultValue: 0.85, range: '← 0.00关闭（原妆不动） | 1.00高清清晰睫毛眼线+饱满无纹唇 →', desc: '← 0.00保持原妆 | 0.5轻理眼妆与唇纹 | 0.8+顺应原妆色系全面精修：极净眼白、锐利清晰瞳孔眼神光、根根分明纤细上下睫毛、干净眼线与零唇纹水润缎光唇 →' }
            ],
            summary: 'v7 200%放大实测定稿：砍掉多余风格选择，双频锁定「眼睫发丝锐利 + 皮肤零毛孔陶瓷平滑 + 极轻原腮红不发红」，思考建议选「中(推荐)」',
            compile: function (p) {
                var keep = clamp01(p.keep_original, 0.75);
                var skin = clamp01(p.matte_skin, 0.95);
                var contour = clamp01(p.contour_clean, 0.85);
                var makeup = clamp01(p.makeup_clean, 0.85);
                if (contour <= 0 && skin <= 0 && makeup <= 0 && keep > 0) return '';
                var opener = keep <= 0.45
                    ? 'Resculpt and transform this cosplay portrait into a high-definition Chinese commercial Cosplay CG portrait combining razor-sharp eyes and hair with 100% smooth airbrushed 3D CG porcelain skin and refined harmonious facial features.'
                    : 'Transform this cosplay portrait into a high-definition Chinese commercial Cosplay CG portrait combining razor-sharp eyes and hair with 100% smooth airbrushed 3D CG porcelain skin.';
                var skinPart = skin > 0
                    ? tier(skin,
                        'DUAL-SURFACE FINISH: Keep her eyes, eyelashes, lips, and wig strands sharp and clear, while smoothing her face, neck, and hand skin into clean bright cool-ivory porcelain with zero oily glare (+0.8 stop clarity).',
                        'DUAL-SURFACE FINISH: Keep her eyes, eyelashes, eyeliner, lips, and wig strands razor-sharp and crystal-clear, while overpainting her face, neck, and hand skin with a smooth airbrushed 3D CGI porcelain paint shader (smooth creamy snow-ivory ceramic gradient with zero bump-map detail, zero micro-dots, and zero oily glare, +1.2 stops bright cool snow-ivory).',
                        'DUAL-SURFACE FINISH: Keep her eyes, eyelashes, eyeliner, iris catchlights, lips, and wig strands razor-sharp and crystal-clear, while completely overpainting 100% of her face, neck, and hand skin with a completely smooth, flat-shaded airbrushed 3D CGI porcelain paint shader (smooth polished creamy snow-ivory ceramic gradient like a luxury airbrushed 3D CG illustration—completely smooth continuous color transitions with ZERO bump-map detail, ZERO micro-dots, and ZERO oily glare, lifted +1.5 stops bright cool snow-ivory).'
                    )
                    : 'Keep her eyes, eyelashes, and hair razor-sharp while preserving her natural skin finish.';
                var sculptPart = '';
                if (keep <= 0) {
                    sculptPart = 'Refine her proportions gracefully while keeping natural human eye size (never cartoon-enlarged eyes): slimmer straight petite nose bridge and neat tip, sleek oval-V jawline and petite chin, lifted luminous mid-face.';
                } else if (keep <= 0.45) {
                    sculptPart = 'Gently refine her facial balance while preserving natural human eye size: slightly slimmer nose bridge and smoother oval jawline and chin.';
                }
                var contourPart = contour > 0
                    ? tier(contour,
                        'Softly lift tear troughs, nasolabial folds, and chin shadows while keeping cheek blush extremely light and clean matching her existing makeup (never heavy pink or red blush).',
                        'Cleanly erase under-eye dark circles, tear troughs, nasolabial folds, and chin shadows with bright luminous inner cheeks and a smooth matte nose bridge; keep cheek blush extremely light and clean matching her existing makeup (never heavy pink or red blush).',
                        'Erase all under-eye dark circles, tear troughs, nasolabial folds, and chin shadows cleanly with bright luminous inner cheeks and a smooth matte nose bridge; keep cheek blush extremely light and clean matching her existing makeup (never heavy pink or red blush).'
                    )
                    : 'Keep cheek blush light and clean matching her existing makeup (never heavy pink or red blush).';
                var makeupPart = makeup <= 0
                    ? 'Keep her existing eye makeup, lashes, eyeliner, and lip finish unchanged.'
                    : tier(makeup,
                        'Keep her existing eye makeup and lips sharp and tidy with clean white sclera, bright iris catchlights, neat lashes, and smooth lips.',
                        'Render spotless white sclera, sharp bright iris reflections, crisp separated upper and lower lashes, clean eyeliner, and smooth plump glossy satin lips in her existing lip shade.',
                        'Render spotless white sclera, sharp bright iris reflections, ultra-fine crisp separated upper and lower lashes, clean eyeliner, and smooth plump glossy satin lips in her existing lip shade.'
                    );
                var keepTail = keep >= 0.75
                    ? 'Keep her recognizable face shape, jawline, natural human eye size, eye shape, gaze, facial piercings or beauty moles, wig, clothing, and background.'
                    : (keep > 0.45
                        ? 'Keep her recognizable face outline, natural human eye size, eye shape, gaze, facial piercings or beauty moles, wig, clothing, and background.'
                        : 'Keep her recognizable personal likeness, natural human eye size, gaze, facial piercings or beauty moles, wig, clothing, and background.');
                return joinParts([opener, skinPart, sculptPart, contourPart, makeupPart, keepTail]);
            }
        }),

        makePreset({
            id: 'nb3-face-bloodline-m',
            name: '血统修脸(男)',
            nb3Group: '面部',
            shortDesc: '男性专属防娘化骨相重塑：强化眉骨投影、颧骨咬肌转折与方正下颌角，保自然男性毛孔/浓眉/喉结',
            fields: [
                {
                    name: '血统方向',
                    defaultValue: '欧亚混血',
                    options: ['欧亚混血', '欧美硬朗', '日系少年', '韩系精致']
                }
            ],
            params: [
                { key: 'bone_strength', label: '男性骨相血统重塑', defaultValue: 0.78, range: '← 0.00关闭（原骨相不动） | 1.00硬朗清晰男性骨相重塑 →', desc: '← 0.00关闭 | 0.4轻修眉鼻利落感 | 0.75+强化眉骨前突、高挺直鼻梁、平坦面中与清晰下颌角棱角，杜绝削尖下巴或柔化变娘 →' },
                { key: 'plane_contour', label: '硬朗明暗转折塑形', defaultValue: 0.70, range: '← 0.00关闭（原明暗不动） | 1.00眉骨咬肌下颌硬朗转折 →', desc: '← 0.00关闭 | 0.5轻提眉鼻立体度 | 0.7+重点雕刻男性力量感三区：眉骨投影、颧骨到咬肌转折、下颌角明暗分界，不改全局曝光 →' },
                { key: 'skin_clean', label: '男性质感与清爽控油', defaultValue: 0.62, range: '← 0.00关闭（原肤质不动） | 1.00清爽控油+保自然男肌 →', desc: '← 0.00关闭 | 0.5去油光与疲惫眼袋 | 0.7+清理瑕疵油光的同时严格保留真实男性细毛孔、浓密自然眉流、胡青质感与喉结结构（清爽绝不等于塑料磨皮） →' }
            ],
            summary: '男性 Coser/人像防娘化专版 · 建议框选头肩半身且思考选「中(推荐)」：结构清晰+骨感硬朗+保男性自然肤质，绝不套用女性柔化逻辑',
            compile: function (p, f) {
                var strength = clamp01(p.bone_strength, 0.78);
                var contour = clamp01(p.plane_contour, 0.70);
                var skin = clamp01(p.skin_clean, 0.62);
                if (strength <= 0 && contour <= 0 && skin <= 0) return '';
                var styleDesc = mapBloodlineMale(f['血统方向']);
                var bonePart = strength > 0
                    ? (strength >= 0.72
                        ? ('Retouch and resculpt this male portrait\'s facial bone structure clearly toward ' + styleDesc + '—retaining his recognizable personal identity and distinctly masculine angular bone structure (keeping full masculine jaw width, strong brow-bone projection, natural eye size, natural male lip thickness, thick natural brows, and masculine neck/Adam\'s-apple structure).')
                        : (strength >= 0.42
                            ? ('Sculpt and refine this male portrait\'s facial bone structure noticeably toward ' + styleDesc + ', preserving his recognizable identity, masculine angularity, brow-bone strength, and natural jaw structure.')
                            : ('Subtly sharpen this male portrait\'s facial bone planes toward ' + styleDesc + ', keeping his recognizable identity and natural masculine bone structure.')))
                    : 'Perform localized masculine editorial retouching on this male portrait while keeping his current masculine bone structure intact.';
                var contourPart = contour > 0
                    ? tier(contour,
                        'Add subtle crisp highlights along the straight nose bridge and clean shadow definition under the brow ridge matching the scene light.',
                        'Sculpt crisp, structured masculine facial light-and-shadow planes matching the scene light—prioritizing crisp brow-ridge shadow over the eye sockets, a clean cheekbone-to-masseter plane break, straight nose-bridge highlight, and clear angular jaw-corner definition without soft feminine blending.',
                        'Sculpt high-definition angular masculine 3D facial light planes matching the scene key light—strong structured brow-ridge shadow, crisp cheekbone-to-masseter transition, straight sculpted nose-bridge highlight, and sharp angular jawline-to-neck plane separation without altering overall scene exposure.'
                    )
                    : '';
                var skinPart = skin > 0
                    ? tier(skin,
                        'Reduce harsh oil shine and mild under-eye tiredness while preserving authentic natural masculine skin pores, natural brow hair, and subtle stubble texture.',
                        'Cleanly remove harsh oil glare, obvious blemishes, and under-eye fatigue while preserving authentic fine masculine skin pores, natural skin topography, full natural brow hair flow, and subtle masculine beard-shadow texture—clean and groomed yet unmistakably masculine.',
                        'Render clean, groomed luxury menswear editorial skin—matte, even, blemish-free, and free of harsh oil glare or dark eye bags, while strictly preserving crisp authentic fine masculine skin pores, realistic facial topography, thick natural eyebrow hairs, subtle stubble character, and masculine neck structure.'
                    )
                    : '';
                return joinParts([
                    bonePart,
                    contourPart,
                    skinPart,
                    'Preserve his hairstyle, masculine hairline, facial accessories, head angle, expression, clothing, scene lighting tone, and surrounding background.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-face-eyes',
            name: '眼妆瞳孔提亮',
            nb3Group: '面部',
            shortDesc: '只修眼部区域：清澈瞳孔与眼神光、干净眼线、根根分明假睫毛与卧蚕质感',
            params: [
                { key: 'iris_glow', label: '瞳孔通透与眼神光', defaultValue: 0.80, desc: '去眼白血丝发黄，增强美瞳层次与清澈灵动眼神光' },
                { key: 'lash_makeup', label: '眼线与睫毛精细度', defaultValue: 0.75, desc: '清理结块睫毛膏与花妆眼线，重绘纤细根根分明上下睫毛' }
            ],
            summary: '局部精修单步 · 推荐框选眼部蒙版或全图跑，100% 锁死脸型与鼻唇',
            compile: function (p) {
                var iris = clamp01(p.iris_glow, 0.80);
                var lash = clamp01(p.lash_makeup, 0.75);
                return joinParts([
                    'Perform precision editorial beauty retouching strictly on the subject\'s eyes, irises, eyelashes, eyelids, and eyebrows.',
                    tier(iris,
                        'Clean up eye redness and add a subtle, clear natural catchlight to both irises matching the scene light.',
                        'Make the sclera clean and bright, enhance the iris depth and color clarity with crisp natural catchlights, and give the eyes a luminous, expressive focus.',
                        'Render crystal-clear, jewel-like luminous irises with intricate color depth, crisp catchlights matching the key light, spotless bright whites, and captivating editorial eye sparkle.'
                    ),
                    tier(lash,
                        'Tidy slightly clumped mascara and smooth uneven eyeliner edges cleanly.',
                        'Clean up smudged eye makeup and replace clumpy lashes with crisp, delicate, individually separated upper and lower eyelashes, sharp refined eyeliner, and smooth eyeshadow blending.',
                        'Upgrade the eye makeup to ultra-crisp high-definition beauty campaign perfection—razor-clean delicate eyeliner, whisper-fine individually separated manga/editorial lashes, softly sculpted aegyo-sal shimmer, and neat defined brows.'
                    ),
                    'Keep the exact eye shape, gaze direction, nose, lips, jawline, face shape, hair, costume, and background 100% frozen.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-face-expression',
            name: '微调表情神态',
            nb3Group: '面部',
            shortDesc: '不换人只微调神态（清冷傲娇 / 轻笑 / 威严 / 温柔），保留本人五官识别',
            fields: [
                {
                    name: '目标神态',
                    defaultValue: '清冷淡然、眼神笃定专注、唇角极轻微收紧',
                    options: [
                        { label: '清冷淡然', value: '清冷淡然、眼神笃定专注、唇角极轻微收紧' },
                        { label: '温柔轻笑', value: '眼神柔和明亮、唇角自然微微上扬浅笑' },
                        { label: '傲娇冷艳', value: '微扬眉眼、清傲疏离的冷艳自信神态' },
                        { label: '威严凌厉', value: '目光锐利威严、沉静克制的强大气场' }
                    ]
                }
            ],
            params: [
                { key: 'expr_shift', label: '神态调整幅度', defaultValue: 0.65, desc: '0.3=极微调唇眼放松；0.65=明显贴合角色情绪；0.9=鲜明戏剧神态' }
            ],
            summary: '单步表情救图 · 专治眨眼、嘴角僵硬或神态出戏，严格锁定本人容貌',
            compile: function (p, f) {
                var shift = clamp01(p.expr_shift, 0.65);
                var target = mapExpressionTarget(f['目标神态']);
                var verb = shift >= 0.75
                    ? 'Clearly adjust only the subject\'s facial expression and eye emotion to convey (' + target + ')'
                    : (shift >= 0.42
                        ? 'Naturally adjust only the subject\'s facial expression, eye tension, and subtle lip curvature to convey (' + target + ')'
                        : 'Subtly relax and refine only the subject\'s eye gaze and lip corner tension toward (' + target + ')');
                return joinParts([
                    verb + ', while strictly preserving her/his exact personal identity, bone structure, nose, makeup, and recognizable likeness.',
                    'Update only the micro-muscles around the eyelids, brows, cheeks, and mouth naturally so the emotion looks completely authentic and unposed.',
                    'Keep the exact head angle, hair, neck, body pose, hands, costume, lighting, and background 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 4. 皮肤（6 条 · 只动肤质/纹理/肤色/血管） ==================== */
        makePreset({
            id: 'nb3-skin-cg',
            name: '皮肤CG化',
            nb3Group: '皮肤',
            nb3Verified: true,
            shortDesc: 'v9 融合定稿：FF7冷白饱满调优 + UE5/Octane暗部零颗粒细腻度 + 0px像素级轮廓坐标防偏移 + 独立提亮滑块',
            params: [
                { key: 'cg_skin', label: '1. FF7×UE5 CG瓷肌细腻度', defaultValue: 0.90, range: '← 0.00关闭（原肤不动） | 1.00FF7冷白饱满+暗部零颗粒 →', desc: '← 0.00关闭 | 0.4轻度去粗糙提纯柔滑肌 | 0.7商业零颗粒CG瓷肌 | 0.9+融合 FF7 重制版冷白饱满瓷肌审美与 UE5/Octane 暗部零颗粒丝滑细腻度，彻底清掉毛孔/颗粒/黑膝盖/腋下黑纹/手脚青筋，且严格像素对齐零瘦身 →' },
                { key: 'satin_sheen', label: '2. 液态真丝纵向高光带', defaultValue: 0.85, range: '← 0.00关闭（无额外高光） | 1.00液态真丝纯白高光带 →', desc: '← 0.00关闭 | 0.5柔和通透顺光高光 | 0.8+顺应原图光线方向沿受光大腿、圆润膝盖、小腿、肩臂与锁骨拉出液态真丝玻璃感纯白高光带（零油斑、不改原轮廓） →' },
                { key: 'skin_bright', label: '3. 肤色提亮与冷白度', defaultValue: 0.65, range: '← 0.00锁原暗调不提亮（逆光暗片必选） | 1.00雪白发光瓷肌+1.8档 →', desc: '← 0.00完全关闭：100% 锁死原图暗调/逆光曝光与明暗氛围不爆亮 | 0.65默认：FF7高透冷白去黄气 (+1.2档) | 0.9+漫展满血雪白发光瓷肌 (+1.8档) →' }
            ],
            summary: 'v9 实测 0px 零偏移融合定稿：FF7 重制版冷白饱满质感 × UE5/Octane 暗部绝对零颗粒细腻度 + 严锁身体与五官像素坐标，思考请选「中(推荐)」',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 45 },
            compile: function (p) {
                var cg = clamp01(p.cg_skin, 0.90);
                var sheen = clamp01(p.satin_sheen, 0.85);
                var bright = clamp01(p.skin_bright, 0.65);
                if (cg <= 0 && sheen <= 0 && bright <= 0) return '';
                var brightPart = bright <= 0
                    ? 'Strictly match the original scene exposure, shadow depth, and dark/backlit ambient lighting mood with zero brightening or relighting, keeping clean soft rosy-peach 3D subsurface scattering inside the original luminance range.'
                    : tier(bright,
                        'Cleanly remove yellow/orange warmth and muddy grey mottling with a subtle +0.6 stop cool-ivory clarity matching the real scene lighting mood and soft rosy-peach 3D subsurface scattering.',
                        'Shade all visible exposed skin with zero yellow/orange warmth, clean soft rosy-peach 3D subsurface scattering, and +1.2 stops luminous cool-ivory clarity matching the real scene lighting direction.',
                        'Shade all visible exposed skin into uniform, bright, glowing snow-ivory milky porcelain (+1.8 stops brighter spotless clarity, zero yellow warmth, zero grey mottling or dark knee hollows) with clean soft rosy-peach 3D subsurface scattering.'
                    );
                return joinParts([
                    'Completely repaint and re-shade strictly the interior surface of all visible exposed skin on the subject—face, neck, collarbones, shoulders, arms, hands, midriff, waist, thighs, knees, shins, calves, ankles, and feet—into spotless, plump, luminous fair ivory-porcelain luxury Cosplay CG skin combining Final Fantasy VII Remake commercial CG porcelain aesthetics with UE5/Octane 100% grain-free shader smoothness: replace 100% of raw skin roughness, pores, hair follicles, high-ISO camera grain, surface lines, mottled grey shadows, dark knee hollows, and armpit/waist creases with completely featureless, creamy snow-ivory translucent porcelain-silk CG shaders that stay 100% noise-free and silky-smooth even inside deep shadow areas.',
                    'STRICT PIXEL-LOCKED SILHOUETTE & LANDMARKS: Paint strictly INSIDE the existing skin boundaries of the input image—ZERO body liquify, ZERO arm, thigh, calf, or waist slimming, and ZERO facial contour or landmark shift; keep the original outer skin silhouette edge, limb thickness, jawline, and eye/nose/lip pixel coordinates aligned pixel-for-pixel with the input for seamless layer masking.',
                    tier(cg,
                        'Smooth away visible pores, camera grain, mottled tones, and surface lines inside the skin boundaries into clean grain-free translucent porcelain.',
                        'Render 100% of visible exposed skin completely grain-free and silky-smooth porcelain-silk CG—erasing mottled shadows, dark knee hollows, and armpit/waist creases without altering any outer body or facial contour.',
                        'Ensure 100% of visible exposed skin stays completely grain-free, poreless, and creamy-smooth even inside deep shadow areas with zero raw skin texture or camera noise surviving anywhere inside the skin boundaries.'
                    ) || 'Keep the skin texture clean while applying the selected shading adjustments strictly inside existing skin boundaries.',
                    brightPart,
                    tier(sheen,
                        'Add a clean smooth satin specular highlight gliding naturally along the lit front curves of the exposed skin matching the scene light direction.',
                        'Paint a liquid-silk glass-smooth luminous satin specular highlight ribbon gliding cleanly along the lit front curves of exposed limbs, shoulders, collarbones, and cheeks matching the scene light direction.',
                        'Paint a vivid, liquid-silk glass-smooth luminous pure-white satin specular highlight ribbon gliding cleanly along the lit front curves of the exposed thighs, rounded knees, shins, shoulders, collarbones, and arms matching the scene light direction.'
                    ),
                    'Keep her original body silhouette, limb widths, facial landmarks, eye size, gaze, pose, hair, costume, hanging ribbons, props, shoes, and background pixel-locked.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-skin-neutral-gray',
            name: '中性灰商业磨皮',
            nb3Group: '皮肤',
            shortDesc: '真实摄影风：高低频中性灰祛瑕匀光，严格保留原生细腻毛孔，零 AI 塑料感',
            params: [
                { key: 'blemish_clean', label: '瑕疵与脏影匀化', defaultValue: 0.75, desc: '清理痘印、斑点、红血丝、黑眼圈与不平整脏阴影' },
                { key: 'pore_keep', label: '原生毛孔肌理保留', defaultValue: 0.82, desc: '数值越高越保留中画幅商业摄影原生皮肤肌理，杜绝塑料感' }
            ],
            summary: '写实商业摄影修肤单步 · 与皮肤CG化互补：去脏影祛瑕疵，还原哈苏/索尼实拍质感',
            compile: function (p) {
                var clean = clamp01(p.blemish_clean, 0.75);
                var pore = clamp01(p.pore_keep, 0.82);
                return joinParts([
                    'Perform authentic commercial studio dodge-and-burn (frequency separation) skin retouching strictly on the subject\'s visible skin—completely photographic with zero CGI or plastic look.',
                    tier(clean,
                        'Gently remove obvious blemishes, spots, and mild blotchiness while softening harsh uneven skin shadows.',
                        'Cleanly remove blemishes, pimples, redness, dark under-eye circles, patchy discoloration, and muddy mid-tone unevenness so skin tone transitions smoothly under the real scene light.',
                        'Thoroughly clear every blemish, freckle blotch, redness patch, under-eye shadow, and uneven tonal lump across face and body, achieving immaculate commercial beauty-editorial dodge-and-burn tonal smoothness.'
                    ),
                    tier(pore,
                        'Keep a refined, smooth real-photography skin texture with subtle natural micro-detail.',
                        'Preserve authentic, fine, uniform natural human skin pores and delicate micro-texture across the cheeks, nose, and limbs so the retouch looks like real medium-format studio photography.',
                        'Strictly preserve crisp, authentic high-frequency human skin pores, fine organic grain, and subtle peach fuzz like untouched Hasselblad medium-format commercial beauty photography.'
                    ),
                    'Keep the subject\'s exact identity, facial structure, makeup, expression, hairstyle, pose, costume, background, and global lighting 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-skin-texture-restore',
            name: '皮肤纹理修复',
            nb3Group: '皮肤',
            shortDesc: '去塑料蜡像感：为过度磨皮、高感涂抹或 AI 假滑皮肤重建细腻真实商业毛孔与微皮纹',
            params: [
                { key: 'pore_rebuild', label: '真实毛孔与皮纹重建', defaultValue: 0.80, desc: '修复过度磨皮、降噪涂抹或 AI 出图塑料假滑感，重建干净细腻的商业人像真实毛孔与微细皮纹' },
                { key: 'micro_luster', label: '自然皮脂漫反射微光', defaultValue: 0.70, desc: '恢复真实皮肤高光处的细腻皮脂微光与极细绒毛质感，不显粗糙、不长痘、不显老' }
            ],
            summary: '专治 AI 塑料肌 / 过度磨皮死滑 / 高感涂抹丢纹理 · 干净重建中画幅级真实皮肤微肌理，零改脸、不加瑕疵',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 80 },
            compile: function (p) {
                var pore = clamp01(p.pore_rebuild, 0.80);
                var luster = clamp01(p.micro_luster, 0.70);
                return joinParts([
                    'Completely restore and re-render strictly the surface micro-texture of the subject\'s exposed skin (face, cheeks, nose, forehead, neck, collarbones, shoulders, arms, and legs) from overly smooth, smeared, or plastic-looking skin into authentic, clean, healthy medium-format commercial beauty photography skin.',
                    tier(pore,
                        'Reintroduce subtle, delicate natural human skin grain and fine uniform micro-pores across the cheeks, nose, and limbs while keeping the complexion completely clean and blemish-free.',
                        'Replace smeared, waxy, or airbrushed plastic skin surfaces with crisp, realistic, clean human skin micro-texture—fine uniform healthy pores across the T-zone and cheeks, delicate natural skin topography across the neck and limbs, and whisper-fine peach fuzz along backlit facial edges, without adding blemishes, blotches, or aging lines.',
                        'Completely reconstruct museum-grade Hasselblad 60MP commercial beauty photography skin micro-texture across every visible skin area—authentic, crisp, fine uniform healthy human pores, realistic tactile micro-grain, subtle natural skin folds at lip and eyelid edges, and ultra-fine backlit peach fuzz, while strictly keeping the skin clean, youthful, even-toned, and blemish-free.'
                    ),
                    tier(luster,
                        'Add subtle natural organic skin light scattering so highlights look realistically photographic rather than glossy plastic.',
                        'Restore physically accurate micro-specular skin luster—soft satin sebum catchlights breaking up finely across real micro-pores along the nose bridge, cheekbones, collarbones, and shoulders matching the real scene light.',
                        'Render ultra-authentic optical subsurface scattering and realistic micro-pore specular sparkle along the nose bridge, cheekbones, cupid\'s bow, collarbones, and limbs so the skin is 100% indistinguishable from an untouched full-frame raw studio photograph.'
                    ),
                    'Strictly keep the subject\'s exact facial structure, real identity, makeup colors, expression, hairstyle, pose, costume, background, lighting direction, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-skin-hands-feet',
            name: '手脚去青筋褶皱',
            nb3Group: '皮肤',
            nb3Verified: true,
            shortDesc: '实测 100% 抹平：正向瓷肌重绘手背/脚背/手腕/脚踝血管与褶皱（强烈建议 PS 框选局部跑）',
            params: [
                { key: 'vein_crease', label: '手脚瓷肌饱满平滑度', defaultValue: 0.92, desc: '用 NB3 实测正向瓷肌锚点将脚背、脚踝、手背、手腕与指节重绘为完全平滑饱满的无瑕瓷肌' },
                { key: 'nail_shape', label: '指型修长与透亮美甲', defaultValue: 0.65, desc: '柔和修顺指尖并赋予自然透亮粉光美甲，让手脚亮度与脸腿统一' }
            ],
            summary: '实测重大心得 · 推荐在 PS 用选框框住手部或脚背（占选区 40%+）运行本预设，1 遍即可 100% 抹平血管青筋与褶皱并零接缝叠回',
            compile: function (p) {
                var skin = clamp01(p.vein_crease, 0.92);
                var nail = clamp01(p.nail_shape, 0.65);
                return joinParts([
                    'Re-render strictly the exposed skin of the subject\'s hands, wrists, fingers, ankles, and tops of feet into completely smooth, plump, featureless, airbrushed fair ivory-porcelain beauty skin like a high-end 3D game character render or flawless porcelain doll.',
                    tier(skin,
                        'Gently smooth and plump the skin across the backs of the hands, wrists, ankles, and tops of feet into an even, soft creamy-ivory satin finish with softer joint transitions.',
                        'Paint the entire exposed tops of feet, ankles, wrists, backs of both hands, and fingers as one seamless, gently rounded, bright creamy-ivory airbrushed porcelain surface with soft satin sheen and delicate peachy translucency—smooth, plump, and youthful with zero surface bumps, zero surface lines, and zero dark joint shadows.',
                        'Paint every inch of the exposed tops of feet, ankles, wrists, backs of both hands, palm edges, and all fingers as one seamless, completely smooth, plump, flat-even, airbrushed fair ivory-porcelain surface with luminous satin sheen and delicate rosy-peachy translucency—blending continuously from the shin or forearm with soft delicate ankle and joint transitions, bright clean shading between fingers, and zero surface bumps, zero surface lines, and zero rough shadows or folds.'
                    ),
                    tier(nail,
                        'Give the nails a neat, clean natural translucent gloss.',
                        'Gently refine the fingers to look slender and graceful, upgrading the nails to refined, clean, glossy translucent pink manicured nails.',
                        'Gracefully refine the fingers to look slender, delicate, and poised, upgrading the nails to crystal-glossy salon-manicured translucent pink elegance with crisp catchlights.'
                    ),
                    'Keep the exact hand posture, exact five-finger gesture, shoes, sleeve cuffs, costume fabric, lighting tone, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-skin-tone-unify',
            name: '统一肤色去暗沉',
            nb3Group: '皮肤',
            shortDesc: '只调肤色一致性：消除脸白脖子/四肢黄红差，提亮膝盖、手肘与指节暗沉',
            params: [
                { key: 'tone_unify', label: '全身肤色匀净统一', defaultValue: 0.80, desc: '消除粉底导致的脸身色差、发黄发灰或泛红不均' },
                { key: 'joint_bright', label: '关节与腋下提亮', defaultValue: 0.72, desc: '淡化膝盖、手肘、脚踝、指关节与颈部暗沉发黑' }
            ],
            summary: '纯肤色统一单步 · 专治脸身两截色与关节发黑，不动五官、体型与肤质纹理',
            compile: function (p) {
                var unify = clamp01(p.tone_unify, 0.80);
                var joint = clamp01(p.joint_bright, 0.72);
                return joinParts([
                    'Correct and unify skin tone strictly across all exposed skin of the subject so the face, neck, chest, shoulders, arms, hands, and legs match harmoniously.',
                    tier(unify,
                        'Gently balance minor warm/cool color shifts and redness between the face and body skin.',
                        'Eliminate color mismatch between the foundation-covered face and the neck, arms, and legs—removing muddy yellow casts, blotchy redness, and dull grey shadows for one cohesive fair complexion.',
                        'Unify every inch of exposed skin across face, neck, torso, arms, hands, and legs into one spotless, luminous, harmonious porcelain-fair complexion with pure clean midtones and zero sallow or reddish mismatch.'
                    ),
                    tier(joint,
                        'Lightly brighten minor darkness on the knees, elbows, and neck folds.',
                        'Cleanly brighten dark shadows and dull discoloration on the knees, elbows, underarms, ankles, and knuckles so joint areas blend seamlessly into the surrounding skin.',
                        'Thoroughly brighten and even out every dull or shadowed joint area—knees, elbows, ankles, wrists, knuckles, underarms, and neck creases—into bright, seamless, even complexion matching the rest of the body.'
                    ),
                    'Keep the subject\'s exact facial features, expression, body shape, hairstyle, costume, background, and overall scene lighting 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-skin-wet-oil',
            name: '水珠与皮肤油光',
            nb3Group: '皮肤',
            shortDesc: '只为露肤区域添加高级身体油高光带与晶莹微汗/水珠效果',
            params: [
                { key: 'oil_sheen', label: '高级身体油高光', defaultValue: 0.72, desc: '沿锁骨、肩头、手臂与大腿拉出顺滑丝缎油光高光带' },
                { key: 'water_drops', label: '清透水珠微汗', defaultValue: 0.55, desc: '在锁骨与肩臂点缀符合重力与受光方向的晶莹水珠（0.00则仅油光）' }
            ],
            summary: '氛围肤质特效单步 · 泳装/战损/雨景/棚拍油光专用，不改动五官与体态',
            compile: function (p) {
                var oil = clamp01(p.oil_sheen, 0.72);
                var drops = clamp01(p.water_drops, 0.55);
                return joinParts([
                    'Re-shade strictly the subject\'s exposed skin (collarbones, shoulders, chest, arms, abdomen, and legs) with a realistic hydrated glossy finish matching the existing key light direction.',
                    tier(oil,
                        'Add a subtle healthy satin body-oil sheen along the highlights of the collarbones, shoulders, and limbs.',
                        'Apply a sleek, luminous studio body-oil sheen across the exposed skin, creating crisp elongated specular highlight ribbons along the collarbones, shoulders, arms, and legs.',
                        'Apply a striking high-gloss editorial body-oil finish across all exposed skin with bright liquid-like specular highlights wrapping cleanly around the collarbones, shoulders, curves, and limbs.'
                    ),
                    tier(drops,
                        'Add a few tiny, delicate glistening perspiration droplets catching the light on the collarbones and shoulders.',
                        'Add realistic, crystal-clear water droplets and subtle damp glistening trails clinging naturally to the skin on the neck, collarbones, shoulders, and arms with accurate micro-highlights.',
                        'Render a vivid freshly wet skin finish covered in varied crystal-clear water beads, delicate downward-running water trails, and damp specular sheen obeying gravity and scene light.'
                    ),
                    'Keep the subject\'s exact face, identity, expression, body proportions, pose, hairstyle, costume, background, and overall lighting 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 5. 体态（4 条 · 纯身形比例液化，不改材质） ==================== */
        makePreset({
            id: 'nb3-body-anime-ratio',
            name: '二次元小脸长腿',
            nb3Group: '体态',
            nb3Verified: true,
            shortDesc: '纯身形液化：瘦大腿、压平小腿肚、修圆膝盖与纤细脚踝（脸型滑块可单独左拉0.00零换脸）',
            params: [
                { key: 'face_small', label: '精致小V脸液化', defaultValue: 0.40, range: '← 0.00关闭（锁原脸绝不换头） | 1.00精致小V脸 →', desc: '← 0.00完全关闭严锁原脸（最稳零换头） | 0.4轻收下颌边缘 | 0.8+明显小V脸液化 →' },
                { key: 'body_long_slim', label: '纤腰与修长美腿', defaultValue: 0.88, range: '← 0.00关闭（身材不动） | 1.00瘦大腿平小腿肚长腿 →', desc: '← 0.00关闭 | 0.5轻收腰腿 | 0.85+明显瘦大腿、压平凸出小腿肚成流畅直线、修圆膝盖并拉细脚踝，背景零畸变 →' }
            ],
            summary: '实测优化 · 纯比例液化单步：把小脸滑块左拉 0.00 可只液化身材双腿绝不换脸，背景直线零畸变',
            compile: function (p) {
                var face = clamp01(p.face_small, 0.40);
                var body = clamp01(p.body_long_slim, 0.88);
                if (face <= 0 && body <= 0) return '';
                return joinParts([
                    'Perform high-end professional Chinese Cosplay editorial proportion liquify strictly on the subject\'s targeted contours while preserving her exact recognizable personal identity, exact pose, and completely straight undistorted background.',
                    face > 0
                        ? tier(face,
                            'Gently slim only the outer lower cheek and jawline edge slightly while keeping her exact eyes, nose, lips, and identity 100% unchanged.',
                            'Clearly refine and slim her outer cheek and jawline into a smaller, delicate V-line contour while strictly keeping her exact real eyes, nose, lips, makeup, and recognizable personal likeness.',
                            'Decisively sculpt her lower face outline into a petite, sleek anime-proportioned V-line jaw while unmistakably keeping her real eyes, nose, lips, and personal identity.'
                        )
                        : 'Strictly freeze her exact face shape, eyes, nose, lips, and expression 100% untouched.',
                    body > 0
                        ? tier(body,
                            'Subtly slim the waist, upper arms, thighs, and calves for sleeker balanced proportions.',
                            'Clearly slim and elongate her body proportions—narrowing the waist and arms cleanly, visibly slimming her thighs, flattening protruding calf muscle bulges smoothly, rounding knees gently, and slimming her calves and ankles.',
                            'Decisively sculpt her physique into ultra-slender, graceful anime-idealized editorial proportions—a narrow slender waist, delicate slim arms, visibly slimmer thighs, completely flattened smooth straight calf contours with no bulky calf muscle protrusion, softly rounded petite knees, and noticeably slimmer elongated calves and ankles.'
                        )
                        : 'Strictly keep her torso, waist, arms, and leg proportions 100% untouched.',
                    'Keep her hairstyle, skin finish, costume design, exact pose, hands, shoes, straight background geometry, original color saturation, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-body-neck-shoulder',
            name: '拉天鹅颈/直角肩',
            nb3Group: '体态',
            shortDesc: '解决耸肩“没脖子”：自然微抬下巴、下沉斜方肌拉出优雅修长天鹅颈与精致锁骨',
            params: [
                { key: 'neck_elongate', label: '拉出修长天鹅颈', defaultValue: 0.82, desc: '自然放松耸肩、微抬头部姿态以露出优雅修长脖颈（专治低角度没脖子）' },
                { key: 'clavicle_sculpt', label: '直角肩与锁骨线条', defaultValue: 0.70, desc: '收薄厚斜方肌形成利落直角肩，自然凸显锁骨立体光影' }
            ],
            summary: '纯肩颈单步 · 专治仰拍/缩肩导致的脖子消失与斜方肌厚重，绝不改变五官相貌',
            compile: function (p) {
                var neck = clamp01(p.neck_elongate, 0.82);
                var clav = clamp01(p.clavicle_sculpt, 0.70);
                return joinParts([
                    'Perform anatomically natural commercial portrait retouching strictly on the subject\'s neck length, shoulder posture, trapezius slope, and collarbones—strictly preserving her exact unaltered face and personal identity.',
                    tier(neck,
                        'Slightly relax tense raised shoulders to reveal a cleaner, slightly longer neck above the collar.',
                        'Naturally lower and open her hunched shoulders and subtly lift her head posture slightly to unveil a clearly visible, slender, graceful neck cleanly above the collar and neckline, seamlessly reconstructing background edges.',
                        'Decisively drop and relax hunched shoulders while elevating her head posture slightly with poised confidence to reveal an unmistakably visible, slender, elongated swan neck cleanly above her collar, seamlessly reconstructing hair and background behind the adjusted contour.'
                    ),
                    tier(clav,
                        'Gently soften minor trapezius bulk and subtly define natural collarbone highlights.',
                        'Slim tense trapezius muscles into a sleek poised right-angle shoulder line and refine delicate natural collarbone highlights and soft hollows matching the scene light.',
                        'Sculpt a crisp, sleek ballet-style flat shoulder line and elegant clearly defined delicate collarbones with smooth upper-chest highlights strictly matching the existing key light.'
                    ),
                    'Strictly keep the subject\'s exact real facial features, eyes, nose, lips, expression, hairstyle, costume design, arms, background, and lighting 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-body-waist-arm',
            name: '瘦腰瘦臂去副乳',
            nb3Group: '体态',
            shortDesc: '只收腰腹、清理腋下副乳勒肉与纤细大臂线条，严格保护背景直线不畸变',
            params: [
                { key: 'waist_slim', label: '腰腹曲线收紧', defaultValue: 0.70, desc: '自然收细腰线与小腹赘肉，背景直线零弯曲' },
                { key: 'arm_armpit', label: '手臂纤细与去副乳', defaultValue: 0.78, desc: '清理礼服/吊带勒出的副乳挤肉，修细修顺手臂线条' }
            ],
            summary: '纯上身体态单步 · 专攻紧身 Cos 服勒肉、副乳与粗手臂，不动脸部与服装款式',
            compile: function (p) {
                var waist = clamp01(p.waist_slim, 0.70);
                var arm = clamp01(p.arm_armpit, 0.78);
                return joinParts([
                    'Perform natural, anatomically believable commercial portrait body retouching strictly on the subject\'s waist, torso, upper arms, and underarm areas.',
                    tier(waist,
                        'Gently refine the waistline and smooth minor waist fullness beneath the outfit.',
                        'Cleanly slim and define the waistline and lower torso for a graceful, poised silhouette, naturally adapting garment edges while keeping every background line completely straight and undistorted.',
                        'Sculpt a distinctly slender, toned hourglass waistline and flat sleek midriff beneath the costume with natural tailoring drape and zero background warping.'
                    ),
                    tier(arm,
                        'Softly smooth minor underarm skin creases and gently slim the upper arms.',
                        'Cleanly remove pinched underarm skin folds along the dress straps or sleeveless edges, and gracefully slim and tone both arms for sleek smooth feminine contours.',
                        'Completely smooth away all pinched underarm bulges and harsh armpit creases along the garment edge, sculpting noticeably slender, gracefully toned arms with natural lighting and skin texture.'
                    ),
                    'Keep the subject\'s exact face, identity, expression, hairstyle, hands, pose, costume design, straight background geometry, and lighting 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-body-legs',
            name: '修顺腿型去淤青',
            nb3Group: '体态',
            shortDesc: '只修大小腿线条与腿部瑕疵：拉直修顺外扩腿型、弱化小腿肌、清蚊虫包与淤青',
            params: [
                { key: 'leg_shape', label: '腿型修长顺直', defaultValue: 0.72, desc: '柔和拉直大小腿外扩线条、弱化明显小腿肌块，背景直线零变形' },
                { key: 'leg_clean', label: '腿部淤青红点清理', defaultValue: 0.80, desc: '清理腿上蚊虫包、红印、淤青与不平阴影，保留自然光影过渡' }
            ],
            summary: '纯腿部精修单步 · 半身/全身腿型拉直顺滑 + 清理腿部红点淤青，不动上半身与鞋型',
            compile: function (p) {
                var shape = clamp01(p.leg_shape, 0.72);
                var clean = clamp01(p.leg_clean, 0.80);
                return joinParts([
                    'Perform high-end editorial retouching strictly on the subject\'s legs (thighs, knees, calves, and ankles).',
                    tier(shape,
                        'Gently smooth minor outer-thigh or calf unevenness while preserving natural leg anatomy.',
                        'Gracefully slim and straighten the thigh and calf contours, softening prominent calf muscle bulges for sleek, balanced, slender leg lines with zero background distortion.',
                        'Sculpt distinctly slender, straight, elongated editorial-model legs by refining outer-thigh fullness and calf muscle prominence cleanly while keeping all shoes, furniture, and background lines completely straight.'
                    ),
                    tier(clean,
                        'Clean up visible bruises, red spots, and minor uneven shadows on the legs.',
                        'Thoroughly remove all red marks, mosquito bites, bruises, scratches, and blotchy shadows across the legs, evening out smooth continuous highlight gradients along the shins and thighs.',
                        'Render flawless, silky-even commercial leg skin—clearing every red dot, mark, bump, bruise, dark knee shadow, and blotch with smooth luminous highlights matching the scene light.'
                    ),
                    'Keep the subject\'s upper body, face, hands, pose, shoes, costume, background, and overall scene exposure 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 6. 服装（6 条 · 严格解耦褶皱/质感/动态/穿帮/丝袜） ==================== */
        makePreset({
            id: 'nb3-cloth-smooth-fit',
            name: '服装去杂乱褶皱',
            nb3Group: '服装',
            nb3Verified: true,
            shortDesc: '实测高弹力学配方：躯干无痕高弹贴身显曼妙曲线，袖管手部布料自然松弛顺滑',
            fields: [
                {
                    name: '服装面料倾向',
                    defaultValue: '高弹力哑光丝滑针织连体衣',
                    options: [
                        { label: '高弹哑光针织', value: '高弹力哑光丝滑针织连体衣' },
                        { label: '高弹哑光缎面', value: '高弹贴身哑光缎面礼服' },
                        { label: '高弹丝绒', value: '高弹力柔软丝绒紧身面料' },
                        { label: '高弹哑光软皮', value: '高弹力服帖哑光软皮面料' }
                    ]
                }
            ],
            params: [
                { key: 'torso_fit', label: '躯干高弹贴身去乱褶', defaultValue: 0.90, desc: '用高弹无痕针织/氨纶力学消除胸腰廉价死褶，紧贴曲线呈现顺滑哑光过渡' },
                { key: 'sleeve_relax', label: '袖管手部自然松弛', defaultValue: 0.82, desc: '让双臂与袖口呈现松弛舒适重垂感，告别紧绷挤褶（0.00则不改袖管）' }
            ],
            summary: '实测 100% 局部验收 · 专修衣服杂乱褶皱与松紧比例，绝不改动人物五官、手脚与裙摆走向',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 55 },
            compile: function (p, f) {
                var torso = clamp01(p.torso_fit, 0.90);
                var sleeve = clamp01(p.sleeve_relax, 0.82);
                var fabRaw = cleanField(f['服装面料倾向'], 'high-elasticity luxury matte stretch couture bodysuit fabric');
                var fabDesc = /丝绒|velvet/i.test(fabRaw)
                    ? 'sleek, seamless, high-elasticity luxury stretch silk-velvet couture fabric'
                    : (/哑光缎面|缎面|satin/i.test(fabRaw)
                        ? 'sleek, seamless, high-elasticity luxury stretch matte-satin couture fabric'
                        : (/皮|革|leather|latex/i.test(fabRaw)
                            ? 'sleek, supple, form-fitting high-elasticity matte stretch leather couture fabric'
                            : (/针织|高弹|连体|紧身|氨纶|莫代尔|stretch|jersey|bodysuit/i.test(fabRaw)
                                ? 'sleek, seamless, high-elasticity luxury matte stretch couture bodysuit / silk-spandex jersey fabric'
                                : 'sleek, seamless, high-elasticity luxury stretch couture fabric (' + fabRaw + ')')));
                return joinParts([
                    'Completely repaint strictly the garment fabric on the subject into ' + fabDesc + ' in the style of a top-tier Chinese Cosplay editorial, creating a clean contrast between a smooth figure-hugging torso and softly relaxed sleeves.',
                    tier(torso,
                        'Smooth out distracting fabric unevenness across the chest, ribcage, and waist so the bodice sits cleanly and gracefully along her curves with soft continuous tonal shading.',
                        'Render the entire bodice (chest, bust, underbust, ribcage, midriff, and waist) as smooth, seamless, elastic second-skin stretch fabric with clean flat-even velvety-matte tonal gradients that mold smoothly over her bust and slender curved waist.',
                        'Make the entire bodice (chest, bust, underbust, ribcage, stomach, and waist) completely smooth, featureless, second-skin elastic stretch fabric with minimal distracting seam lines and completely flat-even velvety-matte tonal gradients that cling seamlessly to her bust and ultra-slender curved waist, accentuating her graceful feminine hourglass figure.'
                    ),
                    tier(sleeve,
                        'Soften the sleeves around the arms, elbows, and cuffs so the fabric drapes more smoothly and comfortably.',
                        'Make both sleeves comfortably relaxed, gently roomy, and supple—smooth heavy-drape stretch fabric falling softly and fluidly over her upper arms, elbows, and wrists with effortless relaxed smoothness.',
                        'Make both sleeves comfortably relaxed, gently roomy, and supple—smooth heavy-drape matte stretch fabric gliding softly and fluidly over her upper arms, bent elbows, and wrists with effortless relaxed drape and broad gentle softness.'
                    ),
                    'Keep the exact costume color, design, collar structure, skirt shape, face, hair, skin, hands, feet, shoes, pose, background, and exact framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-cloth-couture',
            name: '服装高定挺括',
            nb3Group: '服装',
            nb3Verified: true,
            shortDesc: '纯升级面料与版型：软塌 Cos 服/廉价爆折漆皮换哑光缎面、模压哑光皮或丝绒挺括剪裁（不吹动）',
            fields: [
                {
                    name: '目标高定面料',
                    defaultValue: '高定哑光缎面',
                    options: [
                        { label: '高定哑光缎面', value: '高定哑光缎面' },
                        { label: '哑光软皮(破PVC)', value: '模压哑光软皮破PVC乱折' },
                        { label: '深黑高定丝绒', value: '深黑高定丝绒' },
                        { label: '厚重挺括毛呢', value: '厚重挺括高定毛呢' }
                    ]
                }
            ],
            params: [
                { key: 'fabric_upgrade', label: '高定面料与挺括版型', defaultValue: 0.85, desc: '清净灰尘毛球、破除廉价塑料漆皮碎反光与软塌领口，换模压挺括高定面料与平滑柔光渐变' },
                { key: 'trim_detail', label: '刺绣金边与金属锐化', defaultValue: 0.72, desc: '将廉价印花边、塑料扣、扁平徽章与蕾丝升级为立体 3D 刺绣、挺括雪白褶边与真实金属件' }
            ],
            summary: '双角色实测通过 · 已与吹裙摆彻底拆分！支持普通布料高定挺括与「模压哑光软皮」破廉价 PVC 碎反光锁',
            compile: function (p, f) {
                var fab = clamp01(p.fabric_upgrade, 0.85);
                var trim = clamp01(p.trim_detail, 0.72);
                var raw = cleanFieldCore(f['目标高定面料'], 'tailored luxury matte-satin couture fabric');
                var matDesc = /皮|革|漆皮|pvc|vinyl|leather/i.test(raw)
                    ? 'taut, smooth, molded matte-satin luxury leather couture with broad continuous soft light gradients (completely replacing shiny fractured plastic surfaces) like an ironed sculpted bodice'
                    : (/丝绒|velvet/i.test(raw)
                        ? 'rich deep couture silk-velvet with soft plush luster'
                        : (/毛呢|羊毛|wool|tweed/i.test(raw)
                            ? 'structured heavyweight tailored couture wool fabric with crisp sculpted drape and clean matte weave'
                            : (/哑光|缎面|matte|satin/i.test(raw)
                                ? 'rich tailored couture matte-satin luxury fabric with crisp structure and broad continuous soft satin sheen'
                                : 'high-budget tailored couture film-wardrobe fabric (' + raw + ')')));
                return joinParts([
                    'Upgrade strictly the textile cleanliness, collar structure, and tailoring polish of the subject\'s existing costume into ' + matDesc + ', strictly preserving the exact original costume design, silhouette, cut, accessories, color palette, hem positions, and body pose—NEVER redesign the outfit and NEVER add extra skirts, ruffles, bows, ribbons, or accessories.',
                    tier(fab,
                        'Remove surface dust lint and fuzz, neatening the collar, seams, and surface reflections into cleaner tailored couture material.',
                        'Replace thin, dusty, cheap synthetic cloth or shiny crinkled cosplay vinyl with weighty sculpted couture tailoring—spotless smooth molded surfaces with broad continuous soft light gradients, crisp symmetrical structured collars, and clean seams.',
                        'Completely transform cheap synthetic cosplay cloth or shiny fractured plastic surfaces into breathtaking haute-couture tailoring—taut, smooth, molded surfaces wrapping like an ironed sculpted bodice with broad continuous soft satin gradients, spotless rich weave, razor-crisp symmetrical structured collars, and pristine seams without moving or blowing the hems.'
                    ),
                    tier(trim,
                        'Sharpen buttons, trims, and piping slightly for cleaner finish.',
                        'Upgrade flat printed trims, badges, lace, and plastic buttons into crisp dimensional 3D gold piping, sculpted enamel clasps, spotless ironed snow-white pleated lace, and realistic brushed metallic hardware catching the scene light.',
                        'Elevate every trim, braid, rivet, eyelet, buckle, enamel emblem, and lace cuff into exquisite haute-couture 3D metallic embroidery, spotless ironed snow-white pleated ruffles, and gleaming real machined metal hardware matching the lighting.'
                    ),
                    'Keep the subject\'s exact face, hair, skin, hands, body pose, hem silhouette, shoes, background, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-cloth-blow-hem',
            name: '吹裙摆与飘带',
            nb3Group: '服装',
            nb3Verified: true,
            shortDesc: 'NB3 实测定稿：先擦除旧垂落裙片再搬运原片数（绝不重复添衣片）+ Marvelous Designer 流体大褶',
            fields: [
                {
                    name: '飘动方向',
                    defaultValue: '从左向右吹',
                    options: ['从左向右吹', '从右向左吹', '向两侧失重翻飞', '从下向上吹']
                }
            ],
            params: [
                { key: 'flow_power', label: '原布片位移翻飞力度', defaultValue: 0.85, range: '← 0.00关闭（布料不动） | 1.00擦旧垂落+强风大片翻飞 →', desc: '← 0.00关闭 | 0.4轻扬微摆 | 0.8+先彻底擦除原垂落在腿间/身后的布片并无痕还原地板与双腿，严格只把原有布片与飘带顺风扬起，绝不重复新增布片 →' },
                { key: 'couture_drape', label: '高定流体大褶质感', defaultValue: 0.82, range: '← 0.00关闭（保原褶皱质感） | 1.00Marvelous Designer流体大褶 →', desc: '← 0.00关闭 | 0.5整理杂乱碎褶 | 0.8+把吹起的裙摆披风重绘为雕塑感流体大波浪褶皱与顺滑高光，彻底去除廉价皱巴巴碎折 →' }
            ],
            summary: 'NB3 实测 10/10 · 严格「位移而非新增」（自动擦掉旧垂落裙尾还原双腿与地面）+ 保留原花纹与锚点，建议思考选「中(推荐)」',
            compile: function (p, f) {
                var flow = clamp01(p.flow_power, 0.85);
                var drape = clamp01(p.couture_drape, 0.82);
                if (flow <= 0 && drape <= 0) return '';
                var rawDir = cleanFieldCore(f['飘动方向'], '从左向右吹');
                var isZeroG = /左右|两侧|失重|悬空|zero-gravity/i.test(rawDir);
                var windFromTo = isZeroG ? 'outward to both sides in zero-gravity momentum' : mapWindDirection(rawDir).fromTo;
                var sweepTo = isZeroG ? 'outward to both sides in wide zero-gravity S-curve billows' : mapWindDirection(rawDir).sweepTo;
                var windStrength = flow >= 0.72 ? 'a strong, cinematic wind' : (flow >= 0.40 ? 'a graceful, moderate breeze' : 'a soft, gentle breeze');
                var movePart = flow > 0
                    ? joinParts([
                        'Apply ' + windStrength + ' blowing strictly ' + windFromTo + ' ONLY to the loose flowing cloth parts of the subject\'s existing costume (loose hanging skirt tails, dress panels, cape tails, wide sleeves, and hanging ribbons/sashes)—DISPLACEMENT ONLY, NEVER ADDING NEW CLOTH OR EXTRA RIBBONS.',
                        tier(flow,
                            'Gently lift and ripple the loose lower skirt hems, cape edges, and hanging ribbons ' + sweepTo + ' while cleanly revealing the floor and background behind shifted edges—keeping every existing ribbon attached to its anchor point.',
                            'First, ERASE the limp hanging skirt tails, loose dress panels, and hanging ribbons from their old downward resting positions behind and between the legs—seamlessly reconstructing the clean uninterrupted floor, background, and legs underneath. Then lift and relocate ONLY THOSE EXISTING GARMENT PIECES AND RIBBONS (same panel count, length, color, and original patterns, keeping every ribbon still attached to its anchor point—zero duplicate panels) billowing gracefully ' + sweepTo + '.',
                            'First, COMPLETELY ERASE the limp hanging skirt tails, loose dress panels, and hanging ribbons from their old downward resting positions behind and between the legs—seamlessly reconstructing the clean uninterrupted floor, background, and unobstructed legs previously covered by the hanging cloth. Then lift, billow, and relocate ONLY THOSE EXISTING GARMENT PIECES AND RIBBONS (same panel count, length, color, and original patterns, keeping every ribbon/tassel still attached to its anchor point on the garment or prop as it streams cleanly—zero duplicate panels, zero newly invented ribbons) sweeping dramatically ' + sweepTo + ' in wide, buoyant aerodynamic S-curve billows.'
                        )
                    ])
                    : 'Keep the garment panel positions steady while polishing only the cloth fold smoothness.';
                var drapePart = drape > 0
                    ? tier(drape,
                        'Keep the lifted fabric folds smooth, clean, and crisp along the hemlines.',
                        'Render all lifted and flowing fabric with clean Marvelous Designer couture cloth folds—broad sculpted aerodynamic waves, smooth fluid surfaces catching directional specular sheen, and crisp hems.',
                        'Render all lifted and flowing fabric with crisp Marvelous Designer & AAA 3D CGI luxury couture cloth simulation—broad sculptural aerodynamic folds, smooth fluid fabric surfaces catching directional specular sheen, and crisp clean hems with zero messy crinkled wrinkles.'
                    )
                    : 'Maintain the natural cloth weave and lighting.';
                return joinParts([
                    movePart,
                    drapePart,
                    'Keep the subject\'s face, hair, head angle, rigid body pose, arms, hands, fitted bodice/shorts, legs, shoes, props, lighting, and background intact.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-cloth-fix-flaw',
            name: '去肩带/打底穿帮',
            nb3Group: '服装',
            shortDesc: '只消除服装穿帮：擦掉透明肩带、安全裤露边、多余别针、线头与衣角起球',
            params: [
                { key: 'flaw_clean', label: '穿帮物无痕清除', defaultValue: 0.90, desc: '彻底擦除透明硅胶肩带、露出内衣边、安全裤露边、别针与明显线头' }
            ],
            summary: '漫展高频刚需单步 · 专清透明肩带/安全裤/别针线头穿帮，100% 不改人物与设计',
            compile: function (p) {
                var flaw = clamp01(p.flaw_clean, 0.90);
                return joinParts([
                    'Perform surgical wardrobe-malfunction cleanup strictly on minor costume flaws and stray visible undergarments in this cosplay photograph.',
                    tier(flaw,
                        'Remove obvious stray threads, lint pills, and clear plastic bra straps on the shoulders.',
                        'Completely erase all visible clear plastic shoulder straps, peeking bra edges, visible safety-short hems, safety pins, stray loose threads, and fabric lint pills, seamlessly restoring smooth natural skin or matching clean garment fabric underneath.',
                        'Meticulously erase every wardrobe flaw—clear silicone straps, peeking undergarments or safety-short borders, safety pins, clips, gaping inner linings, stray threads, and surface fuzz—reconstructing flawless continuous skin and crisp garment edges beneath.'
                    ),
                    'Keep the subject\'s exact face, identity, hair, body shape, pose, costume design, background, and lighting 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-cloth-black-stockings',
            name: 'CG透肉黑丝',
            nb3Group: '服装',
            nb3Verified: true,
            shortDesc: '实测通过 · 把死黑/起球黑丝升级为 15~20D 透肉渐变 + 纵轴镜面反光带立体 CG 黑丝',
            params: [
                { key: 'sheer_grad', label: '透肉与边缘深黑渐变', defaultValue: 0.75, desc: '大腿与小腿正面透出暖白肤色微光，两侧边缘自然过渡为深邃纯黑' },
                { key: 'specular_band', label: '纵轴丝缎高光带', defaultValue: 0.80, desc: '沿腿部纵轴呈现丝滑各向异性镜面反光带，立体显腿细' }
            ],
            summary: '实测通过 · 只重绘腿部黑丝材质与透肉光影，绝不改腿型、鞋子与背景',
            compile: function (p) {
                var sheer = clamp01(p.sheer_grad, 0.75);
                var spec = clamp01(p.specular_band, 0.80);
                return joinParts([
                    'Completely re-render strictly the black stockings/tights on the subject\'s legs into ultra-refined, high-end aesthetic sheer black nylon hosiery, removing all snags, dust lint, dull flat charcoal patches, and uneven bunching.',
                    tier(sheer,
                        'Render a smooth 30-40 denier semi-opaque luxury black nylon finish with subtle warm skin undertone peeking through the front highlights and rich deep black edges.',
                        'Render a classic 15-20 denier sheer luxury black nylon transparency gradient—soft warm fair skin glowing subtly through the stretched front thigh and shin curves, transitioning smoothly into deep velvety jet-black density along the outer contours and shadow sides.',
                        'Render a breathtakingly refined 15-denier high-contrast sheer black CG hosiery gradient—luminous fair skin translucency across the stretched front thigh and calf planes contrasting crisply against rich deep jet-black outer contours and sculpted knee depth.'
                    ),
                    tier(spec,
                        'Add a delicate soft satin highlight running smoothly along the front curve of the legs.',
                        'Add sleek, elongated anisotropic satin specular highlight ribbons gliding continuously down the front of the thighs and calves matching the scene key light.',
                        'Add crisp, glossy studio anisotropic silk-nylon specular highlight bands sculpting strong 3D leg curvature and premium hosiery micro-weave luster.'
                    ),
                    'Keep the exact leg shape, pose, upper thigh skin above the stocking top, shoes, costume, face, hair, and background 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-cloth-other-stockings',
            name: '白丝/肉丝/渔网袜',
            nb3Group: '服装',
            shortDesc: '只修白丝、裸感肉丝或渔网袜的编织均匀度、透肤渐变与纵轴柔光',
            fields: [
                {
                    name: '丝袜款式',
                    defaultValue: '半透明奶白色20D丝袜',
                    options: [
                        { label: '奶白20D白丝', value: '半透明奶白色20D丝袜' },
                        { label: '裸感超薄肉丝', value: '裸感超薄15D自然肤色肉丝' },
                        { label: '精致黑色渔网袜', value: '精致均匀黑色渔网袜' }
                    ]
                }
            ],
            params: [
                { key: 'weave_polish', label: '编织细腻与丝缎光泽', defaultValue: 0.80, desc: '去除发灰起球与褶皱堆叠，呈现均匀透肤微纹理与高级柔光' }
            ],
            summary: '只改腿部丝袜材质 · 填空可改：半透明奶白色20D丝袜 / 裸感超薄肉丝 / 精致黑色渔网袜',
            compile: function (p, f) {
                var polish = clamp01(p.weave_polish, 0.80);
                var styleDesc = mapStockingType(f['丝袜款式']);
                return joinParts([
                    'Re-render strictly the hosiery/stockings on the subject\'s legs as ' + styleDesc + '.',
                    tier(polish,
                        'Clean up minor snags, grey shadows, and ankle creases for a neat smooth fit.',
                        'Eliminate all ankle bunching, knee wrinkles, pilling, and grey muddy patches so the hosiery wraps smoothly like a second skin with even textile translucency and clean studio highlights.',
                        'Upgrade the hosiery to flawless luxury commercial campaign perfection—completely even ultra-fine weave, spotless luminous translucency, smooth crease-free ankle and knee fit, and sleek anisotropic satin highlight ribbons.'
                    ),
                    'Keep the subject\'s exact leg contours, pose, shoes, costume, face, hair, and background 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 7. 画质（3 条 · 材质高清放大 + 慢快门运动模糊去虚 + 去AI噪点与颗粒） ==================== */
        makePreset({
            id: 'nb3-qual-upscale-texture',
            name: '高清材质放大',
            nb3Group: '画质',
            nb3Verified: true,
            shortDesc: '实测通过 · 远景裁切/糊图超清放大：重建织物经纬、金属镜架、发丝与真实肌肤毛孔，零塑料感',
            params: [
                { key: 'detail_rebuild', label: '真实材质微纹理重建', defaultValue: 0.85, desc: '重建高像素面料经纬线、针脚刺绣、皮革纹理、金属拉丝、清晰发丝与细腻自然皮肤肌理' },
                { key: 'optics_clean', label: '去锯齿彩噪与中画幅锐度', defaultValue: 0.78, desc: '清理裁切/压缩产生的模糊色块、高感彩噪与边缘锯齿，还原真实中画幅通透解析力' }
            ],
            summary: '高清放大与材质解析力重建单步 · 专救远景二次裁切或压缩发糊图，严格锁死原脸、姿态与色调',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 80 },
            compile: function (p) {
                var detail = clamp01(p.detail_rebuild, 0.85);
                var clean = clamp01(p.optics_clean, 0.78);
                return joinParts([
                    'Re-render and optically upscale the fine surface detail across this photograph to pristine full-frame 60MP commercial studio resolution—strictly preserving genuine real-world camera photography optics with zero plastic airbrushing, zero artificial HDR halos, and zero invented extra objects.',
                    tier(detail,
                        'Gently sharpen and clarify soft fabric weave, embroidery stitches, hair strands, and fine facial micro-detail while staying completely faithful to the original texture.',
                        'Reconstruct razor-crisp, authentic high-frequency material detail across the entire subject: clearly resolved woven fabric threads, fine tailoring seams and embroidery, genuine grained leather and brushed metallic reflections, individually defined fine hair strands and eyelashes, and authentic subtle natural skin micro-texture.',
                        'Reconstruct extraordinary Hasselblad medium-format commercial photography micro-detail across every real material in focus—tactile woven textile fibers, crisp needlework and lace mesh, rich leather grain, precise metallic luster, razor-clean individual hair strands and lashes, and refined authentic human skin texture matching the real scene lighting.'
                    ),
                    tier(clean,
                        'Clean up mild compression softness and faint color noise while keeping subtle organic photographic grain.',
                        'Completely eliminate low-resolution softness, JPEG compression blocks, pixelated jagged borders, and high-ISO chroma noise, restoring crisp clean optical clarity and natural smooth tonal transitions.',
                        'Thoroughly remove all digital scaling mush, compression artifacts, color-noise speckling, and muddy blurred edges, delivering ultra-clean optical focus clarity across the subject while keeping natural lens depth-of-field softness in the background.'
                    ),
                    'Strictly keep the subject\'s exact real facial likeness, identity, expression, pose, hairstyle, costume design, colors, natural background bokeh, lighting, and exact original framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-qual-deblur-motion',
            name: '运动模糊去虚',
            nb3Group: '画质',
            nb3Verified: true,
            shortDesc: '实测 10/10 · 慢快门救图：消除移动拖影与轻微跑焦，零AI味还原高速快门定格清晰度',
            params: [
                { key: 'motion_deblur', label: '慢快门拖影与重影消除', defaultValue: 0.88, desc: '彻底消除人物移动、甩发、摆裙或慢快门机震引起的方向性拖尾、双影与糊边' },
                { key: 'edge_focus', label: '主体合焦与细节重建', defaultValue: 0.82, desc: '拉回拖虚的眼眸、眼镜、发丝、唇线与衣缘清晰焦平面，自然保留背景原有光学虚化' }
            ],
            summary: '实测 100% 局部一次过 · 慢快门运动糊图与轻微跑焦救星，还原真实相机 1/2000s 光学合焦且零改容貌、零破坏背景虚化',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 75 },
            compile: function (p) {
                var deblur = clamp01(p.motion_deblur, 0.88);
                var focus = clamp01(p.edge_focus, 0.82);
                return joinParts([
                    'Restore and re-render this photograph as if the exact same candid moment had been captured cleanly with a fast 1/2000s freeze-action shutter speed and tack-sharp autofocus locked squarely onto the subject—strictly preserving authentic full-frame DSLR camera realism.',
                    tier(deblur,
                        'Cleanly reduce mild directional camera-shake softness and slight motion smear along the subject\'s face and garment edges.',
                        'Completely eliminate slow-shutter directional motion blur, movement streaking, camera-shake ghosting, and doubled blurred edges across the moving subject—snapping her face, eyes, hair, hands, and moving costume into crisp, clean freeze-motion clarity.',
                        'Completely obliterate heavy slow-shutter motion smear, subject-movement drag trails, camera-shake ghosting, and smeared double contours across the entire moving subject—resolving the exact frozen instant in crystal-sharp, crisp high-shutter-speed photographic clarity.'
                    ),
                    tier(focus,
                        'Bring the subject\'s eyes, facial features, and garment seams cleanly into natural photographic focus while keeping the background naturally blurred.',
                        'Reconstruct crisp, accurately focused detail on the subject\'s eyes, irises, eyelashes, lips, facial contours, fine hair strands, fingers, and costume textures at true optical focal-plane sharpness, while strictly preserving the genuine shallow-depth-of-field bokeh of the background.',
                        'Restore tack-sharp full-frame prime-lens optical focus across the subject\'s eyes, crisp lashes, authentic skin micro-detail, cleanly resolved individual hair strands, delicate fingers, and sharp woven fabric borders—strictly keeping the natural out-of-focus background lens bokeh untouched so depth looks 100% real in-camera.'
                    ),
                    'Strictly preserve the subject\'s exact real facial identity, personal likeness, expression, exact mid-motion pose, hair flow, costume design, colors, scene lighting, natural background blur, and exact original framing.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-qual-ai-denoise',
            name: '去AI噪点与颗粒',
            nb3Group: '画质',
            nb3Verified: true,
            shortDesc: '实测 V6 修正定稿 · 纯净去满屏 AI 噪点与暗部颗粒，严格锁死原图光影明暗，零假毛孔坑洼、零重打光',
            params: [
                { key: 'denoise_smooth', label: '去噪与柔滑净面强度', defaultValue: 0.85, desc: '0.4=轻度净噪保留原柔感；0.85=实测 V6-S1 强效洗净 AI 噪点与暗部杂粒，皮肤平顺哑光无坑洼；0.95=极致平滑净面' },
                { key: 'edge_clarity', label: '眼睫发丝清晰度还原', defaultValue: 0.65, desc: '只还原原本被噪点糊掉的睫毛、瞳孔、唇缘与发丝清晰轮廓，严禁重打光、严禁加假油光与粗毛孔' }
            ],
            summary: '实测 V6-S1 数值+100%局部双验收 · 专治满屏 AI 噪点与暗部杂粒：100% 锁死原图曝光/灰雾/对比度不改光影，严禁捏造假毛孔凹凸纹理',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 85 },
            compile: function (p) {
                var smooth = clamp01(p.denoise_smooth, 0.85);
                var edge = clamp01(p.edge_clarity, 0.65);
                return joinParts([
                    // NB3 V6-S1 实测破锁配方：主动重绘噪点区域为无毛孔纯哑光平滑渐变（打破像素拷贝锁），
                    // 同时严格禁绝 luminous / satin glow / commercial cosmetics / studio raw 等会触发重打光与假橘皮毛孔的词
                    tier(smooth,
                        'Cleanly denoise and smooth the noisy surfaces across this image—gently evening out digital noise in the skin, shadows, and background into clean soft matte gradients while keeping the exact original exposure, lighting, and tone unchanged.',
                        'Completely repaint and reconstruct every noisy surface of this image so that all skin, shadows, and background become spotless, clean, and smoothly denoised—strictly locking the exact original lighting, exposure, contrast curve, shadow black-level, and muted color palette. Replace noisy facial and body skin with smooth, flat matte, poreless even beauty skin with clean continuous matte transitions—zero pores, zero bumpy texture, zero oil shine, and zero added specular highlights. Replace noisy shadowed zones and background tones with clean smooth matte gradients at the exact same brightness and shadow level as the input.',
                        'Completely repaint and reconstruct every noisy surface of this image so that all skin, shadows, hair, and background become 100% spotless, ultra-clean, and completely smooth—strictly locking the exact original lighting, exposure, contrast curve, atmospheric haze, and shadow black-level. Completely replace all noisy skin across the face, cheeks, nose, philtrum, forehead, chin, neck, and limbs with immaculate, ultra-smooth, flat matte, completely poreless airbrushed beauty skin—buttery-smooth continuous matte tonal transitions with zero pores, zero bumpy texture, zero dimples, zero oil shine, and zero bright specular cheek highlights. Completely replace all noisy dark shadows, hair shadows, and background areas with glass-smooth, completely spotless matte gradients at the exact same brightness and black-level as the input.'
                    ) || 'Cleanly denoise the image while strictly keeping the exact original lighting and matte tone unchanged.',
                    tier(edge,
                        'Keep the existing soft matte eyelashes, irises, lips, and hair strands clean and natural without boosting contrast.',
                        'Cleanly sharpen and resolve only the existing soft matte eyelashes, irises, lip contours, and individual smooth matte hair strands and fabric edges without boosting contrast or adding artificial shine.',
                        'Crisply resolve only the existing matte eyelashes, clear irises, clean lip contours, and finely separated smooth matte hair strands and garment details while keeping their exact original matte brightness and contrast unchanged.'
                    ),
                    'Strictly keep the exact original lighting, exposure, contrast curve, atmospheric mood, exact lighting falloff, color palette, exact real facial identity, makeup, expression, and framing 100% unchanged—zero relighting, zero brightening, zero contrast boost, and zero invented skin texture.'
                ]);
            }
        }),

        /* ==================== 8. 光影（4 条 · 道具/溶图/补光/特效） ==================== */
        makePreset({
            id: 'nb3-vfx-prop-real',
            name: '道具/盔甲去塑料',
            nb3Group: '光影',
            nb3Verified: true,
            shortDesc: '实测 10/10 · 只升级手持武器、盔甲与宝石道具：EVA泡沫/3D打印换锻造雕花精钢与古铜护手',
            params: [
                { key: 'metal_real', label: '锻造精钢/做旧金属', defaultValue: 0.85, desc: '把泡沫/塑料假质感重绘为真实冷硬锻造雕花钢刃、拉丝金属、古董金护手与真实高光' },
                { key: 'gem_clear', label: '宝石水晶通透发光', defaultValue: 0.65, desc: '把塑料装饰宝石升级为折射清澈的切面水晶/宝石质感' }
            ],
            summary: '实测通过 · 泡沫弯刀/3D打印盔甲一次升级为锻造雕花精钢与立体雕刻古金护手，100% 锁死造型与人物主体',
            compile: function (p) {
                var metal = clamp01(p.metal_real, 0.85);
                var gem = clamp01(p.gem_clear, 0.65);
                return joinParts([
                    'Completely repaint strictly the cosplay weapons, armor plates, and prop accessories into authentic Hollywood film-grade real-world materials while preserving their exact silhouette, geometry, and colors.',
                    tier(metal,
                        'Replace dull painted foam sheen with cleaner metallic luster and sharper beveled edges.',
                        'Transform cheap EVA foam and 3D-printed plastic props into gleaming forged polished-steel blades with intricate engravings, ornate sculpted antique-gold handguards, brushed titanium, or seasoned leather with crisp edge highlights and true metallic reflections matching the scene light.',
                        'Transform every armor plate and weapon into breathtaking AAA film-wardrobe craftsmanship—gleaming forged polished-steel blades with intricate carved engravings, ornate sculpted antique-gold hilts and handguards, heavy brushed real metal with razor-sharp specular reflections, subtle patina, and deep authentic contact shadows.'
                    ),
                    tier(gem,
                        'Give inlaid prop gems cleaner glossy surfaces.',
                        'Upgrade dull plastic prop jewels into crystal-clear faceted glass gemstones with realistic internal light refraction and bright specular glints.',
                        'Upgrade all prop gems and crystals into luminous, jewel-grade faceted crystal with rich internal caustic glow and razor-sharp refraction catching the scene light.'
                    ),
                    'Keep the subject\'s exact face, hands, grip posture, hair, fabric costume, background, and exact framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-vfx-3d-blend',
            name: '3D素材真实溶图',
            nb3Group: '光影',
            shortDesc: '只做后期贴入 3D 模型/素材的光影融合：匹配环境色温、景深虚化与接触阴影',
            params: [
                { key: 'light_match', label: '光影色温与接触阴影', defaultValue: 0.85, desc: '将生硬贴图的 3D 元素与现场光源方向、色温和接触投影无缝融合' },
                { key: 'lens_match', label: '景深虚化与噪点统一', defaultValue: 0.72, desc: '让 CG 素材匹配真实相机镜头景深、微色散与胶片噪点，消除“贴纸感”' }
            ],
            summary: '后期合成溶图单步 · 专治 3D 素材/贴图边缘发假、光影脱节，不改素材造型与人物',
            compile: function (p) {
                var light = clamp01(p.light_match, 0.85);
                var lens = clamp01(p.lens_match, 0.72);
                return joinParts([
                    'Seamlessly composite and photorealistically integrate any pasted CGI props, 3D renders, or overlay elements into the real photograph while strictly keeping their exact shapes and placement.',
                    tier(light,
                        'Match the brightness, contrast, and color temperature of the composited elements to the surrounding scene.',
                        'Relight the composited 3D elements to match the exact direction, color temperature, and softness of the real scene light, adding physically accurate ambient occlusion, contact shadows, and mutual color bounce light onto adjacent surfaces.',
                        'Perform Hollywood VFX-grade photorealistic lighting integration—re-shade every composited object with exact directional key light, colored environmental bounce reflections, realistic specular wrap, and grounded contact shadows.'
                    ),
                    tier(lens,
                        'Soften overly sharp pasted edges slightly to match camera sharpness.',
                        'Match the camera\'s exact optical depth-of-field blur, black-level lift, atmospheric haze, and fine sensor grain across the composited elements so zero cutout edges remain.',
                        'Perfectly match lens depth-of-field bokeh, subtle edge light-wrap, authentic optical falloff, and camera ISO grain so the composited elements look 100% captured in-camera on set.'
                    ),
                    'Keep the real human subject\'s exact face, identity, pose, costume, and original framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-vfx-rim-light',
            name: '去过曝与补轮廓光',
            nb3Group: '光影',
            shortDesc: '只调人物边缘光与高光挽回：拉回局部过曝细节，沿发丝肩背轻补自然电影轮廓光',
            fields: [
                {
                    name: '轮廓光色调',
                    defaultValue: '自然微暖白光',
                    options: ['自然微暖白光', '清冷青蓝光', '暖琥珀金边', '纯净冷白光']
                }
            ],
            params: [
                { key: 'highlight_fix', label: '局部过曝细节挽回', defaultValue: 0.72, desc: '找回额头、鼻梁、白衣或肩部死白过曝区域的柔和渐变层次' },
                { key: 'rim_light', label: '发丝与肩背电影轮廓光', defaultValue: 0.75, desc: '沿人物外缘与发丝补一圈干净立体的轮廓光，让主体从暗背景里自然跳出' }
            ],
            summary: '纯光影分离单步 · 挽回过曝死白 + 给主体加干净轮廓光，不改动五官、肤质与背景结构',
            compile: function (p, f) {
                var fix = clamp01(p.highlight_fix, 0.72);
                var rim = clamp01(p.rim_light, 0.75);
                var tint = mapRimTint(f['轮廓光色调']);
                return joinParts([
                    'Refine strictly the highlight roll-off and edge rim lighting on the subject in this photograph while preserving authentic photographic realism.',
                    tier(fix,
                        'Softly recover mild blown-out highlight hotspots on the skin or bright fabrics.',
                        'Recover smooth natural tonal roll-off and fabric/skin texture inside harsh blown-out highlight patches on the forehead, nose, shoulders, or white costume areas without darkening the overall mood.',
                        'Completely restore rich subtle tonal graduation across all clipped overexposed skin and bright costume hotspots, achieving smooth filmic highlight roll-off.'
                    ),
                    tier(rim,
                        'Add a delicate, whisper-thin edge rim highlight along the outer hair strands and shoulder silhouette in (' + tint + ').',
                        'Add a clean, physically believable cinematic rim light in (' + tint + ') tracing the outer edges of the hair, shoulders, and arms to separate the subject crisply from the background.',
                        'Sculpt a striking, crisp theatrical rim light in (' + tint + ') glowing cleanly along the outer hair tips, cheek edge, shoulders, and costume edges for strong 3D depth separation against the backdrop.'
                    ),
                    'Keep the subject\'s exact face, identity, expression, hairstyle, body shape, costume design, background structure, and framing 100% unchanged.'
                ]);
            }
        }),

        makePreset({
            id: 'nb3-vfx-magic-glow',
            name: '武器发光与特效',
            nb3Group: '光影',
            shortDesc: '只在指定区域添加电影级魔法能量、粒子光尘或武器发光，并自动打环境反光',
            fields: [
                {
                    name: '特效内容与颜色',
                    defaultValue: '沿武器与指尖缠绕的清冷翠绿色超能力能量丝带与细腻漂浮光尘',
                    options: [
                        { label: '翠绿能量丝带', value: '沿武器与指尖缠绕的清冷翠绿色超能力能量丝带与细腻漂浮光尘' },
                        { label: '冰蓝电弧微光', value: '沿武器刃缘流转的冰蓝色细碎电弧与冷调微光粒子' },
                        { label: '圣金光尘流辉', value: '环绕武器与周身的淡金色神圣光尘与柔和体积星辉' },
                        { label: '绯红灼热火星', value: '从武器边缘飘散的炽热绯红能量流与细腻电影火星' }
                    ]
                }
            ],
            params: [
                { key: 'vfx_intensity', label: '特效华丽度与环境反光', defaultValue: 0.75, desc: '0.4=克制微光粒子；0.75=电影级体积能量与真实边缘反光；0.95=大片高张力特效' }
            ],
            summary: '纯后期 VFX 特效单步 · 绝不遮挡人物面部，自动为邻近发丝、皮肤与衣褶补上真实环境反光',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'reinhard', colorMatchStrength: 35 },
            compile: function (p, f) {
                var vfx = clamp01(p.vfx_intensity, 0.75);
                var desc = mapMagicVfx(f['特效内容与颜色']);
                return joinParts([
                    'Add photorealistic, high-budget cinematic VFX (' + desc + ') seamlessly into this cosplay photograph.',
                    tier(vfx,
                        'Add delicate, understated translucent glowing accents and sparse fine glowing particles with soft local light spill on nearby edges.',
                        'Render rich volumetric, semi-transparent VFX with crisp glowing cores, fine floating embers or energy particles, subtle depth-of-field blur, and realistic colored bounce light illuminating the adjacent skin, hair edges, weapon, and costume folds.',
                        'Render breathtaking AAA theatrical VFX—dynamic high-detail volumetric energy flows, intense luminous cores, trailing sparks and atmospheric particles with realistic lens bokeh, casting vivid physically accurate colored rim light across nearby hair, costume, and environment.'
                    ),
                    'Ensure the effects never obscure the subject\'s face. Keep the subject\'s exact identity, facial features, expression, pose, costume design, background, and exact framing 100% unchanged.'
                ]);
            }
        }),

        /* ==================== 9. 组合（1 条 · 全角色通用 1-Shot 漫展一键全修旗舰） ==================== */
        makePreset({
            id: 'nb3-combo-b-master',
            name: 'B版漫展一键全修',
            nb3Group: '组合',
            nb3Verified: true,
            shortDesc: 'v7 实测定稿：保原室内建筑零假光斑冲光 + 满血零颗粒v7 CG瓷肌 + 彻底去碎发爆毛 + 锁真脸美腿',
            fields: [
                {
                    name: '场馆背景升级',
                    defaultValue: '保原室内只清路人灯架(零假光斑)',
                    options: [
                        { label: '保原室内只清杂物(推荐)', value: '保原室内只清路人灯架(零假光斑)' },
                        { label: '保原室内+暗调洁净地', value: '保原室内清杂物+暗调洁净地面(零假光斑)' },
                        { label: '保原室内+钢架玻璃天窗', value: '保原室内结构+左上角钢架磨砂玻璃天窗(零假光斑)' }
                    ]
                },
                {
                    name: '服装处理方式',
                    defaultValue: '100%保原款原材质只清灰尘乱褶',
                    options: [
                        { label: '保原材质只清褶', value: '100%保原款原材质只清灰尘乱褶' },
                        { label: '流动真丝蚕丝', value: '流动真丝蚕丝' },
                        { label: '哑光缎面(破PVC)', value: '高定哑光缎面破PVC乱折' },
                        { label: '深黑高定丝绒', value: '深黑高定丝绒' }
                    ]
                },
                {
                    name: '飘发走向处理',
                    defaultValue: '保原发长与造型只去爆毛顺滑',
                    options: [
                        { label: '保原发长顺滑(通用)', value: '保原发长与造型只去爆毛顺滑' },
                        { label: '已有长飘发大S重塑', value: '保头部原发型+已有长飘发大S真丝重塑' }
                    ]
                },
                {
                    name: '吹风方向',
                    defaultValue: '从左向右吹',
                    options: ['从左向右吹', '从右向左吹', '从下向上吹', '正面迎风吹']
                }
            ],
            params: [
                { key: 'bg_clean', label: '1. 清场路人杂物(保原室内)', defaultValue: 0.90, range: '← 0.00关闭（原背景不动） | 1.00全清路人灯架保原室内 →', desc: '← 0.00完全关闭不改背景 | 0.5轻清路人与灯架 | 0.9+清空路人/柔光箱/灯架/杂物并自然延展原室内墙顶地结构，严禁乱生假光斑、形状光或冲光 →' },
                { key: 'remove_support', label: '2. 去支撑物与梯子悬空', defaultValue: 0.00, range: '← 0.00关闭（无梯子务必留0） | 1.00彻底去梯子/辅助人悬空 →', desc: '← 0.00默认关闭（图里没梯子/辅助人时请留0.00！） | 拍到折叠梯子、凳子、箱子或扶手辅助人时再拉到0.8~1.00彻底抹除并还原悬空 →' },
                { key: 'porcelain_skin', label: '3. 满血v7游戏CG瓷肌', defaultValue: 0.92, range: '← 0.00关闭（原肤色不动） | 1.00满血零颗粒游戏CG瓷肌 →', desc: '← 0.00完全关闭不改肤色 | 0.5去暗黄轻提亮通透肌 | 0.9+同步单步皮肤CG化v7引擎：彻底覆写高感颗粒/毛囊/暗沉膝盖腋纹为冷白透亮3D CG瓷肌+腿肩丝缎纯白高光带 →' },
                { key: 'anime_liquify', label: '4. 锁真脸眼神+美腿液化', defaultValue: 0.82, range: '← 0.00关闭（脸妆与身材不动） | 1.00锁真容眼神+纤腰美腿 →', desc: '← 0.00完全关闭 | 0.5保真脸眼神轻收腰腿 | 0.9+保留本人自然真容、眼眶尺寸与原始眼神方向不换脸，精修脸肌原妆并显性瘦腰瘦大腿平小腿肚 →' },
                { key: 'hair_silk', label: '5. 假发彻底去爆毛碎发', defaultValue: 0.88, range: '← 0.00关闭（原假发不动） | 1.00彻底清碎发+XGen真丝 →', desc: '← 0.00完全关闭不动假发 | 0.5轻清静电毛躁 | 0.85+同步单步假发去爆毛引擎，彻底抹净头顶/两颊/发尾成群静电碎发爆毛并重绘平行真丝发簇，不乱长假马尾 →' },
                { key: 'cloth_polish', label: '6. 服装保原款高定提质', defaultValue: 0.72, range: '← 0.00关闭（原服装零改动） | 1.00保原款件数+高定提质 →', desc: '← 0.00完全关闭原衣不动 | 0.5~0.75忠实保留原款服装/飘带/鞋靴/道具件数与设计、绝不乱加饰品 | 0.9+按填空进阶真丝/哑光缎面/丝绒提质 →' },
                { key: 'blow_hair', label: '7. 顺风吹头发(搬运不增发)', defaultValue: 0.00, range: '← 0.00关闭（原发静垂不动） | 1.00先擦旧位再顺风真丝飘飞 →', desc: '← 0.00默认关闭不吹发 | 右拉启用实测v2位移吹发：先擦掉垂在胸肩的旧发并还原衣肤，再只搬运原有发量按上方「吹风方向」飘成高亮 XGen 真丝发浪（绝不重复增发） →' },
                { key: 'blow_cloth', label: '8. 顺风吹裙摆飘带(不增布)', defaultValue: 0.00, range: '← 0.00关闭（原衣摆不动） | 1.00先擦旧摆再流体大浪飘飞 →', desc: '← 0.00默认关闭不吹衣 | 右拉启用实测v2位移吹衣：先擦掉腿后垂落旧裙尾并还原双腿地板，再只搬运原布片与飘带按「吹风方向」吹出高定流体大波浪（严守原件数与锚点） →' }
            ],
            summary: 'v7 实测定稿（保原室内零假光斑冲光 + 满血v7零颗粒CG瓷肌 + 彻底清爆毛 + 可选吹发/吹衣滑块）· 官方 API 思考请选「中(推荐)」',
            defaults: { fitMode: 'smart', maskMode: 'revealAll', colorMatchEnabled: false, colorMatchMethod: 'wavelet', colorMatchStrength: 50 },
            compile: function (p, f) {
                var bg = clamp01(p.bg_clean, 0.90);
                var sup = clamp01(p.remove_support, 0.00);
                var skin = clamp01(p.porcelain_skin, 0.92);
                var liq = clamp01(p.anime_liquify, 0.82);
                var hair = clamp01(p.hair_silk, 0.88);
                var cloth = clamp01(p.cloth_polish, 0.72);
                var blowHair = clamp01(p.blow_hair, 0.00);
                var blowCloth = clamp01(p.blow_cloth, 0.00);
                // 全部滑块完全向左关闭（0.00）时，内置组合提示词彻底不发挥作用
                if (bg <= 0 && sup <= 0 && skin <= 0 && liq <= 0 && hair <= 0 && cloth <= 0 && blowHair <= 0 && blowCloth <= 0) return '';

                // 先剥离括号内提示语再做语义路由，防止默认值括号提示误触发天窗/真丝/PVC分支
                var bgCore = cleanFieldCore(f['场馆背景升级'], '保原室内只清路人灯架');
                var useSkylight = /玻璃|天窗|幕墙|skylight|glass/i.test(bgCore);
                var usePolishedFloor = !useSkylight && /暗调|镜面|洁净地|polished|dark floor/i.test(bgCore);
                var isDefaultBg = !bgCore || /保原室内只清路人灯架/.test(bgCore);
                var customBgNote = (!useSkylight && !usePolishedFloor && !isDefaultBg) ? cleanField(f['场馆背景升级'], '') : '';
                var fabCore = cleanFieldCore(f['服装处理方式'], '100%保原款原材质只清灰尘乱褶');
                var wantSilk = /^(?!.*100%保原款).*?(真丝|蚕丝|丝绸|mulberry|silk)/i.test(fabCore);
                var wantMatteSatin = /^(?!.*100%保原款).*?(哑光|缎面|B版|破PVC|matte|satin)/i.test(fabCore);
                var wantVelvet = /^(?!.*100%保原款).*?(丝绒|velvet)/i.test(fabCore);
                var isDefaultFab = !fabCore || /100%保原款原材质只清灰尘乱褶/.test(fabCore);
                var customFabNote = (!wantSilk && !wantMatteSatin && !wantVelvet && !isDefaultFab) ? cleanField(f['服装处理方式'], '') : '';
                var hairCore = cleanFieldCore(f['飘发走向处理'], '保原发长与造型只去爆毛顺滑');
                var wantSWaveFlow = /大S|重塑|波浪|s-wave/i.test(hairCore);
                var isDefaultHair = !hairCore || /保原发长与造型只去爆毛顺滑/.test(hairCore);
                var customHairNote = (!wantSWaveFlow && !isDefaultHair) ? cleanField(f['飘发走向处理'], '') : '';
                var wind = mapWindDirection(f['吹风方向']);

                var activeSections = [];
                var freezeLocks = [];

                if (sup > 0) {
                    activeSections.push(tier(sup,
                        'REMOVE SUPPORTS: Erase ladders, stools, or helpers.',
                        'ERASE LADDER & SUPPORTS: Erase ladder, stool, or helper continuing real venue.',
                        'ERASE FOLDING LADDER & SUPPORTS: Erase folding ladder, stool, crate, and helper—continue real venue/floor suspending lifted shoes and hands.'
                    ));
                }

                if (skin > 0) {
                    activeSections.push(tier(skin,
                        'AAA 3D CGI SKIN: Light exposed skin into grain-free luminous cool milky porcelain with soft 3D subsurface scattering.',
                        'AAA 3D CGI SKIN: Overpaint exposed skin completely grain-free and poreless (UE5/Octane snow-ivory milky porcelain, +2 stops clarity, rosy-peach 3D subsurface scattering—smoothing armpit creases, dark knee shadows, waist folds) + pure-white satin highlight ribbons.',
                        'AAA 3D CGI SKIN: COMPLETELY DESTROY AND OVERPAINT 100% of raw skin roughness, ISO grain, pores, dark knee shadows, armpit creases, and waist folds across all exposed skin into completely grain-free, 100% poreless UE5/Octane snow-ivory milky porcelain (+2 stops clarity, rosy-peach 3D subsurface scattering) + vivid pure-white satin specular highlight ribbons down thighs, knees, shins, shoulders.'
                    ));
                } else {
                    freezeLocks.push('skin tone, skin texture, and subject lighting');
                }

                if (liq > 0) {
                    activeSections.push(tier(liq,
                        'BODY LIQUIFY & FACE POLISH: Subtly refine leg lines while polishing facial porcelain skin and existing makeup.',
                        'BODY LIQUIFY & FACE POLISH: Slim waist/thighs and flatten protruding calf muscle bulges while polishing facial porcelain skin and existing makeup.',
                        'BODY LIQUIFY & FACE POLISH: Visibly liquify physique—narrower waist, slimmer thighs, flatten protruding calf muscle bulges into sleek slender legs—while polishing facial porcelain skin and enriching existing makeup.'
                    ));
                } else {
                    freezeLocks.push('original face outline, facial features, eye gaze direction, makeup, and body proportions');
                }

                if (blowHair > 0) {
                    var silkFinish = hair > 0
                        ? 'erasing EVERY stray spiderweb flyaway into glossy parallel UE5 XGen 3D CGI silk waves'
                        : 'keeping strands clean and smooth';
                    activeSections.push(tier(blowHair,
                        'BLOW HAIR (DISPLACEMENT ONLY): Gently blow existing hair ' + wind.fromTo + ' sweeping ONLY existing hair ' + wind.sweepTo + ', ' + silkFinish + '.',
                        'BLOW HAIR & ZERO-FRIZZ XGEN SILK: Blow hair ' + wind.fromTo + '—COMPLETELY ERASE old downward chest/shoulder locks (restoring cloth/skin) and sweep ONLY existing hair ' + wind.sweepTo + ', ' + silkFinish + ' (zero duplicate hair).',
                        'BLOW HAIR & ZERO-FRIZZ XGEN SILK: Strongly blow hair ' + wind.fromTo + '—COMPLETELY ERASE old hanging chest/shoulder locks (restoring cloth/skin) and sweep ONLY existing hair dramatically ' + wind.sweepTo + ' (zero duplicate hair), ' + silkFinish + ' (crown/bangs natural).'
                    ));
                } else if (hair > 0) {
                    if (wantSWaveFlow) {
                        activeSections.push(
                            'ZERO-FRIZZ UE5 XGEN SILK HAIR + EXISTING FLYING HAIR S-WAVE: Keep crown, parting, bangs, and short head layers faithful (adding zero extra hair tufts) while ruthlessly erasing and painting out EVERY SINGLE stray spiderweb flyaway hair and static halo fuzz; repaint hair into glossy UE5 XGen 3D CGI silk locks and sculpt ONLY the existing long flying tail into ONE thick lush glossy S-wave silk ribbon.'
                        );
                    } else {
                        activeSections.push(tier(hair,
                            'ZERO-FRIZZ SILKY HAIR: Keep hairstyle length natural while erasing stray flyaways into smooth parallel silk strands.',
                            'ZERO-FRIZZ UE5 XGEN SILK HAIR: Keep hairstyle length natural (adding zero extra ponytails) while erasing stray spiderweb flyaways and halo fuzz into glossy parallel UE5 XGen 3D CGI silk clusters.',
                            'ZERO-FRIZZ UE5 XGEN SILK HAIR: Keep hairstyle length natural (adding zero extra ponytails or tufts) while ruthlessly erasing and painting out EVERY SINGLE stray spiderweb flyaway hair and halo fuzz around crown, sides, and tips into salon-smooth parallel UE5 XGen 3D CGI silk hair clusters with angel-ring sheen.'
                        ));
                    }
                } else {
                    freezeLocks.push('original hair and hairstyle');
                }

                if (blowCloth > 0) {
                    var fabUpgrade = wantSilk
                        ? 'upgrading cloth to fluid mulberry silk'
                        : (wantMatteSatin
                            ? 'upgrading cloth to taut matte-satin (completely replacing shiny fractured plastic surfaces)'
                            : (wantVelvet
                                ? 'upgrading cloth to couture silk-velvet'
                                : (cloth > 0 ? 'cleaning creases/dust and keeping trims crisp' : 'keeping original fabric faithful')));
                    activeSections.push(tier(blowCloth,
                        'BLOW CLOTH (DISPLACEMENT ONLY): Gently lift loose hems and ribbons ' + wind.sweepTo + ' while ' + fabUpgrade + '.',
                        'BLOW CLOTH & CLEAN COSTUME: Blow loose skirt tails and ribbons ' + wind.fromTo + '—COMPLETELY ERASE old hanging cloth behind legs (restoring legs/floor) and billow ONLY existing panels/ribbons ' + wind.sweepTo + ' in Marvelous Designer waves while ' + fabUpgrade + '.',
                        'BLOW CLOTH & CLEAN COSTUME: Strongly blow loose skirt tails, capes, sleeves, and ribbons ' + wind.fromTo + '—COMPLETELY ERASE old downward cloth behind legs (restoring legs/floor) and billow ONLY existing panels and flying ribbons dramatically ' + wind.sweepTo + ' in sculptural Marvelous Designer waves while ' + fabUpgrade + '.'
                    ));
                } else if (cloth > 0) {
                    if (wantSilk) {
                        activeSections.push('ORIGINAL COSTUME IN FLUID MULBERRY SILK: Keep all garments, ribbons, footwear, hardware, and props faithful in design, cut, color, and item count (adding zero extra items); upgrade main cloth to fluid mulberry silk.');
                    } else if (wantMatteSatin) {
                        activeSections.push(tier(cloth,
                            'COSTUME POLISH: Tidy dust and creases into cleaner matte-satin tailoring keeping original items faithful.',
                            'COSTUME MATTE-SATIN POLISH: Upgrade garments to taut smooth matte-satin couture (completely replacing shiny fractured plastic surfaces) keeping original items faithful in design, cut, and count.',
                            'COSTUME MATTE-SATIN COUTURE: Repaint garments to taut smooth molded matte-satin couture (completely replacing shiny fractured plastic surfaces), keeping all garments, ribbons, footwear, and props faithful in design, cut, and item count (adding zero extra items).'
                        ));
                    } else if (wantVelvet) {
                        activeSections.push('COSTUME VELVET COUTURE: Upgrade main cloth to couture silk-velvet keeping all garments, ribbons, footwear, and props faithful in design, cut, and item count (adding zero extra items).');
                    } else {
                        activeSections.push(tier(cloth,
                            'ORIGINAL COSTUME FAITHFUL: Keep original garments, ribbons, footwear, and props faithful in design, cut, and count—cleaning dust.',
                            'ORIGINAL COSTUME CLEANED: Keep all garments, hanging ribbons, footwear, hardware, and props faithful in design, cut, color, and item count (adding zero extra items); clean dust and creases.',
                            'ORIGINAL COSTUME CLEANED: Keep all garments, hanging ribbons, footwear, hardware, and props faithful in design, cut, color, and item count (adding zero extra items); clean dust/creases and keep trims/hardware crisp.'
                        ));
                    }
                } else {
                    freezeLocks.push('original costume, fabric folds, trims, footwear, and props');
                }

                if (bg > 0) {
                    if (useSkylight) {
                        activeSections.push(tier(bg,
                            'CLEAN ORIGINAL INDOOR VENUE + SKYLIGHT: Erase stands/bystanders and veiling glare, adding subtle frosted skylight glass panels between upper-left steel trusses, zero added lights or glare.',
                            'CLEAN ORIGINAL INDOOR VENUE + SKYLIGHT: Erase bystanders, softboxes, stands, and backlit glare haze; keep real indoor walls/floor intact adding frosted skylight glass panels framed by dark steel trusses at upper-left—zero added lights, zero floating spots, and zero artificial glow or glare.',
                            'CLEAN ORIGINAL INDOOR VENUE + SKYLIGHT: Erase bystanders, softboxes, stands, clutter; strip backlit haze/veiling glare for crisp shadows; keep real indoor walls/floor converting upper-left ceiling bays to frosted skylight glass panels framed by dark steel trusses—zero added lights, zero floating spots, and zero artificial glow or glare.'
                        ));
                    } else if (usePolishedFloor) {
                        activeSections.push(tier(bg,
                            'CLEAN ORIGINAL INDOOR VENUE & POLISHED FLOOR: Erase stands/bystanders and glare continuing real indoor walls/ceiling, cleaning floor darker.',
                            'CLEAN ORIGINAL INDOOR VENUE & POLISHED DARK FLOOR: Erase bystanders, softboxes, stands, and backlit glare; continue real existing indoor room walls, ceiling structure (zero added lights, zero floating spots, and zero artificial glow or glare), and clean floor to dark polished venue floor.',
                            'CLEAN ORIGINAL INDOOR VENUE & POLISHED DARK FLOOR: Erase bystanders, softboxes, stands, clutter; strip backlit haze/veiling glare; continue real existing indoor room walls, ceiling structure (zero added lights, zero floating spots, and zero artificial glow or glare), and clean floor to sleek dark polished venue floor.'
                        ));
                    } else {
                        activeSections.push(tier(bg,
                            'CLEAN ORIGINAL INDOOR BACKGROUND: Erase stands, bystanders, and glare continuing real existing indoor room walls, ceiling, and floor with zero added lights or glare.',
                            'CLEAN ORIGINAL INDOOR BACKGROUND: Erase bystanders, softboxes, stands, and backlit glare haze; continue real existing indoor room walls, ceiling structure, and clean venue floor—zero added lights, zero floating spots, and zero artificial glow or glare.',
                            'CLEAN ORIGINAL INDOOR BACKGROUND & DEHAZE GLARE: Erase bystanders, softboxes, stands, clutter; strip milky backlit haze, veiling glare fog, and harsh halation for crisp deep shadows; continue real existing indoor room walls, ceiling structure, and clean floor—quiet matte spaces with zero added lights, zero floating spots, and zero artificial glow or glare.'
                        ));
                    }
                } else {
                    freezeLocks.push('background, venue lighting, and floor');
                }

                if (customBgNote && bg > 0) activeSections.push('CUSTOM BACKGROUND REQUIREMENT: ' + customBgNote + '.');
                if (customFabNote && cloth > 0) activeSections.push('CUSTOM COSTUME REQUIREMENT: ' + customFabNote + '.');
                if (customHairNote && (hair > 0 || blowHair > 0)) activeSections.push('CUSTOM HAIR REQUIREMENT: ' + customHairNote + '.');

                var numbered = activeSections.map(function (sec, idx) { return '(' + (idx + 1) + ') ' + sec; });
                var lead = 'Transform this cosplay photo in ONE single cohesive pass into a Chinese commercial Cosplay CG masterpiece executing ALL ' + numbered.length + ' edits visibly at full strength:';
                var baseAnchor = 'Keep recognizable real face, natural eye size, original eye gaze direction, piercings, costume count, pose, and real indoor architecture intact.';
                var freezeTail = freezeLocks.length
                    ? ('Keep the ' + freezeLocks.join(', ') + ' unchanged. ' + baseAnchor)
                    : baseAnchor;

                return joinParts([lead].concat(numbered).concat([freezeTail]));
            }
        })
    ];

    // NB3 默认容易顺手拉高全局对比度/压死暗部，导致 PS 蒙版叠图出现明暗接缝；
    // 所有局部精修单步（面部/皮肤/毛发/服装/体态/清杂物/放大去虚等）默认自动追加不加对比度锁，
    // 仅显式去雾压光/补光/一键全修及自带更严锁光影的去AI噪点豁免。
    var NO_CONTRAST_BOOST_EXEMPT = {
        'nb3-bg-dehaze-glare': true,
        'nb3-vfx-rim-light': true,
        'nb3-combo-b-master': true,
        'nb3-qual-ai-denoise': true
    };
    var NO_CONTRAST_BOOST_CLAUSE = 'Keep original global contrast, gamma, and black point matched to the input—zero contrast boost, zero crushed shadows, and zero S-curve darkening.';

    function extractManualExtraLines(rawText) {
        var lines = String(rawText || '').split(/\r?\n/);
        var extra = [];
        for (var i = 0; i < lines.length; i++) {
            var t = lines[i].trim();
            if (!t) continue;
            if (t.indexOf('//') === 0) continue;
            if (/^"?@param:/.test(t)) continue;
            if (/^[^【】\r\n]{0,24}[:：]?\s*【填空:[^=】]+?(?:=[^】]*)?】\s*$/.test(t)) continue;
            extra.push(t);
        }
        return extra.join('\n').trim();
    }

    /**
     * NB3 纯净编译器：
     *   · 保留 // [NB3_AUTO_COMPILE] 标记时，实时将滑块与填空编译为高信噪比纯英文 NB3 指令；
     *     若用户在「原文」里额外手加了非注释/非参数正文，一并保留追加，绝不静默丢弃。
     *   · 若用户在「原文」模式中主动删掉标记手改自由文本，则尊重手改文本并剥离残余注释与参数代码；
     *     若删标记后没有自定义正文，则保留当前解析到的滑块与填空值重编，绝不静默回退默认值。
     */
    function compileNb3Prompt(preset, rawUserPrompt, parseParamsFn, parseFieldsFn) {
        if (!preset || typeof preset.compileNb3 !== 'function') return null;
        var text = String(rawUserPrompt || preset.defaultUserPrompt || '');
        var hasMarker = text.indexOf(NB3_MARKER) > -1;

        var paramMap = {};
        var hasAnyParam = false;
        var anyNonZero = false;
        var parsedP = typeof parseParamsFn === 'function' ? parseParamsFn(text) : null;
        if (parsedP && Array.isArray(parsedP.params)) {
            hasAnyParam = parsedP.params.length > 0;
            for (var i = 0; i < parsedP.params.length; i++) {
                paramMap[parsedP.params[i].name] = parsedP.params[i].value;
                if (parsedP.params[i].value > 0) anyNonZero = true;
            }
        }
        var fieldMap = {};
        var parsedF = typeof parseFieldsFn === 'function' ? parseFieldsFn(text) : null;
        if (parsedF && Array.isArray(parsedF)) {
            for (var j = 0; j < parsedF.length; j++) {
                fieldMap[parsedF[j].name] = parsedF[j].value;
            }
        }

        if (!hasMarker) {
            var customLines = text.split(/\r?\n/).filter(function (ln) {
                var t = ln.trim();
                if (!t) return true;
                if (t.indexOf('//') === 0) return false;
                if (/^"?@param:/.test(t)) return false;
                return true;
            });
            var customOut = customLines.join('\n').replace(/【填空:[^=】]+?=([^】]*)】/g, '$1').replace(/\n{3,}/g, '\n\n').trim();
            if (customOut) return customOut;
            if (hasAnyParam && !anyNonZero) return '';
            var fallbackOut = preset.compileNb3(paramMap, fieldMap);
            if (fallbackOut && !NO_CONTRAST_BOOST_EXEMPT[preset.id] && !/zero contrast boost/i.test(fallbackOut)) {
                fallbackOut = joinParts([fallbackOut, NO_CONTRAST_BOOST_CLAUSE]);
            }
            return fallbackOut;
        }

        // 所有参数滑块均完全向左关闭（0.00）时，内置提示词不发挥任何作用
        var manualExtra = extractManualExtraLines(text);
        if (hasAnyParam && !anyNonZero) {
            return manualExtra || '';
        }
        var out = preset.compileNb3(paramMap, fieldMap);
        if (out && !NO_CONTRAST_BOOST_EXEMPT[preset.id] && !/zero contrast boost/i.test(out)) {
            out = joinParts([out, NO_CONTRAST_BOOST_CLAUSE]);
        }
        if (manualExtra) {
            out = out ? (out + '\n\nAdditional refinement requirements: ' + manualExtra) : manualExtra;
        }
        return out;
    }

    return {
        CATEGORIES: NB3_CATEGORIES,
        NB3_CATEGORY: { id: 'bg', name: '背景' },
        NB3_MARKER: NB3_MARKER,
        PRESETS: NB3_PRESETS,
        compileNb3Prompt: compileNb3Prompt
    };
});
