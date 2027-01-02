"""Versioned self-understanding, candidate observations, and provenance-tracked interests.

Storage root: ``<data_dir>/residents/<aid>/self/``
- ``self.md``: current evolving self-understanding
- ``history/<day>_<ts_ms>.md`` + ``history/index.jsonl``: versioned snapshots
- ``observations.jsonl``: append-only daily candidate observations
- ``interests.json``: interests with self vs external provenance and decay
- ``reflection_meta.json``: periodic reflection schedule metadata

Zero imports from ``server.py`` or ``habitat.py``.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any

VALID_INTEREST_STATUSES = ("emerging", "active", "fading", "dormant")

_SELF_LOCK = threading.Lock()
_SAFE_ID_RE = re.compile(r"[^a-zA-Z0-9._-]+")
_MAX_INTERESTS = 30


def _safe_id(value: str) -> str:
    cleaned = _SAFE_ID_RE.sub("_", str(value or "").strip()).strip("._-")
    return cleaned[:80] or "unknown"


def _atomic_write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def self_dir(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / _safe_id(aid) / "self"


def self_md_path(aid: str, data_dir: Path) -> Path:
    return self_dir(aid, data_dir) / "self.md"


def legacy_self_md_path(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / _safe_id(aid) / "self.md"


def history_dir(aid: str, data_dir: Path) -> Path:
    return self_dir(aid, data_dir) / "history"


def history_index_path(aid: str, data_dir: Path) -> Path:
    return history_dir(aid, data_dir) / "index.jsonl"


def observations_path(aid: str, data_dir: Path) -> Path:
    return self_dir(aid, data_dir) / "observations.jsonl"


def interests_path(aid: str, data_dir: Path) -> Path:
    return self_dir(aid, data_dir) / "interests.json"


def reflection_meta_path(aid: str, data_dir: Path) -> Path:
    return self_dir(aid, data_dir) / "reflection_meta.json"


def _day_str(day: str, ts: float) -> str:
    raw = str(day or "").strip()
    if raw and re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)


# ---------------------------------------------------------------- self.md + versioned history
def read_self_md(aid: str, data_dir: Path) -> str:
    """Read current self.md, falling back to legacy ``residents/<aid>/self.md``."""
    p = self_md_path(aid, data_dir)
    if p.is_file():
        try:
            return p.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
    leg = legacy_self_md_path(aid, data_dir)
    if leg.is_file():
        try:
            return leg.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""
    return ""


def write_self_md(
    aid: str,
    text: str,
    data_dir: Path,
    *,
    day: str = "",
    reason: str = "reflection",
    summary: str = "",
    archive: bool = True,
    ts: float | None = None,
) -> dict[str, Any]:
    """Atomically write ``self/self.md`` (mirrored to legacy ``self.md``) with optional snapshot."""
    clean_text = str(text or "").strip()
    now = float(ts) if ts is not None else time.time()
    d_str = _day_str(day, now)
    ts_ms = int(now * 1000)
    cur_path = self_md_path(aid, data_dir)
    leg_path = legacy_self_md_path(aid, data_dir)

    with _SELF_LOCK:
        prev_text = read_self_md(aid, data_dir)
        if clean_text == prev_text and cur_path.is_file():
            return {"changed": False, "version_id": "", "path": str(cur_path)}

        s_dir = self_dir(aid, data_dir)
        h_dir = history_dir(aid, data_dir)
        s_dir.mkdir(parents=True, exist_ok=True)
        h_dir.mkdir(parents=True, exist_ok=True)

        version_id = ""
        snap_name = ""
        if archive:
            idx_path = history_index_path(aid, data_dir)
            if prev_text and not idx_path.is_file():
                leg_ms = max(0, ts_ms - 1)
                leg_name = f"{d_str}_{leg_ms}_legacy.md"
                _atomic_write_text(h_dir / leg_name, prev_text + "\n")
                _append_jsonl(
                    idx_path,
                    {
                        "version_id": f"v-{leg_ms}-init",
                        "day": d_str,
                        "ts": max(0.0, now - 0.001),
                        "file": leg_name,
                        "reason": "legacy_baseline",
                        "summary": "Migrated previous self.md baseline",
                        "length": len(prev_text),
                    },
                )
            version_id = f"v-{ts_ms}-{uuid.uuid4().hex[:4]}"
            snap_name = f"{d_str}_{ts_ms}.md"
            _atomic_write_text(h_dir / snap_name, clean_text + "\n" if clean_text else "")
            _append_jsonl(
                idx_path,
                {
                    "version_id": version_id,
                    "day": d_str,
                    "ts": now,
                    "file": snap_name,
                    "reason": str(reason or "reflection")[:64],
                    "summary": str(summary or "").strip()[:240],
                    "length": len(clean_text),
                },
            )

        payload = clean_text + "\n" if clean_text else ""
        _atomic_write_text(cur_path, payload)
        _atomic_write_text(leg_path, payload)

    return {
        "changed": True,
        "version_id": version_id,
        "file": snap_name,
        "day": d_str,
        "ts": now,
        "path": str(cur_path),
    }


def list_self_history(
    aid: str,
    data_dir: Path,
    *,
    limit: int = 30,
    include_text: bool = False,
) -> list[dict[str, Any]]:
    """Return versioned ``self.md`` snapshots in chronological order (oldest -> newest)."""
    items = _read_jsonl(history_index_path(aid, data_dir))
    items.sort(key=lambda x: float(x.get("ts") or 0.0))
    picked = items[-max(1, int(limit)) :]
    if not include_text:
        return picked
    h_dir = history_dir(aid, data_dir)
    out: list[dict[str, Any]] = []
    for entry in picked:
        rec = dict(entry)
        fname = str(entry.get("file") or "").strip()
        if fname and "/" not in fname and "\\" not in fname and ".." not in fname:
            fpath = h_dir / fname
            if fpath.is_file():
                try:
                    rec["text"] = fpath.read_text(encoding="utf-8", errors="replace").strip()[:4000]
                except OSError:
                    rec["text"] = ""
        out.append(rec)
    return out


# ---------------------------------------------------------------- candidate observations
def append_observation(
    aid: str,
    text: str,
    data_dir: Path,
    *,
    day: str = "",
    evidence: list[str] | None = None,
    source: str = "diary",
    initiator_hint: str = "self",
    meta: dict[str, Any] | None = None,
    ts: float | None = None,
) -> dict[str, Any] | None:
    """Append a candidate self-observation (deduplicated per ``(day, text)``)."""
    clean = str(text or "").strip()[:240]
    if len(clean) < 4:
        return None
    now = float(ts) if ts is not None else time.time()
    d_str = _day_str(day, now)
    init_val = str(initiator_hint or "self").strip().lower()[:24]
    ev_list = [str(e).strip()[:80] for e in list(evidence or []) if str(e or "").strip()][:10]

    path = observations_path(aid, data_dir)
    with _SELF_LOCK:
        existing = _read_jsonl(path)
        for row in existing:
            if str(row.get("day") or "") == d_str and str(row.get("text") or "").strip() == clean:
                return row
        rec: dict[str, Any] = {
            "obs_id": f"obs-{int(now * 1000)}-{uuid.uuid4().hex[:6]}",
            "ts": now,
            "day": d_str,
            "text": clean,
            "evidence": ev_list,
            "source": str(source or "diary")[:32],
            "initiator_hint": init_val,
        }
        if isinstance(meta, dict) and meta:
            rec["meta"] = meta
        _append_jsonl(path, rec)
    return rec


def list_observations(
    aid: str,
    data_dir: Path,
    *,
    since_ts: float = 0.0,
    day: str = "",
    limit: int = 50,
    newest_first: bool = False,
) -> list[dict[str, Any]]:
    """List candidate observations with optional time/day filtering."""
    items = _read_jsonl(observations_path(aid, data_dir))
    since = float(since_ts or 0.0)
    day_f = str(day or "").strip()
    out: list[dict[str, Any]] = []
    for row in items:
        if since and float(row.get("ts") or 0.0) <= since:
            continue
        if day_f and str(row.get("day") or "") != day_f:
            continue
        out.append(row)
    out.sort(key=lambda x: float(x.get("ts") or 0.0), reverse=newest_first)
    return out[: max(1, int(limit))]


# ---------------------------------------------------------------- provenance-tracked interests
def load_interests(aid: str, data_dir: Path) -> list[dict[str, Any]]:
    path = interests_path(aid, data_dir)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return []
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    return []


def save_interests(aid: str, items: list[dict[str, Any]], data_dir: Path) -> Path:
    path = interests_path(aid, data_dir)
    clean_items = [dict(x) for x in items if isinstance(x, dict)]
    if len(clean_items) > _MAX_INTERESTS:
        # Drop oldest dormant items first, then oldest fading, then oldest overall.
        status_rank = {"dormant": 0, "fading": 1, "emerging": 2, "active": 3}
        indexed = list(enumerate(clean_items))
        indexed.sort(key=lambda pair: (status_rank.get(str(pair[1].get("status") or ""), 2), str(pair[1].get("last_seen") or "")))
        drop_count = len(clean_items) - _MAX_INTERESTS
        drop_idxs = {pair[0] for pair in indexed[:drop_count]}
        clean_items = [it for i, it in enumerate(clean_items) if i not in drop_idxs]
    return _atomic_write_text(path, json.dumps(clean_items, ensure_ascii=False, indent=2) + "\n")


def _merge_unique(target: list[str], extra: list[str], cap: int = 20) -> list[str]:
    seen = set(target)
    merged = list(target)
    for item in extra:
        s = str(item or "").strip()[:80]
        if s and s not in seen:
            seen.add(s)
            merged.append(s)
    return merged[-cap:]


def record_interest_signal(
    aid: str,
    topic: str,
    data_dir: Path,
    *,
    day: str = "",
    initiator: str = "self",
    evidence: list[str] | None = None,
    note: str = "",
    status_hint: str = "",
    from_reflection: bool = False,
    ts: float | None = None,
) -> dict[str, Any] | None:
    """Record an interest signal while enforcing anti-fake-growth provenance rules."""
    clean_topic = str(topic or "").strip()[:40]
    if not clean_topic:
        return None
    now = float(ts) if ts is not None else time.time()
    d_str = _day_str(day, now)
    init_val = str(initiator or "self").strip().lower()
    ev_list = [str(e).strip()[:80] for e in list(evidence or []) if str(e or "").strip()][:10]
    hint = str(status_hint or "").strip().lower()
    if hint not in VALID_INTEREST_STATUSES:
        hint = ""
    norm = clean_topic.lower()

    with _SELF_LOCK:
        items = load_interests(aid, data_dir)
        found: dict[str, Any] | None = None
        for row in items:
            if str(row.get("topic") or "").strip().lower() == norm:
                found = row
                break

        if found is None:
            found = {
                "topic": clean_topic,
                "status": "emerging",
                "self_count": 0,
                "external_count": 0,
                "self_evidence": [],
                "external_evidence": [],
                "first_seen": d_str,
                "last_seen": d_str,
                "note": str(note or "").strip()[:160],
                "updated_at": now,
            }
            items.append(found)
        else:
            if note:
                found["note"] = str(note).strip()[:160]
            if not found.get("first_seen"):
                found["first_seen"] = d_str
            found["updated_at"] = now

        if init_val == "self" and not from_reflection:
            found["self_count"] = int(found.get("self_count") or 0) + 1
            found["self_evidence"] = _merge_unique(list(found.get("self_evidence") or []), ev_list)
            found["last_seen"] = max(str(found.get("last_seen") or ""), d_str)
        elif not from_reflection:
            found["external_count"] = int(found.get("external_count") or 0) + 1
            found["external_evidence"] = _merge_unique(list(found.get("external_evidence") or []), ev_list)
            found["last_seen"] = max(str(found.get("last_seen") or ""), d_str)
        elif ev_list:
            # Reflection-only updates never increment self_count.
            found["external_evidence"] = _merge_unique(list(found.get("external_evidence") or []), ev_list)

        self_cnt = int(found.get("self_count") or 0)
        cur_status = str(found.get("status") or "emerging").lower()

        if from_reflection and hint in ("fading", "dormant"):
            cur_status = hint
        elif init_val == "self" and not from_reflection:
            if cur_status in ("fading", "dormant"):
                cur_status = "active" if self_cnt >= 2 else "emerging"
            elif self_cnt >= 2:
                cur_status = "active"
        elif from_reflection and hint == "active" and self_cnt >= 1:
            cur_status = "active"
        elif self_cnt == 0 and cur_status == "active":
            # Never keep an interest active without self-initiated evidence.
            cur_status = "emerging"

        if cur_status not in VALID_INTEREST_STATUSES:
            cur_status = "emerging"
        found["status"] = cur_status

        save_interests(aid, items, data_dir)
    return dict(found)


def _parse_iso_day(raw: str) -> date | None:
    s = str(raw or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def apply_interest_decay(
    aid: str,
    data_dir: Path,
    *,
    current_day: str = "",
    fade_days: int = 14,
    dormant_days: int = 30,
) -> list[dict[str, Any]]:
    """Transition stale interests to ``fading`` or ``dormant`` based on ``last_seen``."""
    today = _parse_iso_day(current_day) or date.today()
    changed = False
    with _SELF_LOCK:
        items = load_interests(aid, data_dir)
        for row in items:
            last_d = _parse_iso_day(str(row.get("last_seen") or ""))
            if not last_d:
                continue
            age = (today - last_d).days
            st = str(row.get("status") or "emerging").lower()
            new_st = st
            if age >= max(1, int(dormant_days)) and st in ("active", "emerging", "fading"):
                new_st = "dormant"
            elif age >= max(1, int(fade_days)) and st in ("active", "emerging"):
                new_st = "fading"
            if new_st != st:
                row["status"] = new_st
                changed = True
        if changed:
            save_interests(aid, items, data_dir)
    return items


# ---------------------------------------------------------------- reflection metadata
def load_reflection_meta(aid: str, data_dir: Path) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "last_reflection_day": "",
        "last_reflection_ts": 0.0,
        "reflection_count": 0,
        "last_changed": False,
        "last_summary": "",
        "last_version_id": "",
    }
    path = reflection_meta_path(aid, data_dir)
    if not path.is_file():
        return defaults
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return defaults
    if isinstance(data, dict):
        defaults.update(data)
    return defaults


def save_reflection_meta(aid: str, meta: dict[str, Any], data_dir: Path) -> Path:
    path = reflection_meta_path(aid, data_dir)
    clean = dict(meta or {})
    return _atomic_write_text(path, json.dumps(clean, ensure_ascii=False, indent=2) + "\n")
