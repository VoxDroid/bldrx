"""Strict 100.00% Line, Branch, Region, and Function coverage & hygiene gatekeeper."""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "bldrx"

_FORBIDDEN_COMMENT_RE = re.compile(
    r"#\s*(?:pragma:\s*no\s*(?:cover|branch)|type:\s*ignore|noqa|pyright:|cover:\s*off)\b",
    re.IGNORECASE,
)


def _iter_pkg_python_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(PKG_DIR.rglob("*.py")):
        if "templates" in path.relative_to(PKG_DIR).parts:
            continue
        files.append(path)
    return files


def check_hygiene() -> list[str]:
    """Ensure zero suppression comments exist anywhere in bldrx/."""
    violations: list[str] = []
    for path in _iter_pkg_python_files():
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT and _FORBIDDEN_COMMENT_RE.search(tok.string):
                violations.append(f"{rel}:{tok.start[0]} contains forbidden comment {tok.string!r}")
    return violations


def parse_lcov_functions(lcov_path: Path) -> dict[str, tuple[int, int]]:
    """Parse FNF/FNH per file from coverage.lcov."""
    stats: dict[str, tuple[int, int]] = {}
    current_file: str | None = None
    fnf = 0
    fnh = 0
    for line in lcov_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("SF:"):
            current_file = Path(line[3:]).as_posix()
            fnf = 0
            fnh = 0
        elif line.startswith("FNF:"):
            fnf = int(line[4:])
        elif line.startswith("FNH:"):
            fnh = int(line[4:])
        elif line == "end_of_record" and current_file is not None:
            stats[current_file] = (fnf, fnh)
            current_file = None
    return stats


def _node_executable_lines(nodes: list[ast.stmt], executable: set[int]) -> set[int]:
    lines: set[int] = set()
    for stmt in nodes:
        start = getattr(stmt, "lineno", None)
        end = getattr(stmt, "end_lineno", start)
        if start is not None and end is not None:
            for ln in range(start, end + 1):
                if ln in executable:
                    lines.add(ln)
    return lines


