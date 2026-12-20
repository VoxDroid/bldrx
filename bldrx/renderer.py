"""Sandboxed Jinja2 template renderer with strict undefined variables and output caps."""

from __future__ import annotations

from collections.abc import Mapping

from jinja2 import StrictUndefined
from jinja2.sandbox import ImmutableSandboxedEnvironment

from bldrx.errors import RenderError

DEFAULT_MAX_OUTPUT_BYTES = 2 * 1024 * 1024


def create_environment() -> ImmutableSandboxedEnvironment:
    """Create a hardened sandboxed Jinja2 environment."""
    return ImmutableSandboxedEnvironment(
        undefined=StrictUndefined,
        autoescape=False,
        keep_trailing_newline=True,
    )


def render_string(
    source: str,
    context: Mapping[str, str],
    *,
    max_output_bytes: int = DEFAULT_MAX_OUTPUT_BYTES,
) -> str:
    """Render a Jinja2 template string safely with streaming size and sandbox enforcement."""
    env = create_environment()
    chunks: list[str] = []
    total_bytes = 0
    try:
        template = env.from_string(source)
        for piece in template.generate(**context):
            total_bytes += len(piece.encode("utf-8"))
            if total_bytes > max_output_bytes:
                raise RenderError(
                    f"Rendered output exceeds safety limit of {max_output_bytes} bytes.",
                    hint="Reduce template expansion size or split the template.",
                )
            chunks.append(piece)
    except RenderError:
        raise
    except Exception as exc:
        raise RenderError(f"Template rendering failed: {exc}") from exc
    return "".join(chunks)


def render_rel_path(rel_path: str, context: Mapping[str, str]) -> str:
    """Render Jinja2 placeholders in a relative path and strip a trailing .j2 suffix."""
    has_expr = "{{" in rel_path or "{%" in rel_path
    rendered = render_string(rel_path, context) if has_expr else rel_path
    if rendered.endswith(".j2"):
        rendered = rendered[:-3]
    return rendered
