"""Pure read-only planning and drift detection engine for bldrx."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from bldrx.config import CONFIG_FILENAME, load_config, load_lockfile
from bldrx.errors import MergeError
from bldrx.fs import sha256_bytes
from bldrx.merge import merge_text, unified_diff_text, wrap_with_markers
from bldrx.models import (
    ActionKind,
    ApplyPlan,
    DriftItem,
    DriftReport,
    DriftStatus,
    MergeMode,
    PlannedAction,
    TemplateMetadata,
)
from bldrx.renderer import render_rel_path, render_string
from bldrx.resolver import (
    TEMPLATE_DESCRIPTOR,
    canonical_template_name,
    resolve_license_file,
    resolve_template,
)
from bldrx.security import is_binary_bytes, iter_safe_tree, safe_resolve_under

_TEMPLATE_IGNORE = frozenset(
    {TEMPLATE_DESCRIPTOR, ".bldrx-manifest.json", "__pycache__", ".DS_Store"}
)


def build_context(
    target: Path,
    metadata_list: Sequence[TemplateMetadata],
    overrides: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Assemble deterministic template rendering context with neutral defaults."""
    project_name = target.resolve().name or "project"
    package_name = project_name.replace("-", "_").replace(" ", "_").lower()
    ctx: dict[str, str] = {
        "project_name": project_name,
        "package_name": package_name,
        "author": "Project Maintainers",
        "author_name": "Project Maintainers",
        "email": "maintainers@example.com",
        "github_org": "your-org",
        "year": str(datetime.now(UTC).year),
        "description": f"{project_name} project",
        "python_version": "3.11",
        "node_version": "24",
        "go_version": "1.24",
    }
    for meta in metadata_list:
        for var in meta.variables:
            if var.default and var.name not in ctx:
                ctx[var.name] = var.default
    if overrides:
        for key, value in overrides.items():
            ctx[str(key)] = str(value)
        if "author" in overrides and "author_name" not in overrides:
            ctx["author_name"] = ctx["author"]
    return ctx


def _plan_single_file(
    *,
    target: Path,
    rel_path: str,
    template_name: str,
    raw_bytes: bytes,
    is_jinja: bool,
    context: Mapping[str, str],
    mode: MergeMode,
    force: bool,
) -> PlannedAction:
    dest_path = safe_resolve_under(target, rel_path)
    if is_binary_bytes(raw_bytes):
        rendered_bytes = raw_bytes
        if not dest_path.is_file():
            return PlannedAction(
                rel_path=rel_path,
                template=template_name,
                kind=ActionKind.CREATE,
                merge_mode=mode,
                content=rendered_bytes,
                sha256=sha256_bytes(rendered_bytes),
            )
        existing_bytes = dest_path.read_bytes()
        if existing_bytes == rendered_bytes or mode is MergeMode.SKIP:
            return PlannedAction(
                rel_path=rel_path,
                template=template_name,
                kind=ActionKind.SKIP,
                merge_mode=mode,
                content=existing_bytes,
                sha256=sha256_bytes(existing_bytes),
                reason="unchanged" if existing_bytes == rendered_bytes else "skip mode",
            )
        if not force and mode is MergeMode.OVERWRITE:
            return PlannedAction(
                rel_path=rel_path,
                template=template_name,
                kind=ActionKind.CONFLICT,
                merge_mode=mode,
                content=rendered_bytes,
                sha256=sha256_bytes(rendered_bytes),
                reason="binary file exists (pass --force to overwrite)",
            )
        return PlannedAction(
            rel_path=rel_path,
            template=template_name,
            kind=ActionKind.UPDATE,
            merge_mode=mode,
            content=rendered_bytes,
            sha256=sha256_bytes(rendered_bytes),
        )

    source_text = raw_bytes.decode("utf-8")
    rendered_text = render_string(source_text, context) if is_jinja else source_text

    if not dest_path.is_file():
        initial_text = (
            wrap_with_markers(rendered_text, template_name, rel_path)
            if mode is MergeMode.MARKER
            else rendered_text
        )
        final_bytes = initial_text.encode("utf-8")
        return PlannedAction(
            rel_path=rel_path,
            template=template_name,
            kind=ActionKind.CREATE,
            merge_mode=mode,
            content=final_bytes,
            sha256=sha256_bytes(final_bytes),
            diff=unified_diff_text("", initial_text, rel_path),
        )

    try:
        existing_text = dest_path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MergeError(
            f"Existing file is not valid UTF-8 and cannot be text-merged: {rel_path}"
        ) from exc

    if mode is MergeMode.OVERWRITE and not force and existing_text != rendered_text:
        return PlannedAction(
            rel_path=rel_path,
            template=template_name,
            kind=ActionKind.CONFLICT,
            merge_mode=mode,
            content=rendered_text.encode("utf-8"),
            sha256=sha256_bytes(rendered_text.encode("utf-8")),
            diff=unified_diff_text(existing_text, rendered_text, rel_path),
            reason="file exists (pass --force or use a merge mode)",
        )

    merged_text = merge_text(
        existing_text,
        rendered_text,
        mode=mode,
        template_name=template_name,
        rel_path=rel_path,
    )
    if merged_text == existing_text:
        existing_bytes = existing_text.encode("utf-8")
        return PlannedAction(
            rel_path=rel_path,
            template=template_name,
            kind=ActionKind.SKIP,
            merge_mode=mode,
            content=existing_bytes,
            sha256=sha256_bytes(existing_bytes),
            reason="unchanged",
        )

    final_bytes = merged_text.encode("utf-8")
    return PlannedAction(
        rel_path=rel_path,
        template=template_name,
        kind=ActionKind.UPDATE,
        merge_mode=mode,
        content=final_bytes,
        sha256=sha256_bytes(final_bytes),
        diff=unified_diff_text(existing_text, merged_text, rel_path),
    )


