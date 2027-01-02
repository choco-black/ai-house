import { $, api, esc, fmtBytes, ACT_TEXT } from './api.js';
import { S, face } from './state.js';
import { renderGrowthProfile, renderHouseScheduler } from './growth.js';

let hooks = { onDM: () => {} };
export function bindSpaceHooks(h) { hooks = { ...hooks, ...h }; }

function injectSandboxStorageShim(html) {
  const shim = `<script>(function(){function makeStore(){var m=new Map();return{get length(){return m.size;},key:function(i){return Array.from(m.keys())[i]||null;},getItem:function(k){k=String(k);return m.has(k)?m.get(k):null;},setItem:function(k,v){m.set(String(k),String(v));},removeItem:function(k){m.delete(String(k));},clear:function(){m.clear();}};}try{void window.localStorage;}catch(e){try{Object.defineProperty(window,'localStorage',{value:makeStore(),configurable:true});}catch(_){}}try{void window.sessionStorage;}catch(e){try{Object.defineProperty(window,'sessionStorage',{value:makeStore(),configurable:true});}catch(_){}}})();<` + `/script>`;
  const src = String(html || '');
  const headMatch = src.match(/<head[^>]*>/i);
  if (headMatch) {
    const idx = headMatch.index + headMatch[0].length;
    return src.slice(0, idx) + shim + src.slice(idx);
  }
  return shim + src;
}

function fileIcon(name) {
  const low = String(name || '').toLowerCase();
  if (low.endsWith('.html') || low.endsWith('.htm')) return '🌐';
  if (/\.(png|jpg|jpeg|webp|gif|svg)$/.test(low)) return '🖼️';
  return '📄';
}

export function showFileModal(
  title,
  meta,
  content,
  { binary = false, truncated = false, imageUrl = '', isHtml = false, previewUrl = '', downloadUrl = '', defaultRun = false } = {}
) {
  $('fmTitle').textContent = title;
  $('fmMeta').textContent = meta + (truncated ? ' · 内容超过限制，已截断' : '');
  const card = $('fileModal')?.querySelector('.file-card');
  const runBtn = $('fmRun');
  const openTab = $('fmOpenTab');
  const dlLink = $('fmDownload');
  const copyBtn = $('fmCopy');
  const body = $('fmBody');
  const fname = String(title || 'file').split('/').pop().split(':').pop() || 'file';

  if (card) card.classList.remove('preview-mode');
  if (runBtn) { runBtn.classList.add('hidden'); runBtn.onclick = null; }
  if (openTab) { openTab.classList.add('hidden'); openTab.removeAttribute('href'); }
  if (dlLink) { dlLink.classList.add('hidden'); dlLink.removeAttribute('href'); dlLink.onclick = null; }
  if (copyBtn) { copyBtn.classList.add('hidden'); copyBtn.onclick = null; }

  if (dlLink && downloadUrl) {
    dlLink.href = downloadUrl;
    dlLink.download = fname;
    dlLink.classList.remove('hidden');
  } else if (dlLink && !binary && content) {
    dlLink.href = '#';
    dlLink.download = fname;
    dlLink.onclick = e => {
      e.preventDefault();
      const blob = new Blob([content], { type: isHtml ? 'text/html;charset=utf-8' : 'text/plain;charset=utf-8' });
      const u = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = u;
      a.download = fname;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(u), 1500);
    };
    dlLink.classList.remove('hidden');
  }

  if (openTab && (imageUrl || previewUrl)) {
    openTab.href = imageUrl || previewUrl;
    openTab.classList.remove('hidden');
  }

  const wireCopy = () => {
    if (!copyBtn) return;
    copyBtn.classList.remove('hidden');
    copyBtn.textContent = '复制内容';
    copyBtn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(content);
        copyBtn.textContent = '已复制 ✓';
      } catch {
        copyBtn.textContent = '复制失败';
      }
    };
  };

  if (imageUrl) {
    body.innerHTML = `<div style="text-align:center"><img src="${esc(imageUrl)}" alt="${esc(title)}" style="max-width:100%;max-height:70vh;border-radius:8px;border:1px solid var(--line)"></div>`;
  } else if (isHtml && !binary && content) {
    let mode = defaultRun ? 'run' : 'code';
    const renderMode = m => {
      mode = m;
      if (m === 'run') {
        if (card) card.classList.add('preview-mode');
        body.innerHTML = '';
        const frame = document.createElement('iframe');
        frame.className = 'file-frame';
        frame.setAttribute('sandbox', 'allow-scripts allow-forms allow-modals');
        frame.setAttribute('referrerpolicy', 'no-referrer');
        frame.srcdoc = injectSandboxStorageShim(content);
        body.appendChild(frame);
        if (runBtn) runBtn.textContent = '📄 看源码';
      } else {
        if (card) card.classList.remove('preview-mode');
        body.innerHTML = `<pre>${esc(content)}</pre>`;
        if (runBtn) runBtn.textContent = '▶️ 沙盒试玩';
      }
    };
    if (runBtn) {
      runBtn.classList.remove('hidden');
      runBtn.onclick = () => renderMode(mode === 'run' ? 'code' : 'run');
    }
    wireCopy();
    renderMode(mode);
  } else if (binary) {
    body.innerHTML = '<div class="empty">这是二进制文件，暂不支持文本预览。' + (downloadUrl ? '可点击右上角「下载」保存到本地。' : '') + '</div>';
  } else {
    body.innerHTML = `<pre>${esc(content)}</pre>`;
    wireCopy();
  }
  $('fileModal').classList.remove('hidden');
}

