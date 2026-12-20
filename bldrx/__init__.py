"""bldrx: Deterministic CLI scaffolder for reusable repository infrastructure."""

from __future__ import annotations

from bldrx.engine import (
    apply_templates,
    check_project,
    init_project,
    install_user_template,
    remove_template_files,
    sync_project,
    uninstall_user_template,
    validate_template_dir,
)
from bldrx.errors import BldrxError, ExitCode
from bldrx.manifest import create_manifest, verify_manifest
from bldrx.models import ActionKind, DriftStatus, MergeMode
from bldrx.planner import check_drift, plan_apply
from bldrx.resolver import list_licenses, list_templates, resolve_template

__version__ = "1.0.0"

__all__ = [
    "ActionKind",
    "BldrxError",
    "DriftStatus",
    "ExitCode",
    "MergeMode",
    "__version__",
    "apply_templates",
    "check_drift",
    "check_project",
    "create_manifest",
    "init_project",
    "install_user_template",
    "list_licenses",
    "list_templates",
    "plan_apply",
    "remove_template_files",
    "resolve_template",
    "sync_project",
    "uninstall_user_template",
    "validate_template_dir",
    "verify_manifest",
]
