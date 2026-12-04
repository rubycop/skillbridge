# Work log

Decisions that shaped the build, and why. Each `Dn` is tagged in the commits that carry it out
(`git log --grep="Decision: Dn" --oneline`).

## About your build

| | |
|---|---|
| Stack you built in | Python 3.12 (FastAPI, Jinja2 + HTMX, SQLModel) |
| Interface (API, CLI, UI, other) | Web UI (server-rendered + HTMX) and JSON API |
| Coding agent(s) and model(s) | Claude Code, Claude Opus 5.5 |
| LLM used in the agent feature | Local model via Ollama, deterministic fallback when unavailable |
| Extensions built, if any | LLM reading of a project description for implied skills (D11) |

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
- **Commits:** `f7381c6`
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
- **Commits:** `f7381c6`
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
- **Agent's role:** the agent first proposed a hosted API with a key; I overruled it (no-secrets rule).
  It then timed `qwen2.5:7b` on the 12 GB GPU: ~50 s cold, 5-6 s warm, valid JSON both times.
- **Commits:** `f7381c6`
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
- **Commits:** `3910ec5`
- **Looking back:** the sibling half was wrong and was replaced a day later by D5.

### D5. Transfer between related skills comes from small curated families, not graph siblings

- **When:** day 2
- **Area:** data
- **Context:** an API test showed knowing Vue.js made Node.js "short": both sit under JavaScript in the
  graph, next to TypeScript, jQuery, Jest and JSON. Sibling-ness in this graph says little.
- **Options considered:** keep graph siblings; ask the LLM; restrict siblings to deep levels of the
  graph; a small `families.json` of skills that solve the same problem.
