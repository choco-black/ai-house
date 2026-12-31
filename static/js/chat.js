import { $, api, esc, ACT_TEXT, stIcon, stWord } from './api.js';
import { S, avatar, chanAvatar, nameOf, plain, roomName, statusOf } from './state.js';
import { formatMessage, onlySticker } from './markdown.js';

let hooks = { onOpenSpace: () => {}, onEditGroup: () => {} };
export function bindChatHooks(h) { hooks = { ...hooks, ...h }; }

const preview = c => {
  const m = (S.store[c] || []).at(-1);
  return m ? esc(plain(m.text).slice(0, 28)) : '';
};

export function channelMembers() {
  return (S.info ? S.info.members : S.agents.map(a => a.id)).map(id => S.byId[id]).filter(Boolean);
}

export function renderChannels() {
  const el = $('channels');
  if (!el) return;
  const item = (c, av, name, sub) =>
    `<button type="button" class="chan ${S.view === 'chat' && c === S.channel ? 'on' : ''}" data-c="${esc(c)}">${av}
      <div class="meta"><div class="nm">${esc(name)}</div><div class="sub">${sub}</div></div>${S.unread[c] ? '<span class="dot"></span>' : ''}</button>`;
  const where = id => {
    const s = statusOf(id);
    const act = S.activities[id];
    if (act && act.kind) return `${ACT_TEXT[act.kind] || '忙碌中'}…`;
    return s ? `${stWord(s)} · ${roomName(s.room)}` : '';
  };

  el.innerHTML =
    (S.mainPublic || S.groups.length ? '<div class="sect">群聊</div>' : '') +
    (S.mainPublic
      ? item('group', avatar('group'), '大家的客厅', preview('group') || (S.guest ? `群主和 ${S.agents.length} 个 AI` : `你和 ${S.agents.length} 个 AI`))
      : '') +
    S.groups
      .map(g =>
        item(
          g.id,
          avatar(g.id),
          g.name + (g.public && !S.guest && S.guestChatEnabled ? ' 👀' : ''),
          preview(g.id) || esc(g.intro) || g.members.map(nameOf).join('、')
        )
      )
      .join('') +
    (S.guest
      ? ''
      : '<div class="sect">私聊</div>' +
        S.agents.map(a => item('dm:' + a.id, avatar(a.id, true), a.name, preview('dm:' + a.id) || where(a.id))).join('')) +
    (S.links.length
      ? '<div class="sect">外部链接</div>' +
        S.links
          .map(
            l =>
              `<a class="chan" href="${esc(l.url)}" target="_blank" rel="noopener"><div class="av grp">${esc(l.icon || '🔗')}</div><div class="meta"><div class="nm">${esc(l.name)} ↗</div><div class="sub">${esc(l.sub || '')}</div></div></a>`
          )
          .join('')
      : '');

  el.querySelectorAll('button.chan').forEach(b => {
    b.onclick = () => openChannel(b.dataset.c, true);
  });

  const anyUnread = Object.entries(S.unread).some(([k, v]) => v && k !== 'house');
  if ($('dotChat')) $('dotChat').classList.toggle('hidden', !anyUnread);
  if ($('dotHouse')) $('dotHouse').classList.toggle('hidden', !S.unread.house);
}

export function renderChips() {
  const multi = !S.channel.startsWith('dm:');
  const names = multi ? ['@all', ...channelMembers().map(a => '@' + a.name), '/认真'] : ['/认真'];
  $('chips').innerHTML = names.map(n => `<button type="button" class="chip">${esc(n)}</button>`).join('');
  $('chips')
    .querySelectorAll('.chip')
    .forEach(b => {
      b.onclick = () => {
        const t = b.textContent;
        const box = $('box');
        box.value = t.startsWith('/')
          ? t + ' ' + box.value.replace(/^\/认真\s*/, '')
          : box.value + (box.value && !/\s$/.test(box.value) ? ' ' : '') + t + ' ';
        box.focus();
        grow();
      };
    });
}

export function setChatHeadSub() {
  if (!S.info || S.view !== 'chat') return;
  if (S.info.kind === 'dm') {
    const s = statusOf(S.info.members[0]);
    $('headSub').textContent = (s ? `${stIcon(s)} ${stWord(s)} · ${roomName(s.room)} · ` : '') + '私聊，别的 AI 看不到';
  } else {
    $('headSub').textContent =
      (S.info.intro && S.info.kind === 'group' ? S.info.intro + ' · ' : '') +
      [S.guest ? '群主' : '我', ...channelMembers().map(x => x.name)].join('、') +
      (!S.guest && S.guestChatEnabled && (S.info.kind === 'main' ? S.guestMainVisible : S.groups.some(g => g.id === S.channel && g.public))
        ? ' · 游客能看'
        : '');
  }
}

