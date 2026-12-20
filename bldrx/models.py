"""Immutable data models and enums for bldrx v1.0.0."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType


class MergeMode(StrEnum):
    """Supported file merge strategies."""

    OVERWRITE = "overwrite"
    SKIP = "skip"
    APPEND = "append"
    PREPEND = "prepend"
    MARKER = "marker"
    PATCH = "patch"


class ActionKind(StrEnum):
    """Classification of a planned file operation."""

    CREATE = "create"
    UPDATE = "update"
    SKIP = "skip"
    CONFLICT = "conflict"
    REMOVE = "remove"


class DriftStatus(StrEnum):
    """Status of a tracked file during drift detection."""

    CLEAN = "clean"
    MODIFIED = "modified"
    MISSING = "missing"


@dataclass(frozen=True, slots=True)
class TemplateVarSpec:
    """Metadata specification for a single template variable."""

    name: str
    description: str = ""
    default: str = ""
    required: bool = False


@dataclass(frozen=True, slots=True)
class TemplateMetadata:
    """Parsed metadata from a template's template.toml descriptor."""

    name: str
    version: str
    description: str
    category: str
    source: str
    path: Path
    tags: tuple[str, ...] = ()
    default_merge_mode: MergeMode = MergeMode.OVERWRITE
    variables: tuple[TemplateVarSpec, ...] = ()

    def to_dict(self) -> dict[str, object]:
        """Serialize metadata to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "category": self.category,
            "source": self.source,
            "path": str(self.path),
            "tags": list(self.tags),
            "default_merge_mode": self.default_merge_mode.value,
            "variables": [
                {
                    "name": var.name,
                    "description": var.description,
                    "default": var.default,
                    "required": var.required,
                }
                for var in self.variables
            ],
        }


@dataclass(frozen=True, slots=True)
class BldrxConfig:
    """Validated project configuration loaded from .bldrx.toml."""

    schema_version: int
    project_name: str
    templates: tuple[str, ...] = ()
    license_id: str | None = None
    merge_mode: MergeMode = MergeMode.OVERWRITE
    variables: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    plugins_allow: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "variables", MappingProxyType(dict(self.variables)))
        object.__setattr__(self, "plugins_allow", MappingProxyType(dict(self.plugins_allow)))

    def to_dict(self) -> dict[str, object]:
        """Serialize config to a JSON-compatible dictionary."""
        return {
            "schema_version": self.schema_version,
            "project_name": self.project_name,
            "templates": list(self.templates),
            "license_id": self.license_id,
            "merge_mode": self.merge_mode.value,
            "variables": dict(self.variables),
            "plugins_allow": dict(self.plugins_allow),
        }


@dataclass(frozen=True, slots=True)
class PlannedAction:
    """A single file operation computed by the planner."""

    rel_path: str
    template: str
    kind: ActionKind
    merge_mode: MergeMode
    content: bytes
    sha256: str
    diff: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize action summary (excluding raw binary payload)."""
        return {
            "path": self.rel_path,
            "template": self.template,
            "kind": self.kind.value,
            "merge_mode": self.merge_mode.value,
            "sha256": self.sha256,
            "diff": self.diff,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class ApplyPlan:
    """Complete read-only plan for applying templates to a target directory."""

    target: Path
    templates: tuple[str, ...]
    actions: tuple[PlannedAction, ...]
    variables: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "variables", MappingProxyType(dict(self.variables)))

    @property
    def has_conflicts(self) -> bool:
        """Return True when any planned action is a conflict."""
        return any(action.kind is ActionKind.CONFLICT for action in self.actions)

    def counts(self) -> dict[str, int]:
        """Return counts grouped by action kind."""
        result = {kind.value: 0 for kind in ActionKind}
        for action in self.actions:
            result[action.kind.value] += 1
        return result


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """Outcome of executing an ApplyPlan."""

    target: Path
    templates: tuple[str, ...]
    actions: tuple[PlannedAction, ...]
    dry_run: bool
    backup_id: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize result to a JSON-compatible dictionary."""
        return {
            "target": str(self.target),
            "templates": list(self.templates),
            "dry_run": self.dry_run,
            "backup_id": self.backup_id,
            "actions": [action.to_dict() for action in self.actions],
        }


@dataclass(frozen=True, slots=True)
class DriftItem:
    """Drift state of a single managed file."""

    rel_path: str
    template: str
    status: DriftStatus
    expected_sha256: str
    actual_sha256: str | None
    diff: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize drift item to a JSON-compatible dictionary."""
        return {
            "path": self.rel_path,
            "template": self.template,
            "status": self.status.value,
            "expected_sha256": self.expected_sha256,
            "actual_sha256": self.actual_sha256,
            "diff": self.diff,
        }


@dataclass(frozen=True, slots=True)
class DriftReport:
    """Aggregate drift report for a target repository."""

    target: Path
    items: tuple[DriftItem, ...]

    @property
    def has_drift(self) -> bool:
        """Return True if any tracked file is modified or missing."""
        return any(item.status is not DriftStatus.CLEAN for item in self.items)

    def to_dict(self) -> dict[str, object]:
        """Serialize drift report to a JSON-compatible dictionary."""
        return {
            "target": str(self.target),
            "has_drift": self.has_drift,
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    """Single file digest entry inside a bldrx manifest."""

    path: str
    sha256: str
    size: int

    def to_dict(self) -> dict[str, str | int]:
        """Serialize manifest entry."""
        return {"path": self.path, "sha256": self.sha256, "size": self.size}


@dataclass(frozen=True, slots=True)
class Manifest:
    """Integrity manifest covering a directory tree."""

    schema_version: int
    algorithm: str
    entries: tuple[ManifestEntry, ...]
    hmac_sha256: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialize manifest for JSON output."""
        data: dict[str, object] = {
            "schema_version": self.schema_version,
            "algorithm": self.algorithm,
            "entries": [entry.to_dict() for entry in self.entries],
        }
        if self.hmac_sha256 is not None:
            data["hmac_sha256"] = self.hmac_sha256
        return data


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """Result of verifying a directory against a bldrx manifest."""

    ok: bool
    checked: int
    missing: tuple[str, ...] = ()
    modified: tuple[str, ...] = ()
    extra: tuple[str, ...] = ()
    signature_valid: bool | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        """Serialize verification result."""
        return {
            "ok": self.ok,
            "checked": self.checked,
            "missing": list(self.missing),
            "modified": list(self.modified),
            "extra": list(self.extra),
            "signature_valid": self.signature_valid,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class BackupInfo:
    """Metadata describing a transaction backup snapshot."""

    backup_id: str
    created_at: str
    file_count: int
    path: Path

    def to_dict(self) -> dict[str, object]:
        """Serialize backup metadata."""
        return {
            "backup_id": self.backup_id,
            "created_at": self.created_at,
            "file_count": self.file_count,
            "path": str(self.path),
        }
