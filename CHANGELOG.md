# Changelog

All notable changes to `bldrx` are documented in this file.

## [1.0.0] - 2026-12-20

### Architecture & Core Rebuild
- Rebuilt `bldrx` from the ground up into a modular, strictly typed Python 3.11+ package (`mypy --strict`, zero `# type: ignore` or `# pragma: no cover`).
- Added declarative `.bldrx.toml` (`schema_version = 1`) configuration and `.bldrx.lock.json` SHA-256 drift tracking.
- Implemented pure read-only planning (`plan_apply`), unified diff previews (`bldrx preview --diff`), and CI drift checks (`bldrx check` exiting `2` on drift).
- Implemented 4-phase transactional writes (`stage -> backup -> commit -> rollback`) with snapshot management (`bldrx backups list|restore`).
- Hardened rendering with `ImmutableSandboxedEnvironment`, `StrictUndefined`, and output byte limits.
- Added strict path traversal containment, symlink rejection, and bounded zip/tar extraction.
- Added deterministic SHA-256 and HMAC-SHA256 integrity manifests (`bldrx manifest create|verify`).
- Switched plugin loading to strictly opt-in (`BLDRX_ENABLE_PLUGINS=1`) with SHA-256 allowlist verification.

### CLI & 2026 Templates
- Unified command tree (`init`, `new`, `inject`, `preview`, `check`, `sync`, `list`, `validate`, `manifest`, `template`, `backups`, `catalog`, `plugin`, `telemetry`, `doctor`) with `--json` response envelopes and `NO_COLOR` support.
- Modernized all 11 built-in templates (`python-cli`, `node-api`, `react-vite`, `ci-python`, `ci-node`, `ci-go`, `lint`, `docker`, `github`, `agents`, `example-template`) with `template.toml` metadata, plus all 15 full SPDX licenses.

### Brand, Docs & Quality Gate
- Redesigned project icon via Blender 3.4.1 headless (2D outlined emblem + matching SVG) and 2x-supersampled `1600x800` social preview.
- Launched hairline-canvas GitHub Pages documentation site with self-hosted JetBrainsMono Nerd Font, interactive 4-scenario CLI workbench, 5-stage pipeline explorer, searchable 11-template catalog, 15-license SPDX grid, and `.bldrx.toml` builder.
- Enforced exact 100.00% Line, Branch, Region, and Function coverage in CI via `scripts/verify_coverage.py`.