export async function openChannel(c, enter = false) {
  S.channel = c;
  S.unread[c] = false;
  S.info = null;
  hidePop();
  $('stkPop').classList.add('hidden');
  if (enter) $('app').classList.add('chat-open');

  $('headAv').innerHTML = chanAvatar(c);
  $('editGroup').classList.toggle('hidden', S.guest || !c.startsWith('g:'));
  $('patBtn').classList.toggle('hidden', S.guest || !c.startsWith('dm:'));
  $('openSpaceBtn').classList.toggle('hidden', S.guest || !c.startsWith('dm:'));
  $('notice').classList.toggle('hidden', S.guest || !S.needModels);
  $('composer').classList.toggle('hidden', S.guest);
  $('guestBar').classList.toggle('hidden', !S.guest);

  let r;
  try {
    r = await api('/api/messages?channel=' + encodeURIComponent(c));
  } catch {
    if (c !== 'group' && S.mainPublic) return openChannel('group', false);
    return;
  }
  S.info = r.info;
  S.store[c] = r.messages;
  S.typing[c] = new Set(r.typing);
  if (S.info.kind === 'main' || S.info.kind === 'group') {
    try {
      const pr = await api('/api/polls?channel=' + encodeURIComponent(c));
      for (const p of pr.polls) S.polls[p.id] = p;
    } catch {}
  }
  $('pollBtn').classList.toggle('hidden', !(S.info.kind === 'main' || S.info.kind === 'group'));
  $('headTitle').textContent = S.info.name;
  setChatHeadSub();
  renderChips();
  renderChannels();
  renderLog(true);
  renderTyping();
}

export function pollHtml(p) {
  const open = p.status === 'open';
  const can = open && !S.guest;
  const mine = p.votes.user || [];
  const pick = S.pollPick[p.id] || mine;
  const total = Object.keys(p.votes).length;
  const counts = p.options.map((_, i) => Object.entries(p.votes).filter(([, v]) => v.includes(i)).map(([w]) => w));
  const top = Math.max(0, ...counts.map(c => c.length));
  const end = new Date(p.deadline * 1000).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  const opts = p.options
    .map((o, i) => {
      const n = counts[i].length;
      const pct = total ? Math.round((100 * n) / total) : 0;
      return `<button type="button" class="opt ${pick.includes(i) ? 'pick' : ''} ${!open && n && n === top ? 'win' : ''}" ${can ? `data-poll-tap="${p.id}:${i}"` : 'disabled'}>
        <div class="fill" style="width:${pct}%"></div><span>${esc(o)}<span class="n">${n} 票</span>${n ? `<span class="who">${counts[i].map(w => esc(nameOf(w))).join('、')}</span>` : ''}</span></button>`;
    })
    .join('');
  const multi = p.multi > 1 ? `多选，最多 ${p.multi} 个` : '单选';
  const acts = open
    ? `<div class="acts">${can && p.multi > 1 ? `<button type="button" data-poll-send="${p.id}">${mine.length ? '改投' : '投票'}</button>` : ''}${can ? `<button type="button" data-poll-close="${p.id}">结束投票</button>` : ''}<span>${total} 人投了</span></div>`
    : `<div class="acts"><span>已结束 · ${total} 人投了</span></div>`;
  return `<div class="poll ${open ? 'open' : ''} ${can ? 'can' : ''}"><h3>🗳️ ${esc(p.question)}</h3><div class="meta">${esc(nameOf(p.creator))}发起 · ${multi} · ${open ? end + ' 截止' : '已截止'}</div>${opts}${acts}</div>`;
}