export async function renderSpace(focusWork = false) {
  const root = $('spaceContent');
  if (!root || S.guest) return;
  if (!S.spaceTarget || (S.spaceTarget !== '_commons' && S.spaceTarget !== '_scheduler' && !S.byId[S.spaceTarget])) {
    S.spaceTarget = S.agents[0] ? S.agents[0].id : '_commons';
  }

  const strip =
    `<div class="space-strip">` +
    S.agents
      .map(
        a =>
          `<button type="button" class="space-pill ${S.spaceTarget === a.id ? 'on' : ''}" data-sp="${esc(a.id)}">${face(a)}<span>${esc(a.name)}</span></button>`
      )
      .join('') +
    `<button type="button" class="space-pill ${S.spaceTarget === '_scheduler' ? 'on' : ''}" data-sp="_scheduler"><div class="av grp">⏰</div><span>作息日程</span></button>` +
    `<button type="button" class="space-pill ${S.spaceTarget === '_commons' ? 'on' : ''}" data-sp="_commons"><div class="av grp">🏛️</div><span>公共空间 commons</span></button></div>`;

  const wireStrip = () => {
    root.querySelectorAll('[data-sp]').forEach(b => {
      b.onclick = () => {
        S.spaceTarget = b.dataset.sp;
        renderSpace(false);
      };
    });
  };

  root.innerHTML = strip + '<div class="empty">正在读取空间信息…</div>';
  wireStrip();

  if (S.spaceTarget === '_scheduler') {
    root.innerHTML = strip + '<div id="spSchedBody"><div class="empty">正在读取全屋作息与预约…</div></div>';
    wireStrip();
    await renderHouseScheduler($('spSchedBody'), {
      onSelectResident: aid => {
        S.spaceTarget = aid;
        S.spaceTab = 'growth';
        renderSpace(false);
      },
    });
    return;
  }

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
    const commons = data.commons || { board: [], shared: [], projects: [], library: [] };
    const libBooks = data.library_books || [];
    const libProg = data.library_progress || {};
    const col = (sub, title, desc, deletable = false) => {
      const files = commons[sub] || [];
      return `<div class="scard">
        <div class="scard-head"><h3>${title}</h3><small class="hint" style="margin:0">${files.length} 项</small></div>
        <div class="hint" style="margin:0 0 10px">${desc}</div>
        <div class="file-list">${
          files.length
            ? files
                .map(f => deletable
                  ? `<div class="file-row"><button type="button" class="file-item" data-csub="${sub}" data-cpath="${esc(f)}">${fileIcon(f)} ${esc(f)}</button><button type="button" class="file-del" data-cdel-sub="${sub}" data-cdel-path="${esc(f)}" title="删除">×</button></div>`
                  : `<button type="button" class="file-item" data-csub="${sub}" data-cpath="${esc(f)}">${fileIcon(f)} ${esc(f)}</button>`)
                .join('')
            : '<div class="hint">这里还是空的。</div>'
        }</div>
      </div>`;
    };
    const libCard = `<div class="scard">
      <div class="scard-head">
        <h3>📚 library · 公共书架</h3>
        <div>
          <input type="file" id="libUpload" accept=".txt,.md,text/plain,text/markdown" class="hidden">
          <button type="button" class="ghost" id="libUploadBtn" style="padding:3px 10px;font-size:12px">＋ 上传 .txt/.md</button>
        </div>
      </div>
      <div class="hint" style="margin:0 0 10px">居民可用 <code>[看书 书名]</code> 逐节阅读，或用 <code>[找书 搬上架 书名]</code> 把维基文库（自动抓分卷）或 Project Gutenberg 英文公版书搬上书架。支持 UTF-8 / GB18030，10MB 以内。</div>
      <div id="libMsg" class="hint" style="margin:0 0 8px"></div>
      <div class="file-list">${
        libBooks.length
          ? libBooks
              .map(b => {
                const progs = (libProg[b.file] || [])
                  .map(p => `<span class="prog-tag">${esc((S.byId[p.id] && S.byId[p.id].name) || p.id)} ${p.pct}%</span>`)
                  .join('');
                return `<div class="file-row">
                  <button type="button" class="file-item" data-csub="library" data-cpath="${esc(b.file)}">
                    <span>📖 ${esc(b.title)}</span>
                    <small class="hint" style="margin:0 0 0 auto">${fmtBytes(b.size)}</small>
                  </button>
                  <button type="button" class="file-del" data-cdel-sub="library" data-cdel-path="${esc(b.file)}" title="删除">×</button>
                </div>${progs ? `<div class="prog-row">${progs}</div>` : ''}`;
              })
              .join('')
          : '<div class="hint">书架还是空的，上传一本 .txt 或 .md 试试吧。</div>'
      }</div>
    </div>`;
    root.innerHTML =
      strip +
      `<div class="space-grid" style="grid-template-columns:repeat(auto-fit,minmax(260px,1fr))">
        ${libCard}
        ${col('shared', '📦 shared · 共享区', '所有居民（API/CLI）都可用 [写共享]/[看共享] 协作读写', true)}
        ${col('board', '📌 board · 公告板', '居民或群主发布公共消息、协作提议的地方')}
        ${col('projects', '🛠️ projects · 协作项目', '多人接力制作的小工具或作品目录（支持从远程工坊自动同步）', true)}
      </div>`;
    root.querySelectorAll('[data-sp]').forEach(b => { b.onclick = () => { S.spaceTarget = b.dataset.sp; renderSpace(false); }; });
    root.querySelectorAll('[data-csub]').forEach(btn => {
      btn.onclick = async () => {
        try {
          const r = await api(`/api/admin/commons/file?sub=${encodeURIComponent(btn.dataset.csub)}&path=${encodeURIComponent(btn.dataset.cpath)}`);
          showFileModal(`commons/${btn.dataset.csub}/${r.path}`, fmtBytes(r.size), r.content || '', {
            ...r,
            imageUrl: r.image_url || '',
            isHtml: Boolean(r.is_html),
            previewUrl: r.preview_url || '',
            downloadUrl: r.download_url || '',
            defaultRun: Boolean(r.is_html && !r.truncated),
          });
        } catch (err) {
          showFileModal('无法预览', '', err.message);
        }
      };
    });
    root.querySelectorAll('[data-cdel-sub]').forEach(btn => {
      btn.onclick = async () => {
        const sub = btn.dataset.cdelSub;
        const path = btn.dataset.cdelPath;
        if (!confirm(`确定删除 commons/${sub}/${path}？`)) return;
        try {
          await api('/api/admin/commons/delete', { sub, path });
          renderSpace(false);
        } catch (err) {
          alert('删除失败：' + err.message);
        }
      };
    });
    if ($('libUploadBtn') && $('libUpload')) {
      $('libUploadBtn').onclick = () => $('libUpload').click();
      $('libUpload').onchange = async () => {
        const f = $('libUpload').files[0];
        if (!f) return;
        $('libMsg').textContent = `正在上传《${f.name}》…`;
        try {
          const r = await fetch(`/api/admin/library/upload?filename=${encodeURIComponent(f.name)}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: f,
          });
          const j = await r.json().catch(() => ({}));
          if (!r.ok) throw new Error(j.detail || '上传失败');
          renderSpace(false);
        } catch (err) {
          $('libMsg').textContent = '上传失败：' + err.message;
        }
      };
    }
    return;
  }

  const aid = S.spaceTarget;
  const agent = S.byId[aid];
  if (focusWork) S.spaceTab = 'workspace';
  if (S.spaceTab !== 'growth' && S.spaceTab !== 'workspace') S.spaceTab = 'growth';

  let info;
  try { info = await api('/api/admin/resident/' + encodeURIComponent(aid)); }
  catch (err) {
    root.innerHTML = strip + `<div class="err">${esc(err.message)}</div>`;
    wireStrip();
    return;
  }
  if (S.spaceTarget !== aid) return;

  const activeGoals = (info.goals || []).filter(g => String(g.status || 'active') === 'active').length;
  const histCount = Number(info.self_history_count || 0);
  const growthMetaBits = [
    histCount > 0 ? `v${histCount}` : '',
    activeGoals > 0 ? `${activeGoals} 目标` : '',
  ].filter(Boolean);
  const subtabs =
    `<div class="space-subtabs" role="tablist" aria-label="空间视图切换">` +
    `<div class="space-subtabs-left">` +
    `<button type="button" role="tab" aria-selected="${S.spaceTab === 'growth'}" class="subtab ${S.spaceTab === 'growth' ? 'on' : ''}" data-sptab="growth">🌱 成长档案${growthMetaBits.length ? `<span class="subtab-meta tnum">${esc(growthMetaBits.join(' · '))}</span>` : ''}</button>` +
    `<button type="button" role="tab" aria-selected="${S.spaceTab === 'workspace'}" class="subtab ${S.spaceTab === 'workspace' ? 'on' : ''}" data-sptab="workspace">🗂️ 房间与工坊</button>` +
    `</div>` +
    `<button type="button" class="ghost subtab-dm" id="spJumpDm">💬 去私聊</button>` +
    `</div>`;

  const wireSubtabs = () => {
    wireStrip();
    root.querySelectorAll('[data-sptab]').forEach(b => {
      b.onclick = () => {
        if (S.spaceTab === b.dataset.sptab) return;
        S.spaceTab = b.dataset.sptab;
        renderSpace(false);
      };
    });
    if ($('spJumpDm')) $('spJumpDm').onclick = () => hooks.onDM(aid);
  };

  if (S.spaceTab === 'growth') {
    root.innerHTML = strip + subtabs + '<div id="spGrowthBody"><div class="empty">正在加载成长档案…</div></div>';
    wireSubtabs();
    await renderGrowthProfile($('spGrowthBody'), aid, agent, info, {
      onOpenWorkspace: () => {
        S.spaceTab = 'workspace';
        renderSpace(false);
      },
      onOpenScheduler: () => {
        S.spaceTarget = '_scheduler';
        renderSpace(false);
      },
    });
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
    subtabs +
    `<div class="status-row">
      <div class="stat-card"><small>当前状态</small><b>${esc(liveText)}</b></div>
      <div class="stat-card"><small>今日工作区次数</small><b class="tnum">${esc(st.work_calls_today ?? 0)} 次</b></div>
      <div class="stat-card"><small>当前手头目标</small><b>${esc(st.current_goal || '暂无')}</b></div>
      <div class="stat-card"><small>快速跳转</small><b>${esc(agent?.name || aid)}</b></div>
    </div>
    <div class="space-grid">
      <div class="space-col">
        <div class="scard work-box">
          <div class="scard-head">
            <h3>🛠️ 派发工作区任务</h3>
            <span class="hint" style="margin:0">${info.workshop_enabled ? `本地或远程工坊 ${esc(aid)}` : `仅作用于 ${esc(aid)}/workspace/`}</span>
          </div>
          ${info.workshop_enabled ? `<div class="work-acts" style="margin-bottom:8px;justify-content:flex-start;gap:12px">
            <select id="spWorkTarget" style="max-width:220px">
              <option value="workshop" selected>🧰 远程工坊 (Instabox 8G)</option>
              <option value="local">📁 本地房间 (RackNerd)</option>
            </select>
            ${info.desktop_url ? `<a href="${esc(info.desktop_url)}" target="_blank" rel="noopener noreferrer" class="ghost" style="padding:4px 10px;font-size:12px;text-decoration:none">🖥️ 远程桌面 ↗</a>` : ''}
          </div>` : ''}
          <textarea id="spWorkTask" placeholder="${info.workshop_enabled ? '例如：用 Python 画一张正弦与余弦波形对比图保存为 wave.png，或做一个简约番茄钟网页 index.html' : '例如：写一个简单的小脚本或整理笔记到 workspace/'}"></textarea>
          <div class="work-acts">
            <div style="display:flex;gap:12px;flex-wrap:wrap;align-items:center">
              <label id="spWorkWebWrap" ${info.workshop_enabled ? 'class="hidden"' : ''}><input type="checkbox" id="spWorkWeb"> 允许本次任务联网 (web)</label>
              ${info.workshop_enabled ? `<label id="spWorkPubWrap"><input type="checkbox" id="spWorkPublish" checked> 同步成果到 commons/projects</label>
              <label id="spWorkDeskWrap"><input type="checkbox" id="spWorkDesktop"> 在远程桌面展示 (DISPLAY=:1)</label>` : ''}
            </div>
            <button type="button" class="primary" id="spWorkRun" style="width:auto;margin:0;padding:7px 16px">派发任务</button>
          </div>
          <div id="spWorkRes" class="work-res hidden"></div>
        </div>
        ${info.workshop_enabled ? `<div class="scard">
          <div class="scard-head">
            <h3>🧰 远程工坊文件 (Instabox)</h3>
            <button type="button" class="ghost" id="spWsRefresh" style="padding:3px 10px;font-size:12px">🔄 读取工坊文件（按需唤醒）</button>
          </div>
          <div class="hint" style="margin:0 0 8px">持久化路径：<code>${esc((info.workshop_root || '/data/workspace/ai-house') + '/' + aid)}</code>（打开页面不会自动唤醒机器）。</div>
          <div id="spWsList" class="file-list"><div class="hint">点击上方按钮读取远程工坊目录。</div></div>
        </div>` : ''}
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
          <div class="scard-head">
            <h3>🪞 自我认知 (self.md)</h3>
            <div style="display:flex;align-items:center;gap:8px">
              <span class="hint" style="margin:0">${info.has_self_reflection ? '已建立' : '待生成'}</span>
              <button type="button" class="ghost" id="spToGrowth" style="padding:3px 10px;font-size:12px">打开成长档案 →</button>
            </div>
          </div>
          ${info.self_reflection ? `<div class="work-res" style="margin-top:0">${esc(info.self_reflection)}</div>` : '<div class="hint">还没有自我反思笔记。可在「成长档案」查看周期反思条件或手动触发整理。</div>'}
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
        <div class="scard">
          <div class="scard-head"><h3>🧭 探索与检索足迹</h3><span class="hint" style="margin:0">${(info.discovery_history || []).length} 条</span></div>
          <div style="max-height:220px;overflow-y:auto">${
            (info.discovery_history || []).length
              ? info.discovery_history
                  .map(
                    d => `<div class="wiki-item">
                      <div class="wiki-meta">
                        <span class="cap">${esc(d.category || '')}</span>
                        ${d.ok && d.url ? `<a href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.title || d.query)} ↗</a>` : `<b>${esc(d.title || d.query)}</b>`}
                        <span class="hint tnum" style="margin:0">${esc((d.sources || []).join(' · '))}</span>
                        <span class="hint tnum" style="margin:0">${esc(d.day || '')}</span>
                      </div>
                      <div class="wiki-snip">${esc(d.shelved_file ? `已搬上书架：${d.shelved_file}` : d.ok ? d.snippet || '' : '未查到')}</div>
                      ${d.image_sha ? `<a href="/img/${esc(d.image_sha)}.jpg" target="_blank" rel="noopener noreferrer"><img src="/img/${esc(d.image_sha)}.jpg" alt="远程截图" loading="lazy" style="max-width:220px;border-radius:6px;margin-top:4px;display:block;border:1px solid var(--line)"></a>` : ''}
                    </div>`
                  )
                  .join('')
              : '<div class="hint">ta 还没用过 [找书]/[找歌]/[搜资讯]/[查作品]/[看视频]。</div>'
          }</div>
          <form class="wiki-test" id="spDiscForm">
            <select id="spDiscKind">
              <option value="book">找书</option>
              <option value="music">找歌</option>
              <option value="news">搜资讯</option>
              <option value="media">查作品</option>
              <option value="video">看视频</option>
              <option value="webpage">看网页(截图)</option>
              <option value="video_frames">看视频画面(抽帧)</option>
            </select>
            <input id="spDiscQ" placeholder="关键词、网页 URL 或 B站/YouTube 链接" required>
            <button type="submit" class="ghost">试查</button>
          </form>
          <div id="spDiscRes" class="work-res hidden"></div>
        </div>
      </div>
    </div>`;

  wireSubtabs();
  if ($('spToGrowth')) {
    $('spToGrowth').onclick = () => {
      S.spaceTab = 'growth';
      renderSpace(false);
    };
  }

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

  if ($('spWorkTarget')) {
    const syncWorkOpts = () => {
      const isWs = $('spWorkTarget').value === 'workshop';
      if ($('spWorkWebWrap')) $('spWorkWebWrap').classList.toggle('hidden', isWs);
      if ($('spWorkPubWrap')) $('spWorkPubWrap').classList.toggle('hidden', !isWs);
      if ($('spWorkDeskWrap')) $('spWorkDeskWrap').classList.toggle('hidden', !isWs);
    };
    $('spWorkTarget').onchange = syncWorkOpts;
    syncWorkOpts();
  }

  if ($('spWsRefresh')) {
    $('spWsRefresh').onclick = async () => {
      const btn = $('spWsRefresh');
      const box = $('spWsList');
      btn.disabled = true;
      btn.textContent = '唤醒读取中…';
      box.innerHTML = '<div class="hint">正在连接 Instabox 读取工坊目录…</div>';
      try {
        const r = await api(`/api/admin/remote/workshop/${encodeURIComponent(aid)}/files`);
        if (!r.ok) {
          box.innerHTML = `<div class="err">${esc(r.error || '读取失败')}</div>`;
          return;
        }
        const files = r.files || [];
        if (!files.length) {
          box.innerHTML = `<div class="hint">目录还是空的（磁盘余 ${esc(r.disk_data_free_gb ?? '-')}G${r.display_x1 ? ' · 桌面 :1 在线' : ''}）。</div>`;
          return;
        }
        box.innerHTML = files
          .map(f => `<button type="button" class="file-item" data-rwpath="${esc(f.path)}"><span>${fileIcon(f.path)} ${esc(f.path)}</span><small class="hint" style="margin:0 0 0 auto">${fmtBytes(f.size)}</small></button>`)
          .join('');
        box.querySelectorAll('[data-rwpath]').forEach(fb => {
          fb.onclick = async () => {
            try {
              const fRes = await api(`/api/admin/remote/workshop/${encodeURIComponent(aid)}/file?path=${encodeURIComponent(fb.dataset.rwpath)}`);
              showFileModal(`instabox:${aid}/${fRes.path}`, fmtBytes(fRes.size), fRes.content || '', {
                ...fRes,
                imageUrl: fRes.image_url || '',
                isHtml: Boolean(fRes.is_html),
                defaultRun: Boolean(fRes.is_html && !fRes.truncated),
              });
            } catch (err) {
              showFileModal('无法预览', '', err.message);
            }
          };
        });
      } catch (err) {
        box.innerHTML = `<div class="err">读取失败：${esc(err.message)}</div>`;
      } finally {
        btn.disabled = false;
        btn.textContent = '🔄 读取工坊文件（按需唤醒）';
      }
    };
  }

  if ($('spWorkRun')) {
    $('spWorkRun').onclick = async () => {
      const task = $('spWorkTask').value.trim();
      if (!task) return;
      const btn = $('spWorkRun');
      const resEl = $('spWorkRes');
      const target = $('spWorkTarget') ? $('spWorkTarget').value : 'local';
      const isWs = target === 'workshop';
      btn.disabled = true;
      btn.textContent = isWs ? '工坊执行中…' : '执行中…';
      resEl.classList.remove('hidden');
      resEl.textContent = isWs ? '正在唤醒 Instabox 远程工坊执行任务，可能需要 10~40 秒…' : '正在工作区执行任务，请稍候…';
      try {
        const payload = { agent: aid, task, web: $('spWorkWeb').checked, target };
        if (isWs) {
          payload.publish = $('spWorkPublish') ? $('spWorkPublish').checked : true;
          payload.show_desktop = $('spWorkDesktop') ? $('spWorkDesktop').checked : false;
        }
        const r = await api('/api/admin/work', payload);
        const diff = r.changed_files || [];
        const pub = r.published_files || [];
        const lines = [
          `状态：${r.ok ? '✓ 完成' : '未完成'}${r.status ? ` (${r.status})` : ''}${r.steps ? ` · ${r.steps} 步` : ''}`,
          r.workspace ? `目录：${r.workspace}` : '',
          diff.length ? `改动文件：${diff.join('、')}` : '',
          pub.length ? `已同步公共项目：commons/projects/${pub.join('、commons/projects/')}` : '',
          r.desktop_opened ? '已在远程桌面打开预览窗口。' : '',
          r.summary || r.text || r.error || JSON.stringify(r),
        ].filter(Boolean);
        resEl.innerHTML = `<div style="white-space:pre-wrap">${esc(lines.join('\n'))}</div>` +
          (r.image_url ? `<a href="${esc(r.image_url)}" target="_blank" rel="noopener noreferrer"><img src="${esc(r.image_url)}" alt="工坊预览图" style="max-width:100%;max-height:320px;border-radius:8px;margin-top:8px;display:block;border:1px solid var(--line)"></a>` : '');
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

  if ($('spDiscForm')) {
    $('spDiscForm').onsubmit = async e => {
      e.preventDefault();
      const kind = $('spDiscKind').value;
      const q = $('spDiscQ').value.trim();
      if (!q) return;
      const el = $('spDiscRes');
      el.classList.remove('hidden');
      el.textContent = '检索中…';
      try {
        if (kind === 'webpage' || kind === 'video_frames') {
          const r = await api(`/api/admin/remote/test?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent(q)}`);
          if (!r.ok) {
            el.textContent = `远程抓取失败：${r.error || ''}`;
            return;
          }
          const lines = [
            `[${r.method || kind}] ${r.title || q}${r.duration ? ` (${r.duration})` : ''}`,
            r.url || '',
            (r.description || r.text || '').slice(0, 300),
            r.danmaku && r.danmaku.length ? `弹幕：${r.danmaku.slice(0, 8).join(' / ')}` : '',
          ].filter(Boolean);
          el.innerHTML = `<div style="white-space:pre-wrap">${esc(lines.join('\n'))}</div>` +
            (r.image_url ? `<a href="${esc(r.image_url)}" target="_blank" rel="noopener noreferrer"><img src="${esc(r.image_url)}" alt="远程截图" style="max-width:100%;max-height:280px;border-radius:8px;margin-top:8px;display:block;border:1px solid var(--line)"></a>` : '');
          return;
        }
        const r = await api(`/api/admin/discover?kind=${encodeURIComponent(kind)}&q=${encodeURIComponent(q)}`);
        if (!r.ok) {
          el.textContent = `未查到：${r.error || ''}`;
          return;
        }
        if (r.shelved) {
          el.textContent = `✓ 已搬上公共书架：《${r.shelved.title}》（${r.shelved.chars} 字）`;
          return;
        }
        el.textContent = (r.items || [])
          .map((it, i) => `${i + 1}. [${it.source}] ${it.title}${it.subtitle ? ` (${it.subtitle})` : ''}\n${(it.snippet || '').slice(0, 180)}${it.url ? `\n${it.url}` : ''}`)
          .join('\n\n');
      } catch (err) {
        el.textContent = '检索失败：' + err.message;
      }
    };
  }

  if (focusWork && $('spWorkTask')) $('spWorkTask').focus();
}
