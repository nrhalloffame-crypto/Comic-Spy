# Comic Spy production memory (Obsidian vault)

- `episodes/` holds one summary per episode (`CS-001.md`), with the episode and format IDs, tags, outcome, and links to the exact script, render and review revisions. Seven-day results are added once available.
- `lessons/` holds reusable lessons with their evidence and scope (`L-0007.md`), written from the database by
  `cs lessons` and `cs knowledge sync`. Lessons start as `status: draft`. Only lessons an editor has approved are
  indexed and used in agent briefings. Edit lessons with `cs lessons approve --text`, not in these files.

PostgreSQL remains the source of truth for status, revisions, rights and approvals.
