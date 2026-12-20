"""Click command tree for bldrx v1.0.0 with POSIX exit codes and JSON output."""

from __future__ import annotations

import importlib.metadata
import platform
import sys
from pathlib import Path
from typing import ClassVar

import click

from bldrx import __version__ as BLDRX_VERSION
from bldrx.cli.ui import OutputConfig, emit_json, emit_line, handle_error, parse_var_pairs
from bldrx.config import CONFIG_FILENAME, load_config
from bldrx.engine import (
    apply_templates,
    check_project,
    get_backups,
    get_template_files,
    init_project,
    install_user_template,
    remove_template_files,
    restore_project_backup,
    sync_project,
    uninstall_user_template,
    validate_template_dir,
)
from bldrx.errors import BldrxError, ConfigError, ExitCode, ValidationError
from bldrx.manifest import create_manifest, verify_manifest
from bldrx.models import DriftStatus, MergeMode
from bldrx.planner import plan_apply
from bldrx.plugins import install_plugin, list_plugins, plugins_enabled, remove_plugin
from bldrx.registry import catalog_info, publish_template, remove_from_catalog, search_catalog
from bldrx.resolver import (
    builtin_templates_dir,
    list_licenses,
    list_templates,
    resolve_template,
    user_templates_dir,
)
from bldrx.telemetry import is_enabled as telemetry_is_enabled
from bldrx.telemetry import set_enabled as telemetry_set_enabled

_DEVELOPER_METADATA: dict[str, str] = {
    "package": "bldrx",
    "version": BLDRX_VERSION,
    "author": "VoxDroid",
    "repository": "https://github.com/VoxDroid/bldrx",
    "homepage": "https://voxdroid.github.io/bldrx/",
    "license": "MIT",
}


class AliasGroup(click.Group):
    """Click Group supporting clean command aliases."""

    _ALIASES: ClassVar[dict[str, str]] = {
        "add": "inject",
        "status": "check",
        "diff": "preview",
        "ls": "list",
        "list-templates": "list",
        "add-templates": "inject",
        "preview-template": "preview",
    }

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        resolved = self._ALIASES.get(cmd_name, cmd_name)
        return super().get_command(ctx, resolved)


def _get_cfg(ctx: click.Context) -> OutputConfig:
    obj = ctx.obj
    return obj if isinstance(obj, OutputConfig) else OutputConfig()


def _parse_templates_csv(raw: str) -> list[str]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    if not items:
        raise BldrxError("No template names were provided.", hint="Pass --templates name1,name2.")
    return items


@click.group(
    cls=AliasGroup,
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)
@click.option("--version", "show_version", is_flag=True, help="Show bldrx version and exit.")
@click.option("--json", "json_mode", is_flag=True, help="Emit machine-readable JSON output.")
@click.option("--plain", is_flag=True, help="Disable styling and color output.")
@click.option(
    "--color",
    "color_mode",
    type=click.Choice(["auto", "always", "never"]),
    default="auto",
    help="Color output preference.",
)
@click.option("-q", "--quiet", is_flag=True, help="Suppress non-error output.")
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose output.")
@click.option("--developer-metadata", is_flag=True, help="Display package metadata and exit.")
@click.option("--whoami", is_flag=True, hidden=True, help="Hidden alias for --developer-metadata.")
@click.pass_context
def cli(
    ctx: click.Context,
    show_version: bool,
    json_mode: bool,
    plain: bool,
    color_mode: str,
    quiet: bool,
    verbose: bool,
    developer_metadata: bool,
    whoami: bool,
) -> None:
    """bldrx: Deterministic CLI scaffolder for reusable repository infrastructure."""
    cfg = OutputConfig(
        json_mode=json_mode,
        plain=plain,
        color_mode=color_mode,
        quiet=quiet,
        verbose=verbose,
    )
    ctx.obj = cfg

    if show_version:
        if cfg.json_mode:
            emit_json(
                command="version",
                ok=True,
                exit_code=ExitCode.OK,
                summary=f"bldrx {BLDRX_VERSION}",
                data={"version": BLDRX_VERSION},
            )
        else:
            emit_line(f"bldrx {BLDRX_VERSION}", cfg=cfg)
        ctx.exit(int(ExitCode.OK))

    if developer_metadata or whoami:
        if cfg.json_mode:
            emit_json(
                command="developer-metadata",
                ok=True,
                exit_code=ExitCode.OK,
                summary="Package metadata",
                data=_DEVELOPER_METADATA,
            )
        else:
            for key, val in _DEVELOPER_METADATA.items():
                emit_line(f"{key}: {val}", cfg=cfg)
        ctx.exit(int(ExitCode.OK))

    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@cli.command("init")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option("--name", "project_name", default=None, help="Project name for .bldrx.toml.")
