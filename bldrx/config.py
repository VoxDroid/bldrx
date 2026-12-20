"""Configuration (.bldrx.toml) and lockfile (.bldrx.lock.json) management."""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path

from bldrx.errors import ConfigError
from bldrx.fs import atomic_write_bytes
from bldrx.models import BldrxConfig, MergeMode

CONFIG_FILENAME = ".bldrx.toml"
LOCK_FILENAME = ".bldrx.lock.json"
SCHEMA_VERSION = 1

_ALLOWED_TOP_KEYS = frozenset(
    {"schema_version", "project", "templates", "merge", "vars", "plugins"}
)
_ALLOWED_PROJECT_KEYS = frozenset({"name", "license"})
_ALLOWED_TEMPLATES_KEYS = frozenset({"enabled"})
_ALLOWED_MERGE_KEYS = frozenset({"mode"})
_ALLOWED_PLUGINS_KEYS = frozenset({"allow"})
_BARE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _check_keys(table: dict[str, object], allowed: frozenset[str], section: str) -> None:
    unknown = sorted(set(table.keys()) - allowed)
    if unknown:
        raise ConfigError(
            f"Unknown keys in {section}: {', '.join(unknown)}",
            hint=f"Allowed keys in {section}: {', '.join(sorted(allowed))}.",
        )


def _require_str(value: object, *, field: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{field} must be a string, got {type(value).__name__}.")
    return value


def load_config(path: Path) -> BldrxConfig:
    """Load and strictly validate a .bldrx.toml file."""
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")
    try:
        raw = tomllib.loads(path.read_bytes().decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Invalid TOML in {path}: {exc}") from exc

    _check_keys(raw, _ALLOWED_TOP_KEYS, "root")
    version = raw.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ConfigError(
            f"Unsupported schema_version: {version!r}",
            hint=f"Set schema_version = {SCHEMA_VERSION}.",
        )

    project_raw = raw.get("project", {})
    if not isinstance(project_raw, dict):
        raise ConfigError("[project] must be a table.")
    _check_keys(project_raw, _ALLOWED_PROJECT_KEYS, "[project]")
    project_name = _require_str(project_raw.get("name", path.parent.name), field="[project].name")
    license_raw = project_raw.get("license")
    license_id = (
        _require_str(license_raw, field="[project].license") if license_raw is not None else None
    )

    templates_raw = raw.get("templates", {})
    if not isinstance(templates_raw, dict):
        raise ConfigError("[templates] must be a table.")
    _check_keys(templates_raw, _ALLOWED_TEMPLATES_KEYS, "[templates]")
    enabled_raw = templates_raw.get("enabled", [])
    if not isinstance(enabled_raw, list) or not all(isinstance(t, str) for t in enabled_raw):
        raise ConfigError("[templates].enabled must be a list of template names.")

    merge_raw = raw.get("merge", {})
    if not isinstance(merge_raw, dict):
        raise ConfigError("[merge] must be a table.")
    _check_keys(merge_raw, _ALLOWED_MERGE_KEYS, "[merge]")
    mode_str = _require_str(merge_raw.get("mode", MergeMode.OVERWRITE.value), field="[merge].mode")
    try:
        merge_mode = MergeMode(mode_str)
    except ValueError as exc:
        raise ConfigError(f"Invalid merge mode: {mode_str!r}") from exc

    vars_raw = raw.get("vars", {})
    if not isinstance(vars_raw, dict):
        raise ConfigError("[vars] must be a table.")
    variables = {k: _require_str(v, field=f"[vars].{k}") for k, v in vars_raw.items()}

    plugins_raw = raw.get("plugins", {})
    if not isinstance(plugins_raw, dict):
        raise ConfigError("[plugins] must be a table.")
    _check_keys(plugins_raw, _ALLOWED_PLUGINS_KEYS, "[plugins]")
    allow_raw = plugins_raw.get("allow", {})
    if not isinstance(allow_raw, dict):
        raise ConfigError(
            "[plugins.allow] must be a table mapping plugin names to SHA-256 digests."
        )
    plugins_allow = {k: _require_str(v, field=f"[plugins.allow].{k}") for k, v in allow_raw.items()}

    return BldrxConfig(
        schema_version=SCHEMA_VERSION,
        project_name=project_name,
        templates=tuple(enabled_raw),
        license_id=license_id,
        merge_mode=merge_mode,
        variables=variables,
        plugins_allow=plugins_allow,
    )


def _toml_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _toml_key(key: str) -> str:
    if _BARE_KEY_RE.match(key):
        return key
    return f'"{_toml_escape(key)}"'


def write_config(target: Path, config: BldrxConfig) -> Path:
    """Serialize a BldrxConfig to target/.bldrx.toml atomically."""
    lines: list[str] = [
        f"schema_version = {config.schema_version}",
        "",
        "[project]",
        f'name = "{_toml_escape(config.project_name)}"',
    ]
    if config.license_id is not None:
        lines.append(f'license = "{_toml_escape(config.license_id)}"')
    lines.extend(
        [
            "",
            "[templates]",
            "enabled = [" + ", ".join(f'"{_toml_escape(t)}"' for t in config.templates) + "]",
            "",
            "[merge]",
            f'mode = "{config.merge_mode.value}"',
        ]
    )
    if config.variables:
        lines.extend(["", "[vars]"])
        for key in sorted(config.variables):
            lines.append(f'{_toml_key(key)} = "{_toml_escape(config.variables[key])}"')
    if config.plugins_allow:
        lines.extend(["", "[plugins.allow]"])
        for key in sorted(config.plugins_allow):
            lines.append(f'{_toml_key(key)} = "{_toml_escape(config.plugins_allow[key])}"')
    content = "\n".join(lines) + "\n"
    out_path = target / CONFIG_FILENAME
    atomic_write_bytes(out_path, content.encode("utf-8"))
    return out_path


def load_lockfile(target: Path) -> dict[str, dict[str, str]]:
    """Load and strictly validate managed file records from target/.bldrx.lock.json."""
    lock_path = target / LOCK_FILENAME
    if not lock_path.is_file():
        return {}
    try:
        raw = json.loads(lock_path.read_bytes().decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Malformed lockfile {lock_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"Invalid lockfile structure in {lock_path}.")
    version = raw.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ConfigError(f"Unsupported lockfile schema_version in {lock_path}: {version!r}")
    files = raw.get("files")
    if not isinstance(files, dict):
        raise ConfigError(f"Invalid lockfile structure in {lock_path}.")
    result: dict[str, dict[str, str]] = {}
    for rel, entry in files.items():
        if (
            not isinstance(rel, str)
            or not isinstance(entry, dict)
            or not isinstance(entry.get("template"), str)
            or not isinstance(entry.get("sha256"), str)
        ):
            raise ConfigError(f"Malformed lockfile entry for {rel!r} in {lock_path}.")
        result[rel] = {
            "template": entry["template"],
            "sha256": entry["sha256"],
        }
    return result


def serialize_lockfile(files: Mapping[str, Mapping[str, str]]) -> bytes:
    """Serialize lockfile payload to deterministic UTF-8 JSON bytes."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "files": {k: dict(files[k]) for k in sorted(files)},
    }
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def save_lockfile(target: Path, files: Mapping[str, Mapping[str, str]]) -> Path:
    """Atomically write target/.bldrx.lock.json."""
    lock_path = target / LOCK_FILENAME
    atomic_write_bytes(lock_path, serialize_lockfile(files))
    return lock_path
