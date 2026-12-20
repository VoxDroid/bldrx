"""Strictly opt-in local JSONL telemetry."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

from bldrx.fs import atomic_write_bytes


def telemetry_dir() -> Path:
    """Return the directory storing telemetry state (respects BLDRX_HOME)."""
    home = os.environ.get("BLDRX_HOME")
    return Path(home).resolve() if home else (Path.home() / ".bldrx").resolve()


def _state_file(root: Path | None = None) -> Path:
    base = root if root is not None else telemetry_dir()
    return base / "telemetry.json"


def _log_file(root: Path | None = None) -> Path:
    base = root if root is not None else telemetry_dir()
    return base / "telemetry.jsonl"


def is_enabled(*, root: Path | None = None) -> bool:
    """Return True only if the user explicitly opted in to local telemetry."""
    state = _state_file(root)
    if not state.is_file():
        return False
    try:
        raw = json.loads(state.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return bool(isinstance(raw, dict) and raw.get("enabled") is True)


def set_enabled(enabled: bool, *, root: Path | None = None) -> Path:
    """Enable or disable opt-in local telemetry."""
    state = _state_file(root)
    payload = json.dumps({"enabled": enabled}, indent=2) + "\n"
    atomic_write_bytes(state, payload.encode("utf-8"))
    return state


def record_event(
    event: str,
    details: dict[str, object] | None = None,
    *,
    root: Path | None = None,
) -> bool:
    """Append an event to local telemetry.jsonl if telemetry is enabled."""
    if not is_enabled(root=root):
        return False
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        "details": details or {},
    }
    log = _log_file(root)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return True
