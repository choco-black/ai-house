import { $, api, esc } from './api.js';
import { S, chanAvatar, cycleTheme, face, initTheme } from './state.js';
import {
  bindChatHooks, initChatEvents, openChannel, renderChannels, renderChips,
  renderLog, renderTyping, setChatHeadSub, syncChat, upsertMessage,
} from './chat.js';
import { bindHouseHooks, hideResidentPopover, loadPhotos, loadWorld, renderHouse } from './house.js';
import { bindSpaceHooks, renderSpace } from './space.js';
import { quickDialog, renderConsole, selectPhone } from './console.js';

let pubTimer = null;
let wsWasOpen = false;
let syncTimer = null;
let editingGroup = null;

const showScreen = id => ['public', 'gate', 'app'].forEach(x => $(x).classList.toggle('hidden', x !== id));

async function boot() {
  initTheme();
  const s = await api('/api/state');
  clearInterval(pubTimer);
  S.links = s.links || [];
  S.guestWorld = !!s.guest_world;
  S.guestChatEnabled = !!s.guest_chat_enabled;
  S.guestMainVisible = !!s.guest_main_visible;
  $('pubLinks').innerHTML = S.links
    .map(l => `<a class="ghost lnk" href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.icon || '🔗')} ${esc(l.name)}</a>`)
    .join('');

  if (!s.authed && (s.setup_needed || !s.guest)) {
    s.setup_needed ? showGate(true) : showPublic();
    return;
  }

  S.guest = !s.authed;
  S.agents = s.agents;
  S.me = S.guest ? '群主' : s.me;
  S.myAvatar = s.my_avatar;
  S.byId = Object.fromEntries(S.agents.map(a => [a.id, a]));
  S.former = s.former || {};
  S.needModels = !!s.needs_models;

  $('app').classList.toggle('guest', S.guest);
  $('logoutText').textContent = S.guest ? '登录' : '退出';
  $('logoutIcon').textContent = S.guest ? '🔑' : '↪';
  showScreen('app');

  const [houseData, stkRes, chans] = await Promise.all([
    api('/api/house'),
    api('/api/stickers'),
    api('/api/channels'),
  ]);
  S.houseData = houseData;
  S.stickers = Object.fromEntries(stkRes.stickers.map(x => [x.label, x.file]));
  S.groups = chans.groups;
  S.mainPublic = chans.main !== false;

  const initialView = S.mainPublic ? 'chat' : 'house';
  renderChannels();
  await switchView(initialView, { channel: S.mainPublic ? 'group' : null });
  connect();
  if (!S.guest) {
    api('/api/world')
      .then(w => {
        if (w.notes_unseen) {
          S.unread.house = true;
          renderChannels();
        }
      })
      .catch(() => {});
  }
}

async function showPublic() {
  showScreen('public');
  const load = async () => {
    try {
      S.houseData = await api('/api/house');
      renderHouse($('pubHouse'), false, false);
    } catch {}
  };
  await load();
  pubTimer = setInterval(load, 15000);
}

function showGate(setup) {
  showScreen('gate');
  $('toPublic').classList.toggle('hidden', setup);
  $('gateTitle').textContent = setup ? '设置你的账号' : '登录';
  $('gateHint').textContent = setup ? '第一次打开：设一个群主账号和密码（至少 8 位）。' : '群主登录后可以发消息、管理小屋。';
  $('gateBtn').textContent = setup ? '创建并进入' : '登录';
  $('p').autocomplete = setup ? 'new-password' : 'current-password';
  $('gateForm').onsubmit = async e => {
    e.preventDefault();
    $('gateErr').textContent = '';
    try {
      await api(setup ? '/api/setup' : '/api/login', { username: $('u').value, password: $('p').value });
      $('p').value = '';
      boot();
    } catch (err) {
      $('gateErr').textContent = err.message;
    }
  };
}

function toLogin() {
  if (S.ws) { S.ws.onclose = null; S.ws.close(); }
  showGate(false);
}

