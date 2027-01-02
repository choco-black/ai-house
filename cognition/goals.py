"""Personal long- and short-term goals storage (``residents/<aid>/self/goals.json``).

Zero imports from ``server.py`` or ``habitat.py``.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

VALID_GOAL_STATUSES = ("active", "paused", "completed", "abandoned")

_GOALS_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_MAX_GOALS = 40

_STATUS_ALIASES = {
    "active": "active",
    "in_progress": "active",
    "ongoing": "active",
    "open": "active",
    "进行中": "active",
    "继续": "active",
    "新建": "active",
    "开始": "active",
    "推进中": "active",
    "paused": "paused",
    "hold": "paused",
    "on_hold": "paused",
    "暂停": "paused",
    "搁置": "paused",
    "暂缓": "paused",
    "completed": "completed",
    "done": "completed",
    "finished": "completed",
    "完成": "completed",
    "已完成": "completed",
    "达成": "completed",
    "abandoned": "abandoned",
    "dropped": "abandoned",
    "cancelled": "abandoned",
    "canceled": "abandoned",
    "放弃": "abandoned",
    "已放弃": "abandoned",
    "取消": "abandoned",
}

_STATUS_LABELS = {
    "active": "进行中",
    "paused": "暂停",
    "completed": "已完成",
    "abandoned": "已放弃",
}


def _safe_id(value: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(value or "").strip()).strip("._-")
    return cleaned[:80] or "unknown"


def _atomic_write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def goals_path(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / _safe_id(aid) / "self" / "goals.json"


def normalize_goal_status(raw: str) -> str:
    key = str(raw or "").strip().lower()
    return _STATUS_ALIASES.get(key, "active")


def load_goals(aid: str, data_dir: Path) -> list[dict[str, Any]]:
    path = goals_path(aid, data_dir)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def save_goals(aid: str, goals: list[dict[str, Any]], data_dir: Path) -> Path:
    clean = [dict(g) for g in goals if isinstance(g, dict)]
    if len(clean) > _MAX_GOALS:
        # Retain active/paused goals first, then newest completed/abandoned.
        rank = {"active": 3, "paused": 2, "completed": 1, "abandoned": 0}
        indexed = list(enumerate(clean))
        indexed.sort(
            key=lambda pair: (
                rank.get(str(pair[1].get("status") or "active"), 1),
                float(pair[1].get("updated_at") or 0.0),
            ),
            reverse=True,
        )
        keep_idxs = {pair[0] for pair in indexed[:_MAX_GOALS]}
        clean = [g for i, g in enumerate(clean) if i in keep_idxs]
    return _atomic_write_text(goals_path(aid, data_dir), json.dumps(clean, ensure_ascii=False, indent=2) + "\n")


def _merge_evidence(existing: list[str], extra: list[str], cap: int = 20) -> list[str]:
    seen = set(existing)
    out = list(existing)
    for item in extra:
        s = str(item or "").strip()[:80]
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out[-cap:]


def upsert_goal(
    aid: str,
    title: str,
    data_dir: Path,
    *,
    status: str = "active",
    next_step: str = "",
    note: str = "",
    initiator: str = "self",
    evidence: list[str] | None = None,
    day: str = "",
    ts: float | None = None,
) -> dict[str, Any] | None:
    """Create or update a resident's goal matched case-insensitively by title."""
    clean_title = str(title or "").strip()[:80]
    if len(clean_title) < 2:
        return None
    now = float(ts) if ts is not None else time.time()
    d_str = str(day or "").strip() or datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    norm_status = normalize_goal_status(status)
    clean_next = str(next_step or "").strip()[:160]
    clean_note = str(note or "").strip()[:200]
    init_val = str(initiator or "self").strip().lower()[:24]
    ev_list = [str(e).strip()[:80] for e in list(evidence or []) if str(e or "").strip()][:10]
    key = clean_title.lower()

    with _GOALS_LOCK:
        goals = load_goals(aid, data_dir)
        found: dict[str, Any] | None = None
        for row in goals:
            if str(row.get("title") or "").strip().lower() == key:
                found = row
                break
        if found is None:
            found = {
                "goal_id": f"goal-{int(now * 1000)}-{uuid.uuid4().hex[:5]}",
                "title": clean_title,
                "status": norm_status,
                "next_step": "" if norm_status in ("completed", "abandoned") else clean_next,
                "note": clean_note,
                "initiator": init_val,
                "evidence": ev_list,
                "created_day": d_str,
                "updated_day": d_str,
                "created_at": now,
                "updated_at": now,
            }
            goals.append(found)
        else:
            found["status"] = norm_status
            if norm_status in ("completed", "abandoned"):
                found["next_step"] = ""
            elif clean_next:
                found["next_step"] = clean_next
            if clean_note:
                found["note"] = clean_note
            if ev_list:
                found["evidence"] = _merge_evidence(list(found.get("evidence") or []), ev_list)
            found["updated_day"] = d_str
            found["updated_at"] = now
        save_goals(aid, goals, data_dir)
    return dict(found)


def format_goals_for_prompt(
    aid: str,
    data_dir: Path,
    *,
    max_active: int = 4,
    max_paused: int = 2,
) -> str:
    """Format active and paused goals concisely for resident prompt context."""
    goals = load_goals(aid, data_dir)
    if not goals:
        return ""
    active = sorted(
        (g for g in goals if str(g.get("status") or "active") == "active"),
        key=lambda g: float(g.get("updated_at") or 0.0),
        reverse=True,
    )[: max(0, int(max_active))]
    paused = sorted(
        (g for g in goals if str(g.get("status") or "") == "paused"),
        key=lambda g: float(g.get("updated_at") or 0.0),
        reverse=True,
    )[: max(0, int(max_paused))]
    picked = active + paused
    if not picked:
        return ""
    lines = ["个人目标："]
    for g in picked:
        st = str(g.get("status") or "active")
        label = _STATUS_LABELS.get(st, st)
        title = str(g.get("title") or "").strip()
        nxt = str(g.get("next_step") or "").strip()
        if nxt and st == "active":
            lines.append(f"- [{label}] {title}（下一步：{nxt}）")
        else:
            lines.append(f"- [{label}] {title}")
    return "\n".join(lines)
