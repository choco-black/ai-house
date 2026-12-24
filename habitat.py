"""Habitat Phase 1 helpers: lean 4-part Resident Home, commons/, credential-stripping work env, and daily work quota.

All mutable state lives under DATA_DIR so the entire house migrates cleanly by copying ./data/.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

SENSITIVE_ENV_PREFIXES = (
    "ANTHROPIC_",
    "OPENAI_",
    "DEEPSEEK_",
    "GEMINI_",
    "GOOGLE_",
    "XAI_",
    "OPENROUTER_",
    "DASHSCOPE_",
    "ARK_",
    "AIHOUSE_",
)
SENSITIVE_ENV_EXACT = {
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "OPENAI_API_KEY",
    "DEEPSEEK_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "XAI_API_KEY",
    "OPENROUTER_API_KEY",
    "DASHSCOPE_API_KEY",
    "ARK_API_KEY",
}
IGNORED_WORKSPACE_NAMES = {
    ".git",
    ".sessions",
    "node_modules",
    ".venv",
    "__pycache__",
    ".pytest_cache",
}
_SAFE_RX = re.compile(r"[^\w\-\u4e00-\u9fff]+")


def safe_id(raw: str) -> str:
    """Sanitize a resident/file identifier so it can never traverse directories."""
    cleaned = _SAFE_RX.sub("_", str(raw or "").strip()).strip("._-")
    return cleaned or "unknown"


def resident_dir(aid: str, data_dir: Path) -> Path:
    return Path(data_dir) / "residents" / safe_id(aid)


def workspace_dir(aid: str, data_dir: Path) -> Path:
    ws = resident_dir(aid, data_dir) / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    return ws


def commons_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "commons"


def ensure_commons(data_dir: Path) -> Path:
    base = commons_dir(data_dir)
    for sub in ("board", "shared", "projects"):
        (base / sub).mkdir(parents=True, exist_ok=True)
    return base


def default_state(aid: str, agent: dict | None = None) -> dict:
    return {
        "id": aid,
        "status": "HOME",
        "interruptible": True,
        "next_wakeup": 0,
        "current_goal": "",
        "account_group": (agent or {}).get("account_group", ""),
        "work_calls_today": 0,
        "work_day": "",
    }


def _atomic_write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
    return path


def load_state(aid: str, data_dir: Path, agent: dict | None = None) -> dict:
    path = resident_dir(aid, data_dir) / "state.json"
    base = default_state(aid, agent)
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                base.update(loaded)
        except (OSError, ValueError):
            pass
    return base


def save_state(aid: str, state: dict, data_dir: Path) -> Path:
    path = resident_dir(aid, data_dir) / "state.json"
    return _atomic_write_text(path, json.dumps(state, ensure_ascii=False, indent=2) + "\n")


def ensure_resident(aid: str, agent: dict, data_dir: Path, root_dir: Path) -> Path:
    """Create the lean 4-part Resident Home without overwriting existing origin.md or state.json."""
    home = resident_dir(aid, data_dir)
    for sub in ("memory", "relationships", "workspace"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    origin = home / "origin.md"
    if not origin.exists():
        persona_file = Path(root_dir) / "personas" / f"{aid}.md"
        if persona_file.is_file():
            content = persona_file.read_text(encoding="utf-8", errors="replace").strip()
        else:
            content = str((agent or {}).get("persona", "")).strip()
        if content:
            _atomic_write_text(origin, content + "\n")
    state_file = home / "state.json"
    if not state_file.exists():
        save_state(aid, default_state(aid, agent), data_dir)
    return home


def sync_diary(aid: str, day: str, text: str, data_dir: Path) -> Path:
    path = resident_dir(aid, data_dir) / "memory" / f"{safe_id(day)}.md"
    return _atomic_write_text(path, (text or "").strip() + "\n")


def sync_relationship(
    aid: str,
    other: str,
    text: str,
    data_dir: Path,
    source: str = "observation",
    day: str = "",
) -> Path:
    path = resident_dir(aid, data_dir) / "relationships" / f"{safe_id(other)}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = day or time.strftime("%Y-%m-%d")
    line = f"- [{stamp} | {source}] {str(text).strip()}\n"
    if path.is_file():
        existing = path.read_text(encoding="utf-8", errors="replace")
        if not existing.endswith("\n") and existing:
            existing += "\n"
        return _atomic_write_text(path, existing + line)
    return _atomic_write_text(path, f"# {other}\n\n{line}")


def record_work_log(aid: str, day: str, task: str, summary: str, data_dir: Path) -> Path:
    path = resident_dir(aid, data_dir) / "memory" / f"work_{safe_id(day)}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H:%M:%S")
    entry = f"## [{stamp}] {str(task).strip()[:120]}\n\n{str(summary).strip()[:1200]}\n\n"
    existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else f"# Work Log {day}\n\n"
    if existing and not existing.endswith("\n"):
        existing += "\n"
    return _atomic_write_text(path, existing + entry)


def check_and_reserve_work_quota(
    aid: str,
    agent: dict,
    cfg: dict,
    data_dir: Path,
    day: str,
) -> tuple[bool, int, int]:
    """Check daily work quota; reset on a new day and atomically reserve one slot when allowed."""
    limit = int(
        (agent or {}).get("work_max_daily")
        or (cfg or {}).get("habitat", {}).get("work_max_daily", 3)
    )
    state = load_state(aid, data_dir, agent)
    if state.get("work_day") != day:
        state["work_day"] = day
        state["work_calls_today"] = 0
    used = int(state.get("work_calls_today", 0))
    if used >= limit:
        return False, used, limit
    state["work_calls_today"] = used + 1
    save_state(aid, state, data_dir)
    return True, used + 1, limit


def list_workspace_files(aid: str, data_dir: Path, limit: int = 20) -> list[str]:
    ws = resident_dir(aid, data_dir) / "workspace"
    if not ws.is_dir():
        return []
    found: list[str] = []
    for root, dirs, files in os.walk(ws):
        dirs[:] = sorted(d for d in dirs if d not in IGNORED_WORKSPACE_NAMES)
        for name in sorted(files):
            if name in IGNORED_WORKSPACE_NAMES:
                continue
            rel = (Path(root) / name).relative_to(ws).as_posix()
            found.append(rel)
            if len(found) >= limit:
                return found
    return found


def _recent_dir_names(path: Path, limit: int = 10) -> list[str]:
    if not path.is_dir():
        return []
    items = [p for p in path.iterdir() if not p.name.startswith(".")]
    items.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return [p.name for p in items[:limit]]


def resident_prompt_context(aid: str, data_dir: Path, cap: int = 1200) -> str:
    """Return a concise prompt block summarizing goal, workspace files, commons, and relationships.

    Returns an empty string when there is nothing meaningful to inject so minimal/test prompts stay clean.
    """
    sections: list[str] = []
    state = load_state(aid, data_dir)
    goal = str(state.get("current_goal") or "").strip()
    if goal:
        sections.append(f"当前手头目标：{goal}")
    ws_files = list_workspace_files(aid, data_dir, limit=15)
    if ws_files:
        sections.append("私人工作区文件：" + "、".join(ws_files))
    c_base = commons_dir(data_dir)
    shared = _recent_dir_names(c_base / "shared", limit=8)
    board = _recent_dir_names(c_base / "board", limit=8)
    if shared or board:
        parts = []
        if shared:
            parts.append("共享区：" + "、".join(shared))
        if board:
            parts.append("公告板：" + "、".join(board))
        sections.append("公共空间：" + "；".join(parts))
    rel_dir = resident_dir(aid, data_dir) / "relationships"
    if rel_dir.is_dir():
        rel_lines: list[str] = []
        for f in sorted(rel_dir.glob("*.md"))[:8]:
            lines = [ln.strip() for ln in f.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip().startswith("- ")]
            if lines:
                rel_lines.append(f"{f.stem}：{lines[-1][2:][:100]}")
        if rel_lines:
            sections.append("印象备忘：\n" + "\n".join(rel_lines))
    if not sections:
        return ""
    return ("【私人空间与手头近况】\n" + "\n".join(sections))[:cap]


def build_work_env(
    base_env: dict,
    *,
    aid: str,
    data_dir: Path,
    keep_claude_auth: bool = False,
    extra_env: dict | None = None,
) -> dict:
    """Build a sanitized environment for persistent work-mode CLI execution."""
    drop_prefixes = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT") if keep_claude_auth else ("CLAUDE", "ANTHROPIC")
    env: dict[str, str] = {}
    for k, v in base_env.items():
        if k in SENSITIVE_ENV_EXACT:
            continue
        if k.startswith(drop_prefixes):
            continue
        if k.startswith("AIHOUSE_") and k.endswith("_API_KEY"):
            continue
        if k.startswith(SENSITIVE_ENV_PREFIXES) and k not in {"UV_CACHE_DIR", "PNPM_STORE_DIR"}:
            continue
        env[k] = v
    env.update(
        {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "AIHOUSE_RESIDENT_ID": str(aid),
            "AIHOUSE_COMMONS_DIR": str(commons_dir(data_dir)),
        }
    )
    if extra_env:
        env.pop("ANTHROPIC_AUTH_TOKEN", None)
        env.update(extra_env)
    return env
