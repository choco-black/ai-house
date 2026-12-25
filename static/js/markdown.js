import { esc } from './api.js';
import { S } from './state.js';

export function onlySticker(t) {
  return /^\s*\[sticker:[^\]\n]+\]\s*$/.test(t) && Boolean(S.stickers[t.trim().slice(9, -1).trim()]);
}

export function formatMessage(text) {
  const raw = String(text ?? '');
  const codeBlocks = [];

  // Extract fenced code blocks first so inner text is untouched by inline/mention rules.
  const withPlaceholders = raw.replace(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    const cleanLang = esc((lang || 'text').slice(0, 20));
    const cleanCode = esc(code.replace(/\n$/, ''));
    codeBlocks.push(
      `<div class="md-code"><div class="md-code-head"><span>${cleanLang}</span><button type="button" class="md-copy" data-copy-code>复制</button></div><pre><code>${cleanCode}</code></pre></div>`
    );
    return `\u0000CB${idx}\u0000`;
  });

  // Escape everything BEFORE inserting safe HTML tags.
  let h = esc(withPlaceholders);

  // Quotes at start of line
  h = h.replace(/(^|\n)&gt;\s?([^\n]+)/g, '$1<span class="md-quote">$2</span>');

  // Safe links (http/https only)
  h = h.replace(
    /https?:\/\/[^\s<>"'\u0000)]+/g,
    url => `<a class="md-link" href="${url}" target="_blank" rel="noopener noreferrer">${url}</a>`
  );

  // Inline code
  h = h.replace(/`([^`\n]+)`/g, '<code class="md-inline">$1</code>');

  // Bold
  h = h.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');

  // @mentions (longest name first)
  const names = ['all', '所有人', '全体', '大家', '群主', ...S.agents.flatMap(a => [a.name, ...(a.aliases || [])])]
    .filter(Boolean)
    .sort((x, y) => y.length - x.length);
  if (names.length) {
    const re = new RegExp('@(' + names.map(n => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')', 'gi');
    h = h.replace(re, '<span class="at">@$1</span>');
  }

  // Images
  h = h.replace(
    /\[图片:([0-9a-f]{64})\]\n?/g,
    (_, sha) => `<img class="pic" data-zoom-img="/img/${sha}.jpg" src="/img/${sha}.jpg" alt="图片">`
  );

  // Stickers
  h = h.replace(/\[sticker:([^\]\n]+)\]/g, (m, label) => {
    const f = S.stickers[label.trim()];
    if (!f) return m;
    const src = '/sticker/' + f.split('/').map(encodeURIComponent).join('/');
    return `<img class="stk" src="${src}" alt="${label}" title="${label}">`;
  });

  // Restore fenced code blocks
  h = h.replace(/\u0000CB(\d+)\u0000/g, (_, idx) => codeBlocks[Number(idx)] || '');
  return h;
}
