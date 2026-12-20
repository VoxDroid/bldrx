"""Security primitives, archive extraction, atomic writes, and transaction rollback tests."""

from __future__ import annotations

import io
import os
import tarfile
import zipfile
from pathlib import Path

import pytest
from bldrx.errors import BldrxError, SecurityError, TransactionError
from bldrx.fs import (
    Transaction,
    atomic_write_bytes,
    copy_tree_clean,
    list_backups,
    restore_backup,
    sha256_bytes,
    sha256_file,
)
from bldrx.security import (
    is_binary_bytes,
    iter_safe_tree,
    safe_extract_archive,
    safe_resolve_under,
    validate_identifier,
)


def test_error_to_dict_with_and_without_hint() -> None:
    err1 = BldrxError("boom")
    assert err1.to_dict() == {"code": "BLDRX_ERROR", "message": "boom", "exit_code": 1}
    err2 = BldrxError("boom", hint="try again")
    assert err2.to_dict()["hint"] == "try again"


def test_validate_identifier_valid_and_adversarial() -> None:
    assert validate_identifier("python-cli_1.0") == "python-cli_1.0"
    for bad in ["", ".", "..", "-leading", "a/b", "a\\b", "a\x00b", "a" * 129, "foo..bar"]:
        with pytest.raises(SecurityError):
            validate_identifier(bad, kind="template")


def test_safe_resolve_under_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    assert safe_resolve_under(base, "sub/file.txt") == (base / "sub" / "file.txt").resolve()
    assert safe_resolve_under(base, ".") == base.resolve()

    for bad in ["../escape.txt", "/etc/passwd", "a/../../b", "bad\x00path", "sub\\..\\..\\out"]:
        with pytest.raises(SecurityError):
            safe_resolve_under(base, bad)

    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = base / "link.txt"
    link.symlink_to(outside)
    with pytest.raises(SecurityError):
        safe_resolve_under(base, "link.txt")


def test_iter_safe_tree_and_binary_detection(tmp_path: Path) -> None:
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "ignored.txt").write_text("x", encoding="utf-8")

    found = [
        p.relative_to(tmp_path).as_posix()
        for p in iter_safe_tree(tmp_path, ignore_names=frozenset({"ignored.txt"}))
    ]
    assert found == ["b.txt", "sub/a.txt"]

    (tmp_path / "badlink").symlink_to(tmp_path / "b.txt")
    with pytest.raises(SecurityError):
        list(iter_safe_tree(tmp_path))

    assert is_binary_bytes(b"hello") is False
    assert is_binary_bytes(b"abc\x00def") is True
    assert is_binary_bytes(b"\xff\xfe\xfd") is True


def test_safe_extract_zip_valid_and_attacks(tmp_path: Path) -> None:
    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("pkg/", "")
        zf.writestr("pkg/hello.txt", "world")
    out = tmp_path / "out_good"
    extracted = safe_extract_archive(good_zip, out)
    assert len(extracted) == 1
    assert (out / "pkg" / "hello.txt").read_text(encoding="utf-8") == "world"

    # Too many files
    with pytest.raises(SecurityError):
        safe_extract_archive(good_zip, tmp_path / "out_maxf", max_files=1)

    # Exceeds max_bytes
    with pytest.raises(SecurityError):
        safe_extract_archive(good_zip, tmp_path / "out_maxb", max_bytes=2)

    # Zip symlink attack
    sym_zip = tmp_path / "sym.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("evil_link")
        zi.external_attr = 0o120777 << 16
        zf.writestr(zi, "/etc/passwd")
    with pytest.raises(SecurityError):
        safe_extract_archive(sym_zip, tmp_path / "out_sym")

    # Unsupported extension
    bad_ext = tmp_path / "archive.rar"
    bad_ext.write_bytes(b"rar")
    with pytest.raises(SecurityError):
        safe_extract_archive(bad_ext, tmp_path / "out_bad")