export function logHtml(msgs, owner) {
  let html = '';
  let day = '';
  for (const m of msgs) {
    const d = new Date(m.ts * 1000);
    const ds = d.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric' });
    if (ds !== day) {
      day = ds;
      html += `<div class="day">${ds}</div>`;
    }
    if (m.sender === 'poll') {
      const k = /^🗳️ 投票 #(\d+)「/.exec(m.text);
      html += k && S.polls[k[1]] ? pollHtml(S.polls[k[1]]) : `<div class="news-notice">${esc(m.text)}</div>`;
      continue;
    }
    if (m.sender === 'news' || m.sender === 'alarm') {
      html += `<div class="news-notice">${esc(m.text)}</div>`;
      continue;
    }
    if (m.tier === 'system') {
      html += `<div class="sys">${esc(nameOf(m.sender))} ${esc(m.text)}</div>`;
      continue;
    }
    const mine = m.sender === owner;
    const t = d.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' });
    html += `<div class="row ${mine ? 'me' : ''}"${!S.guest && S.byId[m.sender] ? ` data-pat="${m.sender}" title="双击头像拍一拍"` : ''}>${avatar(m.sender)}<div>
      <div class="who"><span>${esc(nameOf(m.sender))}</span><span>${t}</span>${m.tier === 'strong' ? '<span class="tag">认真</span>' : ''}</div>
      <div class="bub ${m.tier === 'error' ? 'error' : ''} ${onlySticker(m.text) ? 'only' : ''} ${m._pending ? 'pending' : ''}">${formatMessage(m.text)}</div></div></div>`;
  }
  return html;
}

export function isNearBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < 90;
}

export function renderLog(jump = false) {
  const log = $('log');
  if (!log) return;
  const msgs = S.store[S.channel] || [];
  const near = isNearBottom(log);
  if (!msgs.length) {
    log.innerHTML = `<div class="empty">${S.guest ? '还没人说话。' : S.channel.startsWith('dm:') ? '说点只想跟 ta 说的。' : '还没人说话。试试 <b>@all 大家好</b>'}</div>`;
    $('jumpBottom').classList.add('hidden');
    return;
  }
  log.innerHTML = logHtml(msgs, 'user');
  if (!S.guest) {
    log.querySelectorAll('[data-pat] > .av').forEach(a => {
      a.ondblclick = () => pat(a.parentElement.dataset.pat);
    });
  }
  log.querySelectorAll('[data-poll-tap]').forEach(btn => {
    btn.onclick = () => {
      const [id, i] = btn.dataset.pollTap.split(':').map(Number);
      pollTap(id, i);
    };
  });
  log.querySelectorAll('[data-poll-send]').forEach(btn => {
    btn.onclick = () => pollSend(Number(btn.dataset.pollSend));
  });
  log.querySelectorAll('[data-poll-close]').forEach(btn => {
    btn.onclick = () => pollClose(Number(btn.dataset.pollClose));
  });

  if (jump || near) {
    log.scrollTop = log.scrollHeight;
    $('jumpBottom').classList.add('hidden');
    log.querySelectorAll('img.stk,img.pic').forEach(i => {
      i.onload = () => {
        if (isNearBottom(log)) log.scrollTop = log.scrollHeight;
      };
    });
  } else {
    $('jumpBottom').classList.remove('hidden');
  }
}

export function renderTyping() {
  const bar = $('activityBar');
  const set = S.typing[S.channel] || new Set();
  const acts = Object.values(S.activities)
    .filter(a => a && a.kind && (!a.channel || a.channel === S.channel))
    .map(
      a =>
        `<span class="act-pill"><span class="pulse"></span>${esc(nameOf(a.agent))} ${esc(ACT_TEXT[a.kind] || '正在忙')}${a.detail ? '：' + esc(String(a.detail).slice(0, 26)) : ''}…</span>`
    );
  const jobs = Object.values(S.workJobs)
    .filter(j => j && (j.status === 'QUEUED' || j.status === 'RUNNING'))
    .map(
      j =>
        `<span class="act-pill work"><span class="pulse"></span>${esc(nameOf(j.agent))} · 工作区 ${j.status === 'QUEUED' ? '排队中' : '执行中'}${j.task ? '：' + esc(String(j.task).slice(0, 22)) : ''}</span>`
    );
  const pills = acts.concat(jobs);
  if (bar) {
    bar.innerHTML = pills.join('');
    bar.classList.toggle('hidden', !pills.length);
  }
  $('typing').textContent = set.size ? [...set].map(nameOf).join('、') + ' 正在输入…' : '';
}

export function upsertMessage(m) {
  const list = (S.store[m.channel] ||= []);
  if (m.id != null && list.some(x => x.id === m.id)) return false;
  if (m.sender === 'user') {
    const idx = list.findIndex(x => x._pending && x.sender === 'user' && x.text === m.text);
    if (idx >= 0) {
      list[idx] = m;
      return true;
    }
  }
  list.push(m);
  return true;
}

