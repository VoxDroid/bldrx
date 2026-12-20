"""Tests for planner, engine, registry, plugins, and telemetry."""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

import pytest
from bldrx.engine import (
    apply_templates,
    check_project,
    get_backups,
    get_template_files,
    init_project,
    install_user_template,
    remove_template_files,
    restore_project_backup,
    sync_project,
    uninstall_user_template,
    validate_template_dir,
)
from bldrx.errors import (
    ManifestError,
    MergeError,
    PluginError,
    TemplateNotFoundError,
    ValidationError,
)
from bldrx.models import ActionKind, DriftStatus, MergeMode
from bldrx.planner import plan_apply
from bldrx.plugins import (
    install_plugin,
    list_plugins,
    load_allowed_plugins,
    plugins_enabled,
    remove_plugin,
)
from bldrx.registry import (
    catalog_dir,
    catalog_info,
    publish_template,
    remove_from_catalog,
    search_catalog,
)
from bldrx.telemetry import is_enabled, record_event, set_enabled


def test_apply_plan_sync_drift_remove_and_binary_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLDRX_HOME", str(tmp_path / "home"))
    tpl_root = tmp_path / "tpls"
    my_tpl = tpl_root / "bin-tpl"
    my_tpl.mkdir(parents=True)
    (my_tpl / "data.bin").write_bytes(b"\x00\x01\x02\x03")
    (my_tpl / "note.txt.j2").write_text("hello {{ author_name }}\n", encoding="utf-8")

    proj = tmp_path / "proj"
    # Dry-run apply
    dry = apply_templates(
        proj, ["bin-tpl"], variables={"author": "Alice"}, dry_run=True, templates_dir=tpl_root
    )
    assert dry.dry_run is True
    assert not (proj / "note.txt").exists()

    # Real apply with license
    res = apply_templates(
        proj,
        ["bin-tpl"],
        variables={"author": "Alice"},
        license_id="MIT",
        templates_dir=tpl_root,
    )
    assert res.to_dict()["dry_run"] is False
    assert (proj / "data.bin").read_bytes() == b"\x00\x01\x02\x03"
    assert "Alice" in (proj / "note.txt").read_text(encoding="utf-8")
    assert (proj / "LICENSE").is_file()

    # Re-apply unchanged -> SKIP
    res_skip = apply_templates(
        proj, ["bin-tpl"], variables={"author": "Alice"}, templates_dir=tpl_root
    )
    assert all(a.kind is ActionKind.SKIP for a in res_skip.actions)

    # Modify both binary and text -> CONFLICT without --force
    (proj / "data.bin").write_bytes(b"\x00\xff")
    (proj / "note.txt").write_text("modified\n", encoding="utf-8")
    plan_conflict = plan_apply(
        proj, ["bin-tpl"], variables={"author": "Alice"}, templates_dir=tpl_root
    )
    assert plan_conflict.has_conflicts is True
    assert plan_conflict.counts()["conflict"] == 2
    with pytest.raises(MergeError):
        apply_templates(proj, ["bin-tpl"], variables={"author": "Alice"}, templates_dir=tpl_root)

    # SKIP mode on modified binary
    plan_skip_bin = plan_apply(
        proj,
        ["bin-tpl"],
        merge_mode=MergeMode.SKIP,
        variables={"author": "Alice"},
        templates_dir=tpl_root,
    )
    assert all(a.kind is ActionKind.SKIP for a in plan_skip_bin.actions)

    # Check drift (modified + missing)
    (proj / "LICENSE").unlink()
    report = check_project(proj, include_diff=True)
    assert report.has_drift is True
    statuses = {i.rel_path: i.status for i in report.items}
    assert statuses["note.txt"] is DriftStatus.MODIFIED
    assert statuses["LICENSE"] is DriftStatus.MISSING
    assert report.to_dict()["has_drift"] is True

    # Check drift without diff
    report_nodiff = check_project(proj, include_diff=False)
    assert all(i.diff == "" for i in report_nodiff.items)

    # Force overwrite updates binary + text and creates backup
    res_force = apply_templates(
        proj, ["bin-tpl"], variables={"author": "Alice"}, force=True, templates_dir=tpl_root
    )
    assert res_force.backup_id is not None
    backups = get_backups(proj)
    assert len(backups) == 2
    assert restore_project_backup(proj, res_force.backup_id)

    # Clean sync via .bldrx.toml
    init_project(
        proj,
        project_name="proj",
        templates=["bin-tpl"],
        license_id="MIT",
        variables={"author": "Alice"},
    )
    sync_res = sync_project(proj, force=True, templates_dir=tpl_root)
    assert len(sync_res.actions) == 3
    clean_report = check_project(proj, templates_dir=tpl_root)
    assert clean_report.has_drift is False

    # Remove template files (dry-run, real, and empty)
    assert len(remove_template_files(proj, "bin-tpl", dry_run=True)) == 2
    assert len(remove_template_files(proj, "bin-tpl", dry_run=False)) == 2
    assert remove_template_files(proj, "bin-tpl") == []


