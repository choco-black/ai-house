"""Diary piggyback cognition extraction and periodic self-reflection logic.

Zero imports from ``server.py`` or ``habitat.py``. Only imports ``core.events``
and sibling ``cognition`` modules.
"""

from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from core import events as core_events
from . import goals as cog_goals
from . import self_model as cog_self

_OBS_LINE_RE = re.compile(r"^\s*(?:观察|自我观察)\s*[:：]\s*(.+)$")
_GOAL_LINE_RE = re.compile(r"^\s*(?:目标|个人目标)\s*[:：]\s*(.+)$")
_INTEREST_LINE_RE = re.compile(r"^\s*(?:兴趣|新兴趣)\s*[:：]\s*(.+)$")
_EVIDENCE_TAG_RE = re.compile(r"(?:\[证据\s*[:：]\s*([^\]]+)\]|\((evt-[a-zA-Z0-9-]+)\))")
_DIARY_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
_PURE_INFRA_ERR_RE = re.compile(
    r"^\s*(?:API|接口|网络|服务器|模型服务|超时|报错|429|500|502|503|504)\s*[^。；]{0,28}(?:故障|超时|失败|连不上|挂了|限流|不可用)\s*[。！!.]?\s*$",
    re.IGNORECASE,
)
_META_PREAMBLE_RE = re.compile(r"^\s*(?:好的|明白|收到|以下是|这是我更新后的).{0,40}$")
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)


def _cfg_val(cfg: dict[str, Any] | None, key: str, default: int) -> int:
    if isinstance(cfg, dict) and key in cfg:
        try:
            return int(cfg[key])
        except (TypeError, ValueError):
            pass
    return int(default)


