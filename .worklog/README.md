# Work log

Decisions that shaped the build, tagged in commits with `Decision: Dn`.

## About your build

| | |
|---|---|
| Stack you built in | Python 3.12 (FastAPI, Jinja2 + HTMX, SQLModel) |
| Interface (API, CLI, UI, other) | Web UI (server-rendered + HTMX) and JSON API |
| Coding agent(s) and model(s) | Claude Code (Claude Opus 5.5); Codex CLI (gpt-6.1-sol) for UI work |
| LLM used in the agent feature | Local model via Ollama, deterministic fallback when unavailable |
| Extensions built, if any | Project reading (D11), radar progress (D13), study links (D14), tutor chat (D15), profile deletion (D16), role search (D17) |

## Decisions

### D1. Python with FastAPI + HTMX, server-rendered UI

- **When / Area:** day 1 · architecture, interface
- **Context:** all five capabilities must be visible in a 3-minute recording, in a stack new to me.
- **Options considered:** JSON API with Swagger only; CLI with Typer + Rich; FastAPI + Jinja2 + HTMX.
- **Choice:** FastAPI serving a JSON API and Jinja2 pages with HTMX partials.
- **Why:** a UI shows the flow far better on video, and HTMX needs no JS build, so the logic stays in Python, which is what is judged. Trade-off: two response types per route group.
- **Agent's role:** proposed three interfaces; I picked this one. It scaffolded the uv project. - **Commits:** `f7381c6`

### D2. SQLite through SQLModel

- **When / Area:** day 1 · data
- **Context:** profiles, goals and progress must persist; judges run it locally.
- **Options considered:** JSON files; stdlib `sqlite3` with hand-written SQL; SQLModel on SQLite.
- **Choice:** SQLModel on a local, gitignored SQLite file.
- **Why:** zero setup, and the models double as Pydantic schemas. Trade-off: SQLModel hides some SQLAlchemy.
- **Agent's role:** suggested by the agent; accepted.
- **Commits:** `f7381c6`

### D3. Local LLM through Ollama, with a deterministic fallback

- **When / Area:** day 1 · agent feature
- **Context:** no keys may live in the repo, logs or data, and the agent feature is judged when the LLM fails.
- **Options considered:** hosted API with a key in an env var; local Ollama; both behind one interface.
- **Choice:** Ollama on localhost only; every tutor call has a graph-based fallback, shown as "offline".
- **Why:** no secret exists, so none can leak, and the app works fully without a model. Trade-off: a 7B local model is weaker than a hosted one.
- **Agent's role:** first proposed a hosted key; I overruled it. It timed `qwen2.5:7b`: ~50 s cold, 5-6 s warm.
- **Commits:** `f7381c6`

### D4. Transfer credit comes from the graph shape, not from the LLM

- **When / Area:** day 1 · data, architecture
- **Context:** "skip what you already know" needs a rule for which known skills shorten which new ones.
- **Options considered:** ask the LLM per skill; a hand-written similarity table; derive it from `parent_id`.
- **Choice:** a goal pulls in its ancestors; level >= 3 is skipped, 1-2 is short; a solid sibling or descendant makes a new skill short. The LLM explains transfer but never decides it.
- **Why:** deterministic, testable, offline. Trade-off: the graph is coarse, so some credits are rough.
- **Agent's role:** wrote the rules and tests; I chose graph-only over an LLM decision. - **Commits:** `3910ec5`
- **Looking back:** the sibling half was wrong and was replaced a day later by D5.

### D5. Lateral transfer comes from small curated families, not graph siblings

- **When / Area:** day 2 · data
- **Context:** knowing Vue.js made Node.js "short" because both sit under JavaScript in the graph.
- **Options considered:** keep siblings; ask the LLM; deep-level siblings only; a curated `families.json`.
- **Choice:** 16 families of skills that solve the same problem; the graph still drives ancestors.
- **Why:** deterministic and reviewable in one file; a test checks every name. Trade-off: skills outside a family get no lateral credit.
- **Agent's role:** caught the bug in its own test and proposed the options; I kept "LLM never decides".
- **Commits:** `0cbeb1a`

### D6. The schedule is recomputed from today; missed days never become backlog

- **When / Area:** day 2 · architecture
- **Context:** the path must fit 20 minutes a day and survive a missed day.
- **Options considered:** fixed dates per lesson with overdue state; recompute from today.
- **Choice:** only completions store dates; remaining lessons are laid over weekdays from today, and `?today=` on reads lets the demo jump ahead. A pure calendar projection groups those dates into Monday-first months; the Learning path List/Calendar switch persists locally after plan swaps, with a week agenda on phones and completed sessions on their recorded dates. Both layouts show three chips per day, with an accessible +N more / Show fewer toggle preserving every chip.
- **Why:** nothing to keep in sync after goal or gap changes. Trade-off: no deadline view.
- **Agent's role:** proposed both; I chose recompute.
- **Commits:** `0cbeb1a`