export async function switchView(view, opts = {}) {
  if (S.guest && (view === 'space' || view === 'arena' || view === 'console')) view = 'house';
  S.view = view;
  hideResidentPopover();

  const app = $('app');
  app.classList.toggle('no-sidebar', view !== 'chat');
  app.classList.toggle('view-chat', view === 'chat');
  if (view !== 'chat') app.classList.remove('chat-open');

  document.querySelectorAll('#rail .rail-btn[data-view]').forEach(b => {
    b.classList.toggle('on', b.dataset.view === view);
  });
  ['chat', 'house', 'space', 'arena', 'console'].forEach(v => {
    $(v + 'View').classList.toggle('hidden', v !== view);
  });
  $('notice').classList.toggle('hidden', view !== 'chat' || S.guest || !S.needModels);
  $('openSpaceBtn').classList.add('hidden');
  $('patBtn').classList.add('hidden');
  $('editGroup').classList.add('hidden');

  if (view === 'chat') {
    const ch = opts.channel || S.channel || (S.mainPublic ? 'group' : (S.groups[0]?.id || 'dm:' + (S.agents[0]?.id || '')));
    if (ch) await openChannel(ch, Boolean(opts.enterMobile));
    return;
  }
  if (view === 'house') {
    S.unread.house = false;
    $('headAv').innerHTML = '<div class="av grp">🏠</div>';
    $('headTitle').textContent = '小屋';
    $('headSub').textContent = S.guest ? '看看大家现在在哪、在做什么' : '点居民头像可以私聊、看空间、派活或看手机';
    S.houseData = await api('/api/house');
    renderHouse($('appHouse'), !S.guest, !S.guest || S.guestWorld);
    renderChannels();
    if (!S.guest || S.guestWorld) loadWorld();
    return;
  }
  if (view === 'space') {
    if (opts.resident) S.spaceTarget = opts.resident;
    $('headAv').innerHTML = '<div class="av grp">🗂️</div>';
    $('headTitle').textContent = '空间';
    $('headSub').textContent = '成长档案、自我认知演化、私人工作区、作息预约与公共空间';
    renderChannels();
    await renderSpace(Boolean(opts.focusWork));
    return;
  }
  if (view === 'arena') {
    $('headAv').innerHTML = '<div class="av grp">⚔️</div>';
    $('headTitle').textContent = '外部活动';
    $('headSub').textContent = 'Phase 3 外部活动 / 斗蛐蛐规划';
    renderChannels();
    return;
  }
  if (view === 'console') {
    if (opts.tab) S.consoleTab = opts.tab;
    $('headAv').innerHTML = '<div class="av grp">⚙️</div>';
    $('headTitle').textContent = '控制台';
    renderChannels();
    await renderConsole();
  }
}

