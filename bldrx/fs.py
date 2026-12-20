"""Atomic file writes, SHA-256 digests, and 4-phase transactional backups."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from bldrx.errors import TransactionError
from bldrx.models import BackupInfo
from bldrx.security import iter_safe_tree, safe_resolve_under, validate_identifier

BACKUPS_DIRNAME = ".bldrx/backups"
_DEFAULT_FILE_MODE = 0o644


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hex SHA-256 digest of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Return the lowercase hex SHA-256 digest of a file."""
    return sha256_bytes(path.read_bytes())


def _fsync_dir(directory: Path) -> None:
    dir_fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(dir_fd)
    finally:
        os.close(dir_fd)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes to path, preserving permissions and fsyncing parent dir."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else _DEFAULT_FILE_MODE
    fd, tmp_name = tempfile.mkstemp(prefix=".bldrx-tmp-", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        _fsync_dir(path.parent)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class Transaction:
    """Transactional file writer with automatic backup and rollback on failure."""

    def __init__(self, target: Path, *, create_backup: bool = True) -> None:
        self.target = target.resolve()
        self.create_backup = create_backup
        self._writes: list[tuple[str, bytes]] = []
        self._removals: list[str] = []

    def stage_write(self, rel_path: str, data: bytes) -> None:
        """Stage a file creation or update."""
        safe_resolve_under(self.target, rel_path)
        self._writes.append((rel_path, data))

    def stage_remove(self, rel_path: str) -> None:
        """Stage a file removal."""
        safe_resolve_under(self.target, rel_path)
        self._removals.append(rel_path)

    def commit(self) -> str | None:
        """Execute staged operations atomically; roll back all changes on error."""
        if not self._writes and not self._removals:
            return None

        originals: dict[str, bytes | None] = {}
        touched_paths = [rel for rel, _ in self._writes] + list(self._removals)
        for rel in touched_paths:
            if rel not in originals:
                abs_path = safe_resolve_under(self.target, rel)
                originals[rel] = abs_path.read_bytes() if abs_path.is_file() else None

        backup_id: str | None = None
        existing_originals = {k: v for k, v in originals.items() if v is not None}
        created_files = sorted(k for k, v in originals.items() if v is None)
        if self.create_backup and (existing_originals or created_files):
            backup_id = self._write_backup(existing_originals, created_files)

        try:
            for rel, data in self._writes:
                abs_path = safe_resolve_under(self.target, rel)
                atomic_write_bytes(abs_path, data)
            for rel in self._removals:
                abs_path = safe_resolve_under(self.target, rel)
                abs_path.unlink(missing_ok=True)
        except Exception as exc:
            self._rollback(originals)
            raise TransactionError(f"Transaction failed and was rolled back: {exc}") from exc

        return backup_id

    def _write_backup(self, existing_originals: dict[str, bytes], created_files: list[str]) -> str:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup_root = self.target / BACKUPS_DIRNAME / stamp
        files_root = backup_root / "files"
        files_root.mkdir(parents=True, exist_ok=True)
        for rel, data in existing_originals.items():
            dest = safe_resolve_under(files_root, rel)
            atomic_write_bytes(dest, data)
        meta = {
            "backup_id": stamp,
            "created_at": datetime.now(UTC).isoformat(),
            "files": sorted(existing_originals.keys()),
            "created": created_files,
        }
        atomic_write_bytes(
            backup_root / "metadata.json",
            (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
        return stamp

    def _rollback(self, originals: dict[str, bytes | None]) -> None:
        for rel, content in originals.items():
            abs_path = safe_resolve_under(self.target, rel)
            if content is None:
                abs_path.unlink(missing_ok=True)
            else:
                atomic_write_bytes(abs_path, content)


def list_backups(target: Path) -> list[BackupInfo]:
    """List available backup snapshots under target/.bldrx/backups sorted newest first."""
    backups_root = target.resolve() / BACKUPS_DIRNAME
    if not backups_root.is_dir():
        return []
    items: list[BackupInfo] = []
    for entry in sorted(backups_root.iterdir(), key=lambda p: p.name, reverse=True):
        meta_file = entry / "metadata.json"
        if not entry.is_dir() or not meta_file.is_file():
            continue
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        items.append(
            BackupInfo(
                backup_id=str(meta["backup_id"]),
                created_at=str(meta["created_at"]),
                file_count=len(meta["files"]) + len(meta.get("created", [])),
                path=entry,
            )
        )
    return items


def restore_backup(target: Path, backup_id: str) -> list[str]:
    """Transactionally restore files and remove newly created files from a backup snapshot."""
    validate_identifier(backup_id, kind="backup")
    resolved_target = target.resolve()
    backup_root = resolved_target / BACKUPS_DIRNAME / backup_id
    meta_file = backup_root / "metadata.json"
    files_root = backup_root / "files"
    if not meta_file.is_file() or not files_root.is_dir():
        raise TransactionError(f"Backup not found: {backup_id}")

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    tx = Transaction(resolved_target, create_backup=False)
    restored: list[str] = []
    for rel in meta["files"]:
        src = safe_resolve_under(files_root, rel)
        tx.stage_write(str(rel), src.read_bytes())
        restored.append(str(rel))
    for rel in meta.get("created", []):
        tx.stage_remove(str(rel))
        restored.append(str(rel))
    tx.commit()
    return restored


def copy_tree_clean(src: Path, dst: Path) -> None:
    """Replace dst with a safe regular-file copy of src, rejecting symlinks."""
    resolved_src = src.resolve()
    files = list(iter_safe_tree(resolved_src))
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for file_path in files:
        rel = file_path.relative_to(resolved_src)
        dest_file = safe_resolve_under(dst, rel)
        dest_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file_path, dest_file)
