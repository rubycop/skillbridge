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
- **Agent's role:** the agent first proposed a hosted API with a key; I overruled it after re-reading
  the no-secrets rule and chose a local model. The agent checked the GPU (12 GB) and timed
  `qwen2.5:7b`: about 50 s on a cold start, 5-6 s warm, valid JSON both times.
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
- **Context:** an end-of-day review by the `python-idiom-reviewer` subagent found that keys like
  `react:1` survived a switch from "learn from scratch" to "bridge from Vue.js", so old progress
  silently ticked a lesson the user never did; and `?today=` on write endpoints let a client store any
  completion date.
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
- **Choice:** every action returns `_plan.html`; the full page includes the same template. Creating a
  profile is a plain POST + 303 redirect, so it works without JavaScript. Input errors come back as 422
  with the fragment, and an `htmx-config` meta tag lets htmx swap 422. htmx 2.0.11 is vendored.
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
- **Why:** the schema doubles as the validator, so there is one source of truth. With `qwen2.5:7b`
  live tests showed the model over-applying rules ("Docker must wait for Node.js") and leaving `order`
  null while agreeing in text. Fixes: `order` is required, and the graph computes the earliest order it
  allows for the skills the user names and puts it in the prompt; the model only judges and explains.
- **Agent's role:** the agent ran the live tests that exposed both model failures and changed the
  prompt and schema; the `llm-failure-tester` subagent attacked the failure paths.
- **Commits:** —
- **Looking back:** —

### D10. A user's order is stored, but every order is checked against the graph

- **When:** day 4
- **Area:** data, agent feature
- **Context:** a reorder agreed with the tutor has to persist, and a model can propose anything.
- **Options considered:** store fixed lesson positions; store a preferred skill order and re-derive.
- **Choice:** `Profile.order` holds skill ids. `analyze_gap` sorts by it, then `graph.order` pulls any
  ancestor back in front, so the graph has the last word. `order_problems` refuses proposals that
  drop, add or repeat skills or break a "builds on" rule, both for model proposals and on apply.
- **Why:** an order survives gap and goal changes (unknown skills fall in after it), and no client
  or model can store an order that breaks prerequisites. Trade-off: the new column needs a fresh
  `bridge.db` for databases created before day 4 (no migrations in a five-day build).
- **Agent's role:** the agent chose and implemented this within the day-4 plan I had approved
  ("argue order", reorder validated by the graph).
- **Commits:** —
- **Looking back:** —

## Anything else

Optional: known limitations, shortcuts you took because of the five-day window, or what you'd build next.
