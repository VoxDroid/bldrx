# Contributing to bldrx

## Development Setup

```bash
git clone https://github.com/VoxDroid/bldrx.git
cd bldrx
pip install -e ".[dev]"
```

## Required Quality Checks

Every pull request must pass all local and CI gates:

```bash
ruff check bldrx tests scripts
ruff format --check bldrx tests scripts
mypy bldrx
python3 scripts/ci_validate_templates.py
pytest --cov=bldrx --cov-branch --cov-report=json:coverage.json --cov-report=lcov:coverage.lcov
python3 scripts/verify_coverage.py
```

Exact 100.00% Line, Branch, Region, and Function coverage is required with zero `# pragma: no cover`, `# type: ignore`, or `# noqa` exemptions in `bldrx/`.
