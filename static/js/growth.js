import { $, api, esc, fmtTimeAgo, ACT_TEXT } from './api.js';
import { S, face } from './state.js';

const EVENT_TYPE_LABELS = {
  workshop: '远程工坊',
  work: '工作区任务',
  reading: '读书',
  wiki: '查维基',
  'discovery:book': '找书',
  'discovery:music': '找歌',
  'discovery:news': '搜资讯',
  'discovery:media': '查作品',
  'discovery:video': '看视频',
  'remote:webpage': '看网页',
  'remote:video_frames': '看视频画面',
  shared_write: '写共享笔记',
  shared_read: '看共享笔记',
  showcase: '晒成果',
  activity: '其他活动',
};

const INITIATOR_LABELS = {
  self: '自主',
  user: '受群主所托',
  peer: '与室友互动',
  world: '世界触发',
  admin: '管理任务',
};

const EVENT_STATUS_LABELS = {
  OK: '成功',
  COMPLETED: '已完成',
  REPLIED: '已回复',
  PARTIAL: '部分完成',
  FAILED: '失败',
  INTERRUPTED: '已中断',
};

const VISIBILITY_LABELS = {
  private: '私密',
  shared: '共享',
  house_public: '公开',
};

const GOAL_STATUS = {
  active: ['◉', '进行中'],
  paused: ['○', '暂停'],
  completed: ['✓', '已完成'],
  abandoned: ['◌', '已放弃'],
};

const INTEREST_STATUS = {
  active: '活跃',
  emerging: '萌芽',
  fading: '淡出',
  dormant: '沉寂',
};

const REASON_LABELS = {
  legacy_baseline: '旧版迁移基线',
  reflection: '周期自我反思',
  sync: '同步更新',
};

const _FAIL_STATUSES = new Set(['FAILED', 'PARTIAL', 'INTERRUPTED']);

function eventTypeLabel(t) {
  const key = String(t || 'activity');
  return EVENT_TYPE_LABELS[key] || key;
}

function parseUtcDayMs(dayStr) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(dayStr || '').trim());
  if (!m) return NaN;
  return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

function computeResidenceDay(joinedDay, todayDay) {
  const j = parseUtcDayMs(joinedDay);
  const t = parseUtcDayMs(todayDay);
  if (!Number.isFinite(j) || !Number.isFinite(t)) return 0;
  return Math.max(1, Math.floor((t - j) / 86400000) + 1);
}

