"""Tests for manifest, config, lockfile, and template/license resolver."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from bldrx.config import (
    CONFIG_FILENAME,
    LOCK_FILENAME,
    load_config,
    load_lockfile,
    save_lockfile,
    write_config,
)
from bldrx.errors import ConfigError, ManifestError, TemplateNotFoundError
from bldrx.manifest import MANIFEST_FILENAME, create_manifest, load_manifest, verify_manifest
from bldrx.models import BldrxConfig, MergeMode
from bldrx.resolver import (
    canonical_template_name,
    list_licenses,
    list_templates,
    parse_template_metadata,
    resolve_license_file,
    resolve_template,
)


def test_manifest_create_verify_and_errors(tmp_path: Path) -> None:
    with pytest.raises(ManifestError):
        create_manifest(tmp_path / "missing")

    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "a.txt").write_text("alpha", encoding="utf-8")
    (pkg / "sub").mkdir()
    (pkg / "sub" / "b.txt").write_text("beta", encoding="utf-8")

    # Unsigned manifest
    m = create_manifest(pkg, write=True)
    assert len(m.entries) == 2
    assert m.to_dict()["algorithm"] == "sha256"
    res = verify_manifest(pkg)
    assert res.ok is True
    assert res.to_dict()["checked"] == 2

    # Require signature on unsigned fails
    res_req = verify_manifest(pkg, require_signature=True)
    assert res_req.ok is False and res_req.signature_valid is False

    # Signed manifest
    m_signed = create_manifest(pkg, hmac_key="secret-key", write=True)
    assert m_signed.hmac_sha256 is not None
    assert "hmac_sha256" in m_signed.to_dict()
    assert verify_manifest(pkg, hmac_key="secret-key", require_signature=True).ok is True

    # Signed manifest without key when signature required fails
    assert verify_manifest(pkg, require_signature=True).ok is False
    # Wrong key fails
    assert verify_manifest(pkg, hmac_key="wrong-key").ok is False

    # Modify, delete, add extra
    (pkg / "a.txt").write_text("tampered", encoding="utf-8")
    (pkg / "sub" / "b.txt").unlink()
    (pkg / "extra.txt").write_text("sneaky", encoding="utf-8")
    bad_res = verify_manifest(pkg, hmac_key="secret-key")
    assert bad_res.ok is False
    assert bad_res.modified == ("a.txt",)
    assert bad_res.missing == ("sub/b.txt",)
    assert bad_res.extra == ("extra.txt",)

    # Malformed manifest variants
    mpath = pkg / MANIFEST_FILENAME
    with pytest.raises(ManifestError):
        load_manifest(tmp_path / "nope.json")
    mpath.write_text("{bad json", encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest(mpath)
    mpath.write_text(json.dumps({"schema_version": 99}), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest(mpath)
    mpath.write_text(json.dumps({"schema_version": 1, "algorithm": "md5"}), encoding="utf-8")
    with pytest.raises(ManifestError):
        load_manifest(mpath)
    mpath.write_text(
        json.dumps({"schema_version": 1, "algorithm": "sha256", "entries": "bad"}), encoding="utf-8"
    )
    with pytest.raises(ManifestError):
        load_manifest(mpath)
    mpath.write_text(
        json.dumps({"schema_version": 1, "algorithm": "sha256", "entries": [{"path": "x"}]}),
        encoding="utf-8",
    )
    with pytest.raises(ManifestError):
        load_manifest(mpath)

    # write=False path
    m_mem = create_manifest(pkg, write=False)
    assert len(m_mem.entries) >= 1


def test_config_and_lockfile_roundtrip_and_validation(tmp_path: Path) -> None:
    cfg = BldrxConfig(
        schema_version=1,
        project_name="demo",
        templates=("ci-python", "github"),
        license_id="MIT",
        merge_mode=MergeMode.MARKER,
        variables={"author": "VoxDroid"},
        plugins_allow={"demo_plug": "a" * 64},
    )
    out = write_config(tmp_path, cfg)
    loaded = load_config(out)
    assert loaded == cfg
    assert loaded.to_dict()["project_name"] == "demo"

    # Config without optional sections
    cfg_min = BldrxConfig(schema_version=1, project_name="min")
    write_config(tmp_path, cfg_min)
    assert load_config(tmp_path / CONFIG_FILENAME).license_id is None

    # Error cases
    with pytest.raises(ConfigError):
        load_config(tmp_path / "missing.toml")

    bad_cases = [
        "not = [toml",
        "schema_version = 1\nunknown_key = 1\n",
        "schema_version = 2\n",
        "schema_version = 1\nproject = 'str'\n",
        "schema_version = 1\n[project]\nbad = 1\n",
        "schema_version = 1\ntemplates = 'str'\n",
        "schema_version = 1\n[templates]\nenabled = [1, 2]\n",
        "schema_version = 1\nmerge = 'str'\n",
        "schema_version = 1\n[merge]\nmode = 'invalid'\n",
        "schema_version = 1\nvars = 'str'\n",
        "schema_version = 1\nplugins = 'str'\n",
        "schema_version = 1\n[plugins]\nallow = 'str'\n",
    ]
    for content in bad_cases:
        p = tmp_path / "bad.toml"
        p.write_text(content, encoding="utf-8")
        with pytest.raises(ConfigError):
            load_config(p)

    # Lockfile
    assert load_lockfile(tmp_path) == {}
    save_lockfile(tmp_path, {"README.md": {"template": "agents", "sha256": "abc"}})
    assert load_lockfile(tmp_path)["README.md"]["template"] == "agents"

    # Malformed lockfile entry raises ConfigError
    lp = tmp_path / LOCK_FILENAME
    lp.write_text(json.dumps({"schema_version": 1, "files": {"bad": "x"}}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)
    lp.write_text("{bad", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)
    lp.write_text(json.dumps({"files": "not-a-dict"}), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_lockfile(tmp_path)


def test_resolver_precedence_aliases_metadata_and_licenses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLDRX_HOME", str(tmp_path / "home"))
    assert canonical_template_name("react-app") == "react-vite"
    assert canonical_template_name("ci") == "ci-python"

    # Override dir with custom template (no descriptor) + hidden dir + licenses dir + file
    override = tmp_path / "override"
    (override / "custom-no-toml").mkdir(parents=True)
    (override / "custom-no-toml" / "a.txt").write_text("hi", encoding="utf-8")
    (override / ".hidden").mkdir()
    (override / "stray_file.txt").write_text("x", encoding="utf-8")
    (override / "licenses" / "CUSTOM-1.0").mkdir(parents=True)
    (override / "licenses" / "CUSTOM-1.0" / "LICENSE").write_text("Custom", encoding="utf-8")
    (override / "licenses" / ".hidden").mkdir()
    (override / "licenses" / "stray.txt").write_text("x", encoding="utf-8")
    # Duplicate built-in name in override to test precedence dedupe
    (override / "agents").mkdir()
    (override / "agents" / "AGENTS.md").write_text("override", encoding="utf-8")

    meta = resolve_template("custom-no-toml", templates_dir=override)
    assert meta.source == "override"
    assert meta.to_dict()["name"] == "custom-no-toml"

    all_tpls = list_templates(templates_dir=override)
    names = {t.name for t in all_tpls}
    assert "custom-no-toml" in names and "python-cli" in names

    assert "CUSTOM-1.0" in list_licenses(templates_dir=override)
    assert resolve_license_file("CUSTOM-1.0", templates_dir=override).name == "LICENSE"
    assert resolve_license_file("MIT").name.startswith("LICENSE")

    with pytest.raises(TemplateNotFoundError):
        resolve_template("does-not-exist-xyz")
    with pytest.raises(TemplateNotFoundError):
        resolve_license_file("NO-SUCH-LICENSE")

    # Malformed template.toml cases
    bad_dir = tmp_path / "bad_tpl"
    bad_dir.mkdir()
    (bad_dir / "template.toml").write_text("bad = [", encoding="utf-8")
    with pytest.raises(ConfigError):
        parse_template_metadata(bad_dir, source="local")

    (bad_dir / "template.toml").write_text(
        "[options]\ndefault_merge_mode = 'bogus'\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        parse_template_metadata(bad_dir, source="local")

    # Non-list tags, non-dict var spec, and non-string default_merge_mode
    (bad_dir / "template.toml").write_text("[template]\ntags = 'not-a-list'\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        parse_template_metadata(bad_dir, source="local")
    (bad_dir / "template.toml").write_text("[vars]\nx = 'not-a-dict'\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        parse_template_metadata(bad_dir, source="local")
    (bad_dir / "template.toml").write_text(
        "[options]\ndefault_merge_mode = 123\n", encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        parse_template_metadata(bad_dir, source="local")


def test_resolver_non_dict_vars_table(tmp_path: Path) -> None:
    d = tmp_path / "tpl_nondict"
    d.mkdir()
    (d / "template.toml").write_text('vars = "not-a-table"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        parse_template_metadata(d, source="local")