- **Choice:** 16 families (SQL databases, frontend frameworks, cloud platforms, Java/C#/Kotlin, ...).
  The graph still drives ancestors and "you use a child of this skill" credit.
- **Why:** stays deterministic and reviewable in one file; a test checks every name exists in the graph.
  Trade-off: skills outside a family get no lateral credit until someone adds them.
- **Agent's role:** the agent caught the problem in its own test, proposed the options and wrote the
  file; I accepted families over LLM-decided transfer to keep D4's "LLM explains, never decides".
- **Commits:** `0cbeb1a`
- **Looking back:** —

### D6. The schedule is recomputed from today; missed days never become backlog

- **When:** day 2
- **Area:** architecture
- **Context:** the path must fit 20 minutes before standup and still work after a missed day.
- **Options considered:** store fixed dates per lesson and mark overdue ones; recompute from today.
- **Choice:** nothing stores dates except completions. Remaining lessons are laid out over weekdays from
  today, one per day; the plan reports how many study days were missed, without guilt or catch-up.
  `?today=` on the API lets the demo jump ahead in time.
- **Why:** no overdue state to keep in sync, and a change of goal or gap needs no rescheduling step.
  Trade-off: no "deadline" view; one lesson per day is fixed for now.
- **Agent's role:** the agent proposed both; I chose recompute.
- **Commits:** `0cbeb1a`
- **Looking back:** —

### D7. Lesson keys encode their content; only reads accept a client date

- **When:** day 2
- **Area:** data, security
- **Context:** the `python-idiom-reviewer` subagent found that keys like `react:1` survived a switch
  from "from scratch" to "bridge from Vue.js", silently ticking a lesson never done; and `?today=` on
  writes let a client store any completion date.
- **Options considered:** keep `skill:n` keys and migrate progress on change; keys with
  `skill:transfer:bridge:n`; for dates, trust the client vs. server date on writes.
- **Choice:** content-bearing keys (changed lessons count as `lost_done` in the diff, which compares
  key sets per skill), and `?today=` only on `GET /plan`.
- **Why:** no migration code, and the diff now reports "reshaped" skills honestly. Trade-off: a user who
  gains a related skill loses ticks on lessons that changed, which is the truthful outcome.
- **Agent's role:** the reviewer subagent reported 8 findings; the main agent applied all 8 and added
  tests for both bugs.
- **Commits:** `0cbeb1a`
- **Looking back:** —

### D8. One HTMX-swapped plan region; a plain form only to create a profile

- **When:** day 3
- **Area:** interface
- **Context:** gap edits, ticking a lesson, a goal change and a date preview all change the same
  plan: progress, today's session, the gap table, the dated path and the diff notice.
- **Options considered:** one fragment per widget with out-of-band swaps; re-render the whole page
  on every action; one `#plan` fragment that every action on the profile page swaps whole.
- **Choice:** every action returns `_plan.html`, which the full page also includes. Creating a profile
  is a plain POST + 303 redirect; input errors return 422 fragments (htmx 2.0.11, vendored).
- **Why:** one template, one render function, no state that can drift between widgets, and the web
  routes call the same services as the JSON API. Trade-off: a click re-renders a ~50-row table.
- **Agent's role:** the agent ran the ui-consistency phase first: the repo had no pages or theme, so
  the layout is a proposal (semantic elements, one CSS file of variables), not a copied pattern.
- **Commits:** `4598d3d`
- **Looking back:** —

### D9. The tutor explains and argues; the graph decides what is possible

- **When:** day 4
- **Area:** agent feature
- **Context:** the agent feature must be useful with a 7B local model and must survive the model
  being down, slow or wrong.
- **Options considered:** free-text answers parsed with regexes; `format: json` and hope; a JSON
  schema per answer, generated from the Pydantic model that also validates the reply.
- **Choice:** two calls, both on demand. "Explain" gives a transfer note and a 20-minute task for one
  gap skill. "Argue about the order" answers the user's objection and returns a recommended order.
  Every failure (connect, timeout, HTTP error, bad JSON, schema mismatch) becomes `Offline(reason)`, and
  a graph-only fallback answers instead, labelled "Tutor offline" with the reason. A model warm-up runs
  at startup because a cold start (~50 s) is longer than the 30 s request timeout.
- **Why:** the schema doubles as the validator. Live tests with `qwen2.5:7b` showed it over-applying
  rules and leaving `order` null while agreeing in text, so `order` is required and the graph puts
  the earliest order it allows for the named skills in the prompt; the model only judges.
- **Agent's role:** the agent ran the live tests that exposed both model failures and changed the
  prompt and schema; the `llm-failure-tester` subagent attacked the failure paths.
- **Commits:** `ba2fbe0`
- **Looking back:** —

### D10. A user's order is stored, but every order is checked against the graph

- **When:** day 4
- **Area:** data, agent feature
- **Context:** a reorder agreed with the tutor has to persist, and a model can propose anything.
- **Options considered:** store fixed lesson positions; store a preferred skill order and re-derive.
- **Choice:** `Profile.order` holds skill ids. `analyze_gap` sorts by it, then `graph.order` pulls any
  ancestor back in front, so the graph has the last word. `order_problems` refuses proposals that
  drop, add or repeat skills or break a "builds on" rule, both for model proposals and on apply.
- **Why:** an order survives gap and goal changes, and no client or model can store one that breaks
  prerequisites. Trade-off: databases from before day 4 must be recreated (no migrations).
- **Agent's role:** the agent chose this within the day-4 plan I had approved.
- **Commits:** `ba2fbe0`
- **Looking back:** —

### D11. Extension: the tutor reads a project for skills it implies; the user adds them

- **When:** day 5
- **Area:** agent feature
- **Context:** a project goal only counted skills named word for word, so "a mobile app with a
  Python backend" never brought in a mobile framework.
- **Options considered:** read the text at profile creation and store the result (a new column, so
  old databases break again); suggest on demand and add through the existing gap edits.
- **Choice:** a "Find skills the project implies" button on project goals. The model picks from the
  graph's 100 names; unknown, repeated, planned or known skills are dropped, at most 6 are kept, and
  each comes back as an "Add" button. Offline, only named skills count, and the reply says so.
- **Why:** no schema change, and the user decides, as with the order (D9). Trade-off: a description
  that names no skill at all is still refused at creation.
- **Agent's role:** I asked for this extension; the agent chose the on-demand design and tuned the
  prompt after live runs suggested C# for a Python backend and padded the reply.
- **Commits:** `4d41bc5`
- **Looking back:** —

## Anything else

- Transfer families cover 16 groups; other skills get no lateral credit.
- A project goal must name at least one graph skill; the tutor reads it only after creation.
- One lesson per weekday, no deadline view. Next: a pace setting and more curated families.
