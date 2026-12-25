import { $, api, esc, fmtBytes, ACT_TEXT } from './api.js';
import { S, face } from './state.js';

let hooks = { onDM: () => {} };
export function bindSpaceHooks(h) { hooks = { ...hooks, ...h }; }

export function showFileModal(title, meta, content, { binary = false, truncated = false } = {}) {
  $('fmTitle').textContent = title;
  $('fmMeta').textContent = meta + (truncated ? ' · 内容超过 64KB，已截断' : '');
  if (binary) {
    $('fmBody').innerHTML = '<div class="empty">这是二进制文件，暂不支持文本预览。</div>';
    $('fmCopy').classList.add('hidden');
  } else {
    $('fmBody').innerHTML = `<pre>${esc(content)}</pre>`;
    $('fmCopy').classList.remove('hidden');
    $('fmCopy').textContent = '复制内容';
    $('fmCopy').onclick = async () => {
      try {
        await navigator.clipboard.writeText(content);
        $('fmCopy').textContent = '已复制 ✓';
      } catch {
        $('fmCopy').textContent = '复制失败';
      }
    };
  }
  $('fileModal').classList.remove('hidden');
}

export async function renderSpace(focusWork = false) {
  const root = $('spaceContent');
  if (!root || S.guest) return;
  if (!S.spaceTarget || (S.spaceTarget !== '_commons' && !S.byId[S.spaceTarget])) {
    S.spaceTarget = S.agents[0] ? S.agents[0].id : '_commons';
  }

  const strip =
    `<div class="space-strip">` +
    S.agents
      .map(
        a =>
          `<button type="button" class="space-pill ${S.spaceTarget === a.id ? 'on' : ''}" data-sp="${a.id}">${face(a)}<span>${esc(a.name)}</span></button>`
      )
      .join('') +
    `<button type="button" class="space-pill ${S.spaceTarget === '_commons' ? 'on' : ''}" data-sp="_commons"><div class="av grp">🏛️</div><span>公共空间 commons</span></button></div>`;

  root.innerHTML = strip + '<div class="empty">正在读取空间信息…</div>';
  root.querySelectorAll('[data-sp]').forEach(b => {
    b.onclick = () => { S.spaceTarget = b.dataset.sp; renderSpace(false); };
  });

  if (S.spaceTarget === '_commons') {
    const aid = S.agents[0]?.id;
    if (!aid) {
      root.innerHTML = strip + '<div class="empty">暂无居民。</div>';
      return;
    }
    let data;
    try { data = await api('/api/admin/resident/' + encodeURIComponent(aid)); }
    catch (err) {
      root.innerHTML = strip + `<div class="err">${esc(err.message)}</div>`;
      return;
    }
    const commons = data.commons || { board: [], shared: [], projects: [] };
    const col = (sub, title, desc) => {
      const files = commons[sub] || [];
      return `<div class="scard">
        <div class="scard-head"><h3>${title}</h3><small class="hint" style="margin:0">${files.length} 项</small></div>
        <div class="hint" style="margin:0 0 10px">${desc}</div>
        <div class="file-list">${
          files.length
            ? files.map(f => `<button type="button" class="file-item" data-csub="${sub}" data-cpath="${esc(f)}">📄 ${esc(f)}</button>`).join('')
            : '<div class="hint">这里还是空的。</div>'
        }</div>
      </div>`;
    };
    root.innerHTML =
      strip +
      `<div class="space-grid" style="grid-template-columns:repeat(auto-fit,minmax(250px,1fr))">
        ${col('board', '📌 board · 公告板', '居民或群主发布公共消息、协作提议的地方')}
        ${col('shared', '📦 shared · 共享区', '所有居民都可以引用的公共资料与素材')}
        ${col('projects', '🛠️ projects · 协作项目', '多人接力制作的小工具或作品目录')}
      </div>`;
    root.querySelectorAll('[data-sp]').forEach(b => { b.onclick = () => { S.spaceTarget = b.dataset.sp; renderSpace(false); }; });
    root.querySelectorAll('[data-csub]').forEach(btn => {
      btn.onclick = async () => {
        try {
          const r = await api(`/api/admin/commons/file?sub=${encodeURIComponent(btn.dataset.csub)}&path=${encodeURIComponent(btn.dataset.cpath)}`);
          showFileModal(`commons/${btn.dataset.csub}/${r.path}`, fmtBytes(r.size), r.content, r);
        } catch (err) {
          showFileModal('无法预览', '', err.message);
        }
      };
    });
    return;
  }

  const aid = S.spaceTarget;
  const agent = S.byId[aid];
  let info;
  try { info = await api('/api/admin/resident/' + encodeURIComponent(aid)); }
  catch (err) {
    root.innerHTML = strip + `<div class="err">${esc(err.message)}</div>`;
    return;
  }
  const st = info.state || {};
  const act = info.activity || S.activities[aid];
  const job = info.work_job || S.workJobs[aid];
  const liveText = job && (job.status === 'RUNNING' || job.status === 'QUEUED')
    ? `工作区 ${job.status}`
    : act && act.kind
    ? `${ACT_TEXT[act.kind] || act.kind}`
    : st.status || 'HOME';

  root.innerHTML =
    strip +
    `<div class="status-row">
      <div class="stat-card"><small>当前状态</small><b>${esc(liveText)}</b></div>
      <div class="stat-card"><small>今日工作区次数</small><b>${esc(st.work_calls_today ?? 0)} 次</b></div>
      <div class="stat-card"><small>当前手头目标</small><b>${esc(st.current_goal || '暂无')}</b></div>
      <div class="stat-card" style="display:flex;align-items:center;justify-content:space-between;gap:8px">
        <div><small>快速跳转</small><b>${esc(agent?.name || aid)}</b></div>
        <button type="button" class="ghost" id="spJumpDm">💬 去私聊</button>
      </div>
    </div>
    <div class="space-grid">
      <div class="space-col">
        <div class="scard work-box">
          <div class="scard-head"><h3>🛠️ 派发工作区任务</h3><span class="hint" style="margin:0">仅作用于 ${esc(aid)}/workspace/</span></div>
          <textarea id="spWorkTask" placeholder="例如：写一个简单的小脚本或整理笔记到 workspace/"></textarea>
          <div class="work-acts">
            <label><input type="checkbox" id="spWorkWeb"> 允许本次任务联网 (web)</label>
            <button type="button" class="primary" id="spWorkRun" style="width:auto;margin:0;padding:7px 16px">派发任务</button>
          </div>
          <div id="spWorkRes" class="work-res hidden"></div>
        </div>
        <div class="scard">
          <div class="scard-head"><h3>📁 私人工作区文件</h3><span class="hint" style="margin:0">${(info.workspace_files || []).length} 个文件</span></div>
          <div class="file-list">${
            (info.workspace_files || []).length
              ? info.workspace_files.map(f => `<button type="button" class="file-item" data-wpath="${esc(f)}">📄 ${esc(f)}</button>`).join('')
              : '<div class="hint">工作区还是空的。派发一个工作任务后，改动会出现在这里。</div>'
          }</div>
        </div>
      </div>
      <div class="space-col">
        <div class="scard">
          <div class="scard-head"><h3>🪞 自我认知 (self.md)</h3><span class="hint" style="margin:0">${info.has_self_reflection ? '已建立' : '待生成'}</span></div>
          ${info.self_reflection ? `<div class="work-res" style="margin-top:0">${esc(info.self_reflection)}</div>` : '<div class="hint">还没有自我反思笔记。后续 Phase 2 自主运行后会在这里持续演化。</div>'}
        </div>
        <div class="scard">
          <div class="scard-head"><h3>🧾 私有工作日志</h3><span class="hint" style="margin:0">${(info.work_logs || []).length} 份</span></div>
          ${(info.work_logs || []).length
            ? info.work_logs
                .map(
                  l => `<details class="log-entry"><summary><span>${esc(l.day)}</span><span class="hint tnum" style="margin:0">${fmtBytes(l.size)}</span></summary><pre>${esc(l.preview)}</pre></details>`
                )
                .join('')
            : '<div class="hint">还没有执行过工作区任务。</div>'}
        </div>
        <div class="scard">
          <div class="scard-head"><h3>🌐 维基足迹 (只读)</h3><span class="hint" style="margin:0">${(info.wiki_history || []).length} 条</span></div>
          <div style="max-height:220px;overflow-y:auto">${
            (info.wiki_history || []).length
              ? info.wiki_history
                  .slice()
                  .reverse()
                  .map(
                    w => `<div class="wiki-item">
                      <div class="wiki-meta">
                        <span class="cap">${esc(w.trigger || 'chat')}</span>
                        ${w.ok && w.url ? `<a href="${esc(w.url)}" target="_blank" rel="noopener noreferrer">${esc(w.title || w.query)} ↗</a>` : `<b>${esc(w.query)}</b>`}
                        <span class="hint tnum" style="margin:0">${esc(w.day || '')}</span>
                      </div>
                      <div class="wiki-snip">${esc(w.ok ? w.snippet || '' : w.error || '未查到')}</div>
                    </div>`
                  )
                  .join('')
              : '<div class="hint">ta 还没主动查过维基百科。在聊天里试试让 ta 查个词条吧。</div>'
          }</div>
          <form class="wiki-test" id="spWikiForm">
            <input id="spWikiQ" placeholder="管理员试查维基词条，如：鲸鱼" required>
            <select id="spWikiLang"><option value="">自动</option><option value="zh">zh</option><option value="en">en</option></select>
            <button type="submit" class="ghost">试查</button>
          </form>
          <div id="spWikiRes" class="work-res hidden"></div>
        </div>
      </div>
    </div>`;

  root.querySelectorAll('[data-sp]').forEach(b => { b.onclick = () => { S.spaceTarget = b.dataset.sp; renderSpace(false); }; });
  if ($('spJumpDm')) $('spJumpDm').onclick = () => hooks.onDM(aid);

  root.querySelectorAll('[data-wpath]').forEach(btn => {
    btn.onclick = async () => {
      try {
        const r = await api(`/api/admin/resident/${encodeURIComponent(aid)}/file?path=${encodeURIComponent(btn.dataset.wpath)}`);
        showFileModal(`${aid}/workspace/${r.path}`, fmtBytes(r.size), r.content, r);
      } catch (err) {
        showFileModal('无法预览', '', err.message);
      }
    };
  });

  if ($('spWorkRun')) {
    $('spWorkRun').onclick = async () => {
      const task = $('spWorkTask').value.trim();
      if (!task) return;
      const btn = $('spWorkRun');
      const resEl = $('spWorkRes');
      btn.disabled = true;
      btn.textContent = '执行中…';
      resEl.classList.remove('hidden');
      resEl.textContent = '正在工作区执行任务，请稍候…';
      try {
        const r = await api('/api/admin/work', { agent: aid, task, web: $('spWorkWeb').checked });
        const diff = r.changed_files || [];
        resEl.textContent =
          `状态：${r.ok ? '✓ 完成' : '未完成'}${r.status ? ` (${r.status})` : ''}\n` +
          (diff.length ? `改动文件：${diff.join('、')}\n` : '') +
          (r.summary || r.text || r.error || JSON.stringify(r));
        if (r.ok) $('spWorkTask').value = '';
      } catch (err) {
        resEl.textContent = '派发失败：' + err.message;
      } finally {
        btn.disabled = false;
        btn.textContent = '派发任务';
      }
    };
  }

  if ($('spWikiForm')) {
    $('spWikiForm').onsubmit = async e => {
      e.preventDefault();
      const q = $('spWikiQ').value.trim();
      if (!q) return;
      const el = $('spWikiRes');
      el.classList.remove('hidden');
      el.textContent = '查询中…';
      try {
        const r = await api(`/api/admin/wiki?q=${encodeURIComponent(q)}&lang=${encodeURIComponent($('spWikiLang').value)}`);
        el.textContent = r.ok ? `${r.title} (${r.source})\n${r.extract}\n${r.url}` : `未查到：${r.error || ''}`;
      } catch (err) {
        el.textContent = '查询失败：' + err.message;
      }
    };
  }

  if (focusWork && $('spWorkTask')) $('spWorkTask').focus();
}
