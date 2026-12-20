# Agent Guidelines for bldrx

- Maintain exact 100.00% Line, Branch, Region, and Function coverage (`python3 scripts/verify_coverage.py`).
- Keep `bldrx/` strictly typed (`mypy bldrx`) with zero `# type: ignore`, `# pragma: no cover`, or `# noqa` comments.
- Run `ruff check`, `ruff format --check`, `mypy bldrx`, `python3 scripts/ci_validate_templates.py`, and `pytest` before committing.
- Never include emojis in source code, CLI output, documentation, or commit messages.
- Sign all commits with GPG (`git commit -S`) on a feature branch before opening a pull request.
