import { $, esc, stIcon } from './api.js';

export const S = {
  guest: false,
  mainPublic: true,
  guestWorld: false,
  guestChatEnabled: false,
  guestMainVisible: false,
  links: [],
  agents: [],
  byId: {},
  former: {},
  groups: [],
  view: 'chat',
  channel: 'group',
  info: null,
  me: '',
  myAvatar: false,
  needModels: false,
  avVer: 0,
  ws: null,
  houseData: null,
  worldData: null,
  stickers: {},
  store: {},
  unread: {},
  typing: {},
  activities: {},
  workJobs: {},
  polls: {},
  pollPick: {},
  photoWallHtml: '',
  consoleTab: 'routes',
  spaceTarget: '',
  spaceTab: 'growth',
  admMembers: null,
  admRoutes: null,
};

export const nameOf = s => (s === 'user' ? S.me : S.byId[s] ? S.byId[s].name : S.former[s] || s);
export const statusOf = id => S.houseData && S.houseData.agents.find(x => x.id === id);
export const roomName = id => {
  const r = S.houseData && S.houseData.rooms.find(x => x.id === id);
  return r ? r.name : '';
};
export const plain = t => String(t || '').replace(/\[sticker:[^\]]+\]/g, '[表情]');

export function face(a, badge = '') {
  if (!a) return '<div class="av grp">💬</div>';
  const img = a.avatar
    ? `background-image:url(/avatar/${a.id}?v=${encodeURIComponent(a.av || '')}${S.avVer});` +
      (a.af ? `background-size:${a.af[0]}% auto;background-position:${a.af[1]}% ${a.af[2]}%;` : '')
    : '';
  return `<div class="av${a.av ? ' fc' : ''}"${a.av ? ` title="头像：${esc(a.av)}"` : ''} style="background-color:${esc(a.color)};${img}">${a.avatar ? '' : esc(a.emoji)}${badge ? `<span class="badge">${badge}</span>` : ''}</div>`;
}

export function avatar(id, withStatus = false) {
  if (id === 'house') return '<div class="av grp">🏠</div>';
  if (id === 'user') {
    return `<div class="av me"${S.myAvatar ? ` style="background-image:url(/avatar/user?v=${S.avVer})"` : ''}>${S.myAvatar ? '' : esc(S.me.slice(0, 1).toUpperCase())}</div>`;
  }
  if (!S.byId[id]) return '<div class="av grp">💬</div>';
  const st = withStatus && statusOf(id);
  return face(S.byId[id], st ? stIcon(st) : '');
}

export const chanAvatar = c => (c.startsWith('dm:') ? avatar(c.slice(3), true) : avatar(c));

export function applyTheme(mode) {
  const root = document.documentElement;
  if (mode === 'light' || mode === 'dark') {
    root.dataset.theme = mode;
    localStorage.setItem('aihouse-theme', mode);
  } else {
    delete root.dataset.theme;
    localStorage.removeItem('aihouse-theme');
  }
  const icon = mode === 'dark' ? '🌙' : mode === 'light' ? '☀️' : '🌓';
  if ($('themeIcon')) $('themeIcon').textContent = icon;
  if ($('pubTheme')) $('pubTheme').textContent = icon;
}

export function initTheme() {
  const saved = localStorage.getItem('aihouse-theme') || '';
  applyTheme(saved);
}

export function cycleTheme() {
  const cur = localStorage.getItem('aihouse-theme') || '';
  const next = cur === '' ? 'dark' : cur === 'dark' ? 'light' : '';
  applyTheme(next);
}