def test_safe_extract_tar_valid_and_attacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good_tar = tmp_path / "good.tar.gz"
    with tarfile.open(good_tar, "w:gz") as tf:
        d = tarfile.TarInfo("pkg")
        d.type = tarfile.DIRTYPE
        tf.addfile(d)
        f = tarfile.TarInfo("pkg/a.txt")
        data = b"hello tar"
        f.size = len(data)
        tf.addfile(f, io.BytesIO(data))

    out = tmp_path / "tar_out"
    extracted = safe_extract_archive(good_tar, out)
    assert len(extracted) == 1
    assert (out / "pkg" / "a.txt").read_bytes() == b"hello tar"

    with pytest.raises(SecurityError):
        safe_extract_archive(good_tar, tmp_path / "tar_maxf", max_files=1)

    with pytest.raises(SecurityError):
        safe_extract_archive(good_tar, tmp_path / "tar_maxb", max_bytes=3)

    sym_tar = tmp_path / "sym.tar"
    with tarfile.open(sym_tar, "w") as tf:
        s = tarfile.TarInfo("evil")
        s.type = tarfile.SYMTYPE
        s.linkname = "/etc/passwd"
        tf.addfile(s)
    with pytest.raises(SecurityError):
        safe_extract_archive(sym_tar, tmp_path / "tar_sym")

    # Simulate extractfile returning None
    monkeypatch.setattr(tarfile.TarFile, "extractfile", lambda self, m: None)
    with pytest.raises(SecurityError):
        safe_extract_archive(good_tar, tmp_path / "tar_none")


def test_atomic_write_and_transaction_rollback_and_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tmp_path / "a.txt"
    atomic_write_bytes(f, b"v1")
    assert sha256_file(f) == sha256_bytes(b"v1")

    # Simulate failure during atomic_write_bytes
    def boom_replace(src: object, dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("bldrx.fs.os.replace", boom_replace)
    with pytest.raises(OSError, match="disk full"):
        atomic_write_bytes(tmp_path / "fail.txt", b"data")
    monkeypatch.undo()

    # Empty transaction returns None
    assert Transaction(tmp_path).commit() is None
    assert list_backups(tmp_path) == []

    # Commit with backup + removal
    (tmp_path / "remove_me.txt").write_bytes(b"bye")
    tx = Transaction(tmp_path, create_backup=True)
    tx.stage_write("a.txt", b"v2")
    tx.stage_write("a.txt", b"v2")  # duplicate path exercises dedupe branch
    tx.stage_write("new.txt", b"created")
    tx.stage_remove("remove_me.txt")
    backup_id = tx.commit()
    assert backup_id is not None
    assert f.read_bytes() == b"v2"
    assert not (tmp_path / "remove_me.txt").exists()

    # Add a stray non-backup dir inside backups to test skip branch
    (tmp_path / ".bldrx" / "backups" / "stray").mkdir(parents=True)
    backups = list_backups(tmp_path)
    assert len(backups) == 1
    assert backups[0].backup_id == backup_id
    assert backups[0].to_dict()["file_count"] == 3

    restored = restore_backup(tmp_path, backup_id)
    assert "a.txt" in restored
    assert f.read_bytes() == b"v1"

    with pytest.raises(TransactionError):
        restore_backup(tmp_path, "missing-backup-id")

    # Rollback on failure mid-commit
    calls = {"n": 0}
    real_atomic = atomic_write_bytes

    def flaky_atomic(path: Path, data: bytes) -> None:
        calls["n"] += 1
        if path.name == "second.txt":
            raise OSError("simulated mid-commit crash")
        real_atomic(path, data)

    monkeypatch.setattr("bldrx.fs.atomic_write_bytes", flaky_atomic)
    tx2 = Transaction(tmp_path, create_backup=False)
    tx2.stage_write("a.txt", b"corrupted")
    tx2.stage_write("brand_new.txt", b"temp")
    tx2.stage_write("second.txt", b"boom")
    with pytest.raises(TransactionError, match="rolled back"):
        tx2.commit()
    monkeypatch.undo()
    assert f.read_bytes() == b"v1"
    assert not (tmp_path / "brand_new.txt").exists()

    # copy_tree_clean replaces existing destination
    src_dir = tmp_path / "src_tree"
    dst_dir = tmp_path / "dst_tree"
    src_dir.mkdir()
    (src_dir / "x.txt").write_text("x", encoding="utf-8")
    copy_tree_clean(src_dir, dst_dir)
    copy_tree_clean(src_dir, dst_dir)
    assert (dst_dir / "x.txt").read_text(encoding="utf-8") == "x"


def test_iter_safe_tree_rejects_fifo(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "real.txt").write_text("ok", encoding="utf-8")
    with pytest.raises(SecurityError, match="Non-regular file"):
        list(iter_safe_tree(tmp_path))