@click.option("--templates", "templates_csv", default="", help="Comma-separated default templates.")
@click.option("--license", "license_id", default=None, help="SPDX license identifier.")
@click.option(
    "--merge-mode",
    type=click.Choice([m.value for m in MergeMode]),
    default=MergeMode.OVERWRITE.value,
    help="Default merge mode.",
)
@click.option("--var", "var_pairs", multiple=True, help="Template variable override (KEY=VALUE).")
@click.pass_context
def cmd_init(
    ctx: click.Context,
    target: Path,
    project_name: str | None,
    templates_csv: str,
    license_id: str | None,
    merge_mode: str,
    var_pairs: tuple[str, ...],
) -> None:
    """Initialize a repository with .bldrx.toml."""
    cfg = _get_cfg(ctx)
    try:
        tpls = [t.strip() for t in templates_csv.split(",") if t.strip()]
        variables = parse_var_pairs(var_pairs)
        out = init_project(
            target,
            project_name=project_name,
            templates=tpls,
            license_id=license_id,
            merge_mode=MergeMode(merge_mode),
            variables=variables,
        )
    except BldrxError as exc:
        handle_error(exc, command="init", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="init",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Initialized {out.name}",
            data={"config_path": str(out), "templates": tpls},
        )
    else:
        emit_line(f"Initialized {out}", cfg=cfg, fg="green")


@cli.command("new")
@click.argument("name")
@click.option(
    "--templates", "templates_csv", required=True, help="Comma-separated templates to scaffold."
)
@click.option(
    "--dest", type=click.Path(path_type=Path), default=Path("."), help="Parent directory."
)
@click.option("--license", "license_id", default=None, help="SPDX license identifier.")
@click.option("--var", "var_pairs", multiple=True, help="Template variable override (KEY=VALUE).")
@click.option("--dry-run", is_flag=True, help="Preview without writing files.")
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_new(
    ctx: click.Context,
    name: str,
    templates_csv: str,
    dest: Path,
    license_id: str | None,
    var_pairs: tuple[str, ...],
    dry_run: bool,
    templates_dir: Path | None,
) -> None:
    """Create a new project directory, initialize .bldrx.toml, and apply templates."""
    cfg = _get_cfg(ctx)
    try:
        tpls = _parse_templates_csv(templates_csv)
        variables = parse_var_pairs(var_pairs)
        variables.setdefault("project_name", name)
        target = dest / name
        if not dry_run:
            init_project(
                target,
                project_name=name,
                templates=tpls,
                license_id=license_id,
                variables=variables,
            )
        result = apply_templates(
            target,
            tpls,
            variables=variables,
            force=True,
            dry_run=dry_run,
            license_id=license_id,
            templates_dir=templates_dir,
        )
    except BldrxError as exc:
        handle_error(exc, command="new", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="new",
            ok=True,
            exit_code=ExitCode.OK,
            dry_run=dry_run,
            summary=f"Scaffolded {name} ({len(result.actions)} files)",
            data=result.to_dict(),
        )
    else:
        prefix = "[dry-run] " if dry_run else ""
        emit_line(f"{prefix}Scaffolded {target} ({len(result.actions)} files)", cfg=cfg, fg="green")


