"""Unified personal experience event log and per-resident visibility layer.

This module has zero imports from ``server.py`` or ``habitat.py`` so it can be
safely imported anywhere without circular dependencies.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

VALID_INITIATORS = ("self", "user", "world", "peer", "admin")
VALID_VISIBILITIES = ("private", "shared", "house_public")

_EVENT_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")

_INITIATOR_LABELS = {
    "self": "自主",
    "user": "受群主所托",
    "peer": "与室友互动",
    "world": "世界触发",
    "admin": "管理任务",
}

_TYPE_LABELS = {
    "workshop": "远程工坊",
    "work": "工作区任务",
    "reading": "读书",
    "wiki": "查维基",
    "discovery:book": "找书",
    "discovery:music": "找歌",
    "discovery:news": "搜资讯",
    "discovery:media": "查作品",
    "discovery:video": "看视频",
    "remote:webpage": "看网页",
    "remote:video_frames": "看视频画面",
    "shared_write": "写共享笔记",
    "shared_read": "看共享笔记",
    "showcase": "晒成果",
}

_STATUS_LABELS = {
    "OK": "成功",
    "COMPLETED": "已完成",
    "REPLIED": "已回复",
    "PARTIAL": "部分完成",
    "FAILED": "失败",
    "INTERRUPTED": "已中断",
}


def _safe_id(value: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(value or "").strip()).strip("._-")
    return cleaned[:80] or "unknown"


def events_path(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / _safe_id(aid) / "memory" / "events.jsonl"


def infer_initiator(
    trigger: str,
    *,
    channel_kind: str = "",
    last_sender: str = "",
    actor: str = "",
) -> str:
    """Infer who initiated an experience event for anti-fake-growth tracking."""
    trig = str(trigger or "").strip().lower()
    if trig in ("impulse", "self"):
        return "self"
    if trig == "admin":
        return "admin"
    if trig == "world":
        return "world"
    if trig == "chat":
        ck = str(channel_kind or "").strip().lower()
        sender = str(last_sender or "").strip()
        if sender == "user" or ck == "dm":
            return "user"
        if sender and sender != str(actor or "").strip():
            return "peer"
        return "self"
    return "world"


def record_event(
    aid: str,
    *,
    event_type: str,
    summary: str,
    data_dir: Path,
    day: str = "",
    initiator: str = "self",
    visibility: str = "private",
    participants: list[str] | None = None,
    observers: list[str] | None = None,
    status: str = "OK",
    verified: bool = True,
    target: str = "",
    artifacts: list[str] | None = None,
    model_used: str = "",
    meta: dict[str, Any] | None = None,
    ts: float | None = None,
) -> dict[str, Any]:
    """Append a structured experience event to ``residents/<aid>/memory/events.jsonl``."""
    actor = _safe_id(aid)
    now = float(ts) if ts is not None else time.time()
    day_str = str(day or "").strip() or datetime.fromtimestamp(now).strftime("%Y-%m-%d")

    init_val = str(initiator or "self").strip().lower()
    if init_val not in VALID_INITIATORS:
        init_val = "self"

    vis_val = str(visibility or "private").strip().lower()
    if vis_val not in VALID_VISIBILITIES:
        vis_val = "private"

    parts: list[str] = []
    seen_p: set[str] = set()
    for p in [actor] + list(participants or []):
        ps = str(p or "").strip()
        if ps and ps not in seen_p:
            seen_p.add(ps)
            parts.append(ps)

    obs: list[str] = []
    seen_o: set[str] = set()
    for o in list(observers or []):
        os_ = str(o or "").strip()
        if os_ and os_ not in seen_o:
            seen_o.add(os_)
            obs.append(os_)

    art_list: list[str] = [str(a).strip()[:200] for a in list(artifacts or []) if str(a or "").strip()][:20]

    rec: dict[str, Any] = {
        "event_id": f"evt-{int(now * 1000)}-{uuid.uuid4().hex[:6]}",
        "ts": now,
        "day": day_str,
        "actor": actor,
        "type": str(event_type or "activity").strip()[:64],
        "initiator": init_val,
        "visibility": vis_val,
        "participants": parts,
        "observers": obs,
        "status": str(status or "OK").strip().upper()[:24],
        "verified": bool(verified),
        "target": str(target or "").strip()[:160],
        "summary": str(summary or "").strip()[:400],
        "artifacts": art_list,
        "model_used": str(model_used or "").strip()[:120],
    }
    if isinstance(meta, dict) and meta:
        rec["meta"] = meta

    path = events_path(actor, data_dir)
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with _EVENT_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
    return rec


def _read_raw_events(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    items: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for raw_ln in text.splitlines():
        raw_ln = raw_ln.strip()
        if not raw_ln:
            continue
        try:
            obj = json.loads(raw_ln)
        except ValueError:
            continue
        if isinstance(obj, dict):
            items.append(obj)
    return items


def list_events(
    aid: str,
    data_dir: Path,
    *,
    day: str = "",
    event_type: str = "",
    initiator: str = "",
    visibility: str = "",
    limit: int = 100,
    newest_first: bool = True,
) -> list[dict[str, Any]]:
    """List structured events for one resident with optional filtering."""
    items = _read_raw_events(events_path(aid, data_dir))
    day_f = str(day or "").strip()
    type_f = str(event_type or "").strip()
    init_f = str(initiator or "").strip().lower()
    vis_f = str(visibility or "").strip().lower()

    out: list[dict[str, Any]] = []
    for ev in items:
        if day_f and str(ev.get("day") or "") != day_f:
            continue
        if type_f:
            ev_t = str(ev.get("type") or "")
            if ev_t != type_f and not ev_t.startswith(type_f + ":"):
                continue
        if init_f and str(ev.get("initiator") or "").lower() != init_f:
            continue
        if vis_f and str(ev.get("visibility") or "").lower() != vis_f:
            continue
        out.append(ev)

    out.sort(key=lambda e: float(e.get("ts") or 0.0), reverse=newest_first)
    return out[: max(1, int(limit))]


def can_see_event(event: dict[str, Any], viewer_id: str) -> bool:
    """Enforce per-resident visibility: private / shared / house_public."""
    vis = str(event.get("visibility") or "private").strip().lower()
    if vis == "house_public":
        return True
    viewer = str(viewer_id or "").strip()
    if not viewer:
        return False
    if viewer == str(event.get("actor") or "").strip():
        return True
    if vis == "shared":
        participants = {str(x).strip() for x in (event.get("participants") or [])}
        observers = {str(x).strip() for x in (event.get("observers") or [])}
        return viewer in participants or viewer in observers
    return False


def _discover_resident_ids(data_dir: Path) -> list[str]:
    res_root = Path(data_dir) / "residents"
    if not res_root.is_dir():
        return []
    return sorted(p.name for p in res_root.iterdir() if p.is_dir() and not p.name.startswith("."))


def list_visible_events_for(
    viewer_id: str,
    data_dir: Path,
    *,
    resident_ids: list[str] | None = None,
    day: str = "",
    since_ts: float = 0.0,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Collect events across residents visible to ``viewer_id``, ordered chronologically."""
    rids = list(resident_ids) if resident_ids is not None else _discover_resident_ids(data_dir)
    day_f = str(day or "").strip()
    since = float(since_ts or 0.0)
    seen_ids: set[str] = set()
    visible: list[dict[str, Any]] = []

    for rid in rids:
        for ev in _read_raw_events(events_path(rid, data_dir)):
            ev_id = str(ev.get("event_id") or "")
            if ev_id and ev_id in seen_ids:
                continue
            if day_f and str(ev.get("day") or "") != day_f:
                continue
            if since and float(ev.get("ts") or 0.0) < since:
                continue
            if not can_see_event(ev, viewer_id):
                continue
            if ev_id:
                seen_ids.add(ev_id)
            visible.append(ev)

    visible.sort(key=lambda e: float(e.get("ts") or 0.0))
    return visible[-max(1, int(limit)) :]


