import { $, api, esc, pad2, ROOM_ICON, stIcon, stWord } from './api.js';
import { S, face, nameOf } from './state.js';

let hooks = { onDM: () => {}, onSpace: () => {}, onPhone: () => {}, onUnreadChanged: () => {} };
export function bindHouseHooks(h) { hooks = { ...hooks, ...h }; }

let eatAsk = 0;
let logDay = null;
let logKind = 'all';
let logRows = [];
let calOpen = false;
let calMonth = null;
const LOG_KINDS = [['all', '全部'], ['food', '吃的'], ['out', '出门'], ['life', '作息'], ['game', '游戏'], ['net', '上网'], ['misc', '日常']];
const kindOf = k => ({ meal: 'food', fridge: 'food', dish: 'food', snack: 'food', shop: 'out', outing: 'out', plan: 'out', sleep: 'life', workout: 'life', game: 'game', browse: 'net', discover: 'net', paper: 'net', news: 'net', read: 'misc', shared: 'misc' }[k] || 'misc');

function roomCardHtml(r, clickable, world) {
  const here = S.houseData.agents.filter(a => a.room === r.id);
  if (r.kind === 'out' && !here.length) return '';
  const owners = (r.owners || (r.owner ? [r.owner] : [])).map(id => S.houseData.agents.find(a => a.id === id)).filter(Boolean);
  const owner = owners[0];
  const shared = owners.length > 1;
  const night = owner && here.some(a => owners.includes(a) && a.status === 'sleeping');
  const pawns = here
    .map(
      a => `<${clickable ? 'button type="button"' : 'div'} class="pawn" ${clickable ? `data-res="${a.id}"` : ''} title="${esc(a.name)} · ${esc(stWord(a))}">
        ${face(a, stIcon(a))}<span>${esc(a.name)}</span><small>${esc(stWord(a))}</small>${world ? `<em data-mood="${a.id}"></em>` : ''}</${clickable ? 'button' : 'div'}>`
    )
    .join('');
  return `<section class="room ${r.kind} ${night ? 'night' : ''}" ${owner ? `style="--rc:${esc(owner.color)}"` : ''}>
    <div class="rn"><span>${ROOM_ICON[r.kind] || '🏠'} ${esc(shared ? owners.map(a => a.name).join(' · ') : owner ? owner.name : r.name)}</span><span>${!owner && here.length ? here.length + ' 人' : ''}</span></div>
    ${pawns ? `<div class="occ">${pawns}</div>` : `<div class="vacant">${owner ? '不在房间' : '没人'}</div>`}
    ${world && r.kind === 'living' ? '<div id="newsBoard" class="news-board" hidden></div>' : ''}
    ${world ? owners.map(a => `<div class="decor" data-decor="${a.id}"${shared ? ` data-who="${esc(a.name)}"` : ''}></div>`).join('') : ''}
  </section>`;
}

export function hideResidentPopover() {
  if ($('residentPopover')) $('residentPopover').classList.add('hidden');
}

function showResidentPopover(btn, aid) {
  const pop = $('residentPopover');
  const a = S.byId[aid];
  if (!pop || !a) return;
  const st = S.houseData.agents.find(x => x.id === aid);
  pop.innerHTML = `
    <div class="res-pop-head">${face(a, st ? stIcon(st) : '')}<div><b>${esc(a.name)}</b><small>${esc(st ? stWord(st) : '')}</small></div></div>
    <div class="res-pop-acts">
      <button type="button" class="ghost" data-act="dm">💬 私聊</button>
      <button type="button" class="ghost" data-act="space">🗂️ 空间</button>
      <button type="button" class="ghost" data-act="work">🛠️ 派活</button>
      <button type="button" class="ghost" data-act="phone">📱 手机</button>
    </div>`;
  const rect = btn.getBoundingClientRect();
  const top = Math.min(window.innerHeight - 140, rect.bottom + 8);
  const left = Math.max(12, Math.min(window.innerWidth - 252, rect.left + rect.width / 2 - 120));
  pop.style.top = top + 'px';
  pop.style.left = left + 'px';
  pop.classList.remove('hidden');
  pop.querySelector('[data-act="dm"]').onclick = () => { hideResidentPopover(); hooks.onDM(aid); };
  pop.querySelector('[data-act="space"]').onclick = () => { hideResidentPopover(); hooks.onSpace(aid, false); };
  pop.querySelector('[data-act="work"]').onclick = () => { hideResidentPopover(); hooks.onSpace(aid, true); };
  pop.querySelector('[data-act="phone"]').onclick = () => { hideResidentPopover(); hooks.onPhone(aid); };
}

