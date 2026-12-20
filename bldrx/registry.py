"""Local template catalog with SHA-256 manifest verification."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from bldrx.errors import ManifestError, TemplateNotFoundError
from bldrx.fs import copy_tree_clean
from bldrx.manifest import create_manifest, verify_manifest
from bldrx.models import TemplateMetadata
from bldrx.resolver import parse_template_metadata
from bldrx.security import validate_identifier


def catalog_dir() -> Path:
    """Return the local catalog directory (respects BLDRX_CATALOG_DIR or BLDRX_HOME)."""
    explicit = os.environ.get("BLDRX_CATALOG_DIR")
    if explicit:
        return Path(explicit).resolve()
    home = os.environ.get("BLDRX_HOME")
    base = Path(home) if home else Path.home() / ".bldrx"
    return (base / "catalog").resolve()


def publish_template(
    source: Path,
    *,
    name: str | None = None,
    hmac_key: str | None = None,
    root: Path | None = None,
) -> Path:
    """Publish a template directory to the local catalog with a SHA-256 manifest."""
    src = source.resolve()
    if not src.is_dir():
        raise TemplateNotFoundError(f"Template directory not found: {source}")
    tpl_name = validate_identifier(name or src.name, kind="template")
    dest_root = (root if root is not None else catalog_dir()).resolve()
    dest_root.mkdir(parents=True, exist_ok=True)
    dest = dest_root / tpl_name
    copy_tree_clean(src, dest)
    create_manifest(dest, hmac_key=hmac_key, write=True)
    return dest


def search_catalog(query: str = "", *, root: Path | None = None) -> list[TemplateMetadata]:
    """Search published templates in the local catalog by name, description, or tag."""
    dest_root = (root if root is not None else catalog_dir()).resolve()
    if not dest_root.is_dir():
        return []
    needle = query.lower().strip()
    results: list[TemplateMetadata] = []
    for entry in sorted(dest_root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        meta = parse_template_metadata(entry, source="catalog")
        haystack = " ".join([meta.name, meta.description, meta.category, *meta.tags]).lower()
        if not needle or needle in haystack:
            results.append(meta)
    return results


def catalog_info(name: str, *, root: Path | None = None, verify: bool = True) -> TemplateMetadata:
    """Return metadata for a catalog template, optionally verifying its manifest."""
    tpl_name = validate_identifier(name, kind="template")
    dest_root = (root if root is not None else catalog_dir()).resolve()
    target = dest_root / tpl_name
    if not target.is_dir():
        raise TemplateNotFoundError(f"Catalog template not found: {tpl_name}")
    if verify:
        res = verify_manifest(target)
        if not res.ok:
            raise ManifestError(f"Catalog integrity check failed for {tpl_name}: {res.reason}")
    return parse_template_metadata(target, source="catalog")


def remove_from_catalog(name: str, *, root: Path | None = None) -> Path:
    """Remove a template from the local catalog."""
    tpl_name = validate_identifier(name, kind="template")
    dest_root = (root if root is not None else catalog_dir()).resolve()
    target = dest_root / tpl_name
    if not target.is_dir():
        raise TemplateNotFoundError(f"Catalog template not found: {tpl_name}")
    shutil.rmtree(target)
    return target