@cli.command("inject")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option("--templates", "templates_csv", required=True, help="Comma-separated template names.")
@click.option("--license", "license_id", default=None, help="Optional SPDX license identifier.")
@click.option(
    "--merge-mode",
    type=click.Choice([m.value for m in MergeMode]),
    default=None,
    help="Override merge strategy.",
)
@click.option("--var", "var_pairs", multiple=True, help="Template variable override (KEY=VALUE).")
@click.option("--force", is_flag=True, help="Allow overwriting existing files.")
@click.option("--dry-run", is_flag=True, help="Plan without modifying files.")
@click.option("--no-backup", is_flag=True, help="Skip backup snapshot before overwriting.")
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_inject(
    ctx: click.Context,
    target: Path,
    templates_csv: str,
    license_id: str | None,
    merge_mode: str | None,
    var_pairs: tuple[str, ...],
    force: bool,
    dry_run: bool,
    no_backup: bool,
    templates_dir: Path | None,
) -> None:
    """Inject one or more templates into an existing project."""
    cfg = _get_cfg(ctx)
    try:
        tpls = _parse_templates_csv(templates_csv)
        variables = parse_var_pairs(var_pairs)
        mode = MergeMode(merge_mode) if merge_mode is not None else None
        result = apply_templates(
            target,
            tpls,
            variables=variables,
            merge_mode=mode,
            force=force,
            dry_run=dry_run,
            create_backup=not no_backup,
            license_id=license_id,
            templates_dir=templates_dir,
        )
    except BldrxError as exc:
        handle_error(exc, command="inject", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="inject",
            ok=True,
            exit_code=ExitCode.OK,
            dry_run=dry_run,
            summary=f"Applied {len(result.templates)} template(s) ({len(result.actions)} actions)",
            data=result.to_dict(),
        )
    else:
        for action in result.actions:
            tag = action.kind.value.upper()
            emit_line(f"  {tag:<8} {action.rel_path} ({action.template})", cfg=cfg)
        if result.backup_id:
            emit_line(f"Backup created: {result.backup_id}", cfg=cfg, fg="cyan")


@cli.command("preview")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option("--templates", "templates_csv", required=True, help="Comma-separated template names.")
@click.option("--license", "license_id", default=None, help="Optional SPDX license identifier.")
@click.option(
    "--merge-mode",
    type=click.Choice([m.value for m in MergeMode]),
    default=None,
    help="Merge strategy to simulate.",
)
@click.option("--var", "var_pairs", multiple=True, help="Template variable override (KEY=VALUE).")
@click.option("--force", is_flag=True, help="Simulate overwrite mode.")
@click.option("--diff", "show_diff", is_flag=True, help="Show unified diffs for planned changes.")
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_preview(
    ctx: click.Context,
    target: Path,
    templates_csv: str,
    license_id: str | None,
    merge_mode: str | None,
    var_pairs: tuple[str, ...],
    force: bool,
    show_diff: bool,
    templates_dir: Path | None,
) -> None:
    """Preview planned file operations and unified diffs without writing."""
    cfg = _get_cfg(ctx)
    try:
        tpls = _parse_templates_csv(templates_csv)
        variables = parse_var_pairs(var_pairs)
        mode = MergeMode(merge_mode) if merge_mode is not None else None
        plan = plan_apply(
            target,
            tpls,
            variables=variables,
            merge_mode=mode,
            force=force,
            license_id=license_id,
            templates_dir=templates_dir,
        )
    except BldrxError as exc:
        handle_error(exc, command="preview", cfg=cfg)

    exit_code = ExitCode.DRIFT if plan.has_conflicts else ExitCode.OK
    if cfg.json_mode:
        emit_json(
            command="preview",
            ok=not plan.has_conflicts,
            exit_code=exit_code,
            dry_run=True,
            summary=f"Planned {len(plan.actions)} action(s)",
            data={
                "target": str(plan.target),
                "counts": plan.counts(),
                "actions": [a.to_dict() for a in plan.actions],
            },
        )
    else:
        for action in plan.actions:
            emit_line(f"{action.kind.value.upper():<8} {action.rel_path}", cfg=cfg)
            if show_diff and action.diff:
                emit_line(action.diff.rstrip("\n"), cfg=cfg)
    if plan.has_conflicts:
        ctx.exit(int(ExitCode.DRIFT))