export function renderHouse(el, clickable, world = clickable) {
  if (!S.houseData || !el) return;
  hideResidentPopover();
  const commonRooms = S.houseData.rooms.filter(r => r.kind !== 'bedroom').map(r => roomCardHtml(r, clickable, world)).filter(Boolean).join('');
  const bedrooms = S.houseData.rooms.filter(r => r.kind === 'bedroom').map(r => roomCardHtml(r, clickable, world)).filter(Boolean).join('');

  el.innerHTML =
    `<div class="hinfo"><span>小屋时间 ${esc(S.houseData.time)}</span><span>💤 睡觉　💻 工作　🍚 吃饭　🎮 游戏　💬 聊天　☕ 休息　🤫 悄悄话　🏋️ 健身　🚶 出门</span></div>` +
    (commonRooms ? `<div class="zone-title">公共区域</div><div class="common-grid">${commonRooms}</div>` : '') +
    (bedrooms ? `<div class="zone-title">居民卧室（${S.houseData.rooms.filter(r => r.kind === 'bedroom').length} 间 · 自适应排列）</div><div class="bedrooms-grid">${bedrooms}</div>` : '');

  if (world) {
    el.innerHTML +=
      `<div class="zone-title">小屋生活与记录</div>
      <div class="world-grid">
        <div class="wcard"><h3>🍽️ 餐桌</h3><div class="dishes" id="table"></div></div>
        <div class="wcard"><h3>📅 约好的事</h3><div class="plans" id="plans"></div></div>
        <div class="wcard"><h3>🧊 冰箱和柜子</h3><div class="dishes" id="cooked"></div><div class="fridge" id="fridge"></div>
          ${S.guest ? '' : '<form class="addfood" id="addFood"><input id="foodIn" placeholder="放点东西进去，比如：鸡蛋 12个" maxlength="24"><button class="ghost">放进去</button></form><div class="err" id="foodErr"></div>'}
        </div>
        <div class="wcard"><h3>🧷 冰箱门上的便签</h3><div class="stick" id="stick"></div>
          ${S.guest ? '' : '<form class="addfood" id="addNote"><input id="noteIn" placeholder="给她们留张便签" maxlength="80"><select id="noteTtl" title="贴多久" aria-label="贴多久"><option value="">自动</option><option value="1">1天</option><option value="3">3天</option><option value="7">7天</option><option value="0">不撕</option></select><button class="ghost">贴上</button></form>'}
          <details class="downs" id="downs"><summary>撕下来的</summary><div id="downList"></div></details>
        </div>
        <div class="wcard wide"><h3>🪑 家里的东西</h3><div class="decor" id="kitchenNow" style="text-align:left;margin:0 0 8px;font-size:13px"></div><div class="fridge" id="things"></div>
          ${S.guest ? '' : '<form class="addfood" id="addThing"><input id="thingIn" placeholder="给家里订点东西，比如：跑步机" maxlength="16"><button class="ghost">下单</button></form>'}
        </div>
        <div class="wcard wide"><h3>📷 相片墙</h3><div class="pwall" id="pwall">${S.photoWallHtml || '<div class="pempty">还没有照片。会画图的成员碰到好玩的事会拍下来，会画画的成员也会把画挂上来。</div>'}</div></div>
        <div class="wcard wide"><h3>📒 小屋日志</h3><div class="ldays" id="ldays"></div><div class="ldays" id="lkinds"></div><div class="wlog" id="wlog"></div></div>
      </div>`;
    renderWorld();
  }

  if (clickable) {
    el.querySelectorAll('[data-res]').forEach(btn => {
      btn.onclick = e => {
        e.stopPropagation();
        showResidentPopover(btn, btn.dataset.res);
      };
    });
  }
}