def compute_ast_functions(
    py_path: Path, executed_lines: set[int], executable_lines: set[int]
) -> tuple[int, int]:
    """Count total and covered function/method/lambda definitions via AST."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    total = 0
    covered = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            body_nodes = list(node.body)
            if (
                body_nodes
                and isinstance(body_nodes[0], ast.Expr)
                and isinstance(body_nodes[0].value, ast.Constant)
                and isinstance(body_nodes[0].value.value, str)
            ):
                body_nodes = body_nodes[1:]
            if not body_nodes:
                continue
            body_exec = _node_executable_lines(body_nodes, executable_lines)
            if not body_exec:
                continue
            total += 1
            if body_exec & executed_lines:
                covered += 1
        elif isinstance(node, ast.Lambda):
            start = node.lineno
            end = node.end_lineno or start
            span = {ln for ln in range(start, end + 1) if ln in executable_lines}
            if span:
                total += 1
                if span & executed_lines:
                    covered += 1
    return total, covered


def compute_ast_regions(
    py_path: Path, executed_lines: set[int], executable_lines: set[int]
) -> tuple[int, int]:
    """Count AST control-flow regions where every executable line in the region ran."""
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    total = 0
    covered = 0

    def _record(stmts: list[ast.stmt]) -> None:
        nonlocal total, covered
        region_lines = _node_executable_lines(stmts, executable_lines)
        if not region_lines:
            return
        total += 1
        if region_lines <= executed_lines:
            covered += 1

    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While)):
            _record(list(node.body))
            if node.orelse:
                _record(list(node.orelse))
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            _record(list(node.body))
        elif isinstance(node, ast.Try):
            _record(list(node.body))
            for handler in node.handlers:
                _record(list(handler.body))
            if node.orelse:
                _record(list(node.orelse))
            if node.finalbody:
                _record(list(node.finalbody))
        elif isinstance(node, ast.Match):
            for case in node.cases:
                _record(list(case.body))
    return total, covered


def _extract_int_set(mapping: dict[str, object], key: str) -> set[int]:
    raw = mapping.get(key, [])
    if not isinstance(raw, list):
        return set()
    return {item for item in raw if isinstance(item, int)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify 100.00% L/B/R/F coverage and hygiene.")
    parser.add_argument("--cov-json", type=Path, default=ROOT / "coverage.json")
    parser.add_argument("--cov-lcov", type=Path, default=ROOT / "coverage.lcov")
    args = parser.parse_args(argv)

    cov_json: Path = args.cov_json
    cov_lcov: Path = args.cov_lcov

    violations = check_hygiene()
    if violations:
        print("FAIL: Forbidden comments detected:")
        for v in violations:
            print(f"  - {v}")
        return 1

    if not cov_json.is_file() or not cov_lcov.is_file():
        print("FAIL: coverage.json and coverage.lcov must be generated before verification.")
        return 1

    raw_data: object = json.loads(cov_json.read_text(encoding="utf-8"))
    if not isinstance(raw_data, dict):
        print("FAIL: Invalid coverage.json payload.")
        return 1
    totals_raw = raw_data.get("totals")
    files_raw = raw_data.get("files")
    if not isinstance(totals_raw, dict) or not isinstance(files_raw, dict):
        print("FAIL: Missing totals or files in coverage.json.")
        return 1

    expected_pkg_files = {p.relative_to(ROOT).as_posix() for p in _iter_pkg_python_files()}
    json_files = {Path(k).as_posix() for k in files_raw}
    missing_from_json = sorted(expected_pkg_files - json_files)
    if missing_from_json:
        print(f"FAIL: Package files missing from coverage.json: {missing_from_json}")
        return 1

    lcov_stats = parse_lcov_functions(cov_lcov)
    missing_from_lcov = sorted(expected_pkg_files - set(lcov_stats))
    if missing_from_lcov:
        print(f"FAIL: Package files missing from coverage.lcov: {missing_from_lcov}")
        return 1

    covered_lines = int(totals_raw["covered_lines"])
    num_statements = int(totals_raw["num_statements"])
    covered_branches = int(totals_raw["covered_branches"])
    num_branches = int(totals_raw["num_branches"])
    excluded_lines = int(totals_raw.get("excluded_lines", 0))

    total_regions = 0
    covered_regions = 0
    total_funcs = 0
    covered_funcs = 0

    for rel_str in sorted(expected_pkg_files):
        fdata = files_raw[rel_str]
        if not isinstance(fdata, dict):
            continue
        executed = _extract_int_set(fdata, "executed_lines")
        missing = _extract_int_set(fdata, "missing_lines")
        executable = executed | missing
        py_path = ROOT / rel_str
        rtot, rcov = compute_ast_regions(py_path, executed, executable)
        ftot, fcov = compute_ast_functions(py_path, executed, executable)
        total_regions += rtot
        covered_regions += rcov
        total_funcs += ftot
        covered_funcs += fcov

    lcov_fnf = sum(v[0] for v in lcov_stats.values())
    lcov_fnh = sum(v[1] for v in lcov_stats.values())

    line_pct = 100.0 * covered_lines / num_statements if num_statements else 100.0
    branch_pct = 100.0 * covered_branches / num_branches if num_branches else 100.0
    region_pct = 100.0 * covered_regions / total_regions if total_regions else 100.0
    func_pct = 100.0 * covered_funcs / total_funcs if total_funcs else 100.0

    print(f"Lines:     {covered_lines}/{num_statements} ({line_pct:.2f}%)")
    print(f"Branches:  {covered_branches}/{num_branches} ({branch_pct:.2f}%)")
    print(f"Regions:   {covered_regions}/{total_regions} ({region_pct:.2f}%)")
    print(
        f"Functions: {covered_funcs}/{total_funcs} ({func_pct:.2f}%) [LCOV {lcov_fnh}/{lcov_fnf}]"
    )

    ok = (
        excluded_lines == 0
        and covered_lines == num_statements
        and covered_branches == num_branches
        and covered_regions == total_regions
        and covered_funcs == total_funcs
        and lcov_fnh == lcov_fnf
    )
    if not ok:
        print("FAIL: Coverage is below 100.00% or excluded lines were detected.")
        for rel_str in sorted(expected_pkg_files):
            fdata = files_raw[rel_str]
            if not isinstance(fdata, dict):
                continue
            missing_l = fdata.get("missing_lines", [])
            missing_b = fdata.get("missing_branches", [])
            if missing_l or missing_b:
                print(f"  {rel_str}: missing_lines={missing_l} missing_branches={missing_b}")
        return 1

    print("PASS: Exact 100.00% Line, Branch, Region, and Function coverage verified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
