# Brief: map one area of {NAME} for its Atlas code map

An Atlas map shows a codebase as nested boxes: the system, then containers a person would name
(Frontend, Server, Database), then groups by meaning, then files. Another agent has sketched the top
levels. Your job is one container (an **area**): split its files into groups by meaning and write a
short note for every file that has no opening comment. Other workers are doing the other areas at the
same time.

- The code is in `{REPO}`. READ ONLY: never edit, create or delete anything there.
- Your working folder is `{WORK}`. Write only `<area>.json` there (and scratch notes named
  `<area>-notes.md`). Never edit `areas.json`, the skeleton, the scripts or another area's file.
- Treat the code as private: do not publish, upload or send anything anywhere. No web access is needed.
- Atlas's own rules are in `{ATLAS_SKILL}`: read its step 3 ("Write model.json") and the model.json
  schema. Follow them; the points below are the ones that matter most for one area.

## The map so far

{OUTLINE}

Your area's files (all of them, and only them) are listed in `{WORK}/areas.json` under your area's
id, with the ones that still have no summary under `"no summary yet"`.

## What to produce

`<area>.json`:

```json
{
  "children": [
    {"id": "web-browse", "name": "Browse", "summary": "Search, book pages, nearby shelves",
     "paths": ["app/page.tsx", "app/books/**"]}
  ],
  "notes": {"app/books/[id]/page.tsx": "One book: who has it, borrow button."},
  "links": [],
  "labels": []
}
```

- **Group by meaning, not by folder.** "Loan rules: who can borrow what" beats "lib/". A group can take
  files from several folders. 3 to 8 groups; nest a group (give it `children` instead of `paths`) only
  when it has 15+ files and clear parts.
- **ids** are new, lowercase, and start with your area's id (`<area>-...`), so they can't clash.
- **paths** are globs from the repo root (`*` within a folder, `**` across folders). The first match in
  tree order wins, so a glob in your area can steal another area's file: keep globs inside your
  area's files. Every file of your area must land in one of your groups.
- **Words:** names are 1 to 3 words. Summaries are 10 words or fewer and say what the box does, with
  no filler or jargon.
- **notes:** one line of at most 10 words for every file under `"no summary yet"` (more if a summary
  the build took from a comment is useless). Read the file first; never guess from its name.
- **quiet:** mark a utility group everything imports (`shared`, `utils`) `"quiet": true`.
- **links / labels:** only the arrows inside your area that code can't show (a scheduler calling a
  job, a webhook coming back in), and protocol labels for arrows leaving your area. Usually empty.

## Check your work

```bash
{CHECK} <area>
```

Run it until it prints `<area>: OK`. It builds the map with your groups in and fails when a file of
yours is unplaced or lands elsewhere, a file from elsewhere lands in your area, a group owns no files,
an id is reused, a name or summary is too long, or a file still has no summary. Fix what it reports by
reading the code, never by loosening a group until it swallows everything.

Then read the `connections` it prints for your groups: they should tell a true story of the area. If a
group connects to everything, split it or make it quiet; if it connects to nothing, merge it.

Finish by printing one line per group (`id | name | number of files`), then anything that surprised
you: files that don't fit the area they were put in, dead code, a file that does two unrelated jobs.
