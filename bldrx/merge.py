"""Deterministic file merge strategies, marker blocks, and unified diffs."""

from __future__ import annotations

import difflib
from collections import Counter
from pathlib import Path

from bldrx.errors import MergeError
from bldrx.models import MergeMode

_COMMENT_STYLES: dict[str, tuple[str, str]] = {
    ".html": ("<!-- ", " -->"),
    ".htm": ("<!-- ", " -->"),
    ".md": ("<!-- ", " -->"),
    ".xml": ("<!-- ", " -->"),
    ".svg": ("<!-- ", " -->"),
    ".js": ("// ", ""),
    ".mjs": ("// ", ""),
    ".cjs": ("// ", ""),
    ".ts": ("// ", ""),
    ".tsx": ("// ", ""),
    ".jsx": ("// ", ""),
    ".jsonc": ("// ", ""),
    ".go": ("// ", ""),
    ".rs": ("// ", ""),
    ".c": ("// ", ""),
    ".cpp": ("// ", ""),
    ".java": ("// ", ""),
    ".cs": ("// ", ""),
    ".kt": ("// ", ""),
    ".swift": ("// ", ""),
    ".css": ("/* ", " */"),
}

_COMMENTLESS_EXTENSIONS: frozenset[str] = frozenset({".json"})


def marker_pair(template_name: str, rel_path: str) -> tuple[str, str]:
    """Return comment-safe begin/end marker lines for a file extension."""
    suffix = Path(rel_path).suffix.lower()
    if suffix in _COMMENTLESS_EXTENSIONS:
        raise MergeError(
            f"Marker merge mode is not supported for commentless file type {suffix!r}: {rel_path}",
            hint="Use --merge-mode overwrite or skip for JSON files.",
        )
    prefix, close = _COMMENT_STYLES.get(suffix, ("# ", ""))
    begin = f"{prefix}bldrx:begin {template_name}{close}"
    end = f"{prefix}bldrx:end {template_name}{close}"
    return begin, end


def wrap_with_markers(rendered: str, template_name: str, rel_path: str) -> str:
    """Wrap rendered text in comment-safe begin/end marker lines."""
    begin, end = marker_pair(template_name, rel_path)
    norm = normalize_lf(rendered)
    body = norm if norm.endswith("\n") else f"{norm}\n"
    return f"{begin}\n{body}{end}\n"


def detect_line_ending(text: str) -> str:
    """Detect CRLF vs LF line endings in existing text."""
    return "\r\n" if "\r\n" in text else "\n"


def normalize_lf(text: str) -> str:
    """Normalize CRLF and CR line endings to LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _contains_line_block(existing: str, block: str) -> bool:
    needle = block.splitlines()
    if not needle:
        return True
    haystack = existing.splitlines()
    window = len(needle)
    return any(haystack[i : i + window] == needle for i in range(len(haystack) - window + 1))


def merge_text(
    existing: str,
    rendered: str,
    *,
    mode: MergeMode,
    template_name: str,
    rel_path: str,
) -> str:
    """Merge rendered template text into existing file text according to mode."""
    eol = detect_line_ending(existing)
    norm_existing = normalize_lf(existing)
    norm_rendered = normalize_lf(rendered)

    if mode is MergeMode.OVERWRITE:
        result = norm_rendered
    elif mode is MergeMode.SKIP:
        result = norm_existing
    elif mode is MergeMode.APPEND:
        if _contains_line_block(norm_existing, norm_rendered):
            result = norm_existing
        else:
            sep = "" if norm_existing.endswith("\n") or not norm_existing else "\n"
            result = f"{norm_existing}{sep}{norm_rendered}"
    elif mode is MergeMode.PREPEND:
        if _contains_line_block(norm_existing, norm_rendered):
            result = norm_existing
        else:
            sep = "" if norm_rendered.endswith("\n") or not norm_rendered else "\n"
            result = f"{norm_rendered}{sep}{norm_existing}"
    elif mode is MergeMode.MARKER:
        result = _merge_marker(norm_existing, norm_rendered, template_name, rel_path)
    else:
        result = _merge_patch(norm_existing, norm_rendered)

    return result.replace("\n", eol) if eol == "\r\n" else result


def _merge_marker(existing: str, rendered: str, template_name: str, rel_path: str) -> str:
    begin, end = marker_pair(template_name, rel_path)
    block = wrap_with_markers(rendered, template_name, rel_path)
    lines = existing.splitlines(keepends=True)

    begin_indices = [i for i, line in enumerate(lines) if line.strip() == begin]
    end_indices = [i for i, line in enumerate(lines) if line.strip() == end]

    if len(begin_indices) > 1 or len(end_indices) > 1:
        raise MergeError(f"Duplicate bldrx markers found in {rel_path}.")
    if len(begin_indices) != len(end_indices):
        raise MergeError(
            f"Unmatched bldrx marker in {rel_path}: both begin and end markers are required."
        )
    if begin_indices:
        b_idx = begin_indices[0]
        e_idx = end_indices[0]
        if e_idx < b_idx:
            raise MergeError(
                f"Malformed marker order in {rel_path}: end marker precedes begin marker."
            )
        return "".join(lines[:b_idx]) + block + "".join(lines[e_idx + 1 :])

    sep = "" if not existing or existing.endswith("\n") else "\n"
    return f"{existing}{sep}{block}"


def _merge_patch(existing: str, rendered: str) -> str:
    """Append missing line occurrences from rendered while preserving repeated lines."""
    remaining = Counter(existing.splitlines())
    missing_lines: list[str] = []
    for line in rendered.splitlines():
        if remaining[line] > 0:
            remaining[line] -= 1
        else:
            missing_lines.append(line)
    if not missing_lines:
        return existing
    sep = "" if not existing or existing.endswith("\n") else "\n"
    return f"{existing}{sep}" + "\n".join(missing_lines) + "\n"


def unified_diff_text(old: str, new: str, rel_path: str) -> str:
    """Return a clean unified diff string between old and new text."""
    old_lines = normalize_lf(old).splitlines(keepends=True)
    new_lines = normalize_lf(new).splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
        )
    )
