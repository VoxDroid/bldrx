"""SHA-256 and HMAC-SHA256 integrity manifests for bldrx templates and targets."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from pathlib import Path

from bldrx.errors import ManifestError
from bldrx.fs import atomic_write_bytes, sha256_bytes
from bldrx.models import Manifest, ManifestEntry, VerifyResult
from bldrx.security import iter_safe_tree, safe_resolve_under

MANIFEST_FILENAME = ".bldrx-manifest.json"
SCHEMA_VERSION = 1
_IGNORED_NAMES = frozenset({MANIFEST_FILENAME, ".git", "__pycache__", ".bldrx"})
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_hex64(value: object, *, label: str) -> str:
    if not isinstance(value, str) or not _HEX64_RE.match(value):
        raise ManifestError(f"Invalid {label}: expected 64 lowercase ASCII hex characters.")
    return value


def _canonical_entries_bytes(entries: tuple[ManifestEntry, ...]) -> bytes:
    payload = [entry.to_dict() for entry in entries]
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _compute_hmac(entries: tuple[ManifestEntry, ...], key: str) -> str:
    if not key:
        raise ManifestError("HMAC key must be a non-empty string.")
    return hmac.new(
        key.encode("utf-8"), _canonical_entries_bytes(entries), hashlib.sha256
    ).hexdigest()


def create_manifest(
    root: Path,
    *,
    hmac_key: str | None = None,
    write: bool = True,
) -> Manifest:
    """Generate a deterministic SHA-256 manifest for root, optionally signed with HMAC-SHA256."""
    resolved = root.resolve()
    if not resolved.is_dir():
        raise ManifestError(f"Manifest target is not a directory: {root}")

    entries: list[ManifestEntry] = []
    for file_path in iter_safe_tree(resolved, ignore_names=_IGNORED_NAMES):
        data = file_path.read_bytes()
        rel = file_path.relative_to(resolved).as_posix()
        entries.append(ManifestEntry(path=rel, sha256=sha256_bytes(data), size=len(data)))

    entries_tuple = tuple(entries)
    signature = _compute_hmac(entries_tuple, hmac_key) if hmac_key is not None else None
    manifest = Manifest(
        schema_version=SCHEMA_VERSION,
        algorithm="sha256",
        entries=entries_tuple,
        hmac_sha256=signature,
    )
    if write:
        out_path = resolved / MANIFEST_FILENAME
        atomic_write_bytes(
            out_path,
            (json.dumps(manifest.to_dict(), indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
    return manifest


def load_manifest(manifest_path: Path) -> Manifest:
    """Load and validate a manifest JSON file."""
    if not manifest_path.is_file():
        raise ManifestError(f"Manifest file not found: {manifest_path}")
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ManifestError(f"Malformed manifest JSON: {exc}") from exc

    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int:
        raise ManifestError("Unsupported or invalid manifest schema_version.")
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise ManifestError("Unsupported or invalid manifest schema_version.")
    if raw.get("algorithm") != "sha256":
        raise ManifestError("Unsupported manifest algorithm; expected 'sha256'.")
    raw_entries = raw.get("entries")
    if not isinstance(raw_entries, list):
        raise ManifestError("Manifest 'entries' must be a list.")

    entries: list[ManifestEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict) or not {"path", "sha256", "size"} <= set(item.keys()):
            raise ManifestError("Invalid manifest entry structure.")
        path_val = item["path"]
        size_val = item["size"]
        if not isinstance(path_val, str) or type(size_val) is not int or size_val < 0:
            raise ManifestError("Invalid manifest entry field types.")
        entries.append(
            ManifestEntry(
                path=path_val,
                sha256=_validate_hex64(item["sha256"], label="entry sha256"),
                size=size_val,
            )
        )
    sig_raw = raw.get("hmac_sha256")
    signature = _validate_hex64(sig_raw, label="hmac_sha256") if sig_raw is not None else None
    return Manifest(
        schema_version=SCHEMA_VERSION,
        algorithm="sha256",
        entries=tuple(entries),
        hmac_sha256=signature,
    )


def verify_manifest(
    root: Path,
    *,
    manifest_path: Path | None = None,
    hmac_key: str | None = None,
    require_signature: bool = False,
) -> VerifyResult:
    """Verify directory integrity against a manifest (missing, modified, extra)."""
    resolved = root.resolve()
    mpath = manifest_path if manifest_path is not None else resolved / MANIFEST_FILENAME
    manifest = load_manifest(mpath)

    signature_valid: bool | None = None
    if require_signature and manifest.hmac_sha256 is None:
        return VerifyResult(
            ok=False,
            checked=0,
            signature_valid=False,
            reason="Manifest signature is required but missing.",
        )
    if manifest.hmac_sha256 is not None:
        if hmac_key is None:
            return VerifyResult(
                ok=False,
                checked=0,
                signature_valid=False,
                reason="HMAC key is required to verify signed manifest.",
            )
        expected_sig = _compute_hmac(manifest.entries, hmac_key)
        signature_valid = hmac.compare_digest(manifest.hmac_sha256, expected_sig)
        if not signature_valid:
            return VerifyResult(
                ok=False,
                checked=0,
                signature_valid=False,
                reason="Manifest HMAC-SHA256 signature mismatch.",
            )

    actual_paths = {
        p.relative_to(resolved).as_posix()
        for p in iter_safe_tree(resolved, ignore_names=_IGNORED_NAMES)
    }

    missing: list[str] = []
    modified: list[str] = []
    expected_paths: set[str] = set()
    for entry in manifest.entries:
        expected_paths.add(entry.path)
        target_file = safe_resolve_under(resolved, entry.path)
        if not target_file.is_file():
            missing.append(entry.path)
            continue
        data = target_file.read_bytes()
        actual_sha = sha256_bytes(data)
        if len(data) != entry.size or not hmac.compare_digest(actual_sha, entry.sha256):
            modified.append(entry.path)

    extra = sorted(actual_paths - expected_paths)
    ok = not missing and not modified and not extra
    reason = "" if ok else "Integrity verification failed."
    return VerifyResult(
        ok=ok,
        checked=len(manifest.entries),
        missing=tuple(sorted(missing)),
        modified=tuple(sorted(modified)),
        extra=tuple(extra),
        signature_valid=signature_valid,
        reason=reason,
    )