function connect() {
  if (S.ws) { S.ws.onclose = null; S.ws.close(); }
  S.ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
  S.ws.onopen = () => {
    if (syncTimer) { clearInterval(syncTimer); syncTimer = null; }
    if (wsWasOpen && S.view === 'chat') syncChat(S.channel);
    wsWasOpen = true;
  };
  S.ws.onmessage = async e => {
    const ev = JSON.parse(e.data);
    if (ev.type === 'ping') return;
    if (ev.type === 'message') {
      const m = ev.message;
      if (upsertMessage(m)) {
        if (S.view === 'chat' && m.channel === S.channel) renderLog(m.sender === 'user');
        else S.unread[m.channel] = true;
        renderChannels();
      }
    } else if (ev.type === 'photo') {
      if (S.view === 'house') loadPhotos();
    } else if (ev.type === 'poll') {
      S.polls[ev.poll.id] = ev.poll;
      if (S.view === 'chat' && ev.poll.channel === S.channel) renderLog(false);
    } else if (ev.type === 'typing') {
      const set = (S.typing[ev.channel] ||= new Set());
      ev.on ? set.add(ev.agent) : set.delete(ev.agent);
      if (S.view === 'chat' && ev.channel === S.channel) renderTyping();
    } else if (ev.type === 'activity') {
      if (ev.kind) S.activities[ev.agent] = ev;
      else delete S.activities[ev.agent];
      renderChannels();
      if (S.view === 'chat') renderTyping();
    } else if (ev.type === 'work_status') {
      if (ev.agent) S.workJobs[ev.agent] = ev;
      if (S.view === 'chat') renderTyping();
      if (S.view === 'console' && S.consoleTab === 'usage') renderConsole();
    } else if (ev.type === 'house') {
      if (ev.house.agents.some(a => !S.byId[a.id])) {
        const [state, set] = await Promise.all([api('/api/state'), api('/api/stickers')]);
        S.agents = state.agents;
        S.byId = Object.fromEntries(S.agents.map(a => [a.id, a]));
        S.stickers = Object.fromEntries(set.stickers.map(x => [x.label, x.file]));
        if (S.channel === 'group' && S.info) S.info.members = S.agents.map(a => a.id);
        if (S.view === 'chat') { renderChips(); renderLog(false); }
      }
      const swapped = ev.house.agents.some(x => S.byId[x.id] && (S.byId[x.id].av || '') !== (x.av || ''));
      S.houseData = ev.house;
      for (const x of ev.house.agents) if (S.byId[x.id]) Object.assign(S.byId[x.id], { avatar: x.avatar, av: x.av, af: x.af });
      renderChannels();
      if (swapped && S.view === 'chat') renderLog(false);
      if (S.view === 'house') renderHouse($('appHouse'), !S.guest, !S.guest || S.guestWorld);
      else if (S.view === 'chat') setChatHeadSub();
    } else if (ev.type === 'members') {
      await refreshMembers();
    } else if (ev.type === 'stickers') {
      S.stickers = Object.fromEntries((await api('/api/stickers')).stickers.map(x => [x.label, x.file]));
      if (S.view === 'chat') renderLog(false);
    } else if (ev.type === 'world') {
      if (S.view === 'house') loadWorld();
    } else if (ev.type === 'notes') {
      if (S.view === 'house') loadWorld();
      else if (ev.unseen) { S.unread.house = true; renderChannels(); }
    } else if (ev.type === 'groups') {
      const ch = await api('/api/channels');
      S.groups = ch.groups;
      S.mainPublic = ch.main !== false;
      renderChannels();
      if (S.view === 'chat' && (S.channel.startsWith('g:') || S.channel === 'group')) openChannel(S.channel, false);
    }
  };
  S.ws.onclose = e => {
    if (e.code === 4401) return boot();
    if (!syncTimer) syncTimer = setInterval(() => { if (S.view === 'chat') syncChat(S.channel); }, 3000);
    setTimeout(connect, 2000);
  };
}

async function refreshMembers() {
  const [state, set, house] = await Promise.all([api('/api/state'), api('/api/stickers'), api('/api/house')]);
  S.agents = state.agents;
  S.byId = Object.fromEntries(S.agents.map(a => [a.id, a]));
  S.former = state.former || {};
  S.stickers = Object.fromEntries(set.stickers.map(x => [x.label, x.file]));
  S.myAvatar = state.my_avatar;
  S.needModels = !!state.needs_models;
  S.guestChatEnabled = !!state.guest_chat_enabled;
  S.avVer = Date.now();
  S.houseData = house;

  if (S.channel.startsWith('dm:') && !S.byId[S.channel.slice(3)]) S.channel = 'group';
  if (S.channel === 'group' && S.info) S.info.members = S.agents.map(a => a.id);
  $('notice').classList.toggle('hidden', S.view !== 'chat' || S.guest || !S.needModels);
  if (S.view === 'chat') {
    $('headAv').innerHTML = chanAvatar(S.channel);
    renderChips();
    renderLog(false);
    setChatHeadSub();
  } else if (S.view === 'house') {
    renderHouse($('appHouse'), !S.guest, !S.guest || S.guestWorld);
  } else if (S.view === 'console' && $('modal2').classList.contains('hidden') && $('routeModal').classList.contains('hidden')) {
    renderConsole();
  }
  renderChannels();
}