export async function loadWorld() {
  try {
    S.worldData = await api('/api/world');
    renderWorld();
  } catch {}
  loadPhotos();
}

export async function loadPhotos() {
  const el = $('pwall');
  if (!el) return;
  let r;
  try { r = await api('/api/photos?limit=60'); } catch { return; }
  if (!r.photos.length) return;
  el.innerHTML = S.photoWallHtml = r.photos
    .map(p => {
      const d = new Date(p.ts * 1000);
      const when = d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
      return `<figure class="polaroid ${p.kind || 'photo'}" style="margin:0" data-zoom-img="/img/${p.sha}.jpg"><img loading="lazy" src="/img/${p.sha}.jpg" alt="${esc(p.caption)}">
        <figcaption><div class="cap">${esc(p.caption)}</div><div class="by">${p.kind === 'art' ? '🎨 ' + esc(nameOf(p.photographer)) + ' 画' : p.kind === 'group' ? '📸 合照 · ' + esc(nameOf(p.photographer)) + ' 拍' : '📷 ' + esc(nameOf(p.photographer))} · ${when}${p.subjects.length ? ' · ' + p.subjects.map(x => esc(nameOf(x))).join('、') : ''}</div></figcaption></figure>`;
    })
    .join('');
}

const eatChoices = d => [['bite', '尝一口', d.left > 0.3], ['portion', '吃一份', d.left >= 1.25], ['all', '吃光', true]].filter(o => o[2]);
function dishHtml(d) {
  const bad = d.fresh === '快不行了' || d.fresh === '坏了';
  const btn =
    d.place === 'table'
      ? `<button type="button" data-dish="${d.id}" data-to="fridge" title="收进冰箱">🧊 放冰箱</button>`
      : `<button type="button" data-dish="${d.id}" data-to="table" title="拿出来热一热">🍽️ 拿出来</button>`;
  const head = `<div class="dish q${d.q}"><b>${esc(d.name)}</b> ${+d.qty.toFixed(1)}${esc(d.unit)}<span class="qt">${esc(d.quality)}</span><i>${esc([d.by, d.for ? '留给' + d.for : ''].filter(Boolean).join(' · '))} · <span class="${bad ? 'bad' : ''}">${esc(d.fresh)}</span></i>`;
  if (S.guest) return head + '</div>';
  if (eatAsk === d.id && d.left != null) {
    return head + '<span class="acts">' + eatChoices(d).map(o => `<button type="button" class="eat" data-eat="${d.id}" data-amount="${o[0]}">${o[1]}</button>`).join('') + '<button type="button" data-eat="0" title="先不吃了">✕</button></span></div>';
  }
  const eat = d.left != null ? `<button type="button" class="eat" data-eat="${d.id}" title="吃这道菜">😋 吃</button>` : '';
  return head + `<span class="acts">${eat}${btn}<button type="button" data-dish="${d.id}" data-to="toss" title="倒掉">🗑 倒掉</button></span></div>`;
}

async function editFood(body) {
  try {
    S.worldData.pantry = (await api('/api/pantry', body)).pantry;
    if ($('foodErr')) $('foodErr').textContent = '';
    if (!body.remove && $('foodIn')) $('foodIn').value = '';
    loadWorld();
  } catch (err) {
    if ($('foodErr')) $('foodErr').textContent = err.message;
  }
}

