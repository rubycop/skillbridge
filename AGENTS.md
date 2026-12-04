# Agent rules for this repo

Bridge is a Python 3.12 service (FastAPI + Jinja2 + HTMX, SQLModel on SQLite) that builds
transfer-aware learning paths from the skill graph in `src/bridge/data/skills.json`.

## Rules

- Code, comments, docs and commit messages are in English.
- Never write secrets, tokens, `.env` values, local paths or emails into the repo, logs or the DB.
- Core logic (`graph.py`, `planner.py`) is pure: no I/O, no LLM, no web framework imports.
  The LLM lives only in `tutor.py`, and every tutor call has a deterministic fallback.
- Idiomatic Python is a judging criterion: type hints, dataclasses / Pydantic models,
  `StrEnum`, comprehensions over manual loops, small functions, no needless classes.
- Before each commit: `uv run ruff check src tests` and `uv run pytest` must pass.
- Decisions: log `Dn` in `.worklog/README.md` in the same commit as (or before) the first code
  that carries it out, and end such commits with a `Decision: Dn` trailer line (one per decision).
  Never squash, rebase or force-push.

## Commands

- `uv run pytest` — tests
- `uv run ruff format src tests && uv run ruff check --fix src tests` — format + lint
- `uv run uvicorn bridge.main:app --reload` — run the service
