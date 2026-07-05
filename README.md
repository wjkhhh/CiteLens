# agent-mini

agent-mini is a local-first Python RAG MCP Server project.

The current implementation has completed phase A and phase B: Python project skeleton, configuration loading, core contracts, pluggable interfaces, tests, and verification wiring. The MVP scope is defined in `docs/SPEC.md`.

## Install

Use the project virtual environment and install development dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The current `.venv` uses Python 3.11.7.

## Verify

Run the project verification entrypoint from PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\verify.ps1
```

Expected checks after development dependencies are installed:

- `ruff check .`
- `ruff format --check .`
- `pytest`
- `python -m build`

The script prefers `.venv\Scripts\python.exe` when it is runnable, then falls back to `python`.