export async function syncChat(c) {
  if (!c || S.view !== 'chat') return;
  try {
    const r = await api('/api/messages?channel=' + encodeURIComponent(c));
    if (c !== S.channel || S.view !== 'chat') return;
    S.store[c] = r.messages;
    S.typing[c] = new Set(r.typing);
    renderChannels();
    renderLog(false);
    renderTyping();
  } catch {}
}

async function pollSend(id, picks) {
  picks = picks || S.pollPick[id] || [];
  if (!picks.length) return;
  try {
    const r = await api(`/api/polls/${id}/vote`, { picks });
    S.polls[id] = r.poll;
    delete S.pollPick[id];
    renderLog(false);
  } catch (err) {
    $('typing').textContent = '投票失败：' + err.message;
  }
}
function pollTap(id, i) {
  const p = S.polls[id];
  if (!p || p.status !== 'open') return;
  if (p.multi <= 1) return pollSend(id, [i]);
  let cur = [...(S.pollPick[id] || p.votes.user || [])];
  cur = cur.includes(i) ? cur.filter(x => x !== i) : [...cur, i].slice(-p.multi);
  S.pollPick[id] = cur;
  renderLog(false);
}
async function pollClose(id) {
  if (!confirm('现在就结束这个投票？')) return;
  try {
    await api(`/api/polls/${id}/close`, {});
  } catch (err) {
    $('typing').textContent = err.message;
  }
}

async function sendText(text) {
  try {
    await api('/api/send', { channel: S.channel, text });
    return true;
  } catch (err) {
    $('typing').textContent = '发送失败：' + err.message;
    return false;
  }
}

function grow() {
  const box = $('box');
  box.style.height = 'auto';
  box.style.height = Math.min(box.scrollHeight, 140) + 'px';
}

async function send() {
  const box = $('box');
  const text = box.value.trim();
  if (!text) return;
  box.value = '';
  grow();
  hidePop();
  const c = S.channel;
  const tmp = { id: 'tmp-' + Date.now() + '-' + Math.random(), _pending: true, channel: c, sender: 'user', text, ts: Date.now() / 1000, tier: 'light' };
  (S.store[c] ||= []).push(tmp);
  renderChannels();
  renderLog(true);
  if (c.startsWith('dm:') && !(S.typing[c] && S.typing[c].size)) {
    $('typing').textContent = nameOf(c.slice(3)) + ' 正在思考…';
  }
  const ok = await sendText(text);
  if (!ok) {
    const list = S.store[c] || [];
    const idx = list.indexOf(tmp);
    if (idx >= 0) list.splice(idx, 1);
    renderChannels();
    renderLog(false);
    box.value = text;
    grow();
    return;
  }
  if (!S.ws || S.ws.readyState !== 1) syncChat(c);
}

function shrink(file) {
  return new Promise((ok, bad) => {
    const img = new Image();
    const url = URL.createObjectURL(file);
    img.onload = () => {
      const k = Math.min(1, 1536 / Math.max(img.width, img.height));
      const c = document.createElement('canvas');
      c.width = Math.round(img.width * k);
      c.height = Math.round(img.height * k);
      const g = c.getContext('2d');
      g.fillStyle = '#fff';
      g.fillRect(0, 0, c.width, c.height);
      g.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      ok(c.toDataURL('image/jpeg', 0.88));
    };
    img.onerror = () => {
      URL.revokeObjectURL(url);
      bad(new Error('打不开这张图'));
    };
    img.src = url;
  });
}

async function sendPic(file) {
  if (!file || !file.type.startsWith('image/')) return;
  const box = $('box');
  const text = box.value.trim();
  try {
    $('typing').textContent = '图片上传中…';
    await api('/api/image', { channel: S.channel, data: await shrink(file), text });
    $('typing').textContent = '';
    box.value = '';
    grow();
  } catch (err) {
    $('typing').textContent = '图片发送失败：' + err.message;
  }
}

export async function pat(target) {
  try {
    await api('/api/nudge', { channel: S.channel, target });
  } catch (err) {
    $('typing').textContent = err.message;
  }
}

function bindHorizontalWheel(el) {
  if (!el) return;
  el.addEventListener(
    'wheel',
    e => {
      if (el.scrollWidth <= el.clientWidth + 1) return;
      if (Math.abs(e.deltaY) >= Math.abs(e.deltaX) && e.deltaY !== 0) {
        e.preventDefault();
        el.scrollLeft += e.deltaY;
      }
    },
    { passive: false }
  );
}