function formatClock(tsSec) {
  const n = Number(tsSec || 0);
  if (!Number.isFinite(n) || n <= 0) return '';
  const d = new Date(n * 1000);
  const pad = v => String(v).padStart(2, '0');
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatHm(tsSec) {
  const n = Number(tsSec || 0);
  if (!Number.isFinite(n) || n <= 0) return '';
  const d = new Date(n * 1000);
  const pad = v => String(v).padStart(2, '0');
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatCountdown(targetTs, nowTs) {
  const t = Number(targetTs || 0);
  const now = Number(nowTs || Date.now() / 1000);
  if (!Number.isFinite(t) || t <= 0) return '';
  const diffMin = Math.round((t - now) / 60);
  if (diffMin <= -60) return `已过约 ${Math.round(-diffMin / 60)} 小时`;
  if (diffMin < 0) return `已到点（过 ${-diffMin} 分钟）`;
  if (diffMin < 2) return '即将到点';
  if (diffMin < 60) return `${diffMin} 分钟后`;
  const h = Math.floor(diffMin / 60);
  const m = diffMin % 60;
  return m ? `${h} 小时 ${m} 分钟后` : `${h} 小时后`;
}

function reflectStatusBadge(sr) {
  const info = sr || {};
  if (info.due) {
    return { cls: 'ok', text: `可进行周期反思 · ${info.active_days || 0} 活跃天 / ${info.signal_count || 0} 条信号` };
  }
  const r = String(info.reason || '');
  if (r === 'cooldown') {
    return { cls: 'mute', text: `冷却中 · 距上次反思 ${info.days_since_last ?? 0} 天` };
  }
  if (r === 'insufficient_active_days') {
    return { cls: 'mute', text: `活跃天数积累中 · ${info.active_days || 0} 天` };
  }
  if (r === 'insufficient_signals') {
    return { cls: 'mute', text: `经历信号积累中 · ${info.signal_count || 0} 条` };
  }
  return { cls: 'mute', text: '暂未到周期反思条件' };
}

function liveStatusText(aid, info) {
  const st = info?.state || {};
  const act = info?.activity || S.activities[aid];
  const job = info?.work_job || S.workJobs[aid];
  if (job && (job.status === 'RUNNING' || job.status === 'QUEUED')) return `工作区 ${job.status}`;
  if (act && act.kind) return ACT_TEXT[act.kind] || act.kind;
  const s = String(st.status || 'HOME');
  return s === 'HOME' ? '独处 / 小屋内' : s;
}

function buildBaselineOptions(originMd, personaMd, history) {
  const opts = [];
  if (originMd) {
    opts.push({
      key: 'origin',
      label: '🌱 刚入住初始设定 (origin.md)',
      meta: '入住初始设定 · 只读基线',
      text: originMd,
    });
  }
  if (personaMd && personaMd !== originMd) {
    opts.push({
      key: 'persona',
      label: '📝 当前基础人设 (persona.md)',
      meta: '当前生效基础人设',
      text: personaMd,
    });
  }
  history.forEach((h, idx) => {
    const ver = idx + 1;
    const sum = String(h.summary || '').trim();
    const shortSum = sum ? ` · ${sum.slice(0, 22)}${sum.length > 22 ? '…' : ''}` : '';
    const rLabel = REASON_LABELS[h.reason] || h.reason || '历史快照';
    opts.push({
      key: `h:${idx}`,
      label: `v${ver} · ${h.day || ''}${shortSum}`,
      meta: `${h.day || ''} · ${rLabel}${sum ? ` · ${sum}` : ''}`,
      text: String(h.text || ''),
      ver,
      day: h.day || '',
    });
  });
  return opts;
}

function renderActivityBody(stats) {
  const s = stats || {};
  const total = Number(s.total || 0);
  const selfN = Number(s.self_initiated || 0);
  const extN = Number(s.external_initiated || 0);
  const verOk = Number(s.verified_ok || 0);
  const failN = Number(s.failed_or_partial || 0);
  if (total === 0) {
    return '<div class="hint">这段时间里还没有记录到结构化经历事件。</div>';
  }
  const selfPct = Math.round((selfN / total) * 100);
  const extPct = Math.max(0, 100 - selfPct);
  const entries = Object.entries(s.by_type || {})
    .map(([k, v]) => [k, Number(v || 0)])
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1]);
  const maxVal = entries.length ? entries[0][1] : 1;

  return `
    <div class="ratio-meta tnum">
      <span><i class="ratio-dot self"></i>自主投入 <b>${selfN}</b> 次 (${selfPct}%)</span>
      <span><i class="ratio-dot ext"></i>外部 / 协作 <b>${extN}</b> 次 (${extPct}%)</span>
    </div>
    <div class="ratio-bar" role="img" aria-label="自主投入 ${selfPct}%，外部协作 ${extPct}%">
      <div class="ratio-seg self" style="width:${selfPct}%"></div>
      <div class="ratio-seg ext" style="width:${extPct}%"></div>
    </div>
    <div class="outcome-pills tnum">
      <span class="gbadge gbadge-ok">已验证完成 ${verOk}</span>
      <span class="gbadge ${failN > 0 ? 'gbadge-warn' : 'gbadge-mute'}">失败 / 中断 ${failN}</span>
      <span class="gbadge gbadge-mute">合计 ${total} 次</span>
    </div>
    <div class="act-bars">
      ${entries
        .slice(0, 8)
        .map(([k, v]) => {
          const w = Math.max(6, Math.round((v / maxVal) * 100));
          return `<div class="act-bar-row">
            <span class="act-bar-lbl">${esc(eventTypeLabel(k))}</span>
            <div class="act-bar-track"><div class="act-bar-fill" style="width:${w}%"></div></div>
            <span class="act-bar-num tnum">${v} 次</span>
          </div>`;
        })
        .join('')}
    </div>`;
}

function renderGoalCard(g) {
  const st = String(g.status || 'active');
  const [icon, label] = GOAL_STATUS[st] || ['○', st];
  const initLabel = INITIATOR_LABELS[String(g.initiator || 'self')] || '';
  const evLen = Array.isArray(g.evidence) ? g.evidence.length : 0;
  return `<div class="goal-item goal-${esc(st)}">
    <div class="goal-head">
      <span class="goal-icon" aria-hidden="true">${icon}</span>
      <b class="goal-title">${esc(g.title || '')}</b>
      <span class="gbadge gbadge-${st === 'active' ? 'accent' : st === 'completed' ? 'ok' : st === 'abandoned' ? 'warn' : 'mute'}">${esc(label)}</span>
    </div>
    ${st === 'active' && g.next_step ? `<div class="goal-next">下一步：${esc(g.next_step)}</div>` : ''}
    ${g.note ? `<div class="goal-note">${esc(g.note)}</div>` : ''}
    <div class="goal-meta tnum">
      ${initLabel ? `<span>${esc(initLabel)}</span>` : ''}
      ${g.created_day ? `<span>建于 ${esc(g.created_day)}</span>` : ''}
      ${g.updated_day && g.updated_day !== g.created_day ? `<span>更新 ${esc(g.updated_day)}</span>` : ''}
      ${evLen > 0 ? `<span>关联 ${evLen} 条经历</span>` : ''}
    </div>
  </div>`;
}

