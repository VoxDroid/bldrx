"""Adversarial break tests and 100.00% branch hardening suite for bldrx v1.0.0."""

from __future__ import annotations

import concurrent.futures
import json
import os
import runpy
import sys
import tarfile
import zipfile
from io import BytesIO
from pathlib import Path

import bldrx.__main__ as bldrx_main_mod
import bldrx.cli as bldrx_cli
import bldrx.cli.commands as cli_commands
import pytest
from bldrx.cli.commands import cli
from bldrx.cli.ui import OutputConfig
from bldrx.config import (
    CONFIG_FILENAME,
    LOCK_FILENAME,
    load_config,
    load_lockfile,
    write_config,
)
from bldrx.engine import apply_templates, check_project, init_project, validate_template_dir
from bldrx.errors import (
    ConfigError,
    ExitCode,
    ManifestError,
    MergeError,
    PluginError,
    SecurityError,
)
from bldrx.fs import Transaction, copy_tree_clean, restore_backup
from bldrx.manifest import MANIFEST_FILENAME, create_manifest, load_manifest, verify_manifest
from bldrx.merge import merge_text, wrap_with_markers
from bldrx.models import BldrxConfig, MergeMode
from bldrx.plugins import list_plugins, load_allowed_plugins
from bldrx.renderer import render_rel_path
from bldrx.security import safe_extract_archive, safe_resolve_under, validate_identifier
from click.testing import CliRunner


def test_main_module_entrypoint(monkeypatch: pytest.MonkeyPatch) -> None:
    called: list[bool] = []
    monkeypatch.setattr(bldrx_cli, "main", lambda: called.append(True))
    assert bldrx_main_mod is not None
    monkeypatch.delitem(sys.modules, "bldrx.__main__", raising=False)
    runpy.run_module("bldrx", run_name="__main__")
    assert called == [True]


def test_security_windows_paths_reserved_names_and_archive_escapes(tmp_path: Path) -> None:
    for bad in ("CON", "nul.txt", "COM1", "LPT9.cfg", "trailing."):
        with pytest.raises(SecurityError):
            validate_identifier(bad, kind="template")

    for bad_path in ("C:\\Windows\\win.ini", "\\\\server\\share\\x", "/etc/passwd", "../escape"):
        with pytest.raises(SecurityError):
            safe_resolve_under(tmp_path, bad_path)

    # Zip path traversal (../escape.txt)
    z_trav = tmp_path / "trav.zip"
    with zipfile.ZipFile(z_trav, "w") as zf:
        zf.writestr("../escape.txt", "evil")
    with pytest.raises(SecurityError):
        safe_extract_archive(z_trav, tmp_path / "out1")

    # Zip absolute path (/etc/passwd)
    z_abs = tmp_path / "abs.zip"
    with zipfile.ZipFile(z_abs, "w") as zf:
        zf.writestr("/etc/passwd", "evil")
    with pytest.raises(SecurityError):
        safe_extract_archive(z_abs, tmp_path / "out2")

    # Tar path traversal (../escape.txt)
    t_trav = tmp_path / "trav.tar"
    with tarfile.open(t_trav, "w") as tf:
        info = tarfile.TarInfo("../escape.txt")
        data = b"evil"
        info.size = len(data)
        tf.addfile(info, BytesIO(data))
    with pytest.raises(SecurityError):
        safe_extract_archive(t_trav, tmp_path / "out3")

    # Tar absolute path (/etc/passwd)
    t_abs = tmp_path / "abs.tar"
    with tarfile.open(t_abs, "w") as tf:
        info = tarfile.TarInfo("/etc/passwd")
        data = b"evil"
        info.size = len(data)
        tf.addfile(info, BytesIO(data))
    with pytest.raises(SecurityError):
        safe_extract_archive(t_abs, tmp_path / "out4")

    # restore_backup traversal
    with pytest.raises(SecurityError):
        restore_backup(tmp_path, "../../etc")