def _parse_iso_day(raw: str) -> date | None:
    s = str(raw or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _extract_inline_evidence(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def _collect(m: re.Match[str]) -> str:
        raw = (m.group(1) or m.group(2) or "").strip()
        for part in re.split(r"[,，;\s]+", raw):
            p = part.strip()
            if p:
                found.append(p[:80])
        return ""

    cleaned = _EVIDENCE_TAG_RE.sub(_collect, text).strip()
    return cleaned, found


# ---------------------------------------------------------------- diary piggyback
def parse_diary_cognition(raw_text: str) -> dict[str, Any]:
    """Extract optional ``观察:`` / ``目标:`` / ``兴趣:`` lines from a diary completion.

    Leaves prose, ``对某人:`` lines, and ``心情:`` lines intact in ``remaining_text``.
    """
    keep: list[str] = []
    observations: list[dict[str, Any]] = []
    goal_updates: list[dict[str, Any]] = []
    interest_signals: list[dict[str, Any]] = []

    for ln in str(raw_text or "").splitlines():
        m_obs = _OBS_LINE_RE.match(ln)
        if m_obs:
            body, ev_ids = _extract_inline_evidence(m_obs.group(1))
            if body:
                observations.append({"text": body[:240], "evidence": ev_ids})
            continue

        m_goal = _GOAL_LINE_RE.match(ln)
        if m_goal:
            raw_goal, ev_ids = _extract_inline_evidence(m_goal.group(1))
            parts = [p.strip() for p in re.split(r"[|｜]", raw_goal) if p.strip()]
            if parts:
                title = parts[0][:80]
                status = parts[1] if len(parts) >= 2 else "active"
                next_step = parts[2][:160] if len(parts) >= 3 else ""
                goal_updates.append(
                    {
                        "title": title,
                        "status": cog_goals.normalize_goal_status(status),
                        "next_step": next_step,
                        "evidence": ev_ids,
                    }
                )
            continue

        m_int = _INTEREST_LINE_RE.match(ln)
        if m_int:
            raw_int, ev_ids = _extract_inline_evidence(m_int.group(1))
            parts = [p.strip() for p in re.split(r"[|｜]", raw_int) if p.strip()]
            if parts:
                topic = parts[0][:40]
                note = parts[1][:160] if len(parts) >= 2 else ""
                interest_signals.append({"topic": topic, "note": note, "evidence": ev_ids})
            continue

        keep.append(ln)

    return {
        "remaining_text": "\n".join(keep),
        "observations": observations,
        "goal_updates": goal_updates,
        "interest_signals": interest_signals,
    }


def apply_diary_cognition(
    aid: str,
    day: str,
    parsed: dict[str, Any],
    data_dir: Path,
    *,
    today_events: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Persist diary piggyback observations, goal updates, and interest signals."""
    events = list(today_events) if today_events is not None else []
    non_failed = [e for e in events if str(e.get("status") or "").upper() not in ("FAILED", "INTERRUPTED")]
    self_events = [e for e in non_failed if str(e.get("initiator") or "").lower() == "self"]
    has_self_event = bool(self_events)

    default_ev_ids = [str(e.get("event_id") or "") for e in (self_events or non_failed or events) if e.get("event_id")][:5]
    external_init = ""
    if events and not has_self_event:
        external_init = str(events[0].get("initiator") or "user").lower()

    obs_added = 0
    for item in list(parsed.get("observations") or [])[:3]:
        txt = str(item.get("text") or "").strip()
        if not txt or _PURE_INFRA_ERR_RE.match(txt):
            continue
        ev_ids = list(item.get("evidence") or []) or default_ev_ids
        hint = "self" if has_self_event else (external_init or "self")
        res = cog_self.append_observation(
            aid,
            txt,
            data_dir,
            day=day,
            evidence=ev_ids,
            source="diary",
            initiator_hint=hint,
        )
        if res is not None:
            obs_added += 1

    goals_updated = 0
    for item in list(parsed.get("goal_updates") or [])[:3]:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        ev_ids = list(item.get("evidence") or []) or default_ev_ids
        g = cog_goals.upsert_goal(
            aid,
            title,
            data_dir,
            status=str(item.get("status") or "active"),
            next_step=str(item.get("next_step") or ""),
            initiator="self" if has_self_event else (external_init or "self"),
            evidence=ev_ids,
            day=day,
        )
        if g is not None:
            goals_updated += 1

    interests_updated = 0
    for item in list(parsed.get("interest_signals") or [])[:3]:
        topic = str(item.get("topic") or "").strip()
        if not topic:
            continue
        topic_low = topic.lower()
        matching_self = [
            e
            for e in self_events
            if topic_low in str(e.get("target") or "").lower()
            or topic_low in str(e.get("summary") or "").lower()
            or topic_low in str(e.get("type") or "").lower()
        ]
        if matching_self:
            sig_init = "self"
            sig_ev = [str(e.get("event_id") or "") for e in matching_self if e.get("event_id")][:5]
        elif has_self_event:
            sig_init = "self"
            sig_ev = [str(e.get("event_id") or "") for e in self_events if e.get("event_id")][:5]
        elif events:
            # All recorded events today were external; do not inflate self_count.
            sig_init = external_init or "user"
            sig_ev = default_ev_ids
        else:
            # Pure chat day with no structured events: keep as emerging self mention.
            sig_init = "self"
            sig_ev = []

        ev_ids = list(item.get("evidence") or []) or sig_ev
        updated = cog_self.record_interest_signal(
            aid,
            topic,
            data_dir,
            day=day,
            initiator=sig_init,
            evidence=ev_ids,
            note=str(item.get("note") or ""),
        )
        if updated is not None:
            interests_updated += 1

    return {
        "observations_added": obs_added,
        "goals_updated": goals_updated,
        "interests_updated": interests_updated,
    }


# ---------------------------------------------------------------- periodic weekly reflection
def list_recent_diary_entries(
    aid: str,
    data_dir: Path,
    *,
    limit: int = 7,
    since_day: str = "",
) -> list[dict[str, str]]:
    """Read recent ``YYYY-MM-DD.md`` diary entries (ignoring ``work_*.md``) chronologically."""
    mem_dir = Path(data_dir) / "residents" / cog_self._safe_id(aid) / "memory"
    if not mem_dir.is_dir():
        return []
    found: list[tuple[str, Path]] = []
    for p in mem_dir.iterdir():
        if not p.is_file():
            continue
        m = _DIARY_FILE_RE.match(p.name)
        if not m:
            continue
        d_str = m.group(1)
        if since_day and d_str <= since_day:
            continue
        found.append((d_str, p))
    found.sort(key=lambda pair: pair[0])
    out: list[dict[str, str]] = []
    for d_str, p in found[-max(1, int(limit)) :]:
        try:
            text = p.read_text(encoding="utf-8", errors="replace").strip()[:400]
        except OSError:
            continue
        if text:
            out.append({"day": d_str, "text": text})
    return out


def should_reflect(
    aid: str,
    data_dir: Path,
    *,
    today: str,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Decide whether a resident is due for periodic self-reflection."""
    min_gap = _cfg_val(cfg, "min_days_between", 7)
    min_active_days = _cfg_val(cfg, "min_active_days", 4)
    min_signals = _cfg_val(cfg, "min_events_or_obs", 3)

    meta = cog_self.load_reflection_meta(aid, data_dir)
    last_day = str(meta.get("last_reflection_day") or "").strip()
    last_ts = float(meta.get("last_reflection_ts") or 0.0)
    today_d = _parse_iso_day(today) or date.today()

    days_since_last: int | None = None
    if last_day:
        last_d = _parse_iso_day(last_day)
        if last_d is not None:
            days_since_last = (today_d - last_d).days
            if days_since_last < min_gap:
                return {
                    "due": False,
                    "reason": "cooldown",
                    "days_since_last": days_since_last,
                    "active_days": 0,
                    "signal_count": 0,
                }

    events = [
        e
        for e in core_events.list_events(aid, data_dir, limit=200, newest_first=False)
        if float(e.get("ts") or 0.0) > last_ts and (not last_day or str(e.get("day") or "") > last_day)
    ]
    obs = cog_self.list_observations(aid, data_dir, since_ts=last_ts, limit=100, newest_first=False)
    diaries = list_recent_diary_entries(aid, data_dir, limit=30, since_day=last_day)

    active_days_set = (
        {str(e.get("day") or "") for e in events if e.get("day")}
        | {str(o.get("day") or "") for o in obs if o.get("day")}
        | {str(d.get("day") or "") for d in diaries if d.get("day")}
    )
    active_days = len(active_days_set)
    signal_count = len(events) + len(obs)

    if active_days < min_active_days:
        return {
            "due": False,
            "reason": "insufficient_active_days",
            "days_since_last": days_since_last,
            "active_days": active_days,
            "signal_count": signal_count,
        }
    if signal_count < min_signals:
        return {
            "due": False,
            "reason": "insufficient_signals",
            "days_since_last": days_since_last,
            "active_days": active_days,
            "signal_count": signal_count,
        }
    return {
        "due": True,
        "reason": "due",
        "days_since_last": days_since_last,
        "active_days": active_days,
        "signal_count": signal_count,
    }


def build_reflection_prompt(
    aid: str,
    name: str,
    persona_text: str,
    data_dir: Path,
    *,
    today: str,
    lookback_days: int = 14,
) -> str:
    """Build the weekly self-reflection prompt with strict anti-self-reinforcement rules."""
    win = max(1, int(lookback_days))
    meta = cog_self.load_reflection_meta(aid, data_dir)
    last_ts = float(meta.get("last_reflection_ts") or 0.0)
    cur_self = cog_self.read_self_md(aid, data_dir) or "（目前还没有写过自我认知）"
    stats = core_events.summarize_activity_stats(aid, data_dir, days=win)
    recent_events = core_events.list_events(aid, data_dir, limit=20, newest_first=False)
    obs = cog_self.list_observations(aid, data_dir, since_ts=last_ts, limit=15, newest_first=False)
    diaries = list_recent_diary_entries(aid, data_dir, limit=7)
    goals = cog_goals.load_goals(aid, data_dir)
    interests = cog_self.load_interests(aid, data_dir)

    stats_lines = [
        f"- 统计窗口：最近 {stats['days']} 天，共 {stats['total']} 条真实事件",
        f"- 发起方式：自主发起 {stats['self_initiated']} 次 / 外部托付或触发 {stats['external_initiated']} 次",
        f"- 执行结果：验证成功 {stats['verified_ok']} 次 / 失败或部分完成 {stats['failed_or_partial']} 次",
    ]
    if stats.get("by_type"):
        top_types = sorted(stats["by_type"].items(), key=lambda kv: -kv[1])[:8]
        stats_lines.append("- 活动分布：" + "、".join(f"{k}:{v}" for k, v in top_types))

    ev_lines = [
        f"- [{e.get('day', '')}] [{e.get('initiator', 'world')}] {e.get('type', '')} "
        f"{e.get('target', '')} ({e.get('status', 'OK')}): {str(e.get('summary') or '')[:90]}"
        for e in recent_events
    ] or ["（暂无结构化事件）"]

    obs_lines = [
        f"- [{o.get('day', '')}] ({o.get('initiator_hint', 'self')}) {o.get('text', '')}"
        for o in obs
    ] or ["（近期没有新的候选观察）"]

    diary_lines = [f"- [{d['day']}] {d['text'][:240]}" for d in diaries] or ["（近期没有日记）"]

    goal_lines = [
        f"- [{g.get('status', 'active')}] {g.get('title', '')}"
        + (f"（下一步：{g['next_step']}）" if g.get("next_step") else "")
        for g in goals[-12:]
    ] or ["（暂无记录目标）"]

    int_lines = [
        f"- {it.get('topic', '')} [{it.get('status', 'emerging')}]"
        f"（自主:{it.get('self_count', 0)} / 外部:{it.get('external_count', 0)}）"
        for it in interests[:15]
    ] or ["（暂无记录兴趣）"]

    return (
        f"你是 {name}（ID: {aid}）。今天是 {today}，现在是一次阶段性的自我回顾。\n\n"
        f"【基础人设提醒】\n{str(persona_text or '').strip()[:1000]}\n\n"
        f"【目前的自我认知（self.md）】\n{cur_self[:1200]}\n\n"
        f"【客观经历统计（近 {win} 天）】\n" + "\n".join(stats_lines) + "\n\n"
        "【近期真实事件记录】\n" + "\n".join(ev_lines) + "\n\n"
        "【近期候选自我观察】\n" + "\n".join(obs_lines) + "\n\n"
        "【近期日记摘录】\n" + "\n".join(diary_lines) + "\n\n"
        "【当前目标】\n" + "\n".join(goal_lines) + "\n\n"
        "【当前兴趣追踪】\n" + "\n".join(int_lines) + "\n\n"
        "【回顾原则（务必遵守）】\n"
        "1. 严格区分「自主发起」与「外部托付」；群主派发或系统触发的任务只能反映执行经历，不能直接当作个人爱好。\n"
        "2. 允许保留不确定性、前后矛盾以及兴趣自然淡化，不需要把一切写得绝对肯定。\n"
        "3. 绝对不要把接口报错、超时、网络限制、沙盒休眠或工具故障归因于你自己的性格或能力缺陷。\n"
        "4. 不要把旧 self.md 里的自我评价当成新的独立证据反复强化。\n"
        "5. 如果这段时间没有实质性的新认识，请直接输出 \"update_self\": false，不要强行编造变化。\n\n"
        "请只输出一个 JSON 对象，格式如下：\n"
        "{\n"
        '  "update_self": true 或 false,\n'
        '  "self_md": "若 update_self 为 true，写更新后的第一人称自我认知（80-400字，基于上述真实经历）；否则留空",\n'
        '  "change_summary": "一句话说明本次变化（或为何保持不变）",\n'
        '  "goal_updates": [{"title": "目标名", "status": "active|paused|completed|abandoned", "next_step": "可选"}],\n'
        '  "interest_updates": [{"topic": "话题", "status": "emerging|active|fading|dormant", "note": "可选"}]\n'
        "}"
    )


def _extract_json_obj(raw: str) -> dict[str, Any] | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass

    for m in _CODE_FENCE_RE.finditer(text):
        block = m.group(1).strip()
        try:
            parsed = json.loads(block)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue

    # Balanced brace scan fallback.
    start = text.find("{")
    while start != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(start, len(text)):
            ch = text[i]
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    try:
                        parsed = json.loads(candidate)
                        if isinstance(parsed, dict):
                            return parsed
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


def parse_reflection_response(raw_text: str) -> dict[str, Any] | None:
    """Parse and normalize a weekly reflection JSON response."""
    obj = _extract_json_obj(raw_text)
    if not isinstance(obj, dict):
        return None
    update_flag = bool(obj.get("update_self", False))
    self_md = str(obj.get("self_md") or "").strip()
    change_summary = str(obj.get("change_summary") or "").strip()[:240]
    raw_goals = obj.get("goal_updates") if isinstance(obj.get("goal_updates"), list) else []
    raw_ints = obj.get("interest_updates") if isinstance(obj.get("interest_updates"), list) else []
    return {
        "update_self": update_flag,
        "self_md": self_md,
        "change_summary": change_summary,
        "goal_updates": [g for g in raw_goals if isinstance(g, dict)],
        "interest_updates": [it for it in raw_ints if isinstance(it, dict)],
    }


def apply_reflection_result(
    aid: str,
    day: str,
    parsed: dict[str, Any],
    data_dir: Path,
    *,
    ts: float | None = None,
) -> dict[str, Any]:
    """Apply validated reflection output: decay interests, update goals/interests, archive self.md."""
    now = float(ts) if ts is not None else time.time()
    cog_self.apply_interest_decay(aid, data_dir, current_day=day)

    goals_updated = 0
    for g in list(parsed.get("goal_updates") or [])[:5]:
        title = str(g.get("title") or "").strip()
        if not title:
            continue
        res_g = cog_goals.upsert_goal(
            aid,
            title,
            data_dir,
            status=str(g.get("status") or "active"),
            next_step=str(g.get("next_step") or ""),
            note=str(g.get("note") or ""),
            initiator="self",
            day=day,
            ts=now,
        )
        if res_g is not None:
            goals_updated += 1

    interests_updated = 0
    for it in list(parsed.get("interest_updates") or [])[:6]:
        topic = str(it.get("topic") or "").strip()
        if not topic:
            continue
        # Pass initiator="world" and from_reflection=True so reflection never self-inflates self_count.
        res_i = cog_self.record_interest_signal(
            aid,
            topic,
            data_dir,
            day=day,
            initiator="world",
            note=str(it.get("note") or ""),
            status_hint=str(it.get("status") or ""),
            from_reflection=True,
            ts=now,
        )
        if res_i is not None:
            interests_updated += 1

    new_self_md = str(parsed.get("self_md") or "").strip()
    summary = str(parsed.get("change_summary") or "").strip()
    want_update = bool(parsed.get("update_self"))
    valid_self = (
        want_update
        and 20 <= len(new_self_md) <= 1200
        and not _META_PREAMBLE_RE.match(new_self_md)
    )

    updated = False
    version_id = ""
    if valid_self:
        wr = cog_self.write_self_md(
            aid,
            new_self_md,
            data_dir,
            day=day,
            reason="weekly_reflection",
            summary=summary,
            archive=True,
            ts=now,
        )
        updated = bool(wr.get("changed"))
        version_id = str(wr.get("version_id") or "")

    meta = cog_self.load_reflection_meta(aid, data_dir)
    meta.update(
        {
            "last_reflection_day": day,
            "last_reflection_ts": now,
            "reflection_count": int(meta.get("reflection_count") or 0) + 1,
            "last_changed": updated,
            "last_summary": summary,
            "last_version_id": version_id or str(meta.get("last_version_id") or ""),
        }
    )
    cog_self.save_reflection_meta(aid, meta, data_dir)

    return {
        "updated": updated,
        "version_id": version_id,
        "change_summary": summary,
        "goals_updated": goals_updated,
        "interests_updated": interests_updated,
        "reflection_count": meta["reflection_count"],
    }
