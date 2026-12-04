---
description: Log a decision in .worklog/README.md and get its commit trailer
argument-hint: <short title of the decision>
---

Add a decision to `.worklog/README.md` for: $ARGUMENTS

1. Find the highest existing `### Dn.` heading under `## Decisions` and use n+1.
2. Append a block in the template's format (When, Area, Context, Options considered — at least two,
   Choice, Why, Agent's role, Commits, Looking back). Fill it from this conversation; keep each
   field to 1-3 lines. Leave `Commits` and `Looking back` as `—` until known.
   Write the day as "day N", where day 1 is 4 Dec 2026.
3. Do not commit. Print the trailer line to use, for example `Decision: D5`.
