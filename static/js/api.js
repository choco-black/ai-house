export const $ = id => document.getElementById(id);

export const api = async (path, body) => {
  const r = await fetch(
    path,
    body !== undefined
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
      : {}
  );
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `请求失败 (${r.status})`);
  return j;
};

export const upload = async (url, file) => {
  const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': file.type }, body: file });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || '上传失败');
  return j;
};

export const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
export const pad2 = n => String(n).padStart(2, '0');
export const h2t = h => pad2(Math.floor(h)) + ':' + pad2(Math.round((h % 1) * 60) % 60);
export const t2h = t => {
  const [a, b] = String(t || '0:0').split(':').map(Number);
  return (a || 0) + (b || 0) / 60;
};
export const modelsText = v => (Array.isArray(v) ? v.join(', ') : v || '');
export const fmtTokens = n => (n >= 1e6 ? (n / 1e6).toFixed(2) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(n || 0));
export const fmtBytes = n => (n >= 1024 * 1024 ? (n / (1024 * 1024)).toFixed(1) + ' MB' : n >= 1024 ? (n / 1024).toFixed(1) + ' KB' : `${n || 0} B`);
export const fmtTimeAgo = ts => {
  const h = (Date.now() - ts * 1000) / 36e5;
  return h < 1 ? '刚刚' : h < 24 ? `${Math.round(h)} 小时前` : `${Math.round(h / 24)} 天前`;
};

export const ICON = {
  sleeping: '💤', working: '💻', eating: '🍚', gaming: '🎮', chatting: '💬',
  relaxing: '☕', whispering: '🤫', shopping: '🛒', cooking: '🍳', outing: '🚶',
  exercising: '🏋️', unwell: '🤢',
};
export const WORD = {
  sleeping: '睡觉中', working: '工作中', eating: '吃饭中', gaming: '打游戏', chatting: '聊天中',
  relaxing: '休息中', whispering: '说悄悄话', shopping: '出门买菜', cooking: '做饭中',
  outing: '出门玩', exercising: '健身中', unwell: '不舒服',
};
export const OUTING = {
  park: ['🌳', '公园散步'], hike: ['⛰️', '爬山'], movie: ['🎬', '看电影'], mall: ['🛍️', '逛街'],
  eatout: ['🍲', '下馆子'], cafe: ['☕', '咖啡馆'], library: ['📚', '图书馆'], museum: ['🖼️', '看展'],
  sport: ['🏃', '运动'], ktv: ['🎤', '唱K'], fun: ['🎢', '游乐园'], night: ['🌙', '逛夜市'],
  stars: ['🌠', '看星星'], other: ['🚶', '出门转转'],
};
export const ROOM_ICON = { bedroom: '🛏️', living: '🛋️', game: '🎮', dining: '🍽️', out: '🚪' };
export const ACT_TEXT = {
  wiki: '正在查维基',
  book: '正在找书',
  music: '正在找歌',
  news: '正在搜资讯',
  media: '正在查作品',
  video: '正在看视频',
  webpage: '正在用远程浏览器看网页',
  video_frames: '正在抽帧看视频画面',
  workshop: '正在远程工坊(Instabox)干活',
  web: '正在上网查资料',
  search: '正在翻聊天记录',
  read: '正在看书',
  shared: '正在翻共享笔记',
  work: '正在工作区干活',
  diary: '正在写日记',
};
export const SLOT_LABELS = {
  chat: ['日常聊天 chat', '普通群聊与私聊默认线路'],
  think: ['认真思考 think', '/认真 或保守自动升级时使用'],
  impulse: ['主动冲动 impulse', '自主决定要不要开口说话'],
  work: ['工作区 work', '需要执行 CLI/读写文件的任务'],
  diary: ['写日记 diary', '睡前总结当天记忆'],
  web: ['联网搜索 web', '[上网] 查资料时优先使用'],
  vision: ['看图识图 vision', '消息带图片时优先使用'],
};
export const CAP_LABELS = {
  text: '文本',
  reasoning: '推理',
  vision: '识图',
  web: '联网',
  tools: '工具/CLI',
};
export const SYS_ROLE_LABELS = {
  summarizer: '记忆摘要 (summarizer)',
  narrator: '世界/饭菜旁白 (narrator)',
  router: '后台路由 (router)',
};
export const stIcon = a => (a.status === 'outing' && OUTING[a.activity] ? OUTING[a.activity][0] : ICON[a.status] || '');
export const stWord = a => (a.status === 'outing' && OUTING[a.activity] ? OUTING[a.activity][1] : WORD[a.status] || '');