let stkTab = null;
function renderStickers() {
  const el = $('stkPop');
  const labels = Object.keys(S.stickers);
  if (!labels.length) {
    el.innerHTML = '<div style="padding:8px;color:var(--mute);font-size:13px">stickers 文件夹里还没有图</div>';
    return;
  }
  const prevScroll = el.querySelector('.stkTabs')?.scrollLeft || 0;
  const owners = S.agents.filter(a => labels.some(l => l.startsWith(a.name)));
  const common = labels.filter(l => !owners.some(a => l.startsWith(a.name)));
  const tabs = [...owners.map(a => a.name), ...(common.length ? ['通用'] : [])];
  if (!tabs.includes(stkTab)) {
    stkTab = S.channel.startsWith('dm:') && tabs.includes(S.byId[S.channel.slice(3)]?.name) ? S.byId[S.channel.slice(3)].name : tabs[0];
  }
  const shown = stkTab === '通用' ? common : labels.filter(l => l.startsWith(stkTab));
  el.innerHTML =
    `<div class="stkTabsWrap"><button type="button" class="stkNav" data-stk-dir="-1" aria-label="向左滚动" title="向左滚动">‹</button>` +
    `<div class="stkTabs">${tabs.map(t => `<button type="button" class="chip ${t === stkTab ? 'on' : ''}" data-t="${esc(t)}">${esc(t)}</button>`).join('')}</div>` +
    `<button type="button" class="stkNav" data-stk-dir="1" aria-label="向右滚动" title="向右滚动">›</button></div>` +
    `<div class="stkGrid">` +
    shown
      .map(
        l =>
          `<button type="button" data-l="${esc(l)}" title="${esc(l)}"><img loading="lazy" src="/sticker/${S.stickers[l].split('/').map(encodeURIComponent).join('/')}" alt="${esc(l)}"></button>`
      )
      .join('') +
    '</div>';
  const tabsEl = el.querySelector('.stkTabs');
  const prevBtn = el.querySelector('[data-stk-dir="-1"]');
  const nextBtn = el.querySelector('[data-stk-dir="1"]');
  tabsEl.scrollLeft = prevScroll;
  const active = tabsEl.querySelector('.chip.on');
  if (active) {
    const tr = tabsEl.getBoundingClientRect();
    const ar = active.getBoundingClientRect();
    if (ar.left < tr.left) tabsEl.scrollLeft += ar.left - tr.left - 6;
    else if (ar.right > tr.right) tabsEl.scrollLeft += ar.right - tr.right + 6;
  }
  const syncNav = () => {
    const overflow = tabsEl.scrollWidth > tabsEl.clientWidth + 1;
    prevBtn.classList.toggle('hidden', !overflow);
    nextBtn.classList.toggle('hidden', !overflow);
    if (overflow) {
      prevBtn.disabled = tabsEl.scrollLeft <= 1;
      nextBtn.disabled = tabsEl.scrollLeft + tabsEl.clientWidth >= tabsEl.scrollWidth - 1;
    }
  };
  tabsEl.addEventListener('scroll', syncNav, { passive: true });
  bindHorizontalWheel(tabsEl);
  prevBtn.onclick = () => tabsEl.scrollBy({ left: -180, behavior: 'smooth' });
  nextBtn.onclick = () => tabsEl.scrollBy({ left: 180, behavior: 'smooth' });
  syncNav();
  requestAnimationFrame(syncNav);
  el.querySelectorAll('[data-t]').forEach(b => {
    b.onclick = () => { stkTab = b.dataset.t; renderStickers(); };
  });
  el.querySelectorAll('[data-l]').forEach(b => {
    b.onclick = () => { el.classList.add('hidden'); sendText(`[sticker:${b.dataset.l}]`); };
  });
}

