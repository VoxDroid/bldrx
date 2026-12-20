"""CLI output formatting, JSON envelopes, and color handling (zero emojis)."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import NoReturn

import click

from bldrx.errors import BldrxError, ExitCode

ENVELOPE_SCHEMA_VERSION = 1


@dataclass(frozen=True, slots=True)
class OutputConfig:
    """Global CLI output preferences."""

    json_mode: bool = False
    plain: bool = False
    color_mode: str = "auto"
    quiet: bool = False
    verbose: bool = False

    def use_color(self) -> bool:
        """Determine whether ANSI color should be emitted."""
        if self.json_mode or self.plain or self.color_mode == "never":
            return False
        if self.color_mode == "always":
            return True
        if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
            return False
        return sys.stdout.isatty()


def emit_json(
    *,
    command: str,
    ok: bool,
    exit_code: ExitCode,
    summary: str,
    data: object = None,
    dry_run: bool = False,
    errors: list[dict[str, str | int]] | None = None,
) -> None:
    """Write a canonical JSON response envelope to stdout."""
    envelope: dict[str, object] = {
        "schema_version": ENVELOPE_SCHEMA_VERSION,
        "command": command,
        "ok": ok,
        "dry_run": dry_run,
        "exit_code": int(exit_code),
        "summary": summary,
        "data": data if data is not None else {},
        "errors": errors or [],
    }
    click.echo(json.dumps(envelope, indent=2, sort_keys=True))


def emit_line(text: str, *, cfg: OutputConfig, fg: str | None = None, err: bool = False) -> None:
    """Emit a formatted line respecting quiet and color settings."""
    if cfg.quiet and not err:
        return
    if fg is not None and cfg.use_color():
        click.echo(click.style(text, fg=fg), err=err)
    else:
        click.echo(text, err=err)


def handle_error(exc: BldrxError, *, command: str, cfg: OutputConfig) -> NoReturn:
    """Render a domain error cleanly and exit with its POSIX exit code."""
    if cfg.json_mode:
        emit_json(
            command=command,
            ok=False,
            exit_code=exc.exit_code,
            summary=exc.message,
            errors=[exc.to_dict()],
        )
    else:
        emit_line(f"error [{exc.code}]: {exc.message}", cfg=cfg, fg="red", err=True)
        if exc.hint:
            emit_line(f"hint: {exc.hint}", cfg=cfg, fg="yellow", err=True)
    raise SystemExit(int(exc.exit_code))


def parse_var_pairs(pairs: tuple[str, ...]) -> dict[str, str]:
    """Parse repeatable KEY=VALUE CLI options into a dictionary."""
    result: dict[str, str] = {}
    for pair in pairs:
        if "=" not in pair:
            raise BldrxError(
                f"Invalid --var format: {pair!r}",
                hint="Use --var KEY=VALUE.",
            )
        key, value = pair.split("=", 1)
        key = key.strip()
        if not key:
            raise BldrxError(f"Empty variable name in --var {pair!r}")
        result[key] = value
    return result
