"""Fold pg_dump's separate PRIMARY KEY / FOREIGN KEY constraints into each CREATE TABLE, so a tool that only
reads CREATE TABLE bodies (e.g. Atlas) sees keys and table links.

Usage: fold_pg_schema.py <pg_dump --schema-only -n public output> <out.sql>
"""

from __future__ import annotations

import re
import sys

text = open(sys.argv[1]).read()
tables: dict[str, list[str]] = {}
order: list[str] = []
for m in re.finditer(r"CREATE TABLE public\.(\w+) \(\n(.*?)\n\);", text, re.S):
    tables[m.group(1)] = [ln.rstrip(",") for ln in m.group(2).split("\n")]
    order.append(m.group(1))

alters = re.findall(
    r"ALTER TABLE ONLY public\.(\w+)\n\s+ADD CONSTRAINT \w+ (PRIMARY KEY|FOREIGN KEY) \(([^)]*)\)"
    r"(?: REFERENCES public\.(\w+)\(([^)]*)\))?",
    text,
)
pk = fk = 0
for table, kind, cols, ref_table, ref_cols in alters:
    if table not in tables:
        continue
    lines = tables[table]
    names = [c.strip() for c in cols.split(",")]
    if len(names) == 1:
        i = next((i for i, ln in enumerate(lines) if ln.strip().split(" ")[0].strip('"') == names[0]), None)
        if i is not None:
            lines[i] += " primary key" if kind == "PRIMARY KEY" else f" references public.{ref_table}({ref_cols})"
    else:
        lines.append(f"    {kind.lower()} ({cols})" + (f" references public.{ref_table}({ref_cols})" if ref_table else ""))
    pk += kind == "PRIMARY KEY"
    fk += kind == "FOREIGN KEY"

out = [
    "-- Schema snapshot after every migration ran (pg_dump --schema-only, keys folded into each table).",
    "-- Generated for a code map only; the migrations stay the source of truth.",
    "",
]
for t in order:
    out.append(f"create table public.{t} (\n" + ",\n".join(tables[t]) + "\n);\n")
open(sys.argv[2], "w").write("\n".join(out))
print(f"{len(order)} tables, {pk} primary keys, {fk} foreign keys folded")
