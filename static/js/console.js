import {
  $, api, upload, esc, h2t, t2h, modelsText, fmtTokens,
  SLOT_LABELS, CAP_LABELS, SYS_ROLE_LABELS,
} from './api.js';
import { S, avatar, face, nameOf, plain } from './state.js';
import { logHtml } from './chat.js';

const CONSOLE_TABS = [
  ['routes', '🛣️ 线路与系统'],
  ['members', '👥 成员与槽位'],
  ['phones', '📱 手机'],
  ['usage', '📊 用量与状态'],
  ['stickers', '🖼️ 表情包'],
  ['settings', '⚙️ 设置与备份'],
];

const CONSOLE_SUB = {
  routes: '管理可复用的公共线路池（API / CLI）与底层系统引擎模型',
  members: '管理居民人设、默认线路与认知槽位绑定（chat / think / work / web / vision）',
  phones: '只读查看每名居民的手机：聊天、日记、心里话',
  usage: '分别统计居民与系统引擎的 Token 消耗，以及实时工作队列状态',
  stickers: '文件名就是表情名：AI 靠名字选图，所以名字要有意义',
  settings: '小屋基本设定、思考升级策略与一键打包记忆备份',
};

let phones = [];
let phoneOf = null;
let phoneChat = null;
let stkOwner = '';
let usageDays = 14;

export function selectPhone(aid) {
  phoneOf = aid;
  phoneChat = null;
  S.consoleTab = 'phones';
}

export function renderConsole() {
  if (S.guest) return;
  $('atabs').innerHTML = CONSOLE_TABS.map(
    ([k, n]) => `<button type="button" class="chip ${k === S.consoleTab ? 'on' : ''}" data-tab="${k}">${n}</button>`
  ).join('');
  $('atabs')
    .querySelectorAll('[data-tab]')
    .forEach(b => {
      b.onclick = () => { S.consoleTab = b.dataset.tab; renderConsole(); };
    });
  CONSOLE_TABS.forEach(([k]) => {
    $('pane_' + k).classList.toggle('hidden', k !== S.consoleTab);
  });
  $('headSub').textContent = CONSOLE_SUB[S.consoleTab] || '';
  return {
    routes: loadRoutes,
    members: loadMembers,
    phones: loadPhones,
    usage: loadUsage,
    stickers: loadStickers,
    settings: loadSettings,
  }[S.consoleTab]();
}

function parseSlotRef(ref) {
  if (!ref) return { route: '', model: '', inline: false };
  if (typeof ref === 'string') {
    const idx = ref.indexOf('@');
    if (idx > 0) return { route: ref.slice(0, idx).trim(), model: ref.slice(idx + 1).trim(), inline: false };
    return { route: ref.trim(), model: '', inline: false };
  }
  if (typeof ref === 'object' && typeof ref.route === 'string' && ref.route.trim()) {
    return { route: ref.route.trim(), model: modelsText(ref.model || ref.light || ''), inline: false };
  }
  if (typeof ref === 'object') return { route: '', model: '', inline: true };
  return { route: '', model: '', inline: false };
}

function buildPoolRef(routeId, modelStr) {
  const r = (routeId || '').trim();
  if (!r) return null;
  const m = (modelStr || '').trim();
  return m ? { route: r, model: m } : r;
}

/* ----------------------------------------------------------- Routes & System Models */
async function loadRoutes() {
  const data = await api('/api/admin/routes');
  S.admRoutes = data;
  const routes = Object.values(data.routes || {});
  const routeOpts = (selected = '') =>
    `<option value="">— 回退到默认居民 —</option>` +
    routes.map(r => `<option value="${esc(r.id)}" ${r.id === selected ? 'selected' : ''}>${esc(r.name)} (${esc(r.id)})</option>`).join('');

  const sysHtml = (data.system_roles || [])
    .map(role => {
      const res = (data.system_resolved || {})[role] || {};
      const refs = Array.isArray(res.refs) && res.refs.length ? res.refs : ((data.system_models || {})[role] ? [(data.system_models || {})[role]].flat() : []);
      const cur = refs[0] || '';
      const fb = refs[1] || '';
      const h = res.health || {};
      const note = res.mode === 'route'
        ? `<span class="${h.ready ? 'ok' : 'danger'}">${h.ready ? (h.reason ? esc(h.reason) : '✓ 已绑定线路') : '✗ ' + esc(h.reason || '不可用')}</span>`
        : res.mode === 'fallback_agent'
        ? `当前回退至居民：<b>${esc(nameOf(res.agent_id))}</b>`
        : '未配置';
      const fbOpts = `<option value="">— 无备用 —</option>` +
        routes.map(r => `<option value="${esc(r.id)}" ${r.id === fb ? 'selected' : ''}>${esc(r.name)} (${esc(r.id)})</option>`).join('');
      return `<div class="sys-item">
        <label>${esc(SYS_ROLE_LABELS[role] || role)}</label>
        <select data-sys-role="${esc(role)}">${routeOpts(cur)}</select>
        <select data-sys-fallback="${esc(role)}" style="margin-top:6px" title="主线路失败或限额冷却时自动切换">${fbOpts}</select>
        <div class="hint">${note}</div>
      </div>`;
    })
    .join('');

  const cardsHtml = routes
    .map(r => {
      const h = r.health || {};
      const badge = r.provider === 'mock'
        ? '<span class="rt demo">演示模式</span>'
        : h.cooling_down
        ? `<span class="rt cool" title="${esc(h.reason || '')}">⏳ 冷却中</span>`
        : h.ready
        ? '<span class="rt ok">✓ 就绪</span>'
        : `<span class="rt no" title="${esc(h.reason || '')}">✗ ${esc(h.reason || '不可用')}</span>`;
      const lightTxt = modelsText(r.light);
      const strongTxt = modelsText(r.strong);
      const fallbackTxt = modelsText(r.model) || '默认';
      const modelShow = (lightTxt || strongTxt)
        ? `日常: ${lightTxt || fallbackTxt} · 认真: ${strongTxt || fallbackTxt}`
        : fallbackTxt;
      const caps = (r.capabilities || []).map(c => `<span class="cap">${esc(CAP_LABELS[c] || c)}</span>`).join('');
      const hasTools = (r.capabilities || []).includes('tools');
      return `<div class="rcard">
        <div class="rcard-head"><div><b>${esc(r.name)}</b><small>${esc(r.id)} · ${esc(r.provider)}</small></div>${badge}</div>
        <div class="rcard-meta">模型：<code>${esc(modelShow)}</code>${r.effort ? ` · effort: <code>${esc(String(r.effort))}</code>` : ''}${r.session_header ? ` · session: <code>${esc(r.session_header)}</code>` : ''}${r.cooldown_s ? ` · 冷却: <code>${esc(String(r.cooldown_s))}s</code>` : ''}</div>
        <div class="rcard-caps">${caps}</div>
        <div class="rcard-acts">
          <button type="button" class="ghost" data-redit="${esc(r.id)}">编辑</button>
          <button type="button" class="ghost" data-rtest="${esc(r.id)}" data-rmode="chat">测聊天</button>
          ${hasTools ? `<button type="button" class="ghost" data-rtest="${esc(r.id)}" data-rmode="work">测工作</button>` : ''}
          ${h.cooling_down ? `<button type="button" class="ghost" data-rclear="${esc(r.id)}">解除冷却</button>` : ''}
          <button type="button" class="ghost danger" data-rdel="${esc(r.id)}">删除</button>
        </div>
        <div class="hint" id="rres_${esc(r.id)}"></div>
      </div>`;
    })
    .join('');

  $('pane_routes').innerHTML = `
    <div class="scard">
      <div class="scard-head">
        <h3>⚙️ 系统引擎模型 (system_models)</h3>
        <button type="button" class="ghost" id="saveSysModels">保存绑定</button>
      </div>
      <div class="sys-grid">${sysHtml}</div>
      <div class="err" id="sysModelsMsg" style="min-height:16px"></div>
    </div>
    <div class="scard">
      <div class="scard-head">
        <h3>🛣️ 公共线路池 (${routes.length})</h3>
        <button type="button" class="ghost" id="addRouteBtn">＋ 新增线路</button>
      </div>
      <div class="rgrid">${cardsHtml || '<div class="hint">还没有公共线路卡片。新建一条 DeepSeek / Codex / Gemini 线路后，多名居民的认知槽位可直接复用它。</div>'}</div>
    </div>`;

  $('saveSysModels').onclick = async () => {
    const body = {};
    $('pane_routes').querySelectorAll('[data-sys-role]').forEach(sel => {
      const role = sel.dataset.sysRole;
      const primary = sel.value;
      const fbSel = $('pane_routes').querySelector(`[data-sys-fallback="${role}"]`);
      const backup = fbSel ? fbSel.value : '';
      if (primary && backup && backup !== primary) body[role] = [primary, backup];
      else body[role] = primary || backup || '';
    });
    try {
      await api('/api/admin/system_models', body);
      $('sysModelsMsg').className = 'err ok';
      $('sysModelsMsg').textContent = '已保存系统引擎绑定 ✓';
      setTimeout(loadRoutes, 450);
    } catch (err) {
      $('sysModelsMsg').className = 'err';
      $('sysModelsMsg').textContent = err.message;
    }
  };
  $('addRouteBtn').onclick = () => routeDialog(null);
  $('pane_routes').querySelectorAll('[data-redit]').forEach(b => {
    b.onclick = () => routeDialog(data.routes[b.dataset.redit]);
  });
  $('pane_routes').querySelectorAll('[data-rclear]').forEach(b => {
    b.onclick = async () => {
      const rid = b.dataset.rclear;
      try {
        await api('/api/admin/cooldown/clear', { route_id: rid });
        loadRoutes();
      } catch (err) {
        const out = $('rres_' + rid);
        if (out) { out.className = 'hint danger'; out.textContent = '✗ ' + err.message; }
      }
    };
  });
  $('pane_routes').querySelectorAll('[data-rtest]').forEach(b => {
    b.onclick = async () => {
      const rid = b.dataset.rtest;
      const out = $('rres_' + rid);
      out.textContent = `测试 ${b.dataset.rmode === 'work' ? '工作' : '聊天'} 中…`;
      try {
        const r = await api(`/api/admin/route/${encodeURIComponent(rid)}/test`, { mode: b.dataset.rmode });
        out.className = 'hint ' + (r.ok ? 'ok' : 'danger');
        out.textContent = r.ok ? `✓ ${r.text} (${r.seconds}s)` : `✗ ${r.error}`;
      } catch (err) {
        out.className = 'hint danger';
        out.textContent = '✗ ' + err.message;
      }
    };
  });
  $('pane_routes').querySelectorAll('[data-rdel]').forEach(b => {
    b.onclick = async () => {
      const rid = b.dataset.rdel;
      if (!confirm(`确定删除线路 ${rid}？`)) return;
      try {
        await api(`/api/admin/route/${encodeURIComponent(rid)}/delete`, {});
        loadRoutes();
      } catch (err) {
        if (confirm(`${err.message}\n是否强制解除所有引用并删除？`)) {
          await api(`/api/admin/route/${encodeURIComponent(rid)}/delete`, { force: true });
          loadRoutes();
        }
      }
    };
  });
}

