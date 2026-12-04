# Work log

Record the decisions that shaped your solution, and why you made them. Pick real choices you had to weigh, not every small step. Judges and reviewers read this alongside your code, demo and agent files.

Keep it short: a few lines per field is enough. Don't put your name or other personal details in this file.

## Linking decisions to your git history

Every decision must be traceable in your commits. Follow these three rules:

1. **Give each decision an ID**: `D1`, `D2`, `D3`, and so on, in the order you make them.
2. **Log it when you make it.** Add the entry to this file in the same commit as the first code that carries the decision out, or in an earlier commit. Don't write the log at the end.
3. **Tag every commit that carries the decision out** with a trailer on the last line of the commit message:

   ```
   Add retry wrapper for outbound HTTP calls

   Decision: D4
   ```

   A commit that carries out more than one decision gets one trailer line per decision.

Don't squash, rebase or force-push your history, because that removes the link between this log and your code.

Check your links before you submit:

```
git log --grep="Decision: D4" --oneline
git log --oneline -- .worklog/README.md
```

The first command should list the commits for that decision. The second should show this file growing over the five days, not appearing in one commit at the end.

## About your build

| | |
|---|---|
| Stack you built in | Python 3.12 (FastAPI, Jinja2 + HTMX, SQLModel) |
| Interface (API, CLI, UI, other) | Web UI (server-rendered + HTMX) and JSON API |
| Coding agent(s) and model(s) | Claude Code, Claude Opus 5.5 |
| LLM used in the agent feature | Local model via Ollama, deterministic fallback when unavailable |
| Extensions built, if any | |

## Decisions

### D1. Python with FastAPI + HTMX, server-rendered UI

- **When:** day 1
- **Area:** architecture, interface
- **Context:** all five capabilities must be visible in a 3-minute screen recording, in a stack new to me.
- **Options considered:** JSON API with Swagger only; CLI with Typer + Rich; FastAPI + Jinja2 + HTMX pages.
- **Choice:** FastAPI serving both a JSON API and Jinja2 pages with HTMX partials.
- **Why:** a UI shows the flow far better on video than Swagger or a terminal, and HTMX needs no JS
  build, so all logic stays in Python, which is what is judged. Trade-off: two response types per route group.
- **Agent's role:** the agent proposed three interfaces; I picked this one. It scaffolded the uv project.
- **Commits:** —
- **Looking back:** —

### D2. SQLite through SQLModel

- **When:** day 1
- **Area:** data
- **Context:** profiles, goals, paths and progress must persist between runs; judges run it locally.
- **Options considered:** JSON files; stdlib `sqlite3` with hand-written SQL; SQLModel on SQLite.
- **Choice:** SQLModel on a local SQLite file (gitignored).
- **Why:** zero setup for whoever runs it, and SQLModel models double as Pydantic schemas for FastAPI.
  Trade-off: SQLModel is younger than plain SQLAlchemy and hides some of it.
- **Agent's role:** suggested by the agent; accepted.
- **Commits:** —
- **Looking back:** —

### D3. Local LLM through Ollama, with a deterministic fallback

- **When:** day 1
- **Area:** agent feature
- **Context:** the rules forbid keeping keys, tokens or `.env` values in the repo, logs or stored data,
  and the agent feature is judged including when the LLM call fails.
- **Options considered:** hosted API with a key in an OS env var; local Ollama; both behind one interface.
- **Choice:** Ollama on localhost only; every tutor call has a graph-based fallback and the UI shows "offline".
- **Why:** no secret exists anywhere, so none can leak. The fallback makes the app fully usable without
  any model, which is also the failure story. Trade-off: local models are weaker than hosted ones.
- **Agent's role:** the agent first proposed a hosted API with a key; I overruled it after re-reading
  the no-secrets rule and chose a local model.
- **Commits:** —
- **Looking back:** —

### D4. Transfer credit comes from the graph shape, not from the LLM

- **When:** day 1
- **Area:** data, architecture
- **Context:** "skip what you already know" needs a rule for which known skills shorten which new ones.
- **Options considered:** ask the LLM per skill; a hand-written similarity table; derive it from `parent_id`.
- **Choice:** a goal pulls in its ancestors; known level >= 3 is skipped, level 1-2 is short; a solid
  sibling (same parent) or a solid descendant makes a new skill short. Everything else is full.
- **Why:** deterministic, testable, works offline and on any skill the graph has. Trade-off: the graph is
  coarse (Kotlin sits under Android, Jest under JavaScript), so some credits are rough; the LLM tutor
  explains the transfer but never decides it.
- **Agent's role:** the agent wrote the rules and tests; I chose graph-only over an LLM decision.
- **Commits:** —
- **Looking back:** —

## Anything else

Optional: known limitations, shortcuts you took because of the five-day window, or what you'd build next.
