"""Sandboxed Jinja2 rendering and deterministic merge strategy tests."""

from __future__ import annotations

import pytest
from bldrx.errors import MergeError, RenderError
from bldrx.merge import marker_pair, merge_text, unified_diff_text
from bldrx.models import MergeMode
from bldrx.renderer import render_rel_path, render_string


def test_renderer_strict_sandbox_and_size_cap() -> None:
    assert render_string("Hello {{ name }}!", {"name": "bldrx"}) == "Hello bldrx!"
    assert render_rel_path("src/{{ pkg }}/cli.py.j2", {"pkg": "demo"}) == "src/demo/cli.py"
    assert render_rel_path("plain.txt", {}) == "plain.txt"

    # Undefined variable blocked by StrictUndefined
    with pytest.raises(RenderError):
        render_string("{{ missing }}", {})

    # Sandbox blocks dunder SSTI
    with pytest.raises(RenderError):
        render_string("{{ ''.__class__.__mro__[1].__subclasses__() }}", {})

    # Output cap enforced
    with pytest.raises(RenderError, match="safety limit"):
        render_string("{{ 'x' * 50 }}", {}, max_output_bytes=10)


def test_marker_pairs_across_extensions() -> None:
    assert marker_pair("agents", "AGENTS.md") == (
        "<!-- bldrx:begin agents -->",
        "<!-- bldrx:end agents -->",
    )
    assert marker_pair("lint", "eslint.config.mjs") == (
        "// bldrx:begin lint",
        "// bldrx:end lint",
    )
    assert marker_pair("styles", "app.css") == (
        "/* bldrx:begin styles */",
        "/* bldrx:end styles */",
    )
    assert marker_pair("ci", "ci.yml") == (
        "# bldrx:begin ci",
        "# bldrx:end ci",
    )


def test_all_merge_modes_and_crlf_and_errors() -> None:
    # OVERWRITE + CRLF preservation
    assert (
        merge_text(
            "old\r\n", "new\n", mode=MergeMode.OVERWRITE, template_name="t", rel_path="a.txt"
        )
        == "new\r\n"
    )

    # SKIP
    assert (
        merge_text("keep\n", "new\n", mode=MergeMode.SKIP, template_name="t", rel_path="a.txt")
        == "keep\n"
    )

    # APPEND (idempotent + newline insertion)
    appended = merge_text(
        "line1", "line2\n", mode=MergeMode.APPEND, template_name="t", rel_path="a.txt"
    )
    assert appended == "line1\nline2\n"
    assert (
        merge_text(appended, "line2\n", mode=MergeMode.APPEND, template_name="t", rel_path="a.txt")
        == appended
    )

    # PREPEND (idempotent + newline insertion)
    prepended = merge_text(
        "body\n", "header", mode=MergeMode.PREPEND, template_name="t", rel_path="a.txt"
    )
    assert prepended == "header\nbody\n"
    assert (
        merge_text(prepended, "header", mode=MergeMode.PREPEND, template_name="t", rel_path="a.txt")
        == prepended
    )

    # MARKER (insert, then replace idempotently, plus without trailing newline)
    m1 = merge_text("top", "v1", mode=MergeMode.MARKER, template_name="t", rel_path="a.py")
    assert "# bldrx:begin t\nv1\n# bldrx:end t\n" in m1
    m2 = merge_text(m1, "v2\n", mode=MergeMode.MARKER, template_name="t", rel_path="a.py")
    assert "v2\n" in m2 and "v1" not in m2
    # Marker at EOF without trailing newline after end marker
    no_nl = "# bldrx:begin t\nold\n# bldrx:end t"
    assert "new\n" in merge_text(
        no_nl, "new", mode=MergeMode.MARKER, template_name="t", rel_path="a.py"
    )

    # Malformed marker order & unmatched markers
    with pytest.raises(MergeError, match="Malformed marker order"):
        merge_text(
            "# bldrx:end t\n# bldrx:begin t\n",
            "x",
            mode=MergeMode.MARKER,
            template_name="t",
            rel_path="a.py",
        )
    with pytest.raises(MergeError, match="Unmatched bldrx marker"):
        merge_text(
            "# bldrx:begin t\norphan\n",
            "x",
            mode=MergeMode.MARKER,
            template_name="t",
            rel_path="a.py",
        )

    # PATCH (idempotent line patch)
    p1 = merge_text("a\nb", "b\nc\n", mode=MergeMode.PATCH, template_name="t", rel_path="a.txt")
    assert p1 == "a\nb\nc\n"
    assert merge_text(p1, "b\nc\n", mode=MergeMode.PATCH, template_name="t", rel_path="a.txt") == p1

    # Unified diff
    diff = unified_diff_text("a\n", "b\n", "file.txt")
    assert "--- a/file.txt" in diff and "+b" in diff
