"""Opt-in plugin manager with explicit SHA-256 allowlist verification."""

from __future__ import annotations

import hmac
import os
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

from bldrx.errors import PluginError
from bldrx.fs import atomic_write_bytes, sha256_bytes, sha256_file
from bldrx.security import safe_resolve_under, validate_identifier


def plugins_dir() -> Path:
    """Return the user plugins directory (respects BLDRX_HOME)."""
    home = os.environ.get("BLDRX_HOME")
    base = Path(home) if home else Path.home() / ".bldrx"
    return (base / "plugins").resolve()


def plugins_enabled() -> bool:
    """Return True only when BLDRX_ENABLE_PLUGINS is explicitly set to '1' or 'true'."""
    return os.environ.get("BLDRX_ENABLE_PLUGINS", "").strip().lower() in {"1", "true", "yes"}


def list_plugins(*, root: Path | None = None) -> list[dict[str, str]]:
    """List installed plugin files and their SHA-256 digests."""
    pdir = (root if root is not None else plugins_dir()).resolve()
    if not pdir.is_dir():
        return []
    items: list[dict[str, str]] = []
    for entry in sorted(pdir.glob("*.py"), key=lambda p: p.name):
        if entry.is_symlink():
            raise PluginError(f"Symlink plugin is not permitted: {entry}")
        items.append({"name": entry.stem, "path": str(entry), "sha256": sha256_file(entry)})
    return items


def install_plugin(
    source: Path, *, name: str | None = None, root: Path | None = None
) -> dict[str, str]:
    """Install a Python plugin file into the plugins directory."""
    if source.is_symlink():
        raise PluginError(f"Plugin source cannot be a symlink: {source}")
    src = source.resolve()
    if not src.is_file() or src.suffix != ".py":
        raise PluginError(f"Plugin source must be an existing .py file: {source}")
    plugin_name = validate_identifier(name or src.stem, kind="plugin")
    pdir = (root if root is not None else plugins_dir()).resolve()
    pdir.mkdir(parents=True, exist_ok=True)
    dest = safe_resolve_under(pdir, f"{plugin_name}.py")
    data = src.read_bytes()
    atomic_write_bytes(dest, data)
    return {"name": plugin_name, "path": str(dest), "sha256": sha256_bytes(data)}


def remove_plugin(name: str, *, root: Path | None = None) -> Path:
    """Remove an installed plugin by name."""
    plugin_name = validate_identifier(name, kind="plugin")
    pdir = (root if root is not None else plugins_dir()).resolve()
    target = safe_resolve_under(pdir, f"{plugin_name}.py")
    if not target.is_file():
        raise PluginError(f"Plugin not found: {plugin_name}")
    target.unlink()
    return target


def load_allowed_plugins(
    allowlist: Mapping[str, str],
    *,
    root: Path | None = None,
) -> list[ModuleType]:
    """Load installed plugins only when opted in and matching SHA-256 allowlist."""
    if not plugins_enabled():
        return []
    pdir = (root if root is not None else plugins_dir()).resolve()
    loaded: list[ModuleType] = []
    for name in sorted(allowlist):
        validate_identifier(name, kind="plugin")
        expected_sha = allowlist[name]
        raw_candidate = pdir / f"{name}.py"
        if raw_candidate.is_symlink():
            raise PluginError(f"Symlink plugin is not permitted: {name}")
        plugin_path = safe_resolve_under(pdir, f"{name}.py")
        if not plugin_path.is_file():
            raise PluginError(f"Allowlisted plugin is missing: {name}")
        raw_bytes = plugin_path.read_bytes()
        actual_sha = sha256_bytes(raw_bytes)
        if not hmac.compare_digest(actual_sha, expected_sha):
            raise PluginError(
                f"SHA-256 mismatch for plugin {name}: expected {expected_sha}, got {actual_sha}"
            )
        module = ModuleType(f"bldrx_plugin_{name}")
        module.__file__ = str(plugin_path)
        code = compile(raw_bytes, str(plugin_path), "exec")
        exec(code, module.__dict__)
        loaded.append(module)
    return loaded
