"""Template and license resolution with override > user > built-in precedence."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

from bldrx.errors import ConfigError, TemplateNotFoundError
from bldrx.models import MergeMode, TemplateMetadata, TemplateVarSpec
from bldrx.security import validate_identifier

TEMPLATE_DESCRIPTOR = "template.toml"
TEMPLATE_ALIASES: dict[str, str] = {
    "react-app": "react-vite",
    "ci": "ci-python",
}


def builtin_templates_dir() -> Path:
    """Return the path to built-in package templates."""
    return Path(__file__).resolve().parent / "templates"


def user_templates_dir() -> Path:
    """Return the user templates directory (respects BLDRX_HOME)."""
    home = os.environ.get("BLDRX_HOME")
    base = Path(home) if home else Path.home() / ".bldrx"
    return base / "templates"


def canonical_template_name(name: str) -> str:
    """Resolve compatibility aliases to canonical v1.0.0 template names."""
    validate_identifier(name, kind="template")
    return TEMPLATE_ALIASES.get(name, name)


def _search_roots(templates_dir: Path | None) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    if templates_dir is not None:
        roots.append(("override", templates_dir.resolve()))
    roots.append(("user", user_templates_dir().resolve()))
    roots.append(("builtin", builtin_templates_dir()))
    return roots


def parse_template_metadata(template_dir: Path, *, source: str) -> TemplateMetadata:
    """Parse template.toml metadata if present, or synthesize defaults."""
    descriptor = template_dir / TEMPLATE_DESCRIPTOR
    name = template_dir.name
    if not descriptor.is_file():
        return TemplateMetadata(
            name=name,
            version="1.0.0",
            description="Custom template",
            category="custom",
            source=source,
            path=template_dir,
        )

    try:
        raw = tomllib.loads(descriptor.read_bytes().decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Invalid template.toml in {template_dir}: {exc}") from exc

    t_sec = raw.get("template", {})
    o_sec = raw.get("options", {})
    v_sec = raw.get("vars", {})
    if not isinstance(t_sec, dict) or not isinstance(o_sec, dict) or not isinstance(v_sec, dict):
        raise ConfigError(
            f"Sections [template], [options], and [vars] must be tables in {descriptor}."
        )

    mode_raw = o_sec.get("default_merge_mode", MergeMode.OVERWRITE.value)
    if not isinstance(mode_raw, str):
        raise ConfigError(f"Invalid default_merge_mode in {descriptor}: {mode_raw!r}")
    try:
        default_mode = MergeMode(mode_raw)
    except ValueError as exc:
        raise ConfigError(f"Invalid default_merge_mode in {descriptor}: {mode_raw!r}") from exc

    tags_raw = t_sec.get("tags", [])
    if not isinstance(tags_raw, list) or not all(isinstance(tag, str) for tag in tags_raw):
        raise ConfigError(f"[template].tags must be a list of strings in {descriptor}.")
    tags = tuple(tags_raw)

    variables: list[TemplateVarSpec] = []
    for var_name in sorted(v_sec):
        spec = v_sec[var_name]
        if not isinstance(spec, dict):
            raise ConfigError(f"[vars.{var_name}] must be a table in {descriptor}.")
        variables.append(
            TemplateVarSpec(
                name=str(var_name),
                description=str(spec.get("description", "")),
                default=str(spec.get("default", "")),
                required=bool(spec.get("required", False)),
            )
        )

    return TemplateMetadata(
        name=str(t_sec.get("name", name)),
        version=str(t_sec.get("version", "1.0.0")),
        description=str(t_sec.get("description", "")),
        category=str(t_sec.get("category", "general")),
        source=source,
        path=template_dir,
        tags=tags,
        default_merge_mode=default_mode,
        variables=tuple(variables),
    )


def resolve_template(name: str, *, templates_dir: Path | None = None) -> TemplateMetadata:
    """Resolve a template by name using override > user > built-in precedence."""
    canonical = canonical_template_name(name)
    for source, root in _search_roots(templates_dir):
        candidate = root / canonical
        if candidate.is_dir():
            return parse_template_metadata(candidate, source=source)
    raise TemplateNotFoundError(
        f"Template not found: {name}",
        hint="Run 'bldrx list' to see available templates.",
    )


def list_templates(*, templates_dir: Path | None = None) -> list[TemplateMetadata]:
    """List all unique templates across override, user, and built-in directories."""
    seen: dict[str, TemplateMetadata] = {}
    for source, root in _search_roots(templates_dir):
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name.startswith(".") or entry.name == "licenses":
                continue
            if entry.name not in seen:
                seen[entry.name] = parse_template_metadata(entry, source=source)
    return [seen[key] for key in sorted(seen)]


def list_licenses(*, templates_dir: Path | None = None) -> list[str]:
    """List all available SPDX license identifiers."""
    found: set[str] = set()
    for _, root in _search_roots(templates_dir):
        lic_dir = root / "licenses"
        if not lic_dir.is_dir():
            continue
        for entry in lic_dir.iterdir():
            if entry.is_dir() and not entry.name.startswith("."):
                found.add(entry.name)
    return sorted(found)


def resolve_license_file(license_id: str, *, templates_dir: Path | None = None) -> Path:
    """Resolve the LICENSE template file for an SPDX license identifier."""
    validate_identifier(license_id, kind="license")
    for _, root in _search_roots(templates_dir):
        lic_dir = root / "licenses" / license_id
        for filename in ("LICENSE.j2", "LICENSE"):
            candidate = lic_dir / filename
            if candidate.is_file():
                return candidate
    raise TemplateNotFoundError(
        f"License not found: {license_id}",
        hint="Run 'bldrx list --licenses' to see supported SPDX identifiers.",
    )