@cli.command("check")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option(
    "--diff", "show_diff", is_flag=True, help="Include digest diff headers for drifted files."
)
@click.pass_context
def cmd_check(ctx: click.Context, target: Path, show_diff: bool) -> None:
    """Check managed files for drift against .bldrx.lock.json (exit 2 on drift)."""
    cfg = _get_cfg(ctx)
    try:
        report = check_project(target, include_diff=show_diff)
    except BldrxError as exc:
        handle_error(exc, command="check", cfg=cfg)

    exit_code = ExitCode.DRIFT if report.has_drift else ExitCode.OK
    summary = (
        "Drift detected" if report.has_drift else f"Clean ({len(report.items)} tracked file(s))"
    )
    if cfg.json_mode:
        emit_json(
            command="check",
            ok=not report.has_drift,
            exit_code=exit_code,
            summary=summary,
            data=report.to_dict(),
        )
    else:
        for item in report.items:
            color = "green" if item.status is DriftStatus.CLEAN else "yellow"
            emit_line(
                f"{item.status.value.upper():<8} {item.rel_path} ({item.template})",
                cfg=cfg,
                fg=color,
            )
            if show_diff and item.diff:
                emit_line(item.diff.rstrip("\n"), cfg=cfg)
        emit_line(summary, cfg=cfg, fg="green" if not report.has_drift else "red")

    if report.has_drift:
        ctx.exit(int(ExitCode.DRIFT))


@cli.command("sync")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option(
    "--config",
    "config_path",
    type=click.Path(path_type=Path),
    default=None,
    help="Explicit .bldrx.toml path.",
)
@click.option("--force", is_flag=True, help="Overwrite locally modified managed files.")
@click.option("--dry-run", is_flag=True, help="Preview sync without modifying files.")
@click.option("--no-backup", is_flag=True, help="Skip backup snapshot.")
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_sync(
    ctx: click.Context,
    target: Path,
    config_path: Path | None,
    force: bool,
    dry_run: bool,
    no_backup: bool,
    templates_dir: Path | None,
) -> None:
    """Re-apply all templates declared in .bldrx.toml."""
    cfg = _get_cfg(ctx)
    try:
        result = sync_project(
            target,
            config_path=config_path,
            force=force,
            dry_run=dry_run,
            create_backup=not no_backup,
            templates_dir=templates_dir,
        )
    except BldrxError as exc:
        handle_error(exc, command="sync", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="sync",
            ok=True,
            exit_code=ExitCode.OK,
            dry_run=dry_run,
            summary=f"Synced {len(result.templates)} template(s)",
            data=result.to_dict(),
        )
    else:
        emit_line(
            f"Synced {len(result.templates)} template(s) ({len(result.actions)} files)",
            cfg=cfg,
            fg="green",
        )


@cli.command("list")
@click.option(
    "--licenses",
    "show_licenses",
    is_flag=True,
    help="List supported SPDX licenses instead of templates.",
)
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_list(ctx: click.Context, show_licenses: bool, templates_dir: Path | None) -> None:
    """List available templates or SPDX licenses."""
    cfg = _get_cfg(ctx)
    if show_licenses:
        licenses = list_licenses(templates_dir=templates_dir)
        if cfg.json_mode:
            emit_json(
                command="list",
                ok=True,
                exit_code=ExitCode.OK,
                summary=f"{len(licenses)} license(s)",
                data={"licenses": licenses},
            )
        else:
            for lic in licenses:
                emit_line(lic, cfg=cfg)
        return

    templates = list_templates(templates_dir=templates_dir)
    if cfg.json_mode:
        emit_json(
            command="list",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{len(templates)} template(s)",
            data={"templates": [t.to_dict() for t in templates]},
        )
    else:
        for tpl in templates:
            emit_line(f"{tpl.name:<18} [{tpl.category:<10}] {tpl.description}", cfg=cfg)