def _format_event_bullet(ev: dict[str, Any], *, viewer_id: str = "") -> str:
    ev_type = str(ev.get("type") or "activity")
    type_label = _TYPE_LABELS.get(ev_type, ev_type)
    init_label = _INITIATOR_LABELS.get(str(ev.get("initiator") or "self"), "自主")
    status_raw = str(ev.get("status") or "OK").upper()
    status_label = _STATUS_LABELS.get(status_raw, status_raw)
    target = str(ev.get("target") or "").strip()
    summary = str(ev.get("summary") or "").strip()
    artifacts = ev.get("artifacts") or []
    actor = str(ev.get("actor") or "").strip()

    actor_prefix = f"{actor} " if (viewer_id and actor and actor != viewer_id) else ""
    head = f"[{init_label}] {actor_prefix}{type_label}"
    if target:
        head += f"「{target[:60]}」"
    line = f"- {head}（{status_label}）"
    if summary and summary != target:
        line += f"：{summary[:120]}"
    if isinstance(artifacts, list) and artifacts:
        names = [str(a) for a in artifacts[:3]]
        suffix = f"等{len(artifacts)}个文件" if len(artifacts) > 3 else ""
        line += f" [产物: {', '.join(names)}{suffix}]"
    return line


def format_daily_events_for_diary(
    aid: str,
    day: str,
    data_dir: Path,
    limit: int = 25,
) -> list[str]:
    """Format one resident's factual events for ``day`` as chronological diary prompt bullets."""
    items = list_events(aid, data_dir, day=day, limit=max(1, int(limit)), newest_first=False)
    return [_format_event_bullet(ev) for ev in items]