def plan_apply(
    target: Path,
    templates: Sequence[str],
    *,
    variables: Mapping[str, str] | None = None,
    merge_mode: MergeMode | None = None,
    force: bool = False,
    license_id: str | None = None,
    templates_dir: Path | None = None,
) -> ApplyPlan:
    """Compute a complete deterministic ApplyPlan without mutating disk."""
    resolved_target = target.resolve()
    canonical_names = tuple(canonical_template_name(name) for name in templates)
    metadata_list = [
        resolve_template(name, templates_dir=templates_dir) for name in canonical_names
    ]
    context = build_context(resolved_target, metadata_list, overrides=variables)

    actions: list[PlannedAction] = []
    for meta in metadata_list:
        effective_mode = merge_mode if merge_mode is not None else meta.default_merge_mode
        for src_file in iter_safe_tree(meta.path, ignore_names=_TEMPLATE_IGNORE):
            rel_raw = src_file.relative_to(meta.path).as_posix()
            is_jinja = rel_raw.endswith(".j2")
            rel_out = render_rel_path(rel_raw, context)
            actions.append(
                _plan_single_file(
                    target=resolved_target,
                    rel_path=rel_out,
                    template_name=meta.name,
                    raw_bytes=src_file.read_bytes(),
                    is_jinja=is_jinja,
                    context=context,
                    mode=effective_mode,
                    force=force,
                )
            )

    if license_id is not None:
        lic_file = resolve_license_file(license_id, templates_dir=templates_dir)
        actions.append(
            _plan_single_file(
                target=resolved_target,
                rel_path="LICENSE",
                template_name=f"license:{license_id}",
                raw_bytes=lic_file.read_bytes(),
                is_jinja=lic_file.name.endswith(".j2"),
                context=context,
                mode=merge_mode if merge_mode is not None else MergeMode.OVERWRITE,
                force=force,
            )
        )

    return ApplyPlan(
        target=resolved_target,
        templates=canonical_names,
        actions=tuple(actions),
        variables=context,
    )


def check_drift(
    target: Path,
    *,
    include_diff: bool = False,
    templates_dir: Path | None = None,
) -> DriftReport:
    """Compare live files under target against .bldrx.lock.json and .bldrx.toml."""
    resolved_target = target.resolve()
    lock_entries = load_lockfile(resolved_target)
    items_by_path: dict[str, DriftItem] = {}

    for rel_path in sorted(lock_entries):
        entry = lock_entries[rel_path]
        expected_sha = entry["sha256"]
        template_name = entry["template"]
        live_path = safe_resolve_under(resolved_target, rel_path)
        if not live_path.is_file():
            items_by_path[rel_path] = DriftItem(
                rel_path=rel_path,
                template=template_name,
                status=DriftStatus.MISSING,
                expected_sha256=expected_sha,
                actual_sha256=None,
            )
            continue

        actual_bytes = live_path.read_bytes()
        actual_sha = sha256_bytes(actual_bytes)
        if actual_sha == expected_sha:
            items_by_path[rel_path] = DriftItem(
                rel_path=rel_path,
                template=template_name,
                status=DriftStatus.CLEAN,
                expected_sha256=expected_sha,
                actual_sha256=actual_sha,
            )
        else:
            diff_text = (
                f"--- locked/{rel_path} ({expected_sha[:12]})\n"
                f"+++ working/{rel_path} ({actual_sha[:12]})\n"
                if include_diff
                else ""
            )
            items_by_path[rel_path] = DriftItem(
                rel_path=rel_path,
                template=template_name,
                status=DriftStatus.MODIFIED,
                expected_sha256=expected_sha,
                actual_sha256=actual_sha,
                diff=diff_text,
            )

    cfg_path = resolved_target / CONFIG_FILENAME
    if cfg_path.is_file():
        cfg = load_config(cfg_path)
        variables = dict(cfg.variables)
        variables.setdefault("project_name", cfg.project_name)
        plan = plan_apply(
            resolved_target,
            cfg.templates,
            variables=variables,
            merge_mode=cfg.merge_mode,
            force=True,
            license_id=cfg.license_id,
            templates_dir=templates_dir,
        )
        for action in plan.actions:
            live_path = safe_resolve_under(resolved_target, action.rel_path)
            if not live_path.is_file():
                items_by_path[action.rel_path] = DriftItem(
                    rel_path=action.rel_path,
                    template=action.template,
                    status=DriftStatus.MISSING,
                    expected_sha256=action.sha256,
                    actual_sha256=None,
                )
            elif action.kind is ActionKind.UPDATE:
                actual_sha = sha256_bytes(live_path.read_bytes())
                items_by_path[action.rel_path] = DriftItem(
                    rel_path=action.rel_path,
                    template=action.template,
                    status=DriftStatus.MODIFIED,
                    expected_sha256=action.sha256,
                    actual_sha256=actual_sha,
                    diff=action.diff if include_diff else "",
                )

    ordered = tuple(items_by_path[k] for k in sorted(items_by_path))
    return DriftReport(target=resolved_target, items=ordered)