### D7. Lesson keys encode their content; only reads accept a client date

- **When / Area:** day 2 · data, security
- **Context:** the `python-idiom-reviewer` subagent found keys that survived a change of lesson content, silently ticking lessons never done, and `?today=` on writes letting clients forge completion dates.
- **Options considered:** migrate progress on change; content-bearing keys; trust client dates on writes.
- **Choice:** keys like `skill:transfer:bridge:n` (changed lessons count as `lost_done`), dates only on reads; topic completion writes only remaining lessons in one transaction and returns their exact keys for same-day Undo, preserving earlier completions.
- **Why:** no migration code, and the path diff reports reshaped skills honestly.
- **Agent's role:** the subagent reported 8 findings; the main agent fixed all 8 with tests.
- **Commits:** `0cbeb1a`

### D8. One HTMX-swapped plan region; a plain form only to create a profile

- **When / Area:** day 3 · interface
- **Context:** gap edits, ticking a lesson, goal changes and date previews all change the same plan.
- **Options considered:** a fragment per widget with out-of-band swaps; full reloads; one `#plan` fragment.
- **Choice:** every profile action returns `_plan.html`; creation is POST + 303; errors return 422 fragments.
- **Why:** one template and render path, no drift between widgets, same services as the JSON API. Trade-off: each click re-renders the whole plan.
- **Agent's role:** found no existing pages or theme, so it proposed the layout instead of copying one.
- **Commits:** `4598d3d`

### D9. The tutor explains and argues; the graph decides what is possible

- **When / Area:** day 4 · agent feature
- **Context:** the feature must be useful with a 7B model and survive it being down, slow or wrong.
- **Options considered:** free text parsed with regexes; `format: json`; a JSON schema per answer.
- **Choice:** "Explain" (transfer note + 20-minute task) and "Argue about the order", each validated by the Pydantic schema that generates its prompt. Any failure becomes `Offline(reason)` and a graph-only answer; a startup warm-up hides the cold start.
- **Why:** live runs showed the model leaving `order` null while agreeing, so `order` is required and the graph supplies the allowed orders; the model only judges.
- **Agent's role:** ran the live tests that exposed both failures; `llm-failure-tester` attacked the paths.
- **Commits:** `ba2fbe0`

### D10. A user's order is stored, but every order is checked against the graph

- **When / Area:** day 4 · data, agent feature
- **Context:** an agreed reorder must persist, and a model can propose anything.
- **Options considered:** fixed lesson positions; a preferred skill order re-derived each time.
- **Choice:** `Profile.order` holds skill ids; `order_problems` refuses proposals that drop, add, repeat skills or break a prerequisite, for model proposals and on apply.
- **Why:** orders survive gap and goal changes and never break prerequisites.
- **Agent's role:** chose this within the day-4 plan I approved.
- **Commits:** `ba2fbe0`

### D11. Extension: the tutor reads a project for skills it implies; the user adds them

- **When / Area:** day 5 · agent feature
- **Context:** project goals only counted skills named word for word.
- **Options considered:** read at creation and store the result; suggest on demand through gap edits.
- **Choice:** on demand: the model picks from the graph's names, at most 6, each offered as "Add".
- **Why:** no schema change, and the user decides, as with the order (D9).
- **Agent's role:** I asked for it; the agent chose the design and tuned the prompt after live runs.
- **Commits:** `4d41bc5`

### D12. One dark card design system, built by Codex and checked by Claude in a real browser

- **When / Area:** days 5-7 · interface, process
- **Context:** the first UI worked but read as forms and tables; the demo needs the path to be visual.
- **Options considered:** restyle in place; a reviewed HTML mockup first, then implementation.
- **Choice:** an approved mockup, then: Inter served locally with a content-versioned stylesheet, dark dot-grid cards, one 1200 px column with a sticky icon nav, a header with plain metrics and a keyboard-accessible saved-time explanation, a combined next-session + route card with padded compact timeline rows, a staged progress bar and a secondary double-check topic completion action, gap cards, a two-step setup wizard with star levels and instant validation, and notices above the cards. Open metric tooltips lift their card above siblings; the muted icon stays unfilled and the tooltip width is viewport-clamped.
- **Why:** routes, form fields and HTMX targets stayed unchanged, so tests guarded every restyle.
- **Agent's role:** Codex wrote each UI change from Claude's prompts; Claude ran ruff and pytest and drove headless Edge over CDP for every change, because Codex's sandbox could not open a browser. Claude also reverted a Codex edit that rewrote the challenge text. · **Commits:** tagged `Decision: D12`

### D13. The radar shows progress through each topic

