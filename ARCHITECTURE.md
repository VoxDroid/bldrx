# bldrx v1.0.0 Architecture

`bldrx` is structured as a layered, strictly typed Python 3.11+ package with clean separation between read-only planning, security boundaries, transactional persistence, and CLI presentation.

## Module Map

- `bldrx/errors.py` — Typed `BldrxError` hierarchy and POSIX `ExitCode` (`0` OK, `1` ERROR, `2` DRIFT/VALIDATION).
- `bldrx/models.py` — Frozen slotted dataclasses and `StrEnum` definitions (`MergeMode`, `ActionKind`, `DriftStatus`, `ApplyPlan`, `DriftReport`, `Manifest`, `VerifyResult`, `BackupInfo`).
- `bldrx/security.py` — Identifier validation, strict path containment (`safe_resolve_under`), symlink-rejecting tree walk (`iter_safe_tree`), binary detection, and bounded archive extraction (`safe_extract_archive`).
- `bldrx/fs.py` — Same-directory atomic writes (`os.replace` + `fsync`), SHA-256 digests, and 4-phase `Transaction` (stage, backup, commit, automatic rollback) with backup listing and restoration.
- `bldrx/renderer.py` — Hardened Jinja2 `ImmutableSandboxedEnvironment` with `StrictUndefined` and output byte cap.
- `bldrx/merge.py` — Deterministic merge strategies (`overwrite`, `skip`, `append`, `prepend`, `marker`, `patch`), cross-language comment markers, CRLF preservation, and unified diffs.
- `bldrx/manifest.py` — Deterministic SHA-256 + optional HMAC-SHA256 manifests verified with constant-time `hmac.compare_digest`.
- `bldrx/config.py` — Strict `.bldrx.toml` (`schema_version = 1`) and `.bldrx.lock.json` serialization/validation.
- `bldrx/resolver.py` — Precedence resolver (`--templates-dir` > `~/.bldrx/templates` > built-in `bldrx/templates`), `template.toml` parser, compatibility aliases, and SPDX license resolution.
- `bldrx/planner.py` — Pure read-only `plan_apply` and `check_drift`.
- `bldrx/engine.py` — Orchestration facade (`init_project`, `apply_templates`, `sync_project`, `check_project`, `remove_template_files`, `install_user_template`, `uninstall_user_template`, `validate_template_dir`).
- `bldrx/registry.py` — Local SHA-256 verified template catalog.
- `bldrx/plugins.py` — Opt-in (`BLDRX_ENABLE_PLUGINS=1`) SHA-256 allowlisted plugin loader.
- `bldrx/telemetry.py` — Strictly opt-in local JSONL telemetry.
- `bldrx/cli/` — Click command tree (`commands.py`) and JSON/plain/color output formatter (`ui.py`).