@cli.command("validate")
@click.argument("path", type=click.Path(path_type=Path), default=Path("."))
@click.option(
    "--template", "as_template", is_flag=True, help="Validate path as a template directory."
)
@click.pass_context
def cmd_validate(ctx: click.Context, path: Path, as_template: bool) -> None:
    """Validate a .bldrx.toml configuration or a template directory."""
    cfg = _get_cfg(ctx)
    try:
        if as_template:
            validate_template_dir(path)
            summary = f"Template valid: {path}"
        else:
            cfg_file = path / CONFIG_FILENAME if path.is_dir() else path
            try:
                load_config(cfg_file)
            except ConfigError as exc:
                raise ValidationError(exc.message, hint=exc.hint) from exc
            summary = f"Configuration valid: {cfg_file}"
    except BldrxError as exc:
        handle_error(exc, command="validate", cfg=cfg)

    if cfg.json_mode:
        emit_json(command="validate", ok=True, exit_code=ExitCode.OK, summary=summary)
    else:
        emit_line(summary, cfg=cfg, fg="green")


@cli.group("manifest")
def grp_manifest() -> None:
    """Create and verify SHA-256 / HMAC-SHA256 integrity manifests."""


@grp_manifest.command("create")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option(
    "--hmac-key", default=None, envvar="BLDRX_HMAC_KEY", help="Optional HMAC-SHA256 signing key."
)
@click.pass_context
def cmd_manifest_create(ctx: click.Context, target: Path, hmac_key: str | None) -> None:
    """Create a .bldrx-manifest.json file for target."""
    cfg = _get_cfg(ctx)
    try:
        manifest = create_manifest(target, hmac_key=hmac_key, write=True)
    except BldrxError as exc:
        handle_error(exc, command="manifest create", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="manifest create",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Created manifest with {len(manifest.entries)} file(s)",
            data=manifest.to_dict(),
        )
    else:
        emit_line(f"Created manifest ({len(manifest.entries)} files)", cfg=cfg, fg="green")


@grp_manifest.command("verify")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option(
    "--hmac-key",
    default=None,
    envvar="BLDRX_HMAC_KEY",
    help="Optional HMAC-SHA256 verification key.",
)
@click.option(
    "--require-signature", is_flag=True, help="Fail if manifest has no valid HMAC signature."
)
@click.pass_context
def cmd_manifest_verify(
    ctx: click.Context,
    target: Path,
    hmac_key: str | None,
    require_signature: bool,
) -> None:
    """Verify target directory integrity against .bldrx-manifest.json."""
    cfg = _get_cfg(ctx)
    try:
        res = verify_manifest(target, hmac_key=hmac_key, require_signature=require_signature)
    except BldrxError as exc:
        handle_error(exc, command="manifest verify", cfg=cfg)

    exit_code = ExitCode.OK if res.ok else ExitCode.DRIFT
    summary = f"Manifest verified ({res.checked} files)" if res.ok else res.reason
    if cfg.json_mode:
        emit_json(
            command="manifest verify",
            ok=res.ok,
            exit_code=exit_code,
            summary=summary,
            data=res.to_dict(),
        )
    else:
        emit_line(summary, cfg=cfg, fg="green" if res.ok else "red")
    if not res.ok:
        ctx.exit(int(ExitCode.DRIFT))


@cli.group("template")
def grp_template() -> None:
    """Inspect, install, uninstall, and remove templates."""


