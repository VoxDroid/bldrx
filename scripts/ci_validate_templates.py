"""Validate all bundled bldrx templates, metadata, variable declarations, and hygiene."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from bldrx.engine import apply_templates, validate_template_dir
from bldrx.renderer import create_environment
from bldrx.resolver import list_licenses, list_templates
from jinja2 import meta as jinja_meta

FORBIDDEN_DIRS = {".ruff_cache", "__pycache__", ".pytest_cache", ".mypy_cache", "node_modules"}


def main() -> int:
    templates = list_templates()
    licenses = list_licenses()
    if not templates:
        print("FAIL: No built-in templates found.")
        return 1
    if not licenses:
        print("FAIL: No built-in licenses found.")
        return 1

    env = create_environment()
    for tpl in templates:
        for child in tpl.path.rglob("*"):
            if child.is_dir() and child.name in FORBIDDEN_DIRS:
                print(f"FAIL: Leaked cache directory inside template {tpl.name}: {child}")
                return 1
        validate_template_dir(tpl.path)
        declared = {v.name for v in tpl.variables}
        used: set[str] = set()
        for fpath in tpl.path.rglob("*"):
            if not fpath.is_file() or fpath.name == "template.toml":
                continue
            rel = fpath.relative_to(tpl.path).as_posix()
            if "{{" in rel or "{%" in rel:
                used |= jinja_meta.find_undeclared_variables(env.parse(rel))
            if fpath.name.endswith(".j2"):
                used |= jinja_meta.find_undeclared_variables(
                    env.parse(fpath.read_text(encoding="utf-8"))
                )
        undeclared = sorted(used - declared)
        if undeclared:
            print(f"FAIL: Template {tpl.name} uses undeclared vars in template.toml: {undeclared}")
            return 1

        with tempfile.TemporaryDirectory(prefix=f"bldrx-ci-{tpl.name}-") as tmp:
            apply_templates(Path(tmp), [tpl.name], create_backup=False)
        print(f"OK template: {tpl.name} ({tpl.category})")

    print(f"PASS: Validated {len(templates)} templates and {len(licenses)} SPDX licenses.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