def test_install_uninstall_and_validate_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLDRX_HOME", str(tmp_path / "home"))
    src = tmp_path / "my_tpl"
    src.mkdir()
    (src / "template.toml").write_text("[template]\nname = 'my_tpl'\n", encoding="utf-8")
    (src / "hello.txt.j2").write_text("Hi {{ project_name }}", encoding="utf-8")

    # Directory install
    installed = install_user_template(src)
    assert installed.is_dir()
    assert get_template_files("my_tpl") == ["hello.txt.j2"]
    uninstall_user_template("my_tpl")

    # Zip archive install (single top-level dir)
    zpath = tmp_path / "archived.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("inner/hello.txt.j2", "Hi {{ project_name }}")
    installed_z = install_user_template(zpath)
    assert installed_z.name == "inner"

    # Tar archive install (flat files)
    tpath = tmp_path / "flat.tar.gz"
    with tarfile.open(tpath, "w:gz") as tf:
        tf.add(src / "hello.txt.j2", arcname="hello.txt.j2")
    installed_t = install_user_template(tpath)
    assert installed_t.name == "flat"

    # Error cases
    with pytest.raises(TemplateNotFoundError):
        install_user_template(tmp_path / "nope")
    with pytest.raises(TemplateNotFoundError):
        uninstall_user_template("never-installed")
    with pytest.raises(ValidationError):
        validate_template_dir(tmp_path / "not_a_dir")

    empty_tpl = tmp_path / "empty_tpl"
    empty_tpl.mkdir()
    with pytest.raises(ValidationError, match="no template files"):
        validate_template_dir(empty_tpl)

    bad_j2 = tmp_path / "bad_j2"
    bad_j2.mkdir()
    (bad_j2 / "broken.txt.j2").write_text("{% if unclosed %}", encoding="utf-8")
    with pytest.raises(ValidationError, match=r"broken\.txt\.j2"):
        validate_template_dir(bad_j2)


def test_registry_plugins_and_telemetry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLDRX_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("BLDRX_CATALOG_DIR", raising=False)
    assert catalog_dir().name == "catalog"
    monkeypatch.setenv("BLDRX_CATALOG_DIR", str(tmp_path / "cat"))
    assert catalog_dir() == (tmp_path / "cat").resolve()

    # Empty catalog search
    assert search_catalog() == []

    src = tmp_path / "sample_tpl"
    src.mkdir()
    (src / "a.txt").write_text("ok", encoding="utf-8")
    published = publish_template(src, name="sample")
    (tmp_path / "cat" / ".hidden").mkdir()
    assert len(search_catalog("sample")) == 1
    assert search_catalog("nomatch") == []
    assert catalog_info("sample").name == "sample"
    assert catalog_info("sample", verify=False).name == "sample"

    # Tamper published entry -> ManifestError
    (published / "a.txt").write_text("hacked", encoding="utf-8")
    with pytest.raises(ManifestError):
        catalog_info("sample", verify=True)

    remove_from_catalog("sample")
    with pytest.raises(TemplateNotFoundError):
        catalog_info("sample")
    with pytest.raises(TemplateNotFoundError):
        remove_from_catalog("sample")
    with pytest.raises(TemplateNotFoundError):
        publish_template(tmp_path / "missing_src")

    # Plugins
    assert list_plugins() == []
    assert plugins_enabled() is False
    assert load_allowed_plugins({"demo": "0" * 64}) == []

    pfile = tmp_path / "demo_plugin.py"
    pfile.write_text("VALUE = 42\n", encoding="utf-8")
    info = install_plugin(pfile, name="demo")
    assert len(list_plugins()) == 1

    monkeypatch.setenv("BLDRX_ENABLE_PLUGINS", "1")
    assert plugins_enabled() is True
    mods = load_allowed_plugins({"demo": info["sha256"]})
    assert len(mods) == 1 and mods[0].VALUE == 42

    with pytest.raises(PluginError, match="SHA-256 mismatch"):
        load_allowed_plugins({"demo": "0" * 64})
    with pytest.raises(PluginError, match="missing"):
        load_allowed_plugins({"ghost": "0" * 64})

    # Symlink plugin rejected on list, install, and load
    sym = tmp_path / "sym.py"
    sym.symlink_to(pfile)
    with pytest.raises(PluginError, match="symlink"):
        install_plugin(sym, name="symp")

    remove_plugin("demo")
    with pytest.raises(PluginError):
        remove_plugin("demo")
    with pytest.raises(PluginError):
        install_plugin(tmp_path / "not_py.txt")

    # Telemetry
    assert is_enabled() is False
    assert record_event("test", {"a": 1}) is False
    # Malformed telemetry.json returns False
    tstate = tmp_path / "home" / "telemetry.json"
    tstate.parent.mkdir(parents=True, exist_ok=True)
    tstate.write_text("{bad", encoding="utf-8")
    assert is_enabled() is False

    set_enabled(True)
    assert is_enabled() is True
    assert record_event("apply", {"n": 1}) is True
    set_enabled(False)
    assert is_enabled() is False


def test_custom_var_defaults_and_empty_lockfile_skip(tmp_path: Path) -> None:
    tpl_root = tmp_path / "tpls"
    t = tpl_root / "custom-vars"
    t.mkdir(parents=True)
    (t / "template.toml").write_text(
        '[template]\nname = "custom-vars"\n'
        '[vars.greeting]\ndefault = "bonjour"\n'
        '[vars.empty_default]\ndefault = ""\n',
        encoding="utf-8",
    )
    (t / "msg.txt.j2").write_text("{{ greeting }}\n", encoding="utf-8")

    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "msg.txt").write_text("bonjour\n", encoding="utf-8")
    # Existing identical file -> SKIP and lock_entries remains empty
    res = apply_templates(proj, ["custom-vars"], templates_dir=tpl_root)
    assert res.actions[0].kind is ActionKind.SKIP