@grp_template.command("info")
@click.argument("name")
@click.option(
    "--templates-dir",
    type=click.Path(path_type=Path),
    default=None,
    help="Override templates directory.",
)
@click.pass_context
def cmd_template_info(ctx: click.Context, name: str, templates_dir: Path | None) -> None:
    """Display metadata and file list for a template."""
    cfg = _get_cfg(ctx)
    try:
        meta = resolve_template(name, templates_dir=templates_dir)
        files = get_template_files(name, templates_dir=templates_dir)
    except BldrxError as exc:
        handle_error(exc, command="template info", cfg=cfg)

    payload = meta.to_dict()
    payload["files"] = files
    if cfg.json_mode:
        emit_json(
            command="template info",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{meta.name} v{meta.version}",
            data=payload,
        )
    else:
        emit_line(f"{meta.name} v{meta.version} ({meta.source})", cfg=cfg, fg="cyan")
        emit_line(f"  {meta.description}", cfg=cfg)
        for rel in files:
            emit_line(f"  - {rel}", cfg=cfg)


@grp_template.command("install")
@click.argument("source", type=click.Path(path_type=Path))
@click.option("--name", default=None, help="Override installed template name.")
@click.pass_context
def cmd_template_install(ctx: click.Context, source: Path, name: str | None) -> None:
    """Install a local directory or archive as a user template."""
    cfg = _get_cfg(ctx)
    try:
        dest = install_user_template(source, name=name)
    except BldrxError as exc:
        handle_error(exc, command="template install", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="template install",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Installed template {dest.name}",
            data={"name": dest.name, "path": str(dest)},
        )
    else:
        emit_line(f"Installed template '{dest.name}' to {dest}", cfg=cfg, fg="green")


@grp_template.command("uninstall")
@click.argument("name")
@click.pass_context
def cmd_template_uninstall(ctx: click.Context, name: str) -> None:
    """Uninstall a user-installed template."""
    cfg = _get_cfg(ctx)
    try:
        removed = uninstall_user_template(name)
    except BldrxError as exc:
        handle_error(exc, command="template uninstall", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="template uninstall",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Uninstalled template {name}",
            data={"name": name, "path": str(removed)},
        )
    else:
        emit_line(f"Uninstalled template '{name}'", cfg=cfg, fg="green")


@grp_template.command("remove")
@click.argument("name")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.option("--dry-run", is_flag=True, help="List files that would be removed.")
@click.pass_context
def cmd_template_remove(ctx: click.Context, name: str, target: Path, dry_run: bool) -> None:
    """Remove files tracked under a template from a project."""
    cfg = _get_cfg(ctx)
    try:
        removed = remove_template_files(target, name, dry_run=dry_run)
    except BldrxError as exc:
        handle_error(exc, command="template remove", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="template remove",
            ok=True,
            exit_code=ExitCode.OK,
            dry_run=dry_run,
            summary=f"Removed {len(removed)} file(s) for {name}",
            data={"template": name, "files": removed},
        )
    else:
        for rel in removed:
            emit_line(f"  REMOVE   {rel}", cfg=cfg)


@cli.group("backups")
def grp_backups() -> None:
    """List and restore transaction backup snapshots."""


@grp_backups.command("list")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.pass_context
def cmd_backups_list(ctx: click.Context, target: Path) -> None:
    """List backup snapshots stored under target/.bldrx/backups."""
    cfg = _get_cfg(ctx)
    backups = get_backups(target)
    if cfg.json_mode:
        emit_json(
            command="backups list",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{len(backups)} backup(s)",
            data={"backups": [b.to_dict() for b in backups]},
        )
    else:
        for b in backups:
            emit_line(f"{b.backup_id}  ({b.file_count} files)  {b.created_at}", cfg=cfg)


@grp_backups.command("restore")
@click.argument("backup_id")
@click.argument("target", type=click.Path(path_type=Path), default=Path("."))
@click.pass_context
def cmd_backups_restore(ctx: click.Context, backup_id: str, target: Path) -> None:
    """Restore files from a backup snapshot."""
    cfg = _get_cfg(ctx)
    try:
        restored = restore_project_backup(target, backup_id)
    except BldrxError as exc:
        handle_error(exc, command="backups restore", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="backups restore",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Restored {len(restored)} file(s)",
            data={"backup_id": backup_id, "files": restored},
        )
    else:
        emit_line(f"Restored {len(restored)} file(s) from {backup_id}", cfg=cfg, fg="green")


