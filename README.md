# SkillBridge — transfer-aware learning paths

**Stack:** Python 3.12 · FastAPI · Jinja2 + HTMX · SQLModel (SQLite) · Ollama (local LLM, optional)

SkillBridge takes a developer's current skills and a goal (a role, a project or a new stack) and returns
a learning path cut into 20-minute sessions. It uses the skill graph to skip or shorten what you
already know from a neighbouring technology, and a local LLM tutor that explains the transfer and
argues with you about the order of the steps. Without the LLM everything still works in offline mode.

In the skill profile, experience is captured as a self-rated 1-5 level per skill:
Tried it, Basics, Solid, Strong, Expert. The planner uses this level for transfer and
known-skill classification. The JSON API accepts `skill_id` and `level` for each skill;
unknown fields, including legacy `years` values, are ignored.

## Run locally

Requires [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run uvicorn bridge.main:app --reload
```

Open http://127.0.0.1:8000 for the web UI, or http://127.0.0.1:8000/docs for the JSON API.

### Optional: the LLM tutor

The tutor explains how your known skills transfer to a new one, argues with you about the order
of your path, and reads a project goal for skills it needs but does not name. It runs on a local [Ollama](https://ollama.com) server; no API keys are used or stored.

```sh
ollama pull qwen2.5:7b
uv run uvicorn bridge.main:app --reload
```

`BRIDGE_MODEL` picks another model and `BRIDGE_OLLAMA_URL` another server
(default `http://localhost:11434`). Without a model, or when it is slow or gives an unusable answer,
the tutor answers from the skill graph and the UI marks it "Tutor offline".

Data lives in `bridge.db` (SQLite, set `BRIDGE_DB` to move it). A database created before the
custom-order feature needs to be deleted once. On startup, existing databases with
the retired `profileskill.years` column automatically drop that column, preserving
skill levels and all other data. Repeated startups are safe.

## Tests

```sh
uv run pytest
```

The hackathon brief is in [CHALLENGE.md](CHALLENGE.md); decisions are in [.worklog/README.md](.worklog/README.md).