function renderTimelineBody(filter, events, observations) {
  if (filter === 'obs') {
    if (!observations.length) return '<div class="hint">还没有候选观察记录。</div>';
    return `<div class="tl-list">${observations
      .map(o => {
        const init = String(o.initiator_hint || 'self');
        const evLen = Array.isArray(o.evidence) ? o.evidence.length : 0;
        return `<div class="tl-item tl-obs">
          <div class="tl-top">
            <span class="tl-day tnum">${esc(o.day || '')}</span>
            <span class="gbadge ${init === 'self' ? 'gbadge-accent' : 'gbadge-mute'}">${esc(INITIATOR_LABELS[init] || init)}</span>
            ${o.source ? `<span class="cap">${esc(o.source)}</span>` : ''}
            ${evLen ? `<span class="hint tnum" style="margin:0 0 0 auto">关联 ${evLen} 条经历</span>` : ''}
          </div>
          <div class="tl-text">${esc(o.text || '')}</div>
        </div>`;
      })
      .join('')}</div>`;
  }

  let list = events;
  if (filter === 'self') list = events.filter(e => String(e.initiator || '').toLowerCase() === 'self');
  else if (filter === 'ext') list = events.filter(e => String(e.initiator || '').toLowerCase() !== 'self');
  else if (filter === 'fail') list = events.filter(e => _FAIL_STATUSES.has(String(e.status || '').toUpperCase()));

  if (!list.length) {
    return '<div class="hint">当前筛选条件下没有记录。</div>';
  }
  return `<div class="tl-list">${list
    .map(ev => {
      const init = String(ev.initiator || 'world').toLowerCase();
      const statusRaw = String(ev.status || 'OK').toUpperCase();
      const isFail = _FAIL_STATUSES.has(statusRaw);
      const vis = String(ev.visibility || 'private').toLowerCase();
      const target = String(ev.target || '').trim();
      const summary = String(ev.summary || '').trim();
      const arts = Array.isArray(ev.artifacts) ? ev.artifacts : [];
      const hm = formatHm(ev.ts);
      return `<div class="tl-item ${isFail ? 'is-fail' : ''}">
        <div class="tl-top">
          <span class="tl-day tnum">${esc(ev.day || '')}${hm ? ` ${esc(hm)}` : ''}</span>
          <span class="cap">${esc(eventTypeLabel(ev.type))}</span>
          <span class="gbadge ${init === 'self' ? 'gbadge-accent' : 'gbadge-mute'}">${esc(INITIATOR_LABELS[init] || init)}</span>
          <span class="gbadge ${isFail ? 'gbadge-warn' : ev.verified ? 'gbadge-ok' : 'gbadge-mute'}">${esc(EVENT_STATUS_LABELS[statusRaw] || statusRaw)}</span>
          <span class="tl-vis">${esc(VISIBILITY_LABELS[vis] || vis)}</span>
        </div>
        <div class="tl-text">${target ? `<b>${esc(target)}</b>${summary && summary !== target ? ` — ${esc(summary)}` : ''}` : esc(summary || '（无摘要）')}</div>
        ${arts.length ? `<div class="tl-arts">${arts.slice(0, 6).map(a => `<span class="cap mono">${esc(a)}</span>`).join('')}${arts.length > 6 ? `<span class="hint" style="margin:0">+${arts.length - 6}</span>` : ''}</div>` : ''}
      </div>`;
    })
    .join('')}</div>`;
}