function renderDishes() {
  const ds = S.worldData.dishes || [];
  const table = ds.filter(d => d.place === 'table');
  const cold = ds.filter(d => d.place === 'fridge');
  if ($('table')) $('table').innerHTML = table.length ? table.map(dishHtml).join('') : '<div style="color:var(--mute);font-size:13px">桌上空着</div>';
  if ($('cooked')) $('cooked').innerHTML = cold.length ? '<div style="color:var(--mute);font-size:12px">做好的菜</div>' + cold.map(dishHtml).join('') : '';
  document.querySelectorAll('#table [data-dish],#cooked [data-dish]').forEach(b => {
    b.onclick = async () => { try { await api('/api/dishes', { id: +b.dataset.dish, to: b.dataset.to }); } catch {} loadWorld(); };
  });
  document.querySelectorAll('#table [data-eat],#cooked [data-eat]').forEach(b => {
    b.onclick = async () => {
      const id = +b.dataset.eat;
      const d = (S.worldData.dishes || []).find(x => x.id === id);
      if (b.dataset.amount) { eatAsk = 0; try { await api('/api/dishes', { id, to: 'eat', amount: b.dataset.amount }); } catch {} return loadWorld(); }
      if (d && eatChoices(d).length === 1) { eatAsk = 0; try { await api('/api/dishes', { id, to: 'eat', amount: 'all' }); } catch {} return loadWorld(); }
      eatAsk = id;
      renderDishes();
    };
  });
  const out = (S.worldData.outings || []).map(o => `<div>${o.icon} <b>${esc(o.people)}</b> 在${esc(o.label)}<small>大约 ${new Date(o.until * 1000).toTimeString().slice(0, 5)} 回来</small></div>`);
  const pl = (S.worldData.plans || []).map(p => `<div>${p.icon} <b>${esc(p.when)}</b> ${esc(p.label)} · ${esc(p.by)}约${esc(p.invited)}<small>${p.yes ? '答应了：' + esc(p.yes) : '还没人答应'}${p.no ? ' · 不去：' + esc(p.no) : ''}</small></div>`);
  if ($('plans')) $('plans').innerHTML = out.concat(pl).join('') || '<div style="border:0;color:var(--mute)">还没有约</div>';
}