function groupDialog(g) {
  editingGroup = g;
  $('gfErr').textContent = '';
  $('gfTitle').textContent = g ? '群设置' : '拉个群';
  $('gfSave').textContent = g ? '保存' : '建群';
  $('gfName').value = g ? g.name : '';
  $('gfIntro').value = g ? g.intro : '';
  $('gfPublic').checked = !!(g && g.public);
  $('gfPicks').innerHTML = S.agents
    .map(a => `<label class="pick"><input type="checkbox" value="${a.id}" ${!g || g.members.includes(a.id) ? 'checked' : ''}>${face(a)}<span>${esc(a.name)}</span></label>`)
    .join('');
  $('modal').classList.remove('hidden');
  $('gfName').focus();
}

function initGlobalEvents() {
  $('toLogin').onclick = () => { clearInterval(pubTimer); showGate(false); };
  $('toPublic').onclick = boot;
  $('guestLogin').onclick = toLogin;
  $('themeBtn').onclick = cycleTheme;
  $('pubTheme').onclick = cycleTheme;
  $('logout').onclick = async () => {
    if (S.guest) return toLogin();
    await api('/api/logout', {});
    if (S.ws) { S.ws.onclose = null; S.ws.close(); }
    location.reload();
  };

  document.querySelectorAll('#rail .rail-btn[data-view]').forEach(b => {
    b.onclick = () => switchView(b.dataset.view);
  });

  $('newGroup').onclick = () => groupDialog(null);
  $('gfCancel').onclick = () => $('modal').classList.add('hidden');
  $('groupForm').onsubmit = async e => {
    e.preventDefault();
    const body = {
      name: $('gfName').value,
      intro: $('gfIntro').value,
      public: $('gfPublic').checked,
      members: [...$('gfPicks').querySelectorAll('input:checked')].map(i => i.value),
    };
    try {
      const r = await api(editingGroup ? '/api/groups/' + editingGroup.id.slice(2) : '/api/groups', body);
      $('modal').classList.add('hidden');
      S.groups = (await api('/api/channels')).groups;
      await switchView('chat', { channel: editingGroup ? editingGroup.id : r.id, enterMobile: true });
    } catch (err) {
      $('gfErr').textContent = err.message;
    }
  };

  $('noticeGo').onclick = async () => { await switchView('console', { tab: 'members' }); quickDialog(); };
  $('noticeDemo').onclick = async () => { try { await api('/api/admin/quick', { provider: 'mock' }); } catch {} };

  const closeFileModal = () => {
    $('fileModal').classList.add('hidden');
    if ($('fmBody')) $('fmBody').innerHTML = '';
  };
  $('fmClose').onclick = closeFileModal;
  $('fileModal').addEventListener('click', e => {
    if (e.target === $('fileModal')) closeFileModal();
  });
  document.addEventListener('click', e => {
    if (!e.target.closest('#residentPopover') && !e.target.closest('[data-res]')) hideResidentPopover();
    const copyBtn = e.target.closest('[data-copy-code]');
    if (copyBtn) {
      const code = copyBtn.closest('.md-code')?.querySelector('code')?.textContent || '';
      navigator.clipboard.writeText(code).then(
        () => { copyBtn.textContent = '已复制 ✓'; setTimeout(() => { copyBtn.textContent = '复制'; }, 1400); },
        () => { copyBtn.textContent = '失败'; }
      );
      return;
    }
    const zoom = e.target.closest('[data-zoom-img]');
    if (zoom) window.open(zoom.dataset.zoomImg, '_blank', 'noopener');
  });

  bindChatHooks({
    onOpenSpace: aid => switchView('space', { resident: aid }),
    onEditGroup: g => groupDialog(g),
  });
  bindHouseHooks({
    onDM: aid => switchView('chat', { channel: 'dm:' + aid, enterMobile: true }),
    onSpace: (aid, focusWork) => switchView('space', { resident: aid, focusWork }),
    onPhone: aid => { selectPhone(aid); switchView('console', { tab: 'phones' }); },
    onUnreadChanged: renderChannels,
  });
  bindSpaceHooks({
    onDM: aid => switchView('chat', { channel: 'dm:' + aid, enterMobile: true }),
  });

  initChatEvents();
}

initGlobalEvents();
boot();