export async function renderGrowthProfile(container, aid, agent, info, hooks = {}) {
  if (!container) return;
  container.innerHTML = '<div class="empty">正在加载成长档案…</div>';

  let cog;
  let evRes;
  try {
    [cog, evRes] = await Promise.all([
      api(`/api/habitat/cognition/${encodeURIComponent(aid)}?include_history_text=1`),
      api(`/api/habitat/events/${encodeURIComponent(aid)}?limit=30&days=30`),
    ]);
  } catch (err) {
    if (S.spaceTarget !== aid || S.spaceTab !== 'growth') return;
    container.innerHTML = `<div class="err">读取成长档案失败：${esc(err.message)}</div>`;
    return;
  }

  if (S.spaceTarget !== aid || S.spaceTab !== 'growth') return;

  const selfMd = String(cog.self_md || '').trim();
  const originMd = String(cog.origin_md || '').trim();
  const personaMd = String(cog.persona_md || '').trim();
  const history = Array.isArray(cog.history) ? cog.history : [];
  const goals = Array.isArray(cog.goals) ? cog.goals : [];
  const interests = Array.isArray(cog.interests) ? cog.interests : [];
  const observations = Array.isArray(cog.observations) ? cog.observations : [];
  const meta = cog.reflection_meta || {};
  const sr = cog.should_reflect || {};
  const schedule = cog.schedule || {};
  const stats14 = cog.activity_stats_14d || {};
  const stats30 = cog.activity_stats_30d || {};
  const events = Array.isArray(evRes?.events) ? evRes.events : [];
  const houseNowTs = Number(cog.house_now_ts || Date.now() / 1000);

  const resDay = computeResidenceDay(cog.joined_day, cog.today);
  const resDayLabel = resDay > 0 ? `入住第 ${resDay} 天` : '新入住';
  const activeGoals = goals.filter(g => String(g.status || 'active') === 'active');
  const pausedGoals = goals.filter(g => String(g.status || '') === 'paused');
  const archivedGoals = goals.filter(g => {
    const s = String(g.status || '');
    return s === 'completed' || s === 'abandoned';
  });
  const activeInterests = interests.filter(i => String(i.status || '') === 'active');
  const interestRank = { active: 0, emerging: 1, fading: 2, dormant: 3 };
  const sortedInterests = interests.slice().sort((a, b) => {
    const ra = interestRank[String(a.status || '')] ?? 2;
    const rb = interestRank[String(b.status || '')] ?? 2;
    if (ra !== rb) return ra - rb;
    return Number(b.self_count || 0) - Number(a.self_count || 0);
  });

  const srBadge = reflectStatusBadge(sr);
  const baseOpts = buildBaselineOptions(originMd, personaMd, history);
  const defaultDiffOpen = Boolean(selfMd && (originMd || personaMd || history.length >= 2));
  const defaultBaseKey = history.length >= 2 ? 'h:0' : originMd ? 'origin' : personaMd ? 'persona' : history.length ? 'h:0' : '';

  const hasWakeup = Number(schedule.next_wakeup || 0) > 0;
  const wakeupStr = hasWakeup ? formatClock(schedule.next_wakeup) : '';
  const wakeupRel = hasWakeup ? formatCountdown(schedule.next_wakeup, houseNowTs) : '';

  container.innerHTML = `
    <div class="growth-wrap">
      <div class="growth-hero">
        <div class="growth-hero-main">
          ${face(agent)}
          <div class="growth-hero-id">
            <div class="growth-hero-name">
              <h2>${esc(agent?.name || aid)}</h2>
              <span class="gbadge gbadge-accent tnum">${esc(resDayLabel)}</span>
              <span class="gbadge gbadge-mute">${esc(liveStatusText(aid, info))}</span>
            </div>
            <div class="growth-hero-stats tnum">
              <span>自我认知 <b>${history.length ? `v${history.length}` : '待生成'}</b></span>
              <span>近 30 天经历 <b>${Number(stats30.total || 0)}</b>（自主 ${Number(stats30.self_initiated || 0)}）</span>
              <span>进行中目标 <b>${activeGoals.length}</b></span>
              <span>活跃兴趣 <b>${activeInterests.length}</b></span>
            </div>
          </div>
        </div>
        <div class="growth-hero-acts">
          <span class="gbadge gbadge-${srBadge.cls} tnum">${esc(srBadge.text)}</span>
          <button type="button" class="primary" id="gpReflectBtn" style="width:auto;margin:0;padding:7px 14px">🪞 立即整理反思</button>
          <div id="gpReflectMsg" class="hint hidden" style="margin:0;text-align:right"></div>
        </div>
      </div>

      <div class="scard growth-self-card">
        <div class="scard-head">
          <div>
            <h3>🪞 她现在的自我认识 <span class="hint mono" style="margin:0">self.md</span></h3>
          </div>
          <div class="growth-self-actions">
            ${baseOpts.length ? `<button type="button" class="ghost" id="gpDiffToggle" style="padding:4px 10px;font-size:12px">⇄ 刚入住 / 历史对比</button>` : ''}
          </div>
        </div>
        ${selfMd
          ? `<div class="growth-prose">${esc(selfMd)}</div>`
          : `<div class="growth-empty-note">还没有生成自我认知文本。平时睡前日记会自动沉淀观察、目标与兴趣；满足周期条件后会自动整理，也可以点右上角「立即整理反思」体验一次。</div>`}
        <div class="growth-self-meta tnum">
          <span>上次更新：<b>${esc(meta.last_reflection_day || '尚未生成')}</b></span>
          <span>累计反思：<b>${Number(meta.reflection_count || 0)}</b> 次</span>
          <span>历史版本：<b>${history.length}</b> 份</span>
          ${meta.last_summary ? `<span class="growth-last-sum">最近变化：${esc(meta.last_summary)}</span>` : ''}
        </div>
        ${baseOpts.length ? `
          <div id="gpDiffBox" class="diff-box ${defaultDiffOpen ? '' : 'hidden'}">
            ${history.length > 0 ? `<div class="ver-strip" aria-label="历史版本时间轴">${
              history
                .map((h, idx) => `<button type="button" class="ver-chip tnum" data-ver-key="h:${idx}">v${idx + 1} · ${esc(String(h.day || '').slice(5))}</button>`)
                .join('')
            }${originMd ? `<button type="button" class="ver-chip" data-ver-key="origin">🌱 入住初始</button>` : ''}</div>` : ''}
            <div class="diff-grid">
              <div class="diff-pane">
                <div class="diff-pane-head">
                  <select id="gpBaseSelect" aria-label="选择对比基线版本">
                    ${baseOpts.map(o => `<option value="${esc(o.key)}" ${o.key === defaultBaseKey ? 'selected' : ''}>${esc(o.label)}</option>`).join('')}
                  </select>
                </div>
                <div id="gpBaseMeta" class="diff-pane-meta"></div>
                <div id="gpBaseText" class="diff-pane-text"></div>
              </div>
              <div class="diff-pane current">
                <div class="diff-pane-head"><b>✨ 当前自我认知 (self.md)</b></div>
                <div class="diff-pane-meta tnum">${esc(meta.last_reflection_day ? `${meta.last_reflection_day} 更新` : '等待首次反思')}${meta.last_summary ? ` · ${esc(meta.last_summary)}` : ''}</div>
                <div class="diff-pane-text">${selfMd ? esc(selfMd) : '（尚未生成当前自我认知）'}</div>
              </div>
            </div>
          </div>` : ''}
      </div>

      <div class="space-grid">
        <div class="space-col">
          <div class="scard">
            <div class="scard-head">
              <h3>📊 主动投入 vs 外部托付</h3>
              <div class="seg-mini">
                <button type="button" class="chip" data-gp-win="14">近 14 天</button>
                <button type="button" class="chip on" data-gp-win="30">近 30 天</button>
              </div>
            </div>
            <div id="gpStatsBody">${renderActivityBody(stats30)}</div>
          </div>

          <div class="scard">
            <div class="scard-head">
              <h3>✨ 兴趣来源追踪 <span class="hint mono" style="margin:0">interests.json</span></h3>
              <span class="hint tnum" style="margin:0">${interests.length} 项</span>
            </div>
            <div class="hint" style="margin:0 0 10px">区分真实自主投入与外部任务，防止把群主派活误当成个人兴趣。</div>
            ${sortedInterests.length
              ? `<div class="interest-list">${sortedInterests
                  .map(it => {
                    const st = String(it.status || 'emerging');
                    const sCnt = Number(it.self_count || 0);
                    const eCnt = Number(it.external_count || 0);
                    const badgeCls = st === 'active' ? 'ok' : st === 'emerging' ? 'accent' : st === 'fading' ? 'warn' : 'mute';
                    return `<div class="interest-item interest-${esc(st)}">
                      <div class="interest-head">
                        <b>${esc(it.topic || '')}</b>
                        <span class="gbadge gbadge-${badgeCls}">${esc(INTEREST_STATUS[st] || st)}</span>
                      </div>
                      <div class="interest-prov tnum">
                        <span class="prov-pill self">自主 ${sCnt}</span>
                        <span class="prov-pill ext">外部 ${eCnt}</span>
                        <span class="hint" style="margin:0 0 0 auto">${esc(it.first_seen || '')}${it.last_seen && it.last_seen !== it.first_seen ? ` ~ ${esc(it.last_seen)}` : ''}</span>
                      </div>
                      ${it.note ? `<div class="interest-note">${esc(it.note)}</div>` : ''}
                    </div>`;
                  })
                  .join('')}</div>`
              : '<div class="hint">暂时还没有记录到兴趣信号。随着日常阅读、检索、创作与睡前日记会逐步沉淀。</div>'}
          </div>
        </div>

        <div class="space-col">
          <div class="scard">
            <div class="scard-head">
              <h3>🎯 个人目标 <span class="hint mono" style="margin:0">goals.json</span></h3>
              <span class="hint tnum" style="margin:0">${activeGoals.length} 进行中 / ${goals.length} 总计</span>
            </div>
            ${goals.length
              ? `<div class="goal-list">
                  ${[...activeGoals, ...pausedGoals].map(renderGoalCard).join('')}
                  ${!activeGoals.length && !pausedGoals.length ? '<div class="hint">目前没有进行中或暂停的目标。</div>' : ''}
                  ${archivedGoals.length
                    ? `<details class="goal-archive" ${goals.length <= 6 ? 'open' : ''}>
                        <summary>已完成 / 已放弃 (${archivedGoals.length})</summary>
                        <div class="goal-list" style="margin-top:8px">${archivedGoals.map(renderGoalCard).join('')}</div>
                      </details>`
                    : ''}
                </div>`
              : '<div class="hint">还没有个人目标。睡前日记中写下「目标: ...」或周期反思后会自动出现在这里。</div>'}
          </div>

          <div class="scard">
            <div class="scard-head">
              <h3>⏰ 私人预约与作息</h3>
              <button type="button" class="ghost" id="gpOpenSched" style="padding:3px 10px;font-size:12px">查看全屋作息 →</button>
            </div>
            ${hasWakeup
              ? `<div class="sched-active-box">
                  <div class="sched-active-top">
                    <b class="tnum">${esc(wakeupStr)}</b>
                    <span class="gbadge gbadge-accent tnum">${esc(wakeupRel)}</span>
                    <button type="button" class="ghost" id="gpClearSched" style="margin-left:auto;padding:3px 10px;font-size:12px">取消预约</button>
                  </div>
                  <div class="sched-active-reason">${esc(schedule.next_wakeup_reason || '（未填写原因）')}</div>
                </div>`
              : '<div class="hint" style="margin:0 0 10px">目前没有预约，遵循屋舍公平轮转唤醒。</div>'}
            <form id="gpSchedForm" class="wiki-test" style="margin-top:8px">
              <input id="gpSchedSpec" placeholder="如：30分钟后 继续看书 / 今晚9点 写小工具" required>
              <button type="submit" class="ghost">设预约</button>
            </form>
            <div id="gpSchedMsg" class="hint hidden" style="margin-top:6px"></div>
            <div class="sched-foot tnum">
              <span>上次自主行动：<b>${Number(schedule.last_impulse_at || 0) > 0 ? esc(fmtTimeAgo(schedule.last_impulse_at)) : '暂无'}</b></span>
              <span>上次按约醒来：<b>${Number(schedule.last_personal_wakeup_at || 0) > 0 ? esc(fmtTimeAgo(schedule.last_personal_wakeup_at)) : '暂无'}</b></span>
            </div>
          </div>
        </div>
      </div>

      <div class="scard">
        <div class="scard-head" style="flex-wrap:wrap;gap:8px">
          <h3>🧾 近期经历与候选观察时间线</h3>
          <div class="seg-mini" id="gpTlFilters">
            <button type="button" class="chip on" data-tl="all">全部经历 (${events.length})</button>
            <button type="button" class="chip" data-tl="self">仅自主</button>
            <button type="button" class="chip" data-tl="ext">外部 / 协作</button>
            <button type="button" class="chip" data-tl="fail">失败 / 中断</button>
            <button type="button" class="chip" data-tl="obs">候选观察 (${observations.length})</button>
          </div>
        </div>
        <div id="gpTlBody">${renderTimelineBody('all', events, observations)}</div>
      </div>
    </div>`;

  // Wire diff selector & version timeline chips
  const baseSelect = $('gpBaseSelect');
  const syncBasePane = () => {
    if (!baseSelect) return;
    const key = baseSelect.value;
    const opt = baseOpts.find(o => o.key === key) || baseOpts[0];
    if (!opt) return;
    if ($('gpBaseMeta')) $('gpBaseMeta').textContent = opt.meta;
    if ($('gpBaseText')) $('gpBaseText').textContent = opt.text || '（该版本内容为空）';
    container.querySelectorAll('[data-ver-key]').forEach(ch => {
      ch.classList.toggle('on', ch.dataset.verKey === opt.key);
    });
  };
  if (baseSelect) {
    baseSelect.onchange = syncBasePane;
    syncBasePane();
  }
  container.querySelectorAll('[data-ver-key]').forEach(ch => {
    ch.onclick = () => {
      if (!baseSelect) return;
      baseSelect.value = ch.dataset.verKey;
      syncBasePane();
    };
  });
  if ($('gpDiffToggle') && $('gpDiffBox')) {
    $('gpDiffToggle').onclick = () => {
      $('gpDiffBox').classList.toggle('hidden');
    };
  }

  // Wire activity window switcher (14d / 30d)
  container.querySelectorAll('[data-gp-win]').forEach(btn => {
    btn.onclick = () => {
      container.querySelectorAll('[data-gp-win]').forEach(b => b.classList.toggle('on', b === btn));
      const w = btn.dataset.gpWin;
      if ($('gpStatsBody')) $('gpStatsBody').innerHTML = renderActivityBody(w === '14' ? stats14 : stats30);
    };
  });

  // Wire timeline filter chips
  container.querySelectorAll('[data-tl]').forEach(btn => {
    btn.onclick = () => {
      container.querySelectorAll('[data-tl]').forEach(b => b.classList.toggle('on', b === btn));
      if ($('gpTlBody')) $('gpTlBody').innerHTML = renderTimelineBody(btn.dataset.tl, events, observations);
    };
  });

  // Wire manual reflection button
  if ($('gpReflectBtn')) {
    $('gpReflectBtn').onclick = async () => {
      const btn = $('gpReflectBtn');
      const msg = $('gpReflectMsg');
      btn.disabled = true;
      btn.textContent = '整理反思中…';
      if (msg) {
        msg.classList.remove('hidden');
        msg.textContent = '正在结合近期日记与经历整理自我认知，约需 10~30 秒…';
      }
      try {
        const res = await api(`/api/habitat/cognition/${encodeURIComponent(aid)}/reflect`, { force: true });
        if (!res.ok) {
          if (msg) msg.textContent = `整理未完成：${res.error || res.reason || '未知原因'}`;
          return;
        }
        if (res.updated) {
          await renderGrowthProfile(container, aid, agent, info, hooks);
          const refreshedMsg = $('gpReflectMsg');
          if (refreshedMsg) {
            refreshedMsg.classList.remove('hidden');
            refreshedMsg.textContent = `✓ 已更新为新版本${res.version_id ? ` (${res.version_id})` : ''}`;
          }
        } else if (msg) {
          msg.textContent = `本次反思未改动 self.md：${res.summary || res.reason || '当前认知已与经历一致'}`;
        }
      } catch (err) {
        if (msg) msg.textContent = `触发失败：${err.message}`;
      } finally {
        const curBtn = $('gpReflectBtn');
        if (curBtn) {
          curBtn.disabled = false;
          curBtn.textContent = '🪞 立即整理反思';
        }
      }
    };
  }

  // Wire scheduler actions
  if ($('gpOpenSched')) {
    $('gpOpenSched').onclick = () => {
      if (typeof hooks.onOpenScheduler === 'function') hooks.onOpenScheduler();
    };
  }
  if ($('gpClearSched')) {
    $('gpClearSched').onclick = async () => {
      const btn = $('gpClearSched');
      btn.disabled = true;
      try {
        await api(`/api/habitat/scheduler/${encodeURIComponent(aid)}`, { action: 'clear' });
        await renderGrowthProfile(container, aid, agent, info, hooks);
      } catch (err) {
        const msg = $('gpSchedMsg');
        if (msg) {
          msg.classList.remove('hidden');
          msg.textContent = `取消失败：${err.message}`;
        }
        btn.disabled = false;
      }
    };
  }
  if ($('gpSchedForm')) {
    $('gpSchedForm').onsubmit = async e => {
      e.preventDefault();
      const input = $('gpSchedSpec');
      const spec = input ? input.value.trim() : '';
      const msg = $('gpSchedMsg');
      if (!spec) return;
      try {
        const res = await api(`/api/habitat/scheduler/${encodeURIComponent(aid)}`, { spec });
        if (!res.ok) throw new Error(res.error || '解析失败');
        await renderGrowthProfile(container, aid, agent, info, hooks);
      } catch (err) {
        if (msg) {
          msg.classList.remove('hidden');
          msg.textContent = `预约失败：${err.message}`;
        }
      }
    };
  }
}