export function renderWorld() {
  if (!S.worldData || !$('fridge')) return;
  renderDishes();
  const board = $('newsBoard');
  const news = S.worldData.news || [];
  const weather = S.worldData.weather;
  if (board) {
    const hasW = !!(weather && weather.summary);
    board.hidden = !news.length && !hasW;
    board.innerHTML =
      (hasW ? `<div class="weather-line">🌤️ ${esc(weather.summary)}</div>` : '') +
      (news.length ? '<strong>📰 客厅新闻板</strong>' + news.map(item => `<p><b>${esc(item.title)}</b>——${esc(item.fact)}</p>`).join('') : '');
  }
  $('fridge').innerHTML = S.worldData.pantry.length
    ? S.worldData.pantry.map(p => `<span>${esc(p.item)} ${+p.qty.toFixed(1)}${esc(p.unit)}${S.guest ? '' : `<button type="button" data-rm="${esc(p.item)}" title="拿走">×</button>`}</span>`).join('')
    : '<span>空的</span>';
  $('fridge').querySelectorAll('[data-rm]').forEach(b => { b.onclick = () => editFood({ item: b.dataset.rm, remove: true }); });
  if ($('addFood')) {
    $('addFood').onsubmit = e => {
      e.preventDefault();
      const raw = $('foodIn').value.trim();
      const m = raw.match(/^(.+?)\s*(\d+(?:\.\d+)?)?\s*([^\d\s]{0,4})$/);
      if (!m || !m[1]) return;
      const hasQty = m[2] !== undefined;
      editFood({ item: hasQty ? m[1].trim() : raw, qty: hasQty ? +m[2] : 1, unit: hasQty ? m[3] : '份' });
    };
  }
  $('kitchenNow').textContent = '🍳 ' + S.worldData.kitchen;
  $('things').innerHTML =
    S.worldData.things.map(t => `<span><i>${esc(t.place)}</i>${esc(t.name)}${S.guest ? '' : `<button type="button" data-thing="${esc(t.name)}" title="处理掉">×</button>`}</span>`).join('') +
    S.worldData.coming.map(n => `<span style="border-style:dashed"><i>快递中</i>${esc(n)}</span>`).join('');
  $('things').querySelectorAll('[data-thing]').forEach(b => {
    b.onclick = async () => { await api('/api/things', { name: b.dataset.thing, remove: true }); loadWorld(); };
  });
  if ($('addThing')) {
    $('addThing').onsubmit = async e => {
      e.preventDefault();
      const t = $('thingIn').value.trim();
      if (!t) return;
      $('thingIn').value = '';
      await api('/api/things', { name: t });
      loadWorld();
    };
  }
  const left = n => {
    if (!n.expires) return '不撕';
    const h = (n.expires * 1000 - Date.now()) / 36e5;
    return h < 1 ? '快过期' : h < 24 ? `还剩${Math.round(h)}小时` : `还剩${Math.round(h / 24)}天`;
  };
  const ago = t => {
    const h = (Date.now() - t * 1000) / 36e5;
    return h < 1 ? '刚刚' : h < 24 ? `${Math.round(h)}小时前` : `${Math.round(h / 24)}天前`;
  };
  const how = n => (n.status === 'expired' ? `过期了，${esc(n.down_name || '有人')}撕的` : n.status === 'crowded' ? '被新便签挤掉了' : `${esc(n.down_name)}撕的${n.reason ? '：' + esc(n.reason) : ''}`);
  const downs = S.worldData.notes_down || [];
  $('downList').innerHTML = downs.length
    ? downs.map(n => `<div class="${n.author === 'user' && !n.seen ? 'new' : ''}">${n.status === 'done' ? '✓' : '·'} <b>${esc(n.name)}</b>「${esc(n.text)}」<i>${how(n)} · ${ago(n.down_at)}</i></div>`).join('')
    : '<div style="color:var(--mute)">还没有</div>';
  if (S.worldData.notes_unseen) {
    $('downs').open = true;
    api('/api/notes', { seen: true }).catch(() => {});
    S.unread.house = false;
    hooks.onUnreadChanged();
  }
  $('stick').innerHTML = S.worldData.notes.length
    ? S.worldData.notes.map(n => `<div><b>${esc(n.name)}</b><span>${esc(n.text)}<i class="ttl">${left(n)}</i></span>${S.guest ? '' : `<button type="button" data-note="${n.id}" title="撕掉">×</button>`}</div>`).join('')
    : '<div style="background:none;color:var(--mute)">还没有人贴便签</div>';
  $('stick').querySelectorAll('[data-note]').forEach(b => {
    b.onclick = async () => { await api('/api/notes', { remove: +b.dataset.note }); loadWorld(); };
  });
  if ($('addNote')) {
    $('addNote').onsubmit = async e => {
      e.preventDefault();
      const t = $('noteIn').value.trim();
      if (!t) return;
      $('noteIn').value = '';
      await api('/api/notes', { text: t, ttl: $('noteTtl').value });
      loadWorld();
    };
  }
  for (const [id, m] of Object.entries(S.worldData.minds)) {
    const mood = document.querySelector(`#appHouse [data-mood="${id}"]`);
    const dec = document.querySelector(`#appHouse [data-decor="${id}"]`);
    if (mood) mood.textContent = m.mood || '';
    if (dec) dec.textContent = m.decor ? (dec.dataset.who ? dec.dataset.who + '：' : '') + m.decor : '';
  }
  if (!logDay) logDay = S.worldData.log_days[0].day;
  if (logDay === S.worldData.log_days[0].day) logRows = S.worldData.log;
  renderWlog();
}