- **When / Area:** day 6 · planner, interface
- **Context:** completing sessions changed nothing on the radar.
- **Options considered:** store earned proficiency; derive it from completions.
- **Choice:** pure `planner.earned_level`: start level (0 if unrated) moves to 5 in proportion to done lessons; known skills keep their level. All skills on one radar; Skill flow arrows turn green into done or known skills.
- **Why:** no stored state, so undo and path edits stay consistent.
- **Agent's role:** Codex implemented it; Claude checked 0 -> 1.5 after one of two sessions in the browser. · **Commits:** tagged `Decision: D13`

### D14. Every lesson links to official documentation, with measured reading times

- **When / Area:** day 6 · data, interface
- **Context:** tasks gave nothing to study from.
- **Options considered:** LLM-suggested links; a curated catalogue checked by tests.
- **Choice:** `resources.json`, 1-3 official links per skill (all 100 skills). Reading time comes from the page's word count / 230 wpm and is shown only when 2-30 minutes (66 of 100 links).
- **Why:** a model could invent URLs. Entry pages and script-rendered docs cannot be measured honestly, so they show no time rather than a guess.
- **Agent's role:** Codex drafted the catalogue; Claude fetched every URL (95 of 96 answer; MySQL blocks bots) and measured the pages. · **Commits:** tagged `Decision: D14`

### D15. Tutor answers are cached, and the tutor lives in a chat dialog

- **When / Area:** day 6 · agent feature
- **Context:** "Explain" regenerated on every click, and the tutor section took a full card.
- **Choice:** an in-process cache per profile and skill, including fallbacks, and a persistent chat dialog on the existing order endpoint; optional Add/Remove/Replace suggestions use pure graph validation, deterministic named-skill fallbacks, and gap edits (atomic replace), with stale controls hidden and older suggestions text-only.
- **Why:** repeat clicks cost no model call. Trade-off: the cache is lost on restart.
- **Agent's role:** Codex implemented it; Claude counted one request after three clicks. · **Commits:** tagged `Decision: D15`

### D16. Deleting a profile removes its rows explicitly

- **When / Area:** day 7 · data
- **Context:** SQLite foreign keys are off, so `ondelete="CASCADE"` never runs.
- **Options considered:** enable `PRAGMA foreign_keys`; delete child rows in the service.
- **Choice:** explicit deletes in one transaction, then clearing the profile's cached tutor notes, because SQLite can reuse the id for the next profile. Inline confirmation, no `window.confirm`.
- **Why:** no change to connection behaviour, and no orphaned progress (checked in the database).
- **Agent's role:** Claude flagged the cascade and id-reuse risks in the prompt; Codex implemented it. · **Commits:** tagged `Decision: D16`

### D17. Seventeen target roles from graph skills, seven shown as popular

- **When / Area:** day 7 · data, interface
- **Context:** only seven roles existed, all shown as cards.
- **Choice:** ten more roles using exact graph skill names (Database engineer instead of Security engineer: the graph has no security skills), a searchable role picker, and the original seven as cards.
- **Why:** a test checks every role skill exists and every role yields a plan.
- **Agent's role:** Codex chose the roles; I chose to add data rather than duplicate the cards. · **Commits:** tagged `Decision: D17`

### D18. Experience is the 1-5 skill level; years are retired

- **When / Area:** day 7 · data, API
- **Context:** each skill asked for both a level and years; years never affected the plan or the tutor.
- **Options considered:** keep a compact years field; hide it; drop it and treat the level as experience.
- **Choice:** five-star level per skill (Tried it, Basics, Solid, Strong, Expert); years removed from forms, models and API; a startup migration drops the old `profileskill.years` column.
- **Why:** one input per skill, and the level is what the planner uses to classify known and short skills. Old API payloads with `years` are still accepted and ignored.
- **Agent's role:** Claude raised that the challenge lists "experience"; I chose the level as its measure. · **Commits:** tagged `Decision: D18`

### D19. Started skills stay in front; tutor conversations persist per profile

- **When / Context:** day 7 - reordering displaced started lessons, and reloads erased tutor chat.
- **Choice:** pin started and finished skills in current order before graph ordering; use the same pure rule for proposals and writes.
- **Persistence:** store messages with source and proposal snapshot; show the last 50, with controls only on the newest matching reply; explicitly delete messages with the profile (D16).
- **Why:** progress stays continuous, prerequisites remain authoritative, and stale suggestions cannot be revived.
- **Agent's role:** Codex implemented both fixes with planner, web, API and UI regression checks.

## Anything else

- Transfer families cover 16 groups; other skills get no lateral credit.
- One lesson per weekday, no deadline view. Next: a pace setting and more curated families.
- Logs of both agents are in `.claude/logs/` and `.codex/logs/`, exported by `tools/export_logs.py`.