def test_copy_tree_clean_rejects_symlinks_and_preserves_files(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("ok", encoding="utf-8")
    dst = tmp_path / "dst"
    copy_tree_clean(src, dst)
    assert (dst / "a.txt").read_text(encoding="utf-8") == "ok"

    (src / "link").symlink_to(src / "a.txt")
    with pytest.raises(SecurityError, match="Symlink"):
        copy_tree_clean(src, dst)


def test_manifest_hardening_and_tampering(tmp_path: Path) -> None:
    d = tmp_path / "pkg"
    d.mkdir()
    (d / "a.txt").write_text("hello", encoding="utf-8")

    # Empty HMAC key rejected
    with pytest.raises(ManifestError, match="non-empty"):
        create_manifest(d, hmac_key="")

    # Signed manifest fails closed when verified without key
    create_manifest(d, hmac_key="secret-key")
    res_no_key = verify_manifest(d, hmac_key=None)
    assert res_no_key.ok is False
    assert res_no_key.signature_valid is False

    # Invalid hex64 / bool schema_version / negative size / non-UTF8 manifest
    mpath = d / MANIFEST_FILENAME
    mpath.write_bytes(b"\xff\xfe")
    with pytest.raises(ManifestError):
        load_manifest(mpath)

    mpath.write_text(
        json.dumps({"schema_version": True, "algorithm": "sha256", "entries": []}),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(mpath)

    mpath.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "algorithm": "sha256",
                "entries": [{"path": "a.txt", "sha256": "not-hex", "size": 5}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(mpath)

    mpath.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "algorithm": "sha256",
                "entries": [{"path": "a.txt", "sha256": "a" * 64, "size": -1}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(mpath)

    # Manifest entry with ../evil.txt rejected by safe_resolve_under
    mpath.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "algorithm": "sha256",
                "entries": [{"path": "../evil.txt", "sha256": "a" * 64, "size": 5}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(SecurityError):
        verify_manifest(d)

    # Symlink inside directory rejected during verify_manifest
    create_manifest(d)
    (d / "sym.txt").symlink_to(d / "a.txt")
    with pytest.raises(SecurityError):
        verify_manifest(d)


def test_config_lockfile_immutability_and_toml_escaping(tmp_path: Path) -> None:
    cfg = BldrxConfig(
        schema_version=1,
        project_name="app",
        templates=("agents",),
        variables={"a.b": "line1\nline2\tval"},
        plugins_allow={"plug.1": "a" * 64},
    )
    # MappingProxyType immutability
    with pytest.raises(TypeError):
        cfg.variables["x"] = "y"  # type: ignore[index]

    out = write_config(tmp_path, cfg)
    loaded = load_config(out)
    assert loaded.variables["a.b"] == "line1\nline2\tval"
    assert loaded.plugins_allow["plug.1"] == "a" * 64

    # Bool schema_version rejected
    bad = tmp_path / "bool.toml"
    bad.write_text("schema_version = true\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)

    # Non-string field rejected
    bad.write_text("schema_version = 1\n[project]\nname = 123\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)

    # Non-UTF8 config and lockfile rejected cleanly
    bad.write_bytes(b"\x80\x81\x82")
    with pytest.raises(ConfigError):
        load_config(bad)

    lp = tmp_path / LOCK_FILENAME
    lp.write_bytes(b"\x80\x81")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)

    lp.write_text(json.dumps(["not", "a", "dict"]), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)

    lp.write_text(json.dumps({"schema_version": True, "files": {}}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)

    lp.write_text(json.dumps({"schema_version": 1, "files": []}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)


def test_merge_marker_json_duplicates_crlf_and_patch(tmp_path: Path) -> None:
    # Commentless .json rejected in marker mode
    with pytest.raises(MergeError, match="commentless"):
        wrap_with_markers('{"a": 1}\n', "tpl", "config.json")

    # Duplicate markers rejected
    dup = "# bldrx:begin tpl\na\n# bldrx:end tpl\n# bldrx:begin tpl\nb\n# bldrx:end tpl\n"
    with pytest.raises(MergeError, match="Duplicate"):
        merge_text(dup, "new\n", mode=MergeMode.MARKER, template_name="tpl", rel_path="a.py")

    # Empty block in append/prepend is a no-op
    assert (
        merge_text("a\n", "", mode=MergeMode.APPEND, template_name="t", rel_path="a.txt") == "a\n"
    )

    # Multiplicity-preserving patch
    res = merge_text("x\n", "x\nx\ny\n", mode=MergeMode.PATCH, template_name="t", rel_path="a.txt")
    assert res == "x\nx\ny\n"

    # End-to-end CRLF preservation & new MARKER wrapping & non-UTF8 live file
    tpl_root = tmp_path / "tpls"
    tdir = tpl_root / "crlf-tpl"
    tdir.mkdir(parents=True)
    (tdir / "note.txt").write_text("managed line\n", encoding="utf-8")
    (tdir / "{% if true %}dyn.txt{% endif %}").write_text("dyn\n", encoding="utf-8")
    assert render_rel_path("{% if true %}dyn.txt{% endif %}", {}) == "dyn.txt"

    proj = tmp_path / "proj"
    proj.mkdir()
    apply_templates(proj, ["crlf-tpl"], merge_mode=MergeMode.MARKER, templates_dir=tpl_root)
    assert "# bldrx:begin crlf-tpl" in (proj / "note.txt").read_text(encoding="utf-8")

    # Overwrite live file with CRLF and verify marker merge preserves CRLF
    (proj / "note.txt").write_bytes(b"top\r\n")
    apply_templates(proj, ["crlf-tpl"], merge_mode=MergeMode.MARKER, templates_dir=tpl_root)
    assert b"\r\n" in (proj / "note.txt").read_bytes()

    # Non-UTF8 live file raises MergeError when text-merging
    (proj / "note.txt").write_bytes(b"\xff\xfe\xfd")
    with pytest.raises(MergeError, match="UTF-8"):
        apply_templates(proj, ["crlf-tpl"], merge_mode=MergeMode.APPEND, templates_dir=tpl_root)

    # Config drift in check_drift (missing + modified with and without diff)
    proj2 = tmp_path / "proj2"
    proj2.mkdir()
    init_project(proj2, project_name="proj2", templates=["agents"])
    rep_missing = check_project(proj2)
    assert rep_missing.has_drift is True

    apply_templates(proj2, ["agents"])
    (proj2 / CONFIG_FILENAME).write_text(
        'schema_version = 1\n[project]\nname = "proj2"\n[templates]\nenabled = ["agents"]\n'
        '[merge]\nmode = "overwrite"\n[vars]\nproject_name = "renamed-proj"\n',
        encoding="utf-8",
    )
    rep_mod_diff = check_project(proj2, include_diff=True)
    assert rep_mod_diff.has_drift is True
    assert any(i.diff for i in rep_mod_diff.items)
    rep_mod_nodiff = check_project(proj2, include_diff=False)
    assert rep_mod_nodiff.has_drift is True


def test_plugins_symlinks_and_concurrent_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pdir = tmp_path / "plugins"
    pdir.mkdir()
    real = tmp_path / "real.py"
    real.write_text("X = 1\n", encoding="utf-8")
    (pdir / "bad.py").symlink_to(real)

    with pytest.raises(PluginError, match="Symlink"):
        list_plugins(root=pdir)

    monkeypatch.setenv("BLDRX_ENABLE_PLUGINS", "1")
    with pytest.raises(PluginError, match="Symlink"):
        load_allowed_plugins({"bad": "0" * 64}, root=pdir)

    # Concurrent multi-threaded apply_templates across isolated targets
    def _worker(idx: int) -> bool:
        t = tmp_path / f"worker_{idx}"
        res = apply_templates(t, ["example-template"], create_backup=False)
        return (t / "README.md").is_file() and not res.dry_run

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(_worker, range(8)))
    assert all(results)

    # Transactional restore removes newly created files
    proj = tmp_path / "tx_proj"
    proj.mkdir()
    tx = Transaction(proj, create_backup=True)
    tx.stage_write("created_only.txt", b"hello")
    bid = tx.commit()
    assert bid is not None and (proj / "created_only.txt").is_file()
    restore_backup(proj, bid)
    assert not (proj / "created_only.txt").exists()


def test_cli_hardening_preview_conflict_doctor_unhealthy_and_extreme_args(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = CliRunner()

    # NO_COLOR="" does not disable color; TERM=dumb disables color
    monkeypatch.setenv("NO_COLOR", "")
    monkeypatch.setenv("TERM", "dumb")
    assert OutputConfig(color_mode="auto").use_color() is False
    monkeypatch.delenv("TERM", raising=False)
    monkeypatch.setenv("NO_COLOR", "1")
    assert OutputConfig(color_mode="auto").use_color() is False

    # preview conflict exits 2 with matching JSON envelope
    proj = tmp_path / "cproj"
    proj.mkdir()
    (proj / "AGENTS.md").write_text("custom\n", encoding="utf-8")
    res_prev = runner.invoke(
        cli, ["--json", "preview", str(proj), "--templates", "agents", "--merge-mode", "overwrite"]
    )
    assert res_prev.exit_code == int(ExitCode.DRIFT)
    env = json.loads(res_prev.output)
    assert env["ok"] is False and env["exit_code"] == int(ExitCode.DRIFT)

    # doctor unhealthy exits 2
    monkeypatch.setattr(cli_commands, "list_templates", lambda: [])
    res_doc = runner.invoke(cli, ["--json", "doctor"])
    assert res_doc.exit_code == int(ExitCode.DRIFT)
    assert json.loads(res_doc.output)["ok"] is False
    monkeypatch.undo()

    # Extreme 4096-char CLI var value and flag-like value
    big_val = "x" * 4096
    res_big = runner.invoke(
        cli,
        ["init", str(tmp_path / "big"), "--templates", "agents", "--var", f"note={big_val}"],
    )
    assert res_big.exit_code == 0
    res_flag = runner.invoke(
        cli,
        ["init", str(tmp_path / "flag"), "--templates", "agents", "--var", "note=-v"],
    )
    assert res_flag.exit_code == 0

    # validate_template_dir returns None on valid dir
    tdir = tmp_path / "valid_tpl"
    tdir.mkdir()
    (tdir / "hello.txt").write_text("hi\n", encoding="utf-8")
    assert validate_template_dir(tdir) is None
    assert os.path.isdir(tdir)


def test_cli_inject_no_backup_validate_bad_and_template_remove_plain(tmp_path: Path) -> None:
    runner = CliRunner()
    proj = tmp_path / "p"
    proj.mkdir()
    assert (
        runner.invoke(cli, ["inject", str(proj), "--templates", "agents", "--no-backup"]).exit_code
        == 0
    )
    assert runner.invoke(cli, ["template", "remove", "agents", str(proj)]).exit_code == 0

    bad = tmp_path / "bad.toml"
    bad.write_text("schema_version = 999\n", encoding="utf-8")
    assert runner.invoke(cli, ["validate", str(bad)]).exit_code == int(ExitCode.DRIFT)