def format_personal_brief(
    aid: str,
    day: str,
    data_dir: Path,
    *,
    resident_ids: list[str] | None = None,
    limit: int = 6,
) -> str:
    """Format concise private/shared events visible to ``aid`` today for ``world.brief_for(aid)``."""
    viewer = _safe_id(aid)
    own_events = list_events(viewer, data_dir, day=day, limit=max(1, int(limit)) * 2, newest_first=False)
    picked: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for ev in own_events:
        vis = str(ev.get("visibility") or "private").lower()
        if vis in ("private", "shared"):
            ev_id = str(ev.get("event_id") or "")
            if ev_id:
                seen_ids.add(ev_id)
            picked.append(ev)

    rids = list(resident_ids) if resident_ids is not None else _discover_resident_ids(data_dir)
    for rid in rids:
        if _safe_id(rid) == viewer:
            continue
        for ev in _read_raw_events(events_path(rid, data_dir)):
            if str(ev.get("day") or "") != str(day or ""):
                continue
            if str(ev.get("visibility") or "private").lower() != "shared":
                continue
            if not can_see_event(ev, viewer):
                continue
            ev_id = str(ev.get("event_id") or "")
            if ev_id and ev_id in seen_ids:
                continue
            if ev_id:
                seen_ids.add(ev_id)
            picked.append(ev)

    if not picked:
        return ""
    picked.sort(key=lambda e: float(e.get("ts") or 0.0))
    bullets = [_format_event_bullet(ev, viewer_id=viewer) for ev in picked[-max(1, int(limit)) :]]
    return "【你今天自己的经历（仅你或相关参与者可见）】\n" + "\n".join(bullets)


def summarize_activity_stats(
    aid: str,
    data_dir: Path,
    *,
    days: int = 30,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Aggregate resident experience stats separating self-initiated vs external activity."""
    now = float(now_ts) if now_ts is not None else time.time()
    cutoff = now - max(1, int(days)) * 86400.0
    items = _read_raw_events(events_path(aid, data_dir))

    by_type: dict[str, int] = {}
    by_initiator: dict[str, int] = {}
    total = 0
    self_initiated = 0
    external_initiated = 0
    verified_ok = 0
    failed_or_partial = 0

    for ev in items:
        if float(ev.get("ts") or 0.0) < cutoff:
            continue
        total += 1
        ev_type = str(ev.get("type") or "activity")
        by_type[ev_type] = by_type.get(ev_type, 0) + 1

        init_val = str(ev.get("initiator") or "world").lower()
        by_initiator[init_val] = by_initiator.get(init_val, 0) + 1
        if init_val == "self":
            self_initiated += 1
        else:
            external_initiated += 1

        st = str(ev.get("status") or "").upper()
        if st in ("FAILED", "PARTIAL", "INTERRUPTED"):
            failed_or_partial += 1
        elif bool(ev.get("verified")):
            verified_ok += 1

    return {
        "days": max(1, int(days)),
        "total": total,
        "by_type": by_type,
        "by_initiator": by_initiator,
        "self_initiated": self_initiated,
        "external_initiated": external_initiated,
        "verified_ok": verified_ok,
        "failed_or_partial": failed_or_partial,
    }
