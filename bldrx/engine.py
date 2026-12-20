"""Orchestration facade for applying, syncing, checking, validating, and managing templates."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path

from jinja2 import TemplateError

from bldrx.config import (
    CONFIG_FILENAME,
    LOCK_FILENAME,
    load_config,
    load_lockfile,
    serialize_lockfile,
    write_config,
)
from bldrx.errors import MergeError, TemplateNotFoundError, ValidationError
from bldrx.fs import Transaction, copy_tree_clean, list_backups, restore_backup
from bldrx.models import (
    ActionKind,
    ApplyResult,
    BackupInfo,
    BldrxConfig,
    DriftReport,
    MergeMode,
)
from bldrx.planner import check_drift, plan_apply
from bldrx.renderer import create_environment
from bldrx.resolver import (
    TEMPLATE_DESCRIPTOR,
    canonical_template_name,
    parse_template_metadata,
    resolve_template,
    user_templates_dir,
)
from bldrx.security import (
    is_binary_bytes,
    iter_safe_tree,
    safe_extract_archive,
    validate_identifier,
)
from bldrx.telemetry import record_event


def init_project(
    target: Path,
    *,
    project_name: str | None = None,
    templates: Sequence[str] = (),
    license_id: str | None = None,
    merge_mode: MergeMode = MergeMode.OVERWRITE,
    variables: Mapping[str, str] | None = None,
) -> Path:
    """Initialize a target directory with a validated .bldrx.toml configuration."""
    resolved = target.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    canonical = tuple(canonical_template_name(t) for t in templates)
    config = BldrxConfig(
        schema_version=1,
        project_name=project_name or resolved.name,
        templates=canonical,
        license_id=license_id,
        merge_mode=merge_mode,
        variables=dict(variables or {}),
    )
    return write_config(resolved, config)


def apply_templates(
    target: Path,
    templates: Sequence[str],
    *,
    variables: Mapping[str, str] | None = None,
    merge_mode: MergeMode | None = None,
    force: bool = False,
    dry_run: bool = False,
    create_backup: bool = True,
    license_id: str | None = None,
    templates_dir: Path | None = None,
) -> ApplyResult:
    """Plan and atomically apply one or more templates to target."""
    resolved_target = target.resolve()
    resolved_target.mkdir(parents=True, exist_ok=True)
    plan = plan_apply(
        resolved_target,
        templates,
        variables=variables,
        merge_mode=merge_mode,
        force=force,
        license_id=license_id,
        templates_dir=templates_dir,
    )
    if plan.has_conflicts:
        conflict_paths = ", ".join(
            a.rel_path for a in plan.actions if a.kind is ActionKind.CONFLICT
        )
        raise MergeError(
            f"Refusing to overwrite existing files without --force: {conflict_paths}",
            hint="Re-run with --force or choose --merge-mode marker|append|skip.",
        )

    if dry_run:
        return ApplyResult(
            target=resolved_target,
            templates=plan.templates,
            actions=plan.actions,
            dry_run=True,
        )

    tx = Transaction(resolved_target, create_backup=create_backup)
    lock_entries = load_lockfile(resolved_target)
    staged_any = False
    for action in plan.actions:
        if action.kind in {ActionKind.CREATE, ActionKind.UPDATE}:
            tx.stage_write(action.rel_path, action.content)
            lock_entries[action.rel_path] = {
                "template": action.template,
                "sha256": action.sha256,
            }
            staged_any = True

    if staged_any:
        tx.stage_write(LOCK_FILENAME, serialize_lockfile(lock_entries))

    backup_id = tx.commit()

    record_event("apply", {"templates": list(plan.templates), "actions": len(plan.actions)})
    return ApplyResult(
        target=resolved_target,
        templates=plan.templates,
        actions=plan.actions,
        dry_run=False,
        backup_id=backup_id,
    )


def sync_project(
    target: Path,
    *,
    config_path: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
    create_backup: bool = True,
    templates_dir: Path | None = None,
) -> ApplyResult:
    """Re-apply all templates declared in .bldrx.toml."""
    resolved = target.resolve()
    cfg_file = config_path if config_path is not None else resolved / CONFIG_FILENAME
    cfg = load_config(cfg_file)
    variables = dict(cfg.variables)
    variables.setdefault("project_name", cfg.project_name)
    return apply_templates(
        resolved,
        cfg.templates,
        variables=variables,
        merge_mode=cfg.merge_mode,
        force=force,
        dry_run=dry_run,
        create_backup=create_backup,
        license_id=cfg.license_id,
        templates_dir=templates_dir,
    )


def check_project(
    target: Path,
    *,
    include_diff: bool = False,
    templates_dir: Path | None = None,
) -> DriftReport:
    """Check managed files in target for drift against .bldrx.lock.json and .bldrx.toml."""
    return check_drift(target, include_diff=include_diff, templates_dir=templates_dir)


def remove_template_files(
    target: Path,
    template_name: str,
    *,
    dry_run: bool = False,
    create_backup: bool = True,
) -> list[str]:
    """Remove all files tracked under template_name in .bldrx.lock.json."""
    canonical = canonical_template_name(template_name)
    resolved = target.resolve()
    lock_entries = load_lockfile(resolved)
    matched = sorted(rel for rel, info in lock_entries.items() if info["template"] == canonical)
    if not matched or dry_run:
        return matched

    tx = Transaction(resolved, create_backup=create_backup)
    for rel in matched:
        tx.stage_remove(rel)
        del lock_entries[rel]
    tx.stage_write(LOCK_FILENAME, serialize_lockfile(lock_entries))
    tx.commit()
    return matched


def install_user_template(
    source: Path,
    *,
    name: str | None = None,
    dest_root: Path | None = None,
) -> Path:
    """Install a template from a local directory or archive into the user templates store."""
    src = source.resolve()
    if not src.exists():
        raise TemplateNotFoundError(f"Template source not found: {source}")

    root = (dest_root if dest_root is not None else user_templates_dir()).resolve()
    root.mkdir(parents=True, exist_ok=True)

    if src.is_dir():
        tpl_name = validate_identifier(name or src.name, kind="template")
        validate_template_dir(src)
        dest = root / tpl_name
        copy_tree_clean(src, dest)
        return dest

    with tempfile.TemporaryDirectory(prefix="bldrx-install-") as tmp:
        tmp_path = Path(tmp)
        safe_extract_archive(src, tmp_path)
        children = [p for p in tmp_path.iterdir() if not p.name.startswith(".")]
        extracted_root = children[0] if len(children) == 1 and children[0].is_dir() else tmp_path
        inferred = name or (
            extracted_root.name if extracted_root != tmp_path else src.stem.split(".")[0]
        )
        tpl_name = validate_identifier(inferred, kind="template")
        validate_template_dir(extracted_root)
        dest = root / tpl_name
        copy_tree_clean(extracted_root, dest)
        return dest


def uninstall_user_template(name: str, *, dest_root: Path | None = None) -> Path:
    """Remove an installed user template by name."""
    tpl_name = validate_identifier(name, kind="template")
    root = (dest_root if dest_root is not None else user_templates_dir()).resolve()
    target = root / tpl_name
    if not target.is_dir():
        raise TemplateNotFoundError(f"User template not installed: {tpl_name}")
    shutil.rmtree(target)
    return target


def validate_template_dir(template_dir: Path) -> None:
    """Validate template directory structure, metadata, symlink hygiene, and Jinja2 syntax."""
    resolved = template_dir.resolve()
    if not resolved.is_dir():
        raise ValidationError(f"Template path is not a directory: {template_dir}")

    issues: list[str] = []
    if (resolved / TEMPLATE_DESCRIPTOR).is_file():
        parse_template_metadata(resolved, source="local")

    env = create_environment()
    file_count = 0
    for file_path in iter_safe_tree(resolved, ignore_names=frozenset({".DS_Store", "__pycache__"})):
        if file_path.name == TEMPLATE_DESCRIPTOR:
            continue
        file_count += 1
        data = file_path.read_bytes()
        if file_path.name.endswith(".j2") and not is_binary_bytes(data):
            try:
                env.parse(data.decode("utf-8"))
            except (UnicodeDecodeError, TemplateError) as exc:
                rel = file_path.relative_to(resolved).as_posix()
                issues.append(f"{rel}: {exc}")

    if file_count == 0:
        issues.append("Template directory contains no template files.")
    if issues:
        raise ValidationError("Template validation failed: " + "; ".join(issues))


def get_template_files(name: str, *, templates_dir: Path | None = None) -> list[str]:
    """Return sorted relative file paths contained in a resolved template."""
    meta = resolve_template(name, templates_dir=templates_dir)
    return [
        p.relative_to(meta.path).as_posix()
        for p in iter_safe_tree(
            meta.path, ignore_names=frozenset({TEMPLATE_DESCRIPTOR, "__pycache__"})
        )
    ]


def get_backups(target: Path) -> list[BackupInfo]:
    """Return available backups for target."""
    return list_backups(target)


def restore_project_backup(target: Path, backup_id: str) -> list[str]:
    """Restore a backup snapshot into target."""
    return restore_backup(target, backup_id)