@cli.group("catalog")
def grp_catalog() -> None:
    """Manage the local verified template catalog."""


@grp_catalog.command("publish")
@click.argument("source", type=click.Path(path_type=Path))
@click.option("--name", default=None, help="Catalog entry name.")
@click.option(
    "--hmac-key", default=None, envvar="BLDRX_HMAC_KEY", help="Optional HMAC-SHA256 signing key."
)
@click.pass_context
def cmd_catalog_publish(
    ctx: click.Context, source: Path, name: str | None, hmac_key: str | None
) -> None:
    """Publish a template directory to the local catalog."""
    cfg = _get_cfg(ctx)
    try:
        dest = publish_template(source, name=name, hmac_key=hmac_key)
    except BldrxError as exc:
        handle_error(exc, command="catalog publish", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="catalog publish",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Published {dest.name}",
            data={"name": dest.name, "path": str(dest)},
        )
    else:
        emit_line(f"Published '{dest.name}' to catalog", cfg=cfg, fg="green")


@grp_catalog.command("search")
@click.argument("query", default="")
@click.pass_context
def cmd_catalog_search(ctx: click.Context, query: str) -> None:
    """Search templates in the local catalog."""
    cfg = _get_cfg(ctx)
    items = search_catalog(query)
    if cfg.json_mode:
        emit_json(
            command="catalog search",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{len(items)} match(es)",
            data={"results": [item.to_dict() for item in items]},
        )
    else:
        for item in items:
            emit_line(f"{item.name:<18} {item.description}", cfg=cfg)


@grp_catalog.command("info")
@click.argument("name")
@click.pass_context
def cmd_catalog_info(ctx: click.Context, name: str) -> None:
    """Show metadata and verify integrity of a catalog entry."""
    cfg = _get_cfg(ctx)
    try:
        meta = catalog_info(name)
    except BldrxError as exc:
        handle_error(exc, command="catalog info", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="catalog info",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{meta.name} v{meta.version}",
            data=meta.to_dict(),
        )
    else:
        emit_line(f"{meta.name} v{meta.version}: {meta.description}", cfg=cfg)


@grp_catalog.command("remove")
@click.argument("name")
@click.pass_context
def cmd_catalog_remove(ctx: click.Context, name: str) -> None:
    """Remove a template from the local catalog."""
    cfg = _get_cfg(ctx)
    try:
        removed = remove_from_catalog(name)
    except BldrxError as exc:
        handle_error(exc, command="catalog remove", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="catalog remove",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Removed {name} from catalog",
            data={"name": name, "path": str(removed)},
        )
    else:
        emit_line(f"Removed '{name}' from catalog", cfg=cfg, fg="green")


@cli.group("plugin")
def grp_plugin() -> None:
    """Manage opt-in bldrx plugins."""


@grp_plugin.command("list")
@click.pass_context
def cmd_plugin_list(ctx: click.Context) -> None:
    """List installed plugins and their SHA-256 digests."""
    cfg = _get_cfg(ctx)
    items = list_plugins()
    if cfg.json_mode:
        emit_json(
            command="plugin list",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"{len(items)} plugin(s)",
            data={"enabled": plugins_enabled(), "plugins": items},
        )
    else:
        for item in items:
            emit_line(f"{item['name']:<18} {item['sha256']}", cfg=cfg)


@grp_plugin.command("install")
@click.argument("source", type=click.Path(path_type=Path))
@click.option("--name", default=None, help="Override plugin name.")
@click.pass_context
def cmd_plugin_install(ctx: click.Context, source: Path, name: str | None) -> None:
    """Install a Python plugin file."""
    cfg = _get_cfg(ctx)
    try:
        info = install_plugin(source, name=name)
    except BldrxError as exc:
        handle_error(exc, command="plugin install", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="plugin install",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Installed plugin {info['name']}",
            data=info,
        )
    else:
        emit_line(
            f"Installed plugin '{info['name']}' (sha256: {info['sha256']})", cfg=cfg, fg="green"
        )


