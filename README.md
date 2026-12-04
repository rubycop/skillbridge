# SkillBridge — transfer-aware learning paths

**Stack:** Python 3.12 · FastAPI · Jinja2 + HTMX · SQLModel (SQLite) · Ollama (local LLM, optional)

SkillBridge takes a developer's current skills and a goal (a role, a project or a new stack) and returns
a learning path cut into 20-minute sessions. It uses the skill graph to skip or shorten what you
already know from a neighbouring technology, and a local LLM tutor that explains the transfer and
argues with you about the order of the steps. Without the LLM everything still works in offline mode.

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run uvicorn bridge.main:app --reload
```

Optional LLM: install [Ollama](https://ollama.com), pull a model and point SkillBridge at it.
No API keys are used or stored.

```sh
ollama pull <model>
BRIDGE_MODEL=<model> uv run uvicorn bridge.main:app --reload
```

## Tests

```sh
uv run pytest
```

The hackathon brief is in [CHALLENGE.md](CHALLENGE.md); decisions are in [.worklog/README.md](.worklog/README.md).
