"""End-to-end CLI tests (plain, color, JSON envelopes, aliases, error codes, and subprocess)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from bldrx.cli import cli, main
from bldrx.cli.ui import OutputConfig, parse_var_pairs
from bldrx.errors import BldrxError, ExitCode
from click.testing import CliRunner


def test_output_config_and_var_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    assert OutputConfig(json_mode=True).use_color() is False
    assert OutputConfig(plain=True).use_color() is False
    assert OutputConfig(color_mode="never").use_color() is False
    assert OutputConfig(color_mode="always").use_color() is True
    monkeypatch.setenv("NO_COLOR", "1")
    assert OutputConfig(color_mode="auto").use_color() is False
    monkeypatch.delenv("NO_COLOR", raising=False)
    # In non-tty test runner, isatty() is False
    assert isinstance(OutputConfig(color_mode="auto").use_color(), bool)

    assert parse_var_pairs(("a=1", "b=2=3")) == {"a": "1", "b": "2=3"}
    with pytest.raises(BldrxError):
        parse_var_pairs(("no_equals",))
    with pytest.raises(BldrxError):
        parse_var_pairs(("=empty_key",))


def test_cli_global_flags_and_help(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    # No subcommand prints help
    res_help = runner.invoke(cli, [])
    assert res_help.exit_code == 0 and "Deterministic CLI scaffolder" in res_help.output

    # Version plain + JSON + quiet + color=always
    assert "bldrx 1.0.0" in runner.invoke(cli, ["--version"]).output
    v_json = json.loads(runner.invoke(cli, ["--json", "--version"]).output)
    assert v_json["ok"] is True and v_json["data"]["version"] == "1.0.0"
    assert runner.invoke(cli, ["-q", "--version"]).output == ""

    # Developer metadata & hidden --whoami
    assert "VoxDroid" in runner.invoke(cli, ["--developer-metadata"]).output
    w_json = json.loads(runner.invoke(cli, ["--json", "--whoami"]).output)
    assert w_json["data"]["author"] == "VoxDroid"


def test_cli_full_workflow_plain_and_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BLDRX_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("BLDRX_CATALOG_DIR", str(tmp_path / "catalog"))
    runner = CliRunner()

    # list templates & licenses (plain + JSON + alias)
    assert runner.invoke(cli, ["list"]).exit_code == 0
    assert runner.invoke(cli, ["ls", "--licenses"]).exit_code == 0
    lj = json.loads(runner.invoke(cli, ["--json", "list"]).output)
    assert len(lj["data"]["templates"]) >= 11
    llj = json.loads(runner.invoke(cli, ["--json", "list", "--licenses"]).output)
    assert "MIT" in llj["data"]["licenses"]

    # init (plain + JSON + error)
    proj = tmp_path / "app"
    assert (
        runner.invoke(
            cli,
            [
                "--color",
                "always",
                "init",
                str(proj),
                "--templates",
                "ci-python,agents",
                "--license",
                "MIT",
            ],
        ).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "init", str(proj), "--templates", "example-template"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["init", str(proj), "--var", "badvar"]).exit_code == int(
        ExitCode.ERROR
    )

    # new (dry-run + real + JSON + error)
    assert (
        runner.invoke(
            cli,
            [
                "new",
                "demo1",
                "--dest",
                str(tmp_path),
                "--templates",
                "example-template",
                "--dry-run",
            ],
        ).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli,
                [
                    "--json",
                    "new",
                    "demo2",
                    "--dest",
                    str(tmp_path),
                    "--templates",
                    "example-template",
                ],
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(
        cli, ["--json", "new", "demo3", "--dest", str(tmp_path), "--templates", "   "]
    ).exit_code == int(ExitCode.ERROR)

    # preview / diff (plain + diff + JSON + error)
    assert (
        runner.invoke(cli, ["preview", str(proj), "--templates", "example-template"]).exit_code == 0
    )
    assert (
        runner.invoke(
            cli, ["preview", str(proj), "--templates", "example-template", "--diff"]
        ).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "diff", str(proj), "--templates", "example-template"]
            ).output
        )["dry_run"]
        is True
    )
    assert runner.invoke(
        cli, ["preview", str(proj), "--templates", "missing-tpl"]
    ).exit_code == int(ExitCode.ERROR)

    # inject / add (plain + JSON + overwrite backup + error)
    assert (
        runner.invoke(cli, ["inject", str(proj), "--templates", "example-template"]).exit_code == 0
    )
    (proj / "README.md").write_text("changed\n", encoding="utf-8")
    assert (
        runner.invoke(
            cli, ["add", str(proj), "--templates", "example-template", "--force"]
        ).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "inject", str(proj), "--templates", "example-template", "--force"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["inject", str(proj), "--templates", "nonexistent"]).exit_code == int(
        ExitCode.ERROR
    )

    # check / status (clean + drift with --diff + JSON + error on bad lockfile)
    assert runner.invoke(cli, ["check", str(proj)]).exit_code == int(ExitCode.OK)
    assert json.loads(runner.invoke(cli, ["--json", "status", str(proj)]).output)["ok"] is True
    (proj / "README.md").write_text("drifted!\n", encoding="utf-8")
    res_drift = runner.invoke(cli, ["check", str(proj), "--diff"])
    assert res_drift.exit_code == int(ExitCode.DRIFT)
    (proj / ".bldrx.lock.json").write_text("{corrupt", encoding="utf-8")
    assert runner.invoke(cli, ["check", str(proj)]).exit_code == int(ExitCode.ERROR)

    # sync (plain + JSON + error)
    (proj / ".bldrx.lock.json").unlink()
    assert runner.invoke(cli, ["sync", str(proj), "--force"]).exit_code == 0
    assert json.loads(runner.invoke(cli, ["--json", "sync", str(proj)]).output)["ok"] is True
    assert runner.invoke(cli, ["sync", str(tmp_path / "no_cfg")]).exit_code == int(ExitCode.ERROR)

    # validate (config + template + JSON + error)
    assert runner.invoke(cli, ["validate", str(proj)]).exit_code == 0
    assert json.loads(runner.invoke(cli, ["--json", "validate", str(proj)]).output)["ok"] is True
    tpl_dir = tmp_path / "custom_tpl"
    tpl_dir.mkdir()
    (tpl_dir / "a.txt").write_text("ok", encoding="utf-8")
    assert runner.invoke(cli, ["validate", str(tpl_dir), "--template"]).exit_code == 0
    assert runner.invoke(cli, ["validate", str(tmp_path / "nope"), "--template"]).exit_code == int(
        ExitCode.DRIFT
    )

    # manifest create + verify (plain + JSON + tamper exit 2 + errors)
    assert runner.invoke(cli, ["manifest", "create", str(tpl_dir)]).exit_code == 0
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "manifest", "create", str(tpl_dir), "--hmac-key", "k"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["manifest", "create", str(tmp_path / "missing")]).exit_code == int(
        ExitCode.DRIFT
    )
    assert (
        runner.invoke(
            cli, ["manifest", "verify", str(tpl_dir), "--hmac-key", "k", "--require-signature"]
        ).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "manifest", "verify", str(tpl_dir), "--hmac-key", "k"]
            ).output
        )["ok"]
        is True
    )
    (tpl_dir / "a.txt").write_text("tampered", encoding="utf-8")
    assert runner.invoke(
        cli, ["manifest", "verify", str(tpl_dir), "--hmac-key", "k"]
    ).exit_code == int(ExitCode.DRIFT)
    assert runner.invoke(
        cli, ["manifest", "verify", str(tmp_path / "no_manifest")]
    ).exit_code == int(ExitCode.DRIFT)

    # template info / install / uninstall / remove
    assert runner.invoke(cli, ["template", "info", "python-cli"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "template", "info", "python-cli"]).output)["ok"]
        is True
    )
    assert runner.invoke(cli, ["template", "info", "unknown"]).exit_code == int(ExitCode.ERROR)
    assert (
        runner.invoke(cli, ["template", "install", str(tpl_dir), "--name", "my-custom"]).exit_code
        == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "template", "install", str(tpl_dir), "--name", "my-custom2"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["template", "install", str(tmp_path / "missing")]).exit_code == int(
        ExitCode.ERROR
    )
    assert runner.invoke(cli, ["template", "uninstall", "my-custom"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "template", "uninstall", "my-custom2"]).output)[
            "ok"
        ]
        is True
    )
    assert runner.invoke(cli, ["template", "uninstall", "missing"]).exit_code == int(ExitCode.ERROR)
    assert runner.invoke(cli, ["template", "remove", "ci-python", str(proj)]).exit_code == 0
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "template", "remove", "ci-python", str(proj), "--dry-run"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["template", "remove", "../evil", str(proj)]).exit_code == int(
        ExitCode.ERROR
    )

    # backups list + restore
    bl = json.loads(runner.invoke(cli, ["--json", "backups", "list", str(proj)]).output)
    assert runner.invoke(cli, ["backups", "list", str(proj)]).exit_code == 0
    bid = bl["data"]["backups"][0]["backup_id"]
    assert runner.invoke(cli, ["backups", "restore", bid, str(proj)]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "backups", "restore", bid, str(proj)]).output)[
            "ok"
        ]
        is True
    )
    assert runner.invoke(cli, ["backups", "restore", "nope", str(proj)]).exit_code == int(
        ExitCode.ERROR
    )

    # catalog publish / search / info / remove
    assert (
        runner.invoke(cli, ["catalog", "publish", str(tpl_dir), "--name", "cat-tpl"]).exit_code == 0
    )
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "catalog", "publish", str(tpl_dir), "--name", "cat-tpl2"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["catalog", "publish", str(tmp_path / "nope")]).exit_code == int(
        ExitCode.ERROR
    )
    assert runner.invoke(cli, ["catalog", "search", "cat"]).exit_code == 0
    assert json.loads(runner.invoke(cli, ["--json", "catalog", "search"]).output)["ok"] is True
    assert runner.invoke(cli, ["catalog", "info", "cat-tpl"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "catalog", "info", "cat-tpl"]).output)["ok"]
        is True
    )
    assert runner.invoke(cli, ["catalog", "info", "missing"]).exit_code == int(ExitCode.ERROR)
    assert runner.invoke(cli, ["catalog", "remove", "cat-tpl"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "catalog", "remove", "cat-tpl2"]).output)["ok"]
        is True
    )
    assert runner.invoke(cli, ["catalog", "remove", "missing"]).exit_code == int(ExitCode.ERROR)

    # plugin list / install / remove
    pfile = tmp_path / "plug.py"
    pfile.write_text("X = 1\n", encoding="utf-8")
    assert runner.invoke(cli, ["plugin", "install", str(pfile)]).exit_code == 0
    assert (
        json.loads(
            runner.invoke(
                cli, ["--json", "plugin", "install", str(pfile), "--name", "plug2"]
            ).output
        )["ok"]
        is True
    )
    assert runner.invoke(cli, ["plugin", "install", str(tmp_path / "bad.txt")]).exit_code == int(
        ExitCode.ERROR
    )
    assert runner.invoke(cli, ["plugin", "list"]).exit_code == 0
    assert json.loads(runner.invoke(cli, ["--json", "plugin", "list"]).output)["ok"] is True
    assert runner.invoke(cli, ["plugin", "remove", "plug"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "plugin", "remove", "plug2"]).output)["ok"] is True
    )
    assert runner.invoke(cli, ["plugin", "remove", "missing"]).exit_code == int(ExitCode.ERROR)

    # telemetry status / enable / disable
    assert runner.invoke(cli, ["telemetry", "status"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "telemetry", "status"]).output)["data"]["enabled"]
        is False
    )
    assert runner.invoke(cli, ["telemetry", "enable"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "telemetry", "enable"]).output)["data"]["enabled"]
        is True
    )
    assert runner.invoke(cli, ["telemetry", "disable"]).exit_code == 0
    assert (
        json.loads(runner.invoke(cli, ["--json", "telemetry", "disable"]).output)["data"]["enabled"]
        is False
    )

    # doctor
    assert runner.invoke(cli, ["doctor"]).exit_code == 0
    doc_json = json.loads(runner.invoke(cli, ["--json", "doctor"]).output)
    assert doc_json["data"]["bldrx_version"] == "1.0.0"

    # main() entrypoint coverage + real subprocess smoke test
    monkeypatch.setattr(sys, "argv", ["bldrx", "--version"])
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 0

    proc = subprocess.run(
        [sys.executable, "-m", "bldrx", "--json", "doctor"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(proc.stdout)["ok"] is True