function routeDialog(r) {
  const isNew = !r;
  const data = S.admRoutes;
  r = r || { id: '', name: '', provider: 'api', base_url: '', key_env: '', model: '', light: '', strong: '', effort: '', capabilities: ['text'], vision: true, web_search: false };
  const caps = new Set(r.capabilities || []);
  const effortVal = typeof r.effort === 'string' ? r.effort : '';

  $('routeForm').innerHTML = `
    <h1>${isNew ? '新增公共线路' : `编辑线路 · ${esc(r.id)}`}</h1>
    <p>API Key 只写入本地 <code>.env</code>，绝不会存入 <code>config.json</code>。</p>
    <div class="frow">
      <div><label>线路 ID（小写英文）</label><input id="rfId" value="${esc(r.id)}" ${isNew ? '' : 'disabled'} placeholder="如 ds_chat / codex_work" required></div>
      <div><label>显示名称</label><input id="rfName" value="${esc(r.name)}" placeholder="如 DeepSeek 聊天"></div>
    </div>
    <div class="frow">
      <div><label>平台预设（可选）</label><select id="rfPreset"><option value="">— 不使用预设 —</option>${data.presets.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></div>
      <div><label>线路类型</label><select id="rfProvider">${Object.entries(data.providers).map(([k, n]) => `<option value="${k}" ${k === r.provider ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div>
    </div>
    <div id="rfApiRow"><label>接口地址 (base_url)</label><input id="rfBase" value="${esc(r.base_url || '')}" placeholder="https://api.deepseek.com"></div>
    <div class="frow">
      <div><label>通用模型 (model，日常/认真留空时生效)</label><input id="rfModel" value="${esc(modelsText(r.model))}" placeholder="如 gpt-6-luna / deepseek-chat"></div>
      <div><label>思考强度 effort</label><select id="rfEffort">
        <option value="" ${effortVal === '' ? 'selected' : ''}>默认</option>
        <option value="none" ${effortVal === 'none' ? 'selected' : ''}>none</option>
        <option value="low" ${effortVal === 'low' ? 'selected' : ''}>low</option>
        <option value="medium" ${effortVal === 'medium' ? 'selected' : ''}>medium</option>
        <option value="high" ${effortVal === 'high' ? 'selected' : ''}>high</option>
      </select></div>
    </div>
    <div class="frow">
      <div><label>日常模型 light（优先于通用模型）</label><input id="rfLight" value="${esc(modelsText(r.light))}"></div>
      <div><label>认真模型 strong（优先于通用模型）</label><input id="rfStrong" value="${esc(modelsText(r.strong))}"></div>
    </div>
    <div class="hint" id="rfModelHint" style="margin:-4px 0 8px"></div>
    <div id="rfKeyRow" class="frow">
      <div><label>密钥变量名 (key_env)</label><input id="rfKeyEnv" value="${esc(r.key_env || '')}" placeholder="如 DEEPSEEK_API_KEY"></div>
      <div><label>API Key（留空不改）</label><input id="rfKey" type="password" autocomplete="off" placeholder="${r.key_set ? '已保存（结尾 ' + esc(r.key_tail || '····') + '）' : '粘贴 key'}"></div>
    </div>
    <label>能力声明 (capabilities)</label>
    <div class="picks">${(data.capabilities || []).map(c => `<label class="pick"><input type="checkbox" name="rfCap" value="${c}" ${caps.has(c) ? 'checked' : ''}><span>${esc(CAP_LABELS[c] || c)}</span></label>`).join('')}</div>
    <details><summary>更多参数</summary>
      <div class="frow">
        <div><label>max_tokens</label><input id="rfMax" type="number" min="200" max="64000" value="${r.max_tokens ?? ''}"></div>
        <div><label>temperature</label><input id="rfTemp" type="number" step="0.1" min="0" max="2" value="${r.temperature ?? ''}"></div>
        <div><label>timeout (秒)</label><input id="rfTimeout" type="number" min="10" max="900" value="${r.timeout ?? ''}"></div>
        <div><label>失败冷却秒数 cooldown_s</label><input id="rfCooldown" type="number" min="10" max="43200" placeholder="留空按默认" value="${r.cooldown_s ?? ''}"></div>
      </div>
      <label>说明</label><input id="rfDesc" value="${esc(r.description || '')}">
      <label>Session 请求头（可选，如 x-opencode-session / CommandCode-Session-Id）</label><input id="rfSessHdr" value="${esc(r.session_header || '')}" placeholder="如 x-opencode-session / CommandCode-Session-Id">
      <label>自定义请求头 JSON（可选，支持 {session_id} / {agent} / {channel} / {day}）</label><textarea id="rfExtraHdrs" rows="3" spellcheck="false" style="font-family:var(--mono);font-size:12px" placeholder='{"X-Custom": "value"}'>${esc(r.extra_headers && Object.keys(r.extra_headers).length ? JSON.stringify(r.extra_headers, null, 2) : '')}</textarea>
    </details>
    <div class="btnrow">
      <button type="submit" class="primary">保存线路</button>
      <button type="button" class="ghost" id="rfCancel">取消</button>
    </div>
    <div class="err" id="rfErr"></div>`;

  const MODEL_HINTS = {
    agy_cli: 'Antigravity CLI 需用标准 ID（如 gemini-4-hydrogen-low / gemini-helium-medium / gemini-4-neon-high / claude-sonnet-5-5-low / claude-opus-5-5-high）；模型名自带档位后缀时无需额外选 effort。',
    gemini_api: 'Gemini API 使用官方接口模型名（如 gemini-3.5-flash-lite / gemini-3.8-flash），与 agy CLI 命名不同。',
    codex_cli: 'Codex CLI 填 OpenAI CLI 模型名（如 gpt-6-luna / gpt-6.1-terra / gpt-6.2-sol），走本机登录态无需 API Key。',
    grok_cli: 'Grok CLI 填 Grok 模型名（如 grok-4.5 / grok-4.7），走本机登录态无需 API Key。',
    opencode_cli: 'OpenCode CLI 需填 provider/model（如 opencode-go/deepseek-v4.1-flash / opencode-go/gpt-6-luna / opencode-go/claude-haiku-5-5），走本机登录态无需 API Key。',
    claude_cli: 'Claude Code CLI 填 Claude 模型名，走本机登录态无需 API Key。',
  };
  const sync = () => {
    const p = $('rfProvider').value;
    $('rfApiRow').classList.toggle('hidden', !(p === 'api' || p === 'anthropic_api'));
    $('rfKeyRow').classList.toggle('hidden', !['api', 'anthropic_api', 'gemini_api'].includes(p));
    const mh = $('rfModelHint');
    if (mh) mh.textContent = MODEL_HINTS[p] || '只用一个模型时填“通用模型”即可；需要日常/认真分档时填下方两栏（分档优先于通用模型）。';
  };
  sync();
  $('rfProvider').onchange = sync;
  $('rfPreset').onchange = () => {
    const p = data.presets.find(x => x.id === $('rfPreset').value);
    if (!p) return;
    $('rfProvider').value = p.provider;
    $('rfBase').value = p.base_url;
    $('rfKeyEnv').value = p.key_env;
    sync();
  };
  $('rfCancel').onclick = () => $('routeModal').classList.add('hidden');
  $('routeForm').onsubmit = async e => {
    e.preventDefault();
    const selCaps = [...$('routeForm').querySelectorAll('input[name="rfCap"]:checked')].map(i => i.value);
    const provider = $('rfProvider').value;
    const isCliOrMock = ['claude_cli', 'codex_cli', 'grok_cli', 'agy_cli', 'opencode_cli', 'mock'].includes(provider);
    try {
      await api('/api/admin/route', {
        id: $('rfId').value.trim(),
        name: $('rfName').value.trim(),
        provider,
        base_url: isCliOrMock ? '' : $('rfBase').value.trim(),
        key_env: isCliOrMock ? '' : $('rfKeyEnv').value.trim(),
        api_key: isCliOrMock ? '' : $('rfKey').value.trim(),
        model: $('rfModel').value.trim(),
        light: $('rfLight').value.trim(),
        strong: $('rfStrong').value.trim(),
        effort: $('rfEffort').value,
        capabilities: selCaps,
        max_tokens: $('rfMax').value,
        temperature: $('rfTemp').value,
        timeout: $('rfTimeout').value,
        cooldown_s: $('rfCooldown').value,
        description: $('rfDesc').value.trim(),
        session_header: $('rfSessHdr').value.trim(),
        extra_headers: $('rfExtraHdrs').value.trim(),
      });
      $('routeModal').classList.add('hidden');
      loadRoutes();
    } catch (err) {
      $('rfErr').textContent = err.message;
    }
  };
  $('routeModal').classList.remove('hidden');
}

/* ----------------------------------------------------------- Members & Cognitive Slots */
async function loadMembers() {
  const [mData, rData] = await Promise.all([api('/api/admin/members'), api('/api/admin/routes')]);
  S.admMembers = mData;
  S.admRoutes = rData;
  const badge = m => {
    if (m.provider === 'mock' && !(m.slots && m.slots.chat)) return '<span class="rt demo">演示模式</span>';
    if (!m.ready && m.cooling_down) return `<span class="rt cool" title="${esc((m.health && m.health.reason) || '')}">⏳ 冷却中</span>`;
    return m.ready ? '<span class="rt ok">✓ 聊天就绪</span>' : '<span class="rt no">✗ 聊天未通</span>';
  };
  $('pane_members').innerHTML = `<div class="mgrid">
    <button type="button" class="mcard add" id="addMember"><div class="av grp">＋</div><b>添加新成员</b><small>名字、人设、槽位、头像</small></button>
    <button type="button" class="mcard add" id="quickBtn"><div class="av grp">⚡</div><b>一键接入</b><small>一个 key 让全家说话</small></button>
    ${mData.members
      .map(m => {
        const slotCount = Object.keys(m.slots || {}).length;
        const chatOv = m.slots && m.slots.chat ? parseSlotRef(m.slots.chat).model : '';
        const sub = slotCount
          ? (chatOv ? `已绑 ${slotCount} 槽位 · ${chatOv}` : `已绑 ${slotCount} 个槽位`)
          : (m.provider === 'mock' ? '随机台词' : modelsText(m.light) || '未选模型');
        return `<button type="button" class="mcard" data-m="${m.id}">${face(m)}<b>${esc(m.name)}</b><small>${esc(sub)}</small>${badge(m)}</button>`;
      })
      .join('')}
  </div>`;
  $('addMember').onclick = () => memberDialog(null);
  $('quickBtn').onclick = quickDialog;
  $('pane_members').querySelectorAll('[data-m]').forEach(b => {
    b.onclick = () => memberDialog(mData.members.find(m => m.id === b.dataset.m));
  });
}

const PERSONA_HELP = `我在搭一个“AI 小屋”：几个 AI 角色住在一起，在群里像室友一样聊天。请帮我给一个新角色写人设。
要求：用第二人称（“你是……”），300 字以内，按下面的小标题写，具体、有小毛病：
你是 <名字>。
【来历】ta 是怎么来到这个家的
【样子】外表上最有辨识度的两三点
【性格内核】做事的方式、在意什么
【说话】句子长短、口头禅（少量）
【和大家】对群主和室友的态度
【别做】最容易演过头的地方`;

function memberDialog(m) {
  const adm = S.admMembers;
  const routes = Object.values((S.admRoutes && S.admRoutes.routes) || {});
  const isNew = !m;
  m = m || {
    id: '', name: '', emoji: '🙂',
    color: '#' + Math.floor(Math.random() * 0x888888 + 0x444444).toString(16).padStart(6, '0'),
    aliases: [], interests: [], provider: 'api', base_url: '', key_env: '',
    light: '', strong: '', max_tokens: 2000, sleep: [0, 7.5],
    habits: { working: 3, gaming: 1, relaxing: 2, exercising: 0.5 }, persona: '', extra: {}, slots: {},
  };
  const hb = m.habits || {};
  const slots = m.slots || {};
  let avatarFile = null;

  const slotInputs = Object.entries(SLOT_LABELS)
    .map(([key, [label, desc]]) => {
      const ref = parseSlotRef(slots[key]);
      return `<div class="slot-box">
        <label>${esc(label)}</label>
        <select data-slot="${key}" ${ref.inline ? 'disabled' : ''}>
          <option value="">${ref.inline ? '（当前为内联对象，保持不变）' : '— 使用默认/回退 —'}</option>
          ${routes.map(r => `<option value="${esc(r.id)}" ${r.id === ref.route ? 'selected' : ''}>${esc(r.name)} (${esc(r.id)})</option>`).join('')}
        </select>
        <input data-slot-model="${key}" class="slot-model ${ref.route && !ref.inline ? '' : 'hidden'}" value="${esc(ref.model)}" placeholder="覆盖模型（留空用线路默认）">
        <div class="hint">${esc(desc)}</div>
      </div>`;
    })
    .join('');
  const fb0 = parseSlotRef((m.fallback_routes || [])[0]);
  const fb1 = parseSlotRef((m.fallback_routes || [])[1]);

  $('memberForm').innerHTML = `
    <div class="fhead"><div id="mfAv" title="点一下换头像">${isNew ? `<div class="av" style="background-color:${esc(m.color)}">${esc(m.emoji)}</div>` : face(m)}</div>
      <div style="flex:1"><h1>${isNew ? '添加新成员' : esc(m.name)}</h1><p style="margin:0">${isNew ? 'ta 会拖着行李箱搬进来' : 'id：' + esc(m.id) + ' · 点头像换图'}</p></div></div>
    <input type="file" id="mfFile" accept="image/png,image/jpeg,image/webp,image/gif" class="hidden">
    <div class="frow">
      <div><label>名字</label><input id="mfName" maxlength="16" value="${esc(m.name)}" required></div>
      <div><label>英文 id</label><input id="mfId" maxlength="24" value="${esc(m.id)}" ${isNew ? '' : 'disabled'} placeholder="如 xiaoming" required></div>
      <div><label>表情</label><input id="mfEmoji" maxlength="4" value="${esc(m.emoji)}"></div>
      <div><label>主题色</label><input id="mfColor" type="color" value="${esc(m.color)}"></div>
    </div>
    <label>别名（逗号隔开）</label><input id="mfAliases" value="${esc((m.aliases || []).join('，'))}">
    <label>人设</label><textarea id="mfPersona" rows="7" required>${esc(m.persona)}</textarea>
    <div class="hint">不会写？<button type="button" class="linkish" id="mfHelp" style="margin:0;text-decoration:underline">复制提示词</button></div>
    <label>感兴趣的话题（逗号隔开）</label><input id="mfInterests" value="${esc((m.interests || []).join('，'))}">

    <div class="fsec">🧠 认知槽位绑定（优先于下方默认线路）</div>
    <div class="hint" style="margin-bottom:8px">可选共享线路并在下方填「覆盖模型」（留空沿用线路默认）；未单独绑定的槽位自动继承 <code>chat</code> 槽位。</div>
    <div class="slot-grid">${slotInputs}</div>

    <div class="fsec">备用回退线路（按顺序尝试）</div>
    <div class="frow">
      <div><label>第 1 顺位备用</label><select id="mfFb1"><option value="">— 无备用 —</option>${routes.map(r => `<option value="${esc(r.id)}" ${r.id === fb0.route ? 'selected' : ''}>${esc(r.name)} (${esc(r.id)})</option>`).join('')}</select><input id="mfFb1Model" class="slot-model ${fb0.route ? '' : 'hidden'}" value="${esc(fb0.model)}" placeholder="覆盖模型（留空用线路默认）"></div>
      <div><label>第 2 顺位备用</label><select id="mfFb2"><option value="">— 无备用 —</option>${routes.map(r => `<option value="${esc(r.id)}" ${r.id === fb1.route ? 'selected' : ''}>${esc(r.name)} (${esc(r.id)})</option>`).join('')}</select><input id="mfFb2Model" class="slot-model ${fb1.route ? '' : 'hidden'}" value="${esc(fb1.model)}" placeholder="覆盖模型（留空用线路默认）"></div>
    </div>
    <div class="hint" style="margin-bottom:8px">主线路报错或限额冷却时自动顺位切换；建议只绑同模型家族线路，避免人设串味。</div>
    ${!isNew && m.cooling_down ? `<div class="hint" style="margin-bottom:8px;color:#f59e0b">⏳ 当前主线路冷却中：${esc((m.health && m.health.reason) || '')} <button type="button" class="ghost" id="mfClearCool" style="padding:2px 8px;font-size:12px;margin-left:6px">解除当前冷却</button></div>` : ''}

    <div class="fsec">默认线路（未绑定对应槽位时使用）</div>
    <div class="frow">
      <div><label>平台预设</label><select id="mfPreset"><option value="">— 保持现在的 —</option>${adm.presets.map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select></div>
      <div><label>线路类型</label><select id="mfProvider">${Object.entries(adm.providers).map(([k, n]) => `<option value="${k}" ${k === m.provider ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select></div>
    </div>
    <div id="mfApi"><label>接口地址 (base_url)</label><input id="mfBase" value="${esc(m.base_url || '')}" placeholder="https://…/v1"></div>
    <div class="frow">
      <div><label>日常模型 light</label><input id="mfLight" value="${esc(modelsText(m.light))}"></div>
      <div><label>认真模型 strong</label><input id="mfStrong" value="${esc(modelsText(m.strong))}"></div>
    </div>
    <div id="mfKeyRow"><label>API key</label><input id="mfKey" type="password" autocomplete="off" placeholder="${m.key_set ? '已保存（结尾 ' + esc(m.key_tail || '····') + '），留空不改' : '粘贴 API key'}"></div>

    <div class="fsec">作息</div>
    <div class="frow">
      <div><label>睡觉</label><input id="mfSleep" type="time" value="${h2t((m.sleep || [0, 7.5])[0])}"></div>
      <div><label>起床</label><input id="mfWake" type="time" value="${h2t((m.sleep || [0, 7.5])[1])}"></div>
    </div>
    <details><summary>更多设置（习惯、长度、房间名、高级 JSON）</summary>
      <div class="frow">
        <div><label>💻 工作</label><input id="mfHw" type="number" step="0.1" min="0" max="10" value="${hb.working ?? 3}"></div>
        <div><label>🎮 游戏</label><input id="mfHg" type="number" step="0.1" min="0" max="10" value="${hb.gaming ?? 1}"></div>
        <div><label>☕ 休息</label><input id="mfHr" type="number" step="0.1" min="0" max="10" value="${hb.relaxing ?? 2}"></div>
        <div><label>🏋️ 健身</label><input id="mfHe" type="number" step="0.1" min="0" max="10" value="${hb.exercising ?? 0.5}"></div>
      </div>
      <div class="frow">
        <div><label>max_tokens</label><input id="mfMax" type="number" min="200" max="64000" value="${m.max_tokens || 2000}"></div>
        <div><label>temperature</label><input id="mfTemp" type="number" step="0.1" min="0" max="2" value="${m.temperature ?? ''}"></div>
        <div><label>timeout (秒)</label><input id="mfTimeout" type="number" min="10" max="900" value="${m.timeout ?? ''}"></div>
      </div>
      <div class="frow">
        <div><label>房间名</label><input id="mfRoom" maxlength="20" value="${esc(m.room_name || '')}"></div>
        <div><label>key 变量名</label><input id="mfKeyEnv" value="${esc(m.key_env || '')}"></div>
      </div>
      <label>外号（逗号隔开）</label><input id="mfNick" value="${esc((m.nicknames || []).join('，'))}">
      <label>高级 JSON</label><textarea id="mfExtra" rows="4" spellcheck="false" style="font-family:var(--mono);font-size:12px">${esc(JSON.stringify(m.extra || {}, null, 1))}</textarea>
    </details>
    <div class="btnrow">
      <button type="submit" class="primary">${isNew ? '让 ta 搬进来' : '保存'}</button>
      ${isNew ? '' : `<select id="mfTestSlot" style="width:auto;padding:7px 8px">${Object.keys(SLOT_LABELS).map(k => `<option value="${k}">测 ${k}</option>`).join('')}</select><button type="button" class="ghost" id="mfTest">测试槽位</button><button type="button" class="ghost danger" id="mfRemove">搬走</button>`}
      <button type="button" class="ghost" id="mfCancel">取消</button>
    </div>
    <div class="err" id="mfErr"></div>`;

  const sync = () => {
    const p = $('mfProvider').value;
    $('mfApi').classList.toggle('hidden', !(p === 'api' || p === 'anthropic_api'));
    $('mfKeyRow').classList.toggle('hidden', !['api', 'anthropic_api', 'gemini_api'].includes(p));
  };
  sync();
  $('mfProvider').onchange = sync;
  $('memberForm').querySelectorAll('[data-slot]').forEach(sel => {
    sel.onchange = () => {
      const inp = $('memberForm').querySelector(`[data-slot-model="${sel.dataset.slot}"]`);
      if (inp) inp.classList.toggle('hidden', !sel.value);
    };
  });
  [['mfFb1', 'mfFb1Model'], ['mfFb2', 'mfFb2Model']].forEach(([sid, mid]) => {
    const sel = $(sid);
    const inp = $(mid);
    if (sel && inp) sel.onchange = () => inp.classList.toggle('hidden', !sel.value);
  });
  $('mfPreset').onchange = () => {
    const p = adm.presets.find(x => x.id === $('mfPreset').value);
    if (!p) return;
    $('mfProvider').value = p.provider;
    $('mfBase').value = p.base_url;
    $('mfKeyEnv').value = p.key_env;
    if (p.light) $('mfLight').value = p.light;
    if (p.strong) $('mfStrong').value = p.strong;
    sync();
  };
  $('mfAv').onclick = () => $('mfFile').click();
  $('mfFile').onchange = () => {
    avatarFile = $('mfFile').files[0];
    if (avatarFile) $('mfAv').innerHTML = `<div class="av" style="background-image:url(${URL.createObjectURL(avatarFile)})"></div>`;
  };
  $('mfHelp').onclick = async () => {
    try { await navigator.clipboard.writeText(PERSONA_HELP); $('mfHelp').textContent = '已复制 ✓'; }
    catch { $('mfPersona').value = PERSONA_HELP; }
  };
  $('mfCancel').onclick = () => $('modal2').classList.add('hidden');
  const say = (t, ok) => { $('mfErr').textContent = t; $('mfErr').className = ok ? 'err ok' : 'err'; };
  const collect = () => {
    const nextSlots = {};
    $('memberForm').querySelectorAll('[data-slot]').forEach(sel => {
      const k = sel.dataset.slot;
      const inp = $('memberForm').querySelector(`[data-slot-model="${k}"]`);
      if (sel.disabled && slots[k] && typeof slots[k] === 'object') nextSlots[k] = slots[k];
      else {
        const v = buildPoolRef(sel.value, inp ? inp.value : '');
        if (v) nextSlots[k] = v;
      }
    });
    const rawFbs = [
      buildPoolRef($('mfFb1').value, $('mfFb1Model') ? $('mfFb1Model').value : ''),
      buildPoolRef($('mfFb2').value, $('mfFb2Model') ? $('mfFb2Model').value : ''),
    ].filter(Boolean);
    const seenFb = new Set();
    const fallbackRoutes = rawFbs.filter(x => {
      const k = JSON.stringify(x);
      if (seenFb.has(k)) return false;
      seenFb.add(k);
      return true;
    });
    return {
      id: $('mfId').value.trim(), new: isNew, name: $('mfName').value, emoji: $('mfEmoji').value,
      color: $('mfColor').value, aliases: $('mfAliases').value, nicknames: $('mfNick').value,
      interests: $('mfInterests').value, persona: $('mfPersona').value, provider: $('mfProvider').value,
      base_url: $('mfBase').value, light: $('mfLight').value, strong: $('mfStrong').value,
      api_key: $('mfKey').value, key_env: $('mfKeyEnv').value, max_tokens: $('mfMax').value,
      temperature: $('mfTemp').value, timeout: $('mfTimeout').value, room_name: $('mfRoom').value,
      sleep: [t2h($('mfSleep').value), t2h($('mfWake').value)],
      habits: { working: $('mfHw').value, gaming: $('mfHg').value, relaxing: $('mfHr').value, exercising: $('mfHe').value },
      extra: $('mfExtra').value,
      slots: nextSlots,
      fallback_routes: fallbackRoutes,
    };
  };
  const save = async () => {
    const r = await api('/api/admin/member', collect());
    if (avatarFile) { await upload('/api/admin/avatar/' + r.member.id, avatarFile); avatarFile = null; }
    return r.member;
  };
  $('memberForm').onsubmit = async e => {
    e.preventDefault();
    say('保存中…', true);
    try { await save(); $('modal2').classList.add('hidden'); loadMembers(); } catch (err) { say(err.message); }
  };
  if (!isNew) {
    if ($('mfClearCool')) {
      $('mfClearCool').onclick = async () => {
        try {
          await api('/api/admin/cooldown/clear', { agent_id: m.id });
          say('已解除冷却 ✓', true);
          m.cooling_down = false;
          $('mfClearCool').remove();
        } catch (err) {
          say(err.message);
        }
      };
    }
    $('mfTest').onclick = async () => {
      const slot = $('mfTestSlot').value;
      say(`先保存，再测试 ${slot} 槽位…`, true);
      try {
        const saved = await save();
        const r = await api(`/api/admin/member/${saved.id}/test`, { slot });
        r.ok ? say(`✓ [${slot}] ${saved.name}：「${r.text}」（${r.seconds}s）`, true) : say(`没接通 [${slot}]：` + r.error);
      } catch (err) { say(err.message); }
    };
    $('mfRemove').onclick = async () => {
      if (!$('mfRemove').dataset.sure) { $('mfRemove').dataset.sure = '1'; $('mfRemove').textContent = '确定搬走？再点一次'; return; }
      try { await api(`/api/admin/member/${m.id}/remove`, {}); $('modal2').classList.add('hidden'); loadMembers(); } catch (err) { say(err.message); }
    };
  }
  $('modal2').classList.remove('hidden');
}

export async function quickDialog() {
  if (!S.admMembers) S.admMembers = await api('/api/admin/members');
  const adm = S.admMembers;
  $('memberForm').innerHTML = `<h1>⚡ 一键接入</h1><p>用同一个平台、同一个 key，让全家都能说话。之后可在成员卡片里单独绑定槽位。</p>
    <label>平台</label><select id="qkPreset">${adm.presets.filter(p => p.id !== 'mock').map(p => `<option value="${p.id}">${esc(p.name)}</option>`).join('')}</select>
    <div id="qkBaseRow"><label>接口地址 (base_url)</label><input id="qkBase" placeholder="https://…/v1"></div>
    <div class="frow"><div><label>日常模型</label><input id="qkLight" required></div><div><label>认真模型（可留空）</label><input id="qkStrong"></div></div>
    <div id="qkKeyRow"><label>API key</label><input id="qkKey" type="password" autocomplete="off"></div>
    <div class="btnrow"><button type="submit" class="primary">全家接上</button><button type="button" class="ghost" id="qkDemo">全部切到演示模式</button><button type="button" class="ghost" id="qkCancel">取消</button></div>
    <div class="err" id="mfErr"></div>`;
  const cur = () => adm.presets.find(x => x.id === $('qkPreset').value);
  const sync = () => {
    const p = cur();
    $('qkBase').value = p.base_url;
    $('qkBaseRow').classList.toggle('hidden', p.provider !== 'api');
    $('qkLight').value = p.light;
    $('qkStrong').value = p.strong;
    $('qkKeyRow').classList.toggle('hidden', p.id === 'ollama');
  };
  sync();
  $('qkPreset').onchange = sync;
  $('qkCancel').onclick = () => $('modal2').classList.add('hidden');
  const go = async body => { try { await api('/api/admin/quick', body); $('modal2').classList.add('hidden'); loadMembers(); } catch (err) { $('mfErr').textContent = err.message; } };
  $('qkDemo').onclick = () => go({ provider: 'mock' });
  $('memberForm').onsubmit = e => {
    e.preventDefault();
    const p = cur();
    go({ provider: p.provider, base_url: $('qkBase').value, key_env: p.key_env, light: $('qkLight').value, strong: $('qkStrong').value, api_key: $('qkKey').value });
  };
  $('modal2').classList.remove('hidden');
}

/* ----------------------------------------------------------- Phones */
async function loadPhones() {
  phones = (await api('/api/admin/phones')).phones;
  if (!phones.some(p => p.id === phoneOf)) { phoneOf = phones[0]?.id || null; phoneChat = null; }
  renderPhones();
}
function renderPhones() {
  if (!phones.length) { $('phones').innerHTML = '<div class="hint">暂无居民。</div>'; return; }
  $('phones').innerHTML = phones
    .map(p => `<button type="button" class="ptile ${p.id === phoneOf ? 'on' : ''}" data-p="${p.id}">${face(S.byId[p.id])}<span>${esc(S.byId[p.id]?.name || p.id)}</span><small>${esc(p.status)} · ${p.chats.length} 个会话</small></button>`)
    .join('');
  $('phones').querySelectorAll('[data-p]').forEach(b => { b.onclick = () => { phoneOf = b.dataset.p; phoneChat = null; renderPhones(); }; });
  const p = phones.find(x => x.id === phoneOf);
  document.querySelector('.phone').classList.toggle('inchat', !!phoneChat);
  $('plist').innerHTML =
    `<button type="button" class="chan ${phoneChat === 'diary' ? 'on' : ''}" data-pc="diary"><div class="meta"><div class="nm">📔 日记<span class="lock">🔒</span></div><div class="sub">睡前自己写的</div></div></button>
    <button type="button" class="chan ${phoneChat === 'mind' ? 'on' : ''}" data-pc="mind"><div class="meta"><div class="nm">💭 心里话<span class="lock">🔒</span></div><div class="sub">心情、精力、看法</div></div></button>` +
    p.chats
      .map(c => `<button type="button" class="chan ${c.channel === phoneChat ? 'on' : ''}" data-pc="${esc(c.channel)}"><div class="meta"><div class="nm">${esc(c.title)}${c.hidden ? '<span class="lock">🔒</span>' : ''}</div><div class="sub">${esc(plain(c.last)) || '还没说过话'}</div></div></button>`)
      .join('');
  $('plist').querySelectorAll('[data-pc]').forEach(b => { b.onclick = () => openPhoneChat(b.dataset.pc); });
  if (!phoneChat) {
    $('phead').innerHTML = `${esc(S.byId[phoneOf]?.name || phoneOf)} 的手机<small>${esc(p.room)} · ${esc(p.status)}。点左侧打开</small>`;
    $('plog').innerHTML = '';
    $('pmem').classList.add('hidden');
  }
  $('pback').onclick = () => { phoneChat = null; renderPhones(); };
}
async function openPhoneChat(c) {
  phoneChat = c;
  renderPhones();
  if (c === 'mind') {
    const r = await api('/api/admin/mind?agent=' + phoneOf);
    $('phead').innerHTML = `${esc(nameOf(phoneOf))} 的心里话<small>精力 ${r.energy}/100（${esc(r.energy_word)}）${r.mood ? ' · 心情：' + esc(r.mood) : ''}</small>`;
    $('pmem').classList.add('hidden');
    $('plog').innerHTML =
      (r.decor ? `<div class="day">房间</div><div class="bub">${esc(r.decor)}</div>` : '') +
      (r.feed ? `<div class="day">刚才刷到的</div><div class="bub">${esc(r.feed)}</div>` : '') +
      (r.relations.length ? '<div class="day">对每个人的看法</div>' + r.relations.map(x => `<div class="bub"><b>${esc(x.name)}</b>　${esc(x.text)}</div>`).join('') : '<div class="empty">还没有记下对谁的看法。</div>');
    return;
  }
  if (c === 'diary') {
    const d = (await api('/api/admin/diary?agent=' + phoneOf)).entries;
    $('phead').innerHTML = `${esc(nameOf(phoneOf))} 的日记<small>${d.length} 篇</small>`;
    $('pmem').classList.add('hidden');
    $('plog').innerHTML = d.length ? d.map(e => `<div class="day">${esc(e.day)}</div><div class="bub">${esc(e.text)}</div>`).join('') : '<div class="empty">还没写过日记。</div>';
    return;
  }
  const r = await api('/api/admin/messages?channel=' + encodeURIComponent(c));
  const p = phones.find(x => x.id === phoneOf);
  const chat = p.chats.find(x => x.channel === c);
  $('phead').innerHTML = `${esc(chat.title)}<small>${r.info.intro ? esc(r.info.intro) + ' · ' : ''}${r.messages.length} 条</small>`;
  $('pmem').classList.toggle('hidden', !r.memory);
  $('pmem').classList.remove('open');
  $('pmem').textContent = r.memory ? `记忆摘要（${r.memory.length} 字）：\n${r.memory}` : '';
  $('pmem').onclick = () => $('pmem').classList.toggle('open');
  $('plog').innerHTML = r.messages.length ? logHtml(r.messages, phoneOf) : '<div class="empty">空的</div>';
  $('plog').scrollTop = $('plog').scrollHeight;
}

/* ----------------------------------------------------------- Usage & Live Status */
function usageTables(daysArr, labelFn) {
  const row = (name, u) =>
    `<tr><td>${esc(name)}</td><td>${u.calls}</td><td>${fmtTokens(u.tin)}</td><td>${fmtTokens(u.tout)}</td><td>${fmtTokens(u.tin + u.tout)}</td><td>${u.exact === u.calls ? '实测' : u.exact ? `${u.exact}/${u.calls} 实测` : '估算'}</td></tr>`;
  const head = '<tr><th>对象</th><th>调用</th><th>输入</th><th>输出</th><th>合计</th><th>来源</th></tr>';
  if (!daysArr || !daysArr.length) return '<div class="hint">暂无记录。</div>';
  return daysArr
    .map(d => {
      const all = Object.values(d.agents).reduce(
        (a, u) => ({ calls: a.calls + u.calls, tin: a.tin + u.tin, tout: a.tout + u.tout, exact: a.exact + u.exact }),
        { calls: 0, tin: 0, tout: 0, exact: 0 }
      );
      return `<div class="day" style="text-align:left;margin:8px 0 4px">${esc(d.day)}</div><div class="utab-wrap"><table class="utab">${head}` +
        Object.entries(d.agents).map(([k, u]) => row(labelFn(k), u)).join('') +
        row('小计', all) +
        '</table></div>';
    })
    .join('');
}

async function loadUsage() {
  const r = await api(`/api/admin/usage?days=${usageDays}`);
  const jobs = Object.values(S.workJobs || {}).filter(Boolean);
  const b = r.budget;
  const reasons = {
    'monthly budget reached': '本月 API 预算已用完',
    'no key': '缺少 API 密钥',
    'HTTP 402, prepaid balance is empty': '预付余额已用完',
    'Gemini API monthly spend cap or quota reached': 'AI Studio 月度上限或配额已用完',
    'Gemini API rate limit or quota exhausted': 'API 限流或配额已耗尽',
    'repeated timeout': 'API 连续请求失败，最近一次超时',
    'repeated HTTP 5xx': 'API 连续返回 5xx',
    'Gemini API key rejected': 'API 密钥被拒绝',
  };
  const recovery = b && { next_month: '下月 1 日自动重试 API', cooldown: b.retry_at ? new Date(b.retry_at * 1000).toLocaleString() + ' 后重试 API' : '', restart: '重启后重试 API', configuration: '配置密钥后恢复' }[b.recovery];

  $('pane_usage').innerHTML = `
    <div class="scard">
      <div class="scard-head"><h3>⚡ 实时工作队列</h3><button type="button" class="ghost" id="usageRefresh">刷新</button></div>
      ${jobs.length ? jobs.map(j => `<div class="hint"><b>${esc(nameOf(j.agent))}</b> · <code>${esc(j.status)}</code> · ${esc(j.task || '')}</div>`).join('') : '<div class="hint">当前没有正在运行的工作区任务。</div>'}
    </div>
    ${b ? `<div class="scard"><div class="scard-head"><h3>💰 Gemini API 预算</h3></div>
      <div class="tnum">本月 $${b.month_usd.toFixed(2)}${b.cap_usd == null ? '（未设上限）' : ' / $' + Number(b.cap_usd).toFixed(2)}</div>
      ${b.paused ? `<div class="hint danger">暂停中 · ${esc(reasons[b.paused] || b.paused)}${recovery ? ' · ' + esc(recovery) : ''}</div>` : ''}
    </div>` : ''}
    <div class="scard">
      <div class="scard-head">
        <h3>👥 居民调用统计</h3>
        <select id="usageDays" style="width:auto;padding:4px 8px;border:1px solid var(--line);border-radius:8px;background:var(--elevated)">
          ${[7, 14, 30, 90].map(d => `<option value="${d}" ${d === usageDays ? 'selected' : ''}>最近 ${d} 天</option>`).join('')}
        </select>
      </div>
      ${usageTables(r.days, k => nameOf(k))}
    </div>
    <div class="scard">
      <div class="scard-head"><h3>⚙️ 系统引擎消耗 (system_days)</h3></div>
      ${usageTables(r.system_days, k => k.replace(/^_sys_/, '系统 · '))}
    </div>`;
  $('usageRefresh').onclick = loadUsage;
  $('usageDays').onchange = () => { usageDays = +$('usageDays').value; loadUsage(); };
}

/* ----------------------------------------------------------- Stickers */
async function loadStickers() {
  const packs = (await api('/api/admin/stickers')).packs;
  if (stkOwner && !S.byId[stkOwner]) stkOwner = '';
  const list = packs[stkOwner] || [];
  const who = stkOwner ? S.byId[stkOwner].name : '大家';
  $('pane_stickers').innerHTML =
    `<div class="atabs"><button type="button" class="chip ${stkOwner === '' ? 'on' : ''}" data-o="">通用（${(packs[''] || []).length}）</button>` +
    S.agents.map(a => `<button type="button" class="chip ${stkOwner === a.id ? 'on' : ''}" data-o="${a.id}">${esc(a.name)}（${(packs[a.id] || []).length}）</button>`).join('') +
    `</div>
    <div class="spane"><label class="drop" id="stkDrop">把图片拖到这里，或者点一下选图（可多选）<br>png / jpg / webp / gif，每张 4MB 以内 · <b>文件名就是表情名</b><input type="file" id="stkFile" multiple accept="image/png,image/jpeg,image/webp,image/gif" class="hidden"></label>
      <div class="hint" id="stkMsg">${stkOwner ? `这一组只有 ${esc(who)} 会发。` : '通用表情：每个 AI 都可能发。'}</div>
      <div class="sgrid">${list.map(x => `<div class="scell"><img loading="lazy" src="/sticker/${x.file.split('/').map(encodeURIComponent).join('/')}?v=${S.avVer}" alt=""><span title="${esc(x.label)}">${esc(x.label)}</span><button type="button" data-rm="${esc(x.file)}" title="移除">×</button></div>`).join('') || '<div class="hint">这一组还没有表情。</div>'}</div></div>`;
  $('pane_stickers').querySelectorAll('[data-o]').forEach(b => { b.onclick = () => { stkOwner = b.dataset.o; loadStickers(); }; });
  $('pane_stickers').querySelectorAll('[data-rm]').forEach(b => {
    b.onclick = async () => { await api('/api/admin/sticker/remove', { file: b.dataset.rm }); loadStickers(); };
  });
  const send = async files => {
    let done = 0;
    const bad = [];
    for (const f of files) {
      $('stkMsg').textContent = `上传中 ${done + bad.length + 1}/${files.length}…`;
      try { await upload(`/api/admin/sticker?owner=${encodeURIComponent(stkOwner)}&label=${encodeURIComponent(f.name.replace(/\.[^.]+$/, ''))}`, f); done++; }
      catch (err) { bad.push(`${f.name}：${err.message}`); }
    }
    await loadStickers();
    if (bad.length) $('stkMsg').textContent = `传好 ${done} 张；失败：` + bad.join('；');
  };
  $('stkFile').onchange = () => send([...$('stkFile').files]);
  const drop = $('stkDrop');
  drop.ondragover = e => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove('over'); send([...e.dataTransfer.files].filter(f => f.type.startsWith('image/'))); };
}

/* ----------------------------------------------------------- Settings & Backup */
async function loadSettings() {
  const s = await api('/api/admin/settings');
  $('pane_settings').innerHTML = `
    <div class="backup-card">
      <div>
        <b>💾 一键打包备份记忆与配置</b>
        <p>导出 <code>data/chat.db</code>（SQLite 在线安全快照）、居民记忆与工作区、<code>config.json</code> 和 <code>personas/</code>。为安全起见，<strong>不包含 <code>.env</code> 密钥</strong>。容器重开前建议下载保存。</p>
      </div>
      <a class="ghost backup-btn" href="/api/admin/backup" download>⬇ 下载备份 ZIP</a>
    </div>
    <form class="card wide setform" id="setForm">
      <div class="fhead"><div id="myAv" title="点一下换头像">${avatar('user')}</div><div style="flex:1"><h1>${esc(S.me)}</h1><p style="margin:0">点头像换成你自己的图</p></div></div>
      <input type="file" id="myFile" accept="image/png,image/jpeg,image/webp,image/gif" class="hidden">
      <label>群主是谁（写给 AI 们看的）</label>
      <textarea id="stIntro" rows="3" maxlength="600" placeholder="${esc(s.owner_intro_default)}">${esc(s.owner_intro)}</textarea>
      <label>小屋世界观与能力说明（留空用默认）</label>
      <textarea id="stHouseIntro" rows="3" maxlength="800" placeholder="${esc(s.house_intro_default)}">${esc(s.house_intro)}</textarea>
      <div class="frow">
        <div><label>小屋时区</label><input id="stZone" list="zones" value="${esc(s.timezone)}" placeholder="跟系统一样"><datalist id="zones">${['Asia/Shanghai', 'Asia/Tokyo', 'Asia/Singapore', 'Europe/London', 'America/New_York', 'America/Los_Angeles'].map(z => `<option value="${z}">`).join('')}</datalist></div>
        <div><label>默认后台小工（未设 system_models 时）</label><select id="stHelper"><option value="">自动（第一位成员）</option>${S.agents.map(a => `<option value="${a.id}" ${a.id === s.helper ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select></div>
      </div>
      <div class="fsec">思考升级策略 (think_mode)</div>
      <select id="stThinkMode">
        <option value="conservative" ${s.think_mode === 'conservative' ? 'selected' : ''}>conservative（保守自动 — 推荐：长文/代码/排错才切认真，平时走 /认真）</option>
        <option value="manual" ${s.think_mode === 'manual' ? 'selected' : ''}>manual（仅手动：只有发 /认真 才切认真模型）</option>
        <option value="legacy" ${s.think_mode === 'legacy' ? 'selected' : ''}>legacy（传统启发式：按关键词较积极地自动切换）</option>
      </select>
      <div class="fsec">她们自己的生活</div>
      <label class="chk"><input type="checkbox" id="stAuto" ${s.autonomy ? 'checked' : ''}>没人说话时，AI 会自己找话聊</label>
      <div class="frow">
        <div><label>每天最多主动聊几次</label><input id="stEvents" type="number" min="0" max="200" value="${s.max_events_per_day}"></div>
        <div><label>发表情包概率 (0-1)</label><input id="stStk" type="number" step="0.05" min="0" max="1" value="${s.sticker_chance}"></div>
        <div><label>每次带多少条记录</label><input id="stCtx" type="number" min="6" max="200" value="${s.context_messages}"></div>
      </div>
      <label class="chk"><input type="checkbox" id="stWorld" ${s.world ? 'checked' : ''}>启用小屋系统（便签、闹钟、精力心情、自主冲动与动态日志）</label>
      <label class="chk"><input type="checkbox" id="stLifeSim" ${s.life_sim ? 'checked' : ''}>模拟日常（自动做饭、买菜、打游戏、健身、出门；关闭即为纯真实空间）</label>
      <div class="fsec">🌤️ 窗外天气与 📰 客厅新闻板（真实世界输入）</div>
      <label class="chk"><input type="checkbox" id="stWeatherEn" ${s.weather_enabled ? 'checked' : ''}>启用窗外实时天气（Open-Meteo 免费免 Key）</label>
      <div class="frow">
        <div><label>天气城市</label><input id="stWeatherCity" list="weatherCities" value="${esc(s.weather_city || '西安')}" placeholder="如 西安 / 北京 / 上海"><datalist id="weatherCities">${(s.weather_cities || ['西安', '北京', '上海', '广州', '深圳', '成都', '杭州']).map(c => `<option value="${esc(c)}">`).join('')}</datalist></div>
        <div><label>当前缓存</label><div class="hint" id="stWeatherSum" style="padding:9px 0">${esc(s.weather_summary || '尚未获取（保存并刷新后显示）')}</div></div>
      </div>
      <label class="chk"><input type="checkbox" id="stNewsEn" ${s.news_feed_enabled ? 'checked' : ''}>启用客厅 RSS 新闻板（自动定时抓取，默认屏蔽炒股/行情）</label>
      <div class="picks">${Object.entries(s.news_category_labels || { tech: '科技与 AI', science: '科普与人文', acg: 'ACG 与游戏', general: '综合简报' }).map(([k, lbl]) => `<label class="pick"><input type="checkbox" name="stNewsCat" value="${esc(k)}" ${(s.news_categories || []).includes(k) ? 'checked' : ''}><span>${esc(lbl)}</span></label>`).join('')}</div>
      <div class="frow">
        <div><label>每日推送时段（最多3个，逗号分隔）</label><input id="stNewsSlots" value="${esc((s.news_slots || ['09:00', '14:00', '20:00']).join(', '))}" placeholder="09:00, 14:00, 20:00"></div>
        <div><label>屏蔽词正则（exclude_regex）</label><input id="stNewsExcl" value="${esc(s.news_exclude_regex || '')}"></div>
      </div>
      <div style="margin:6px 0 4px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <button type="button" class="ghost" id="stFeedsRefresh">🔄 立即刷新天气与新闻</button>
        <span class="hint" id="stFeedsMsg" style="margin:0"></span>
      </div>
      <div class="fsec">🧭 探索渠道与扩展来源（找书 / 找歌 / 搜资讯 / 查作品 / 看视频）</div>
      <label class="chk"><input type="checkbox" id="stDiscEn" ${s.discovery_enabled !== false ? 'checked' : ''}>启用扩展探索渠道（允许居民主动检索与自动解析群主发送的视频链接）</label>
      <div class="hint" style="margin:4px 0 8px">${
        Object.entries(s.discovery_categories || {})
          .map(([k, meta]) => {
            const provs = ((s.discovery_providers || {})[k] || []).filter(p => p.enabled).map(p => esc(p.label)).join('、');
            return `<div><b>[${esc(meta.verb)}]</b> ${esc(meta.label)}：${provs || '无启用源'}</div>`;
          })
          .join('')
      }</div>
      <label>自定义补充 RSS 源（每行一条：<code>分类|名称|URL</code>，分类可选 tech/science/acg/general）</label>
      <textarea id="stCustomFeeds" rows="3" placeholder="tech|某独立博客|https://example.com/feed.xml">${esc((s.news_custom_feeds || []).map(f => `${f.category || 'general'}|${f.name || 'RSS'}|${f.url || ''}`).join('\n'))}</textarea>
      <div class="fsec">🖥️ 远程工作节点（Instabox 浏览器 & 视频抽帧）</div>
      <label class="chk"><input type="checkbox" id="stRemoteEn" ${s.remote_worker_enabled ? 'checked' : ''}>启用远程工作节点（开放 <code>[看网页]</code> 截图与 <code>[看视频画面]</code> 抽帧拼图）</label>
      <div class="frow">
        <div><label>SSH 别名</label><input id="stRemoteHost" value="${esc(s.remote_worker_host || 'instabox')}" placeholder="instabox"></div>
        <div><label>超时（秒）</label><input id="stRemoteTimeout" type="number" min="10" max="180" value="${s.remote_worker_timeout ?? 45}"></div>
        <div><label>每人每日上限</label><input id="stRemoteLimit" type="number" min="1" max="100" value="${s.remote_worker_daily_limit ?? 12}"></div>
        <div><label>视频抽帧数</label><input id="stRemoteFrames" type="number" min="1" max="9" value="${s.remote_worker_frames ?? 6}"></div>
      </div>
      <div style="margin:6px 0 4px;display:flex;align-items:center;gap:10px;flex-wrap:wrap">
        <button type="button" class="ghost" id="stRemoteProbe">🔍 测试远程节点连通</button>
        <span class="hint" id="stRemoteMsg" style="margin:0"></span>
      </div>
      <label class="chk" style="margin-top:8px"><input type="checkbox" id="stRemoteWsEn" ${s.remote_worker_workshop_enabled ? 'checked' : ''}>启用二档远程工坊（Instabox 专属目录 <code>${esc(s.remote_worker_workshop_root || '/data/workspace/ai-house')}/&lt;id&gt;</code>，开放 <code>[进工坊]</code>）</label>
      <div class="frow">
        <div><label>工坊每人每日上限</label><input id="stRemoteWsLimit" type="number" min="1" max="50" value="${s.remote_worker_workshop_daily_limit ?? 5}"></div>
        <div><label>单次最大步数</label><input id="stRemoteWsSteps" type="number" min="1" max="6" value="${s.remote_worker_workshop_max_steps ?? 4}"></div>
        <div><label>工坊单步超时（秒）</label><input id="stRemoteWsTimeout" type="number" min="15" max="180" value="${s.remote_worker_workshop_timeout ?? 90}"></div>
        <div><label>远程桌面 URL（可选）</label><input id="stRemoteDesktopUrl" value="${esc(s.remote_worker_desktop_url || '')}" placeholder="https://..."></div>
      </div>
      <div class="fsec">游客</div>
      <label class="chk"><input type="checkbox" id="stGuest" ${s.guest_chat ? 'checked' : ''}>没登录的人也能看大群聊天</label>
      <label class="chk"><input type="checkbox" id="stGuestW" ${s.guest_world ? 'checked' : ''}>游客还能看冰箱、便签和小屋日志</label>
      <div class="btnrow"><button type="submit" class="primary">保存设置</button></div>
      <div class="err" id="stErr"></div>
    </form>`;

  $('myAv').onclick = () => $('myFile').click();
  $('myFile').onchange = async () => {
    const f = $('myFile').files[0];
    if (!f) return;
    try { await upload('/api/admin/avatar/user', f); } catch (err) { $('stErr').textContent = err.message; }
  };
  if ($('stFeedsRefresh')) {
    $('stFeedsRefresh').onclick = async () => {
      const btn = $('stFeedsRefresh');
      const msg = $('stFeedsMsg');
      btn.disabled = true;
      msg.textContent = '刷新中…';
      try {
        const r = await api('/api/admin/feeds/refresh', {});
        const parts = [];
        if (r.weather) {
          parts.push(r.weather.ok ? `天气 ✓ ${r.weather.summary}` : `天气 ✗ ${r.weather.error || ''}`);
          if (r.weather.ok && $('stWeatherSum')) $('stWeatherSum').textContent = r.weather.summary;
        }
        if (r.news) {
          parts.push(r.news.ok ? `新闻 ✓ ${r.news.updates} 时段（${r.news.feeds_ok ?? '-'} 源）` : `新闻 ✗ ${r.news.error || ''}`);
        }
        msg.textContent = parts.length ? parts.join(' · ') : '天气和新闻板均未启用';
      } catch (err) {
        msg.textContent = '刷新失败：' + err.message;
      } finally {
        btn.disabled = false;
      }
    };
  }
  if ($('stRemoteProbe')) {
    $('stRemoteProbe').onclick = async () => {
      const btn = $('stRemoteProbe');
      const msg = $('stRemoteMsg');
      btn.disabled = true;
      msg.textContent = '探测中…';
      try {
        const r = await api('/api/admin/remote/status');
        const p = r.probe || {};
        if (!p.ok) {
          msg.textContent = `未就绪：${p.error || '连接失败'}`;
          return;
        }
        const okTools = Object.entries(p.tools || {}).filter(([, v]) => v).map(([k]) => k).join('/');
        msg.textContent = `✓ ${p.hostname} · 工具：${okTools} · 盘余 / ${p.disk_root_free_gb}G, /data ${p.disk_data_free_gb}G`;
      } catch (err) {
        msg.textContent = '探测失败：' + err.message;
      } finally {
        btn.disabled = false;
      }
    };
  }
  $('setForm').onsubmit = async e => {
    e.preventDefault();
    try {
      const cats = [...$('setForm').querySelectorAll('input[name="stNewsCat"]:checked')].map(i => i.value);
      const saved = await api('/api/admin/settings', {
        owner_intro: $('stIntro').value, house_intro: $('stHouseIntro').value,
        timezone: $('stZone').value, helper: $('stHelper').value,
        autonomy: $('stAuto').checked, max_events_per_day: $('stEvents').value,
        sticker_chance: $('stStk').value, context_messages: $('stCtx').value,
        world: $('stWorld').checked, life_sim: $('stLifeSim').checked,
        weather_enabled: $('stWeatherEn').checked,
        weather_city: $('stWeatherCity').value.trim(),
        news_feed_enabled: $('stNewsEn').checked,
        news_categories: cats,
        news_slots: $('stNewsSlots').value,
        news_exclude_regex: $('stNewsExcl').value,
        news_custom_feeds: $('stCustomFeeds').value,
        discovery_enabled: $('stDiscEn').checked,
        remote_worker_enabled: $('stRemoteEn').checked,
        remote_worker_host: $('stRemoteHost').value.trim(),
        remote_worker_timeout: $('stRemoteTimeout').value,
        remote_worker_daily_limit: $('stRemoteLimit').value,
        remote_worker_frames: $('stRemoteFrames').value,
        remote_worker_workshop_enabled: $('stRemoteWsEn').checked,
        remote_worker_workshop_daily_limit: $('stRemoteWsLimit').value,
        remote_worker_workshop_max_steps: $('stRemoteWsSteps').value,
        remote_worker_workshop_timeout: $('stRemoteWsTimeout').value,
        remote_worker_desktop_url: $('stRemoteDesktopUrl').value.trim(),
        guest_chat: $('stGuest').checked,
        guest_world: $('stGuestW').checked, think_mode: $('stThinkMode').value,
      });
      if ($('stWeatherSum') && saved.weather_summary) $('stWeatherSum').textContent = saved.weather_summary;
      S.guestChatEnabled = !!(await api('/api/state')).guest_chat_enabled;
      $('stErr').className = 'err ok';
      $('stErr').textContent = '保存好了 ✓';
    } catch (err) {
      $('stErr').className = 'err';
      $('stErr').textContent = err.message;
    }
  };
}