export async function renderHouseScheduler(container, hooks = {}) {
  if (!container) return;
  container.innerHTML = '<div class="empty">正在读取全屋作息与预约…</div>';

  let data;
  try {
    data = await api('/api/habitat/scheduler');
  } catch (err) {
    if (S.spaceTarget !== '_scheduler') return;
    container.innerHTML = `<div class="err">读取全屋作息失败：${esc(err.message)}</div>`;
    return;
  }
  if (S.spaceTarget !== '_scheduler') return;

  const rows = Array.isArray(data.residents) ? data.residents : [];
  const scheduledCount = rows.filter(r => Number(r.next_wakeup || 0) > 0).length;
  const houseCap = Number(data.house_cap || 0);
  const usedHouse = Number(data.house_impulses_today || 0);

  const sorted = rows.slice().sort((a, b) => {
    const aw = Number(a.next_wakeup || 0);
    const bw = Number(b.next_wakeup || 0);
    if (aw > 0 && bw > 0) return aw - bw;
    if (aw > 0) return -1;
    if (bw > 0) return 1;
    if (Boolean(a.awake) !== Boolean(b.awake)) return a.awake ? -1 : 1;
    return String(a.name || a.id).localeCompare(String(b.name || b.id), 'zh-CN');
  });

  container.innerHTML = `
    <div class="status-row">
      <div class="stat-card"><small>当前日期</small><b class="tnum">${esc(data.day || '')}</b></div>
      <div class="stat-card"><small>全屋今日自主行动</small><b class="tnum">${usedHouse}${houseCap > 0 ? ` / ${houseCap}` : '（无全屋上限）'}</b></div>
      <div class="stat-card"><small>已设私人预约</small><b class="tnum">${scheduledCount} / ${rows.length} 人</b></div>
      <div class="stat-card" style="display:flex;align-items:center;justify-content:space-between;gap:8px">
        <div><small>视图操作</small><b>公平轮转调度</b></div>
        <button type="button" class="ghost" id="hsRefresh" style="padding:4px 10px;font-size:12px">🔄 刷新</button>
      </div>
    </div>
    <div class="scard">
      <div class="scard-head">
        <h3>⏰ 全屋居民作息与私人预约</h3>
        <span class="hint" style="margin:0">按最近预约时间优先排列 · 点击头像进入成长档案</span>
      </div>
      <div id="hsMsg" class="hint hidden" style="margin:0 0 8px"></div>
      <div class="sched-list">
        ${sorted
          .map(r => {
            const agent = S.byId[r.id];
            const nw = Number(r.next_wakeup || 0);
            const used = Number(r.used_today || 0);
            const quota = Number(r.quota_today || 0);
            const pct = quota > 0 ? Math.min(100, Math.round((used / quota) * 100)) : 0;
            return `<div class="sched-row">
              <button type="button" class="sched-who" data-hs-open="${esc(r.id)}">
                ${face(agent)}
                <span>
                  <b>${esc(r.name || r.id)}</b>
                  <small class="gbadge ${r.awake ? 'gbadge-ok' : 'gbadge-mute'}">${r.awake ? '醒着' : '睡觉中'}</small>
                </span>
              </button>
              <div class="sched-quota tnum">
                <small>今日自主 ${used}${quota > 0 ? ` / ${quota}` : ''}</small>
                ${quota > 0 ? `<div class="mini-meter"><div style="width:${pct}%"></div></div>` : ''}
              </div>
              <div class="sched-next">
                ${nw > 0
                  ? `<div class="sched-next-line"><b class="tnum">${esc(r.next_wakeup_text || formatClock(nw))}</b><span class="sched-reason">${esc(r.next_wakeup_reason || '（无说明）')}</span></div>`
                  : '<span class="hint" style="margin:0">暂无预约</span>'}
              </div>
              <form class="sched-inline-form" data-hs-form="${esc(r.id)}">
                <input name="spec" placeholder="如：45分钟后 继续画图" aria-label="给 ${esc(r.name || r.id)} 设置预约">
                <button type="submit" class="ghost">设预约</button>
                ${nw > 0 ? `<button type="button" class="ghost" data-hs-clear="${esc(r.id)}">取消</button>` : ''}
              </form>
            </div>`;
          })
          .join('')}
      </div>
    </div>`;

  if ($('hsRefresh')) $('hsRefresh').onclick = () => renderHouseScheduler(container, hooks);
  container.querySelectorAll('[data-hs-open]').forEach(btn => {
    btn.onclick = () => {
      if (typeof hooks.onSelectResident === 'function') hooks.onSelectResident(btn.dataset.hsOpen);
    };
  });
  container.querySelectorAll('[data-hs-clear]').forEach(btn => {
    btn.onclick = async () => {
      const target = btn.dataset.hsClear;
      btn.disabled = true;
      try {
        await api(`/api/habitat/scheduler/${encodeURIComponent(target)}`, { action: 'clear' });
        await renderHouseScheduler(container, hooks);
      } catch (err) {
        if ($('hsMsg')) {
          $('hsMsg').classList.remove('hidden');
          $('hsMsg').textContent = `取消 ${target} 预约失败：${err.message}`;
        }
        btn.disabled = false;
      }
    };
  });
  container.querySelectorAll('[data-hs-form]').forEach(form => {
    form.onsubmit = async e => {
      e.preventDefault();
      const target = form.dataset.hsForm;
      const input = form.querySelector('input[name="spec"]');
      const spec = input ? input.value.trim() : '';
      if (!spec) return;
      try {
        const res = await api(`/api/habitat/scheduler/${encodeURIComponent(target)}`, { spec });
        if (!res.ok) throw new Error(res.error || '解析失败');
        await renderHouseScheduler(container, hooks);
      } catch (err) {
        if ($('hsMsg')) {
          $('hsMsg').classList.remove('hidden');
          $('hsMsg').textContent = `为 ${target} 设置预约失败：${err.message}`;
        }
      }
    };
  });
}
