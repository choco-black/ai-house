"""Personal wakeup scheduling and fair impulse selection for residents.

Zero imports from ``server.py``, ``habitat.py``, or ``world.py``.
Stores scheduling fields inside ``<data_dir>/residents/<aid>/state.json``:
- ``next_wakeup``: epoch seconds (0 when unset)
- ``next_wakeup_reason``: private reminder string
- ``next_wakeup_set_at``: epoch seconds when scheduled
- ``last_impulse_at``: epoch seconds of last autonomous impulse
- ``last_personal_wakeup_at``: epoch seconds of last fired personal wakeup
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

_SCHED_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")

_HALF_HOUR_RE = re.compile(r"^\s*半(?:个)?小时(?:后|以后|之后)?")
_REL_MIN_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:分钟|分|mins?|m)(?:后|以后|之后)?", re.IGNORECASE)
_REL_HOUR_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:个?小时|钟头|hrs?|h)(?:后|以后|之后)?", re.IGNORECASE)
_CLOCK_RE = re.compile(
    r"^\s*(明天|明早|明晚|今晚|今天|下午|上午|晚上|早上|凌晨)?\s*(\d{1,2})\s*[:：点时]\s*(\d{1,2}|半)?\s*(?:分)?"
)
_PERIOD_ONLY_RE = re.compile(r"^\s*(明天上午|明天下午|明天晚上|明早|明晚|今晚|下午)")
_LEAD_STRIP_RE = re.compile(r"^[\s,，:：;；\-—·]*(?:(?:后|以后|之后|再|提醒我|提醒自己)[\s,，:：]*)*")

_PERIOD_HOURS = {
    "明早": (1, 8, 30),
    "明天上午": (1, 9, 30),
    "明天下午": (1, 14, 30),
    "明晚": (1, 20, 30),
    "明天晚上": (1, 20, 30),
    "今晚": (0, 20, 30),
    "下午": (0, 14, 30),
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


def _state_path(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / _safe_id(aid) / "state.json"


def _load_state_raw(aid: str, data_dir: Path) -> dict[str, Any]:
    path = _state_path(aid, data_dir)
    if not path.is_file():
        return {"id": aid, "next_wakeup": 0}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        if isinstance(loaded, dict):
            return loaded
    except (OSError, ValueError):
        pass
    return {"id": aid, "next_wakeup": 0}


def _save_state_raw(aid: str, state: dict[str, Any], data_dir: Path) -> Path:
    return _atomic_write_text(_state_path(aid, data_dir), json.dumps(state, ensure_ascii=False, indent=2) + "\n")


def _clean_reason(rest: str) -> str:
    txt = _LEAD_STRIP_RE.sub("", str(rest or "")).strip()[:120]
    return txt or "继续之前惦记的事"


def parse_wakeup_spec(
    raw: str,
    now: datetime | None = None,
    *,
    min_minutes: int = 15,
    max_hours: int = 24,
) -> tuple[float, str] | None:
    """Parse a natural Chinese/ASCII wakeup spec into ``(target_ts, reason)``."""
    text = str(raw or "").strip()
    if not text:
        return None
    ref = now if now is not None else datetime.now()
    now_ts = ref.timestamp()
    target_ts: float | None = None
    rest = ""

    m_half = _HALF_HOUR_RE.match(text)
    if m_half:
        target_ts = now_ts + 30 * 60
        rest = text[m_half.end() :]
    else:
        m_min = _REL_MIN_RE.match(text)
        if m_min:
            mins = float(m_min.group(1))
            if mins > 0:
                target_ts = now_ts + mins * 60
                rest = text[m_min.end() :]
        if target_ts is None:
            m_hr = _REL_HOUR_RE.match(text)
            if m_hr:
                hrs = float(m_hr.group(1))
                if hrs > 0:
                    target_ts = now_ts + hrs * 3600
                    rest = text[m_hr.end() :]
        if target_ts is None:
            m_clk = _CLOCK_RE.match(text)
            if m_clk:
                prefix = str(m_clk.group(1) or "")
                hour = int(m_clk.group(2))
                min_tok = str(m_clk.group(3) or "")
                if min_tok == "半":
                    minute = 30
                elif min_tok.isdigit():
                    minute = int(min_tok)
                else:
                    minute = 0
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    if prefix in ("下午", "晚上", "今晚", "明晚") and 1 <= hour < 12:
                        hour += 12
                    cand = ref.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    if prefix.startswith("明") or cand.timestamp() <= now_ts:
                        if prefix.startswith("明") and cand.date() == ref.date():
                            cand = cand + timedelta(days=1)
                        elif cand.timestamp() <= now_ts:
                            cand = cand + timedelta(days=1)
                    target_ts = cand.timestamp()
                    rest = text[m_clk.end() :]
        if target_ts is None:
            m_per = _PERIOD_ONLY_RE.match(text)
            if m_per:
                tok = m_per.group(1)
                day_off, hour, minute = _PERIOD_HOURS[tok]
                cand = (ref + timedelta(days=day_off)).replace(hour=hour, minute=minute, second=0, microsecond=0)
                if cand.timestamp() <= now_ts:
                    cand = cand + timedelta(days=1)
                target_ts = cand.timestamp()
                rest = text[m_per.end() :]

    if target_ts is None:
        return None
    min_ts = now_ts + max(0, int(min_minutes)) * 60
    max_ts = now_ts + max(1, int(max_hours)) * 3600
    clamped = min(max(target_ts, min_ts), max_ts)
    return float(clamped), _clean_reason(rest)


def schedule_wakeup(
    aid: str,
    spec: str,
    data_dir: Path,
    *,
    now: datetime | None = None,
    min_minutes: int = 15,
    max_hours: int = 24,
) -> dict[str, Any]:
    """Parse ``spec`` and store a private wakeup reminder in ``state.json``."""
    ref = now if now is not None else datetime.now()
    parsed = parse_wakeup_spec(spec, ref, min_minutes=min_minutes, max_hours=max_hours)
    if parsed is None:
        return {
            "ok": False,
            "error": "无法解析预约时间，请写如「40分钟 继续读卷一」或「16:30 回工坊」",
        }
    target_ts, reason = parsed
    now_ts = ref.timestamp()
    with _SCHED_LOCK:
        state = _load_state_raw(aid, data_dir)
        state["next_wakeup"] = target_ts
        state["next_wakeup_reason"] = reason
        state["next_wakeup_set_at"] = now_ts
        _save_state_raw(aid, state, data_dir)
    dt = datetime.fromtimestamp(target_ts, tz=ref.tzinfo)
    return {
        "ok": True,
        "agent": aid,
        "next_wakeup": target_ts,
        "reason": reason,
        "time_text": dt.strftime("%m-%d %H:%M"),
    }


def clear_wakeup(aid: str, data_dir: Path) -> dict[str, Any]:
    """Clear any pending private wakeup reminder in ``state.json``."""
    with _SCHED_LOCK:
        state = _load_state_raw(aid, data_dir)
        state["next_wakeup"] = 0
        state["next_wakeup_reason"] = ""
        state["next_wakeup_set_at"] = 0
        _save_state_raw(aid, state, data_dir)
    return {"ok": True, "agent": aid}


def get_schedule(aid: str, data_dir: Path) -> dict[str, Any]:
    """Read scheduling fields from ``state.json``."""
    state = _load_state_raw(aid, data_dir)
    return {
        "next_wakeup": float(state.get("next_wakeup") or 0.0),
        "next_wakeup_reason": str(state.get("next_wakeup_reason") or ""),
        "next_wakeup_set_at": float(state.get("next_wakeup_set_at") or 0.0),
        "last_impulse_at": float(state.get("last_impulse_at") or 0.0),
        "last_personal_wakeup_at": float(state.get("last_personal_wakeup_at") or 0.0),
    }


def mark_impulse_run(
    aid: str,
    data_dir: Path,
    *,
    now_ts: float | None = None,
    scheduled: bool = False,
) -> None:
    """Update ``last_impulse_at`` (and clear scheduled wakeup if ``scheduled=True``)."""
    ts = float(now_ts) if now_ts is not None else time.time()
    with _SCHED_LOCK:
        state = _load_state_raw(aid, data_dir)
        state["last_impulse_at"] = ts
        if scheduled:
            state["last_personal_wakeup_at"] = ts
            state["next_wakeup"] = 0
            state["next_wakeup_reason"] = ""
            state["next_wakeup_set_at"] = 0
        _save_state_raw(aid, state, data_dir)


def consume_wakeup(aid: str, data_dir: Path, *, now_ts: float | None = None) -> str:
    """Atomically read and clear a due wakeup, returning its reminder reason."""
    ts = float(now_ts) if now_ts is not None else time.time()
    with _SCHED_LOCK:
        state = _load_state_raw(aid, data_dir)
        reason = str(state.get("next_wakeup_reason") or "").strip() or "继续之前惦记的事"
        state["next_wakeup"] = 0
        state["next_wakeup_reason"] = ""
        state["next_wakeup_set_at"] = 0
        state["last_impulse_at"] = ts
        state["last_personal_wakeup_at"] = ts
        _save_state_raw(aid, state, data_dir)
    return reason


def expire_stale_wakeups(
    agent_ids: list[str],
    data_dir: Path,
    *,
    now_ts: float | None = None,
    max_overdue_hours: float = 12.0,
) -> list[str]:
    """Clear wakeup schedules overdue by more than ``max_overdue_hours``."""
    ts = float(now_ts) if now_ts is not None else time.time()
    cutoff = ts - max(1.0, float(max_overdue_hours)) * 3600.0
    expired: list[str] = []
    with _SCHED_LOCK:
        for aid in agent_ids:
            path = _state_path(aid, data_dir)
            if not path.is_file():
                continue
            state = _load_state_raw(aid, data_dir)
            nw = float(state.get("next_wakeup") or 0.0)
            if 0.0 < nw < cutoff:
                state["next_wakeup"] = 0
                state["next_wakeup_reason"] = ""
                state["next_wakeup_set_at"] = 0
                _save_state_raw(aid, state, data_dir)
                expired.append(aid)
    return expired


def pick_due_wakeup(
    candidates: list[str],
    data_dir: Path,
    *,
    now_ts: float | None = None,
) -> dict[str, Any] | None:
    """Return the most overdue scheduled wakeup among ``candidates``, or ``None``."""
    ts = float(now_ts) if now_ts is not None else time.time()
    due: list[dict[str, Any]] = []
    for aid in candidates:
        sched = get_schedule(aid, data_dir)
        nw = sched["next_wakeup"]
        if 0.0 < nw <= ts:
            due.append(
                {
                    "agent": aid,
                    "next_wakeup": nw,
                    "reason": sched["next_wakeup_reason"] or "继续之前惦记的事",
                    "source": "scheduled",
                }
            )
    if not due:
        return None
    due.sort(key=lambda item: item["next_wakeup"])
    return due[0]


def pick_fair_candidate(
    candidates: list[str],
    data_dir: Path,
    *,
    now_ts: float | None = None,
    quota_used_map: dict[str, int] | None = None,
    starvation_hours: float = 10.0,
    rng: Any = None,
) -> tuple[str, str] | None:
    """Pick the next impulse candidate using anti-starvation floor + fair weighted random."""
    if not candidates:
        return None
    ts = float(now_ts) if now_ts is not None else time.time()
    used_map = quota_used_map if isinstance(quota_used_map, dict) else {}
    starve_sec = max(1.0, float(starvation_hours)) * 3600.0
    last_map: dict[str, float] = {aid: get_schedule(aid, data_dir)["last_impulse_at"] for aid in candidates}

    # Tier 2: anti-starvation floor for residents with 0 impulses today who waited >= starvation_hours.
    starved = [
        aid
        for aid in candidates
        if int(used_map.get(aid, 0) or 0) == 0
        and last_map[aid] > 0.0
        and (ts - last_map[aid]) >= starve_sec
    ]
    if starved:
        starved.sort(key=lambda a: last_map[a])
        return starved[0], "starvation_floor"

    # Tier 3: fair weighted random favoring fewer impulses today and newcomers with no prior impulse.
    chooser = rng if rng is not None else random
    weights = [
        (1.0 / (1.0 + max(0, int(used_map.get(aid, 0) or 0))))
        * (1.25 if last_map[aid] == 0.0 else 1.0)
        for aid in candidates
    ]
    picked = chooser.choices(candidates, weights=weights, k=1)[0]
    return picked, "random"


def format_schedule_for_prompt(
    aid: str,
    data_dir: Path,
    *,
    now_ts: float | None = None,
    tz: Any = None,
) -> str:
    """Return a concise prompt line when the resident has an active personal wakeup."""
    ts = float(now_ts) if now_ts is not None else time.time()
    sched = get_schedule(aid, data_dir)
    nw = sched["next_wakeup"]
    if nw <= 0.0 or nw < ts - 6 * 3600.0:
        return ""
    reason = sched["next_wakeup_reason"] or "继续之前惦记的事"
    dt = datetime.fromtimestamp(nw, tz=tz)
    return f"个人预约：预计 {dt.strftime('%m-%d %H:%M')} 提醒自己「{reason}」"