let popItems = [];
let popSel = 0;
let composing = false;
function hidePop() {
  if ($('pop')) $('pop').classList.add('hidden');
  popItems = [];
}
function updatePop() {
  const box = $('box');
  if (S.channel.startsWith('dm:')) return hidePop();
  const m = box.value.slice(0, box.selectionStart).match(/@([^\s@]*)$/);
  if (!m) return hidePop();
  const q = m[1].toLowerCase();
  popItems = [
    { label: 'all', emoji: '📣', hint: '所有人都回' },
    ...channelMembers().map(a => ({ label: a.name, emoji: a.emoji, keys: [a.name, ...(a.aliases || [])] })),
  ].filter(i => !q || (i.keys || [i.label]).some(k => k.toLowerCase().startsWith(q)));
  if (!popItems.length) return hidePop();
  popSel = Math.min(popSel, popItems.length - 1);
  $('pop').innerHTML = popItems
    .map(
      (i, n) =>
        `<button type="button" class="${n === popSel ? 'sel' : ''}" data-n="${n}"><span>${esc(i.emoji)}</span><span>${esc(i.label)}</span><span style="color:var(--mute);font-size:12px">${esc(i.hint || '')}</span></button>`
    )
    .join('');
  $('pop').classList.remove('hidden');
  $('pop')
    .querySelectorAll('button')
    .forEach(b => {
      b.onmousedown = e => { e.preventDefault(); pick(+b.dataset.n); };
    });
}
function pick(n) {
  const box = $('box');
  const at = box.selectionStart;
  const head = box.value.slice(0, at).replace(/@([^\s@]*)$/, '@' + popItems[n].label + ' ');
  box.value = head + box.value.slice(at);
  box.selectionStart = box.selectionEnd = head.length;
  hidePop();
  box.focus();
}

export function initChatEvents() {
  const box = $('box');
  $('sendBtn').onclick = send;
  $('picBtn').onclick = () => $('picIn').click();
  $('picIn').onchange = e => { sendPic(e.target.files[0]); e.target.value = ''; };
  $('stkBtn').onclick = () => { if (!$('stkPop').classList.toggle('hidden')) renderStickers(); };
  bindHorizontalWheel($('chips'));
  $('patBtn').onclick = () => pat(S.channel.slice(3));
  $('editGroup').onclick = () => hooks.onEditGroup(S.groups.find(g => g.id === S.channel));
  $('openSpaceBtn').onclick = () => { if (S.channel.startsWith('dm:')) hooks.onOpenSpace(S.channel.slice(3)); };
  $('back').onclick = () => $('app').classList.remove('chat-open');

  $('log').addEventListener('scroll', () => {
    if (isNearBottom($('log'))) $('jumpBottom').classList.add('hidden');
  });
  $('jumpBottom').onclick = () => {
    $('log').scrollTop = $('log').scrollHeight;
    $('jumpBottom').classList.add('hidden');
  };

  box.addEventListener('paste', e => {
    const f = [...((e.clipboardData || {}).files || [])].find(x => x.type.startsWith('image/'));
    if (f) { e.preventDefault(); sendPic(f); }
  });
  $('log').addEventListener('dragover', e => e.preventDefault());
  $('log').addEventListener('drop', e => {
    const f = [...e.dataTransfer.files].find(x => x.type.startsWith('image/'));
    if (f) { e.preventDefault(); sendPic(f); }
  });
  box.addEventListener('compositionstart', () => { composing = true; });
  box.addEventListener('compositionend', () => { composing = false; updatePop(); });
  box.addEventListener('input', () => { grow(); popSel = 0; updatePop(); });
  box.addEventListener('keydown', e => {
    if (composing || e.isComposing) return;
    if (popItems.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        popSel = (popSel + (e.key === 'ArrowDown' ? 1 : -1) + popItems.length) % popItems.length;
        return updatePop();
      }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); return pick(popSel); }
      if (e.key === 'Escape') return hidePop();
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  });

  // Poll dialog
  $('pollBtn').onclick = () => {
    const d = new Date(Date.now() + 2 * 3600e3);
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    $('pfQ').value = '';
    $('pfOpts').value = '';
    $('pfMulti').value = 1;
    $('pfErr').textContent = '';
    $('pfEnd').value = d.toISOString().slice(0, 16);
    $('pollModal').classList.remove('hidden');
    $('pfQ').focus();
  };
  $('pfCancel').onclick = () => $('pollModal').classList.add('hidden');
  $('pollForm').onsubmit = async e => {
    e.preventDefault();
    const options = $('pfOpts').value.split('\n').map(x => x.trim()).filter(Boolean);
    const deadline = $('pfEnd').value ? new Date($('pfEnd').value).getTime() / 1000 : 0;
    try {
      await api('/api/polls', { channel: S.channel, question: $('pfQ').value, options, deadline, multi: +$('pfMulti').value || 1 });
      $('pollModal').classList.add('hidden');
    } catch (err) {
      $('pfErr').textContent = err.message;
    }
  };
}