function dayLabel(day) {
  const [y, m, d] = day.split('-').map(Number);
  const wd = '日一二三四五六'[new Date(y, m - 1, d).getDay()];
  const t = S.worldData.log_days[0].day;
  const prev = new Date(...t.split('-').map((v, i) => (i === 1 ? v - 1 : +v)));
  prev.setDate(prev.getDate() - 1);
  const yd = `${prev.getFullYear()}-${pad2(prev.getMonth() + 1)}-${pad2(prev.getDate())}`;
  return `${m}月${d}日 周${wd}` + (day === t ? ' · 今天' : day === yd ? ' · 昨天' : '');
}
async function pickDay(day) {
  logDay = day;
  calMonth = day.slice(0, 7);
  logRows = day === S.worldData.log_days[0].day ? S.worldData.log : (await api('/api/world/log?day=' + day)).log;
  renderWlog();
  if ($('wlog')) $('wlog').scrollTop = 0;
}
function shiftDay(n) {
  const [y, m, d] = logDay.split('-').map(Number);
  const x = new Date(y, m - 1, d + n);
  const day = `${x.getFullYear()}-${pad2(x.getMonth() + 1)}-${pad2(x.getDate())}`;
  if (day <= S.worldData.log_days[0].day) pickDay(day);
}
function calHtml() {
  const counts = Object.fromEntries(S.worldData.log_days.map(d => [d.day, d.n]));
  const today = S.worldData.log_days[0].day;
  const [y, m] = calMonth.split('-').map(Number);
  const first = new Date(y, m - 1, 1).getDay();
  const n = new Date(y, m, 0).getDate();
  let cells = '日一二三四五六'.split('').map(w => `<i>${w}</i>`).join('') + '<span></span>'.repeat(first);
  for (let d = 1; d <= n; d++) {
    const day = `${y}-${pad2(m)}-${pad2(d)}`;
    const c = counts[day] || 0;
    cells += `<button type="button" data-cal="${day}" class="${day === logDay ? 'on' : ''} ${day === today ? 'today' : ''}" ${day > today ? 'disabled' : ''}>${d}${c ? `<small>${c}</small>` : ''}</button>`;
  }
  const next = `${m === 12 ? y + 1 : y}-${pad2(m === 12 ? 1 : m + 1)}`;
  const prev = `${m === 1 ? y - 1 : y}-${pad2(m === 1 ? 12 : m - 1)}`;
  return `<div class="calhead"><button type="button" data-mon="${prev}">‹</button><b>${y}年${m}月</b><button type="button" data-mon="${next}" ${next > today.slice(0, 7) ? 'disabled' : ''}>›</button><button type="button" data-cal="${today}" class="ghost">今天</button></div><div class="calgrid">${cells}</div>`;
}
function renderWlog() {
  if (!$('wlog')) return;
  const today = S.worldData.log_days[0].day;
  calMonth = calMonth || logDay.slice(0, 7);
  $('ldays').innerHTML =
    `<div class="daybar"><button type="button" data-step="-1">‹</button><button type="button" id="calBtn" class="${calOpen ? 'on' : ''}">📅 ${dayLabel(logDay)}<small>${logRows.length} 条</small></button><button type="button" data-step="1" ${logDay >= today ? 'disabled' : ''}>›</button></div>` +
    (calOpen ? `<div class="cal">${calHtml()}</div>` : '');
  $('calBtn').onclick = () => { calOpen = !calOpen; calMonth = logDay.slice(0, 7); renderWlog(); };
  $('ldays').querySelectorAll('[data-step]').forEach(b => { b.onclick = () => shiftDay(+b.dataset.step); });
  $('ldays').querySelectorAll('[data-mon]').forEach(b => { b.onclick = () => { calMonth = b.dataset.mon; renderWlog(); }; });
  $('ldays').querySelectorAll('[data-cal]').forEach(b => { b.onclick = () => { calOpen = false; pickDay(b.dataset.cal); }; });
  const count = k => (k === 'all' ? logRows.length : logRows.filter(r => kindOf(r.kind) === k).length);
  $('lkinds').innerHTML = LOG_KINDS.filter(([k]) => k === 'all' || count(k))
    .map(([k, n]) => `<button type="button" class="chip ${k === logKind ? 'on' : ''}" data-kind="${k}">${n}<small> ${count(k)}</small></button>`)
    .join('');
  $('lkinds').querySelectorAll('[data-kind]').forEach(b => { b.onclick = () => { logKind = b.dataset.kind; renderWlog(); }; });
  const rows = logRows.filter(r => logKind === 'all' || kindOf(r.kind) === logKind).reverse();
  $('wlog').innerHTML =
    rows.map(r => `<div><time>${r.hm}</time>${esc(r.text)}</div>`).join('') ||
    `<div class="d">${logRows.length ? '这一天没有这类记录。' : '这一天还没有记录。吃饭、买菜、睡觉起床都会记在这里。'}</div>`;
}
