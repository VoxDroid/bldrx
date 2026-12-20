"""Security primitives: identifier validation, safe path containment, and safe archives."""

from __future__ import annotations

import os
import re
import stat
import tarfile
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath, PureWindowsPath

from bldrx.errors import SecurityError

_IDENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_WIN_RESERVED = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_MAX_ARCHIVE_FILES = 2000
_MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
_STREAM_CHUNK_BYTES = 65536


def validate_identifier(name: str, *, kind: str = "identifier") -> str:
    """Validate a template, license, plugin, or backup identifier."""
    if not name or name in {".", ".."} or name.endswith(".") or not _IDENT_RE.match(name):
        raise SecurityError(
            f"Invalid {kind} name: {name!r}",
            hint="Use 1-128 ASCII letters, digits, dots, hyphens, or underscores.",
        )
    if ".." in name or name.split(".", 1)[0].upper() in _WIN_RESERVED:
        raise SecurityError(
            f"Invalid {kind} name: {name!r}",
            hint="Avoid '..' sequences and reserved OS device names.",
        )
    return name


def safe_resolve_under(base: Path, relative: str | Path) -> Path:
    """Resolve a relative path strictly inside base, rejecting traversal and escapes."""
    raw = str(relative)
    if "\x00" in raw:
        raise SecurityError(f"Null byte in path: {raw!r}")
    win = PureWindowsPath(raw)
    normalized = raw.replace("\\", "/")
    posix = PurePosixPath(normalized)
    if (
        win.drive
        or win.is_absolute()
        or posix.is_absolute()
        or normalized.startswith("/")
        or ".." in posix.parts
    ):
        raise SecurityError(
            f"Unsafe path escapes target root: {raw!r}",
            hint="Paths must be relative and cannot contain '..' segments or drive prefixes.",
        )
    resolved_base = base.resolve()
    candidate = (resolved_base / Path(*posix.parts)).resolve()
    if candidate != resolved_base and resolved_base not in candidate.parents:
        raise SecurityError(f"Resolved path escapes base directory: {raw!r}")
    return candidate


def iter_safe_tree(root: Path, *, ignore_names: frozenset[str] = frozenset()) -> Iterator[Path]:
    """Yield regular files under root in deterministic sorted order, rejecting symlinks."""
    resolved_root = root.resolve()
    stack: list[Path] = [resolved_root]
    files: list[Path] = []
    while stack:
        current = stack.pop()
        for entry in sorted(current.iterdir(), key=lambda p: p.name):
            if entry.name in ignore_names:
                continue
            mode = entry.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise SecurityError(f"Symlink not permitted inside managed tree: {entry}")
            if stat.S_ISDIR(mode):
                stack.append(entry)
            elif stat.S_ISREG(mode):
                files.append(entry)
            else:
                raise SecurityError(f"Non-regular file not permitted inside managed tree: {entry}")
    files.sort(key=lambda p: p.relative_to(resolved_root).as_posix())
    yield from files


def is_binary_bytes(data: bytes) -> bool:
    """Return True if data contains NUL bytes or cannot be decoded as UTF-8."""
    if b"\x00" in data:
        return True
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _extract_zip(
    archive_path: Path,
    dest_dir: Path,
    *,
    max_files: int,
    max_bytes: int,
) -> list[Path]:
    extracted: list[Path] = []
    total_bytes = 0
    with zipfile.ZipFile(archive_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > max_files:
            raise SecurityError(f"Archive exceeds maximum file limit ({max_files}).")
        for info in infos:
            if info.is_dir():
                continue
            unix_type = (info.external_attr >> 16) & 0o170000
            if unix_type != 0 and unix_type != stat.S_IFREG:
                raise SecurityError(
                    f"Archive contains unsupported or unsafe entry: {info.filename!r}"
                )
            target = safe_resolve_under(dest_dir, info.filename)
            chunks: list[bytes] = []
            with zf.open(info, "r") as stream:
                while True:
                    remaining = max_bytes - total_bytes + 1
                    chunk = stream.read(min(_STREAM_CHUNK_BYTES, remaining))
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > max_bytes:
                        raise SecurityError(
                            f"Archive exceeds maximum uncompressed size ({max_bytes} bytes)."
                        )
                    chunks.append(chunk)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"".join(chunks))
            extracted.append(target)
    return extracted


def _extract_tar(
    archive_path: Path,
    dest_dir: Path,
    *,
    max_files: int,
    max_bytes: int,
) -> list[Path]:
    extracted: list[Path] = []
    total_bytes = 0
    with tarfile.open(archive_path, "r:*") as tf:
        members = tf.getmembers()
        if len(members) > max_files:
            raise SecurityError(f"Archive exceeds maximum file limit ({max_files}).")
        for member in members:
            if member.isdir():
                continue
            if member.issym() or member.islnk() or not member.isfile():
                raise SecurityError(
                    f"Archive contains unsupported or unsafe entry: {member.name!r}"
                )
            target = safe_resolve_under(dest_dir, member.name)
            stream = tf.extractfile(member)
            if stream is None:
                raise SecurityError(f"Unable to read archive member: {member.name!r}")
            data = stream.read(max_bytes - total_bytes + 1)
            total_bytes += len(data)
            if total_bytes > max_bytes:
                raise SecurityError(
                    f"Archive exceeds maximum uncompressed size ({max_bytes} bytes)."
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            extracted.append(target)
    return extracted


def safe_extract_archive(
    archive_path: Path,
    dest_dir: Path,
    *,
    max_files: int = _MAX_ARCHIVE_FILES,
    max_bytes: int = _MAX_ARCHIVE_BYTES,
) -> list[Path]:
    """Safely extract a .zip or .tar(.gz/.bz2/.xz) archive into dest_dir."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    suffixes = "".join(archive_path.suffixes).lower()
    if suffixes.endswith(".zip"):
        return _extract_zip(archive_path, dest_dir, max_files=max_files, max_bytes=max_bytes)
    if suffixes.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
        return _extract_tar(archive_path, dest_dir, max_files=max_files, max_bytes=max_bytes)
    raise SecurityError(
        f"Unsupported archive format: {os.fspath(archive_path)}",
        hint="Supported archive formats are .zip, .tar, .tar.gz, .tgz, .tar.bz2, and .tar.xz.",
    )