@grp_plugin.command("remove")
@click.argument("name")
@click.pass_context
def cmd_plugin_remove(ctx: click.Context, name: str) -> None:
    """Remove an installed plugin."""
    cfg = _get_cfg(ctx)
    try:
        removed = remove_plugin(name)
    except BldrxError as exc:
        handle_error(exc, command="plugin remove", cfg=cfg)

    if cfg.json_mode:
        emit_json(
            command="plugin remove",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Removed plugin {name}",
            data={"name": name, "path": str(removed)},
        )
    else:
        emit_line(f"Removed plugin '{name}'", cfg=cfg, fg="green")


@cli.group("telemetry")
def grp_telemetry() -> None:
    """Configure strictly opt-in local telemetry."""


@grp_telemetry.command("status")
@click.pass_context
def cmd_telemetry_status(ctx: click.Context) -> None:
    """Show current opt-in telemetry status."""
    cfg = _get_cfg(ctx)
    enabled = telemetry_is_enabled()
    state = "enabled" if enabled else "disabled"
    if cfg.json_mode:
        emit_json(
            command="telemetry status",
            ok=True,
            exit_code=ExitCode.OK,
            summary=f"Telemetry is {state}",
            data={"enabled": enabled},
        )
    else:
        emit_line(f"Telemetry is {state}", cfg=cfg)


@grp_telemetry.command("enable")
@click.pass_context
def cmd_telemetry_enable(ctx: click.Context) -> None:
    """Enable local JSONL telemetry."""
    cfg = _get_cfg(ctx)
    telemetry_set_enabled(True)
    if cfg.json_mode:
        emit_json(
            command="telemetry enable",
            ok=True,
            exit_code=ExitCode.OK,
            summary="Telemetry enabled",
            data={"enabled": True},
        )
    else:
        emit_line("Telemetry enabled", cfg=cfg, fg="green")


@grp_telemetry.command("disable")
@click.pass_context
def cmd_telemetry_disable(ctx: click.Context) -> None:
    """Disable local JSONL telemetry."""
    cfg = _get_cfg(ctx)
    telemetry_set_enabled(False)
    if cfg.json_mode:
        emit_json(
            command="telemetry disable",
            ok=True,
            exit_code=ExitCode.OK,
            summary="Telemetry disabled",
            data={"enabled": False},
        )
    else:
        emit_line("Telemetry disabled", cfg=cfg, fg="green")


@cli.command("doctor")
@click.pass_context
def cmd_doctor(ctx: click.Context) -> None:
    """Inspect environment diagnostics and template resolution paths."""
    cfg = _get_cfg(ctx)
    tpl_count = len(list_templates())
    lic_count = len(list_licenses())
    healthy = tpl_count > 0 and lic_count > 0 and builtin_templates_dir().is_dir()
    exit_code = ExitCode.OK if healthy else ExitCode.DRIFT
    summary = "Environment healthy" if healthy else "Environment check failed"
    info = {
        "bldrx_version": BLDRX_VERSION,
        "python_version": platform.python_version(),
        "platform": sys.platform,
        "click_version": importlib.metadata.version("click"),
        "jinja2_version": importlib.metadata.version("Jinja2"),
        "builtin_templates_dir": str(builtin_templates_dir()),
        "user_templates_dir": str(user_templates_dir()),
        "builtin_template_count": tpl_count,
        "license_count": lic_count,
        "plugins_enabled": plugins_enabled(),
        "telemetry_enabled": telemetry_is_enabled(),
        "healthy": healthy,
    }
    if cfg.json_mode:
        emit_json(
            command="doctor",
            ok=healthy,
            exit_code=exit_code,
            summary=summary,
            data=info,
        )
    else:
        for key, val in info.items():
            emit_line(f"{key}: {val}", cfg=cfg)
    if not healthy:
        ctx.exit(int(ExitCode.DRIFT))


def main() -> None:
    """Console script entrypoint."""
    cli(prog_name="bldrx")
