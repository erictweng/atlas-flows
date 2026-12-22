"""Check a proposal (a planned module, not built yet) before it is drawn onto a real code map.

A proposal is one JSON file written from a spec. It holds no code: planned parts are boxes with a name, a job
and the spec words they come from, and planned flow steps are plain sentences. Every planned element quotes
the spec line it comes from (or says why it is assumed), and every point where it touches the real system
names a real file:line that this script reads. Nothing here runs the code.

    python plan/proposal_check.py --proposal <proposal.json> --host <real repo> --entries <entries.json> \\
        --spec-root <folder the spec paths start from> [--openapi <openapi.json>] [--json]

--openapi is the host API's own contract; types marked origin "api" are checked against it field by field.
A host made by plan/openapi_host.py carries its openapi.json, which is then used without the flag.

<entries.json> is the host's list_entries.py output. Exit 0 when clean, 1 with a list of problems.

The shape (keys not listed are ignored):

  name, title, status ("draft" | "ready"), branch (null until there is one)
  spec: ["mock-a/SPEC.md"]                                  paths under --spec-root
  parts: [{id, name, kind, summary, files?: [...], GROUND}]  kind: screen | client | service | store | test
                                                           files: the names the spec gives, shown as text only
  attachments: [{id, from: <part id>, route: "PATCH /x/{id}" (method + path as the spec writes them),
                 to: {file, line, text}, label, GROUND}]
  host_data: [{name: "Equipment.promised_delivery", file, line, text}]   what the host already holds
  flows: [{id, title, spec_flow: <number in the spec's Core flows>, level: full | short, reads: [...],
           writes: [...], why, GROUND, steps: [STEP, ...]}]
    why:           {text, user?, GROUND}                       why the flow exists, 12 words at most; user is a
                                                               name from overview.users. An assumed why counts
                                                               in the "assumed" total.
    STEP, planned: {part, layer, does, GROUND}                 a sentence, no code
    STEP, real:    {real: {file, line, text}, layer, does, attachment?}
    every STEP:    does is one sentence of 15 words at most; example? is one line of 14 words at most with
                   real-looking values ("120 of 400 m = 30% done"); picture? is a bar (plan/proposal_data.py).
                   A flow with a rule step (layer service) shows an example or a picture on one of its steps.
                   A flow over 8 steps is not a problem: it prints a note after the summary (consider splitting).
  sample: {name, note, values}                              one made-up row (plan/proposal_data.py)
  not_drawn: [{spec_flow, why}]                             spec flows deliberately left off the map
  questions: [{id, q, why, answer?}]                        open points, asked in one numbered message

  types, state, stores, unused, overview, and each step's in / out / uses / changes / store: the data side,
  described and checked in plan/proposal_data.py

  GROUND = {"source": "<spec path>:<line>", "quote": "<words copied from that line>"} or {"assumed": "<why>"}
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
import tempfile

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import list_entries  # noqa: E402
import proposal_data  # noqa: E402
from proposal_data import words  # noqa: E402
from verify import LAYERS, squash  # noqa: E402

PART_KINDS = {"screen", "client", "service", "store", "test"}
WRITE_LAYERS = {"store", "database"}
WHY_WORDS, DOES_WORDS, EXAMPLE_WORDS, MOST_STEPS = 12, 15, 14, 8


class Proposal:
    def __init__(self, data: dict, host: pathlib.Path, entries: list[dict], spec_root: pathlib.Path, openapi: dict | None = None):
        self.d, self.host, self.spec_root = data, host, spec_root
        if openapi is None and (pathlib.Path(host) / "openapi.json").is_file():
            openapi = json.loads((pathlib.Path(host) / "openapi.json").read_text())
        self.openapi = openapi
        self.entries = {e["id"]: e for e in entries}
        self.parts = {p.get("id"): p for p in data.get("parts", [])}
        self.attachments = {a.get("id"): a for a in data.get("attachments", [])}
        self.flows = data.get("flows", [])
        self.stats = {"quoted": 0, "assumed": 0}

    # -- helpers ------------------------------------------------------------------------------------------
    def grounded(self, where: str, item: dict) -> list[str]:
        """A planned element quotes its spec line, or says why it is assumed."""
        if item.get("assumed"):
            if len(squash(str(item["assumed"]))) < 6:
                return [f"{where}: 'assumed' says why in a few words"]
            self.stats["assumed"] += 1
            return []
        source, quote = item.get("source"), item.get("quote")
        if not source or not quote:
            return [f"{where}: needs source + quote from the spec, or 'assumed' with a reason"]
        path, _, line = str(source).rpartition(":")
        if path not in self.d.get("spec", []):
            return [f"{where}: source {source!r} is not one of the proposal's spec files {self.d.get('spec', [])}"]
        if not line.isdigit():
            return [f"{where}: source must be <spec path>:<line>, got {source!r}"]
        problem = line_problem(where, self.spec_root / path, int(line), quote, label=source)
        if problem:
            return [problem]
        self.stats["quoted"] += 1
        return []

    def real(self, where: str, spot: dict | None) -> list[str]:
        spot = spot or {}
        problem = line_problem(where, self.host / str(spot.get("file")), spot.get("line"), spot.get("text", ""),
                               label=f"{spot.get('file')}:{spot.get('line')}")
        return [problem] if problem else []

    def spec_flows(self) -> dict[int, str]:
        """The numbered items under the spec's '## Core flows' heading: {number: title}."""
        found = {}
        for name in self.d.get("spec", []):
            path = self.spec_root / name
            if not path.is_file():
                continue
            inside = False
            for line in path.read_text().split("\n"):
                if line.startswith("## "):
                    inside = line[3:].strip().lower().startswith("core flows")
                    continue
                match = re.match(r"(\d+)\.\s+\*\*(.+?)\*\*", line) if inside else None
                if match:
                    found[int(match.group(1))] = match.group(2).strip(" .")
        return found


def line_problem(where: str, path: pathlib.Path, line, text: str, label: str) -> str | None:
    """The same rule verify.py uses for traces: the words are on that line (spaces squashed)."""
    if not path.is_file():
        return f"{where}: no such file {label.rpartition(':')[0]!r}"
    lines = path.read_text().split("\n")
    if not isinstance(line, int) or not 1 <= line <= len(lines):
        return f"{where}: {label} is not a line of that file"
    if len(squash(str(text))) < 6:
        return f"{where}: quote at least 6 characters from {label}"
    if squash(str(text)) not in squash(lines[line - 1]):
        return f"{where}: {label} does not contain {text!r}. That line is: {lines[line - 1].strip()[:110]!r}"
    return None


# -- the checks: each returns a list of problems -----------------------------------------------------------
def check_shape(p: Proposal) -> list[str]:
    """Ids are unique, references resolve, steps sit in the files of their part."""
    problems = []
    for kind, items in (("part", p.d.get("parts", [])), ("attachment", p.d.get("attachments", [])),
                        ("flow", p.flows), ("question", p.d.get("questions", []))):
        seen = set()
        for item in items:
            iid = item.get("id")
            if not re.fullmatch(r"[a-z0-9-]+", str(iid)) or iid in seen:
                problems.append(f"{kind} {iid!r}: id must be unique, lowercase letters, digits and dashes")
            seen.add(iid)
    for part in p.parts.values():
        if part.get("kind") not in PART_KINDS:
            problems.append(f"part {part.get('id')}: kind must be one of {sorted(PART_KINDS)}")
        if not part.get("summary"):
            problems.append(f"part {part.get('id')}: says in a few words what it does (summary)")
    for f in {f for part in p.parts.values() for f in part.get("files", [])}:
        if sum(f in part.get("files", []) for part in p.parts.values()) > 1:
            problems.append(f"file {f} is in more than one part")
    for att in p.attachments.values():
        if att.get("from") not in p.parts:
            problems.append(f"attachment {att.get('id')}: from {att.get('from')!r} is not a part")
    for flow in p.flows:
        fid = flow.get("id")
        if flow.get("level") not in ("full", "short"):
            problems.append(f"flow {fid}: level must be 'full' or 'short'")
        why = flow.get("why")
        if not isinstance(why, dict) or not words(why.get("text") or ""):
            problems.append(f"flow {fid}: needs a `why`: one line on why the flow exists (why.text)")
        elif words(why["text"]) > WHY_WORDS:
            problems.append(f"flow {fid}: why.text is one line of at most {WHY_WORDS} words")
        steps = flow.get("steps", [])
        if any(s.get("layer") == "service" for s in steps) and not any(s.get("example") or s.get("picture") for s in steps):
            problems.append(f"flow {fid}: has a rule step (layer service), so one step shows an example or a picture")
        for n, step in enumerate(steps, 1):
            where = f"flow {fid} step {n}"
            if step.get("layer") not in LAYERS:
                problems.append(f"{where}: layer must be one of {sorted(LAYERS)}")
            if not step.get("does") or words(step["does"]) > DOES_WORDS:
                problems.append(f"{where}: `does` is one plain sentence of at most {DOES_WORDS} words")
            if "example" in step and (not isinstance(step["example"], str) or not words(step["example"])):
                problems.append(f"{where}: `example` is one line of real-looking values")
            elif "example" in step and words(step["example"]) > EXAMPLE_WORDS:
                problems.append(f"{where}: `example` is one line of at most {EXAMPLE_WORDS} words")
            if ("part" in step) == ("real" in step):
                problems.append(f"{where}: a step is either planned (part + sentence) or real (real: file, line, text)")
            elif "part" in step:
                if step["part"] not in p.parts:
                    problems.append(f"{where}: part {step['part']!r} is not a part")
                if "file" in step or "line" in step or "text" in step:
                    problems.append(f"{where}: a planned step has no code: give the part and a sentence, not a file or line")
            if step.get("attachment") and step["attachment"] not in p.attachments:
                problems.append(f"{where}: attachment {step['attachment']!r} is not an attachment")
        if not flow.get("steps"):
            problems.append(f"flow {fid}: has no steps")
    return problems


def check_grounded(p: Proposal) -> list[str]:
    """Every planned element quotes the spec, or is marked assumed with a reason."""
    problems = []
    for part in p.parts.values():
        problems += p.grounded(f"part {part.get('id')}", part)
    for att in p.attachments.values():
        problems += p.grounded(f"attachment {att.get('id')}", att)
    for flow in p.flows:
        problems += p.grounded(f"flow {flow.get('id')}", flow)
        if isinstance(flow.get("why"), dict):
            problems += p.grounded(f"flow {flow.get('id')} why", flow["why"])
        for n, step in enumerate(flow.get("steps", []), 1):
            if "part" in step:
                problems += p.grounded(f"flow {flow.get('id')} step {n}", step)
    return problems


def check_real(p: Proposal) -> list[str]:
    """Every point on the real system is a real line, and each route attachment names a real entry point:
    its method + path (as the spec writes it, parameter names may differ) matches exactly one host route by the
    same matching the code map uses for callers, and it lands on that route."""
    problems = []
    for att in p.attachments.values():
        aid = att.get("id")
        problems += p.real(f"attachment {aid}", att.get("to"))
        route = att.get("route")
        if not route:
            continue
        reached = sorted(route_matches(route, list(p.entries.values())))
        if len(reached) != 1:
            problems.append(f"attachment {aid}: {route!r} matches " + (f"{len(reached)} host routes {reached}" if reached else "no host route")
                            + " (method + path, e.g. PATCH /equipment/{tag})")
            continue
        entry = p.entries[reached[0]]
        att["host_route"] = entry["id"]
        to = att.get("to") or {}
        # the attachment lands on the route itself: its decorator lines or its body, up to the next entry point
        after = sorted(e["line"] for e in p.entries.values() if e["file"] == entry["file"] and e["line"] > entry["line"])
        last = after[0] - 2 if after else 10**9
        if to.get("file") != entry["file"] or not isinstance(to.get("line"), int) or not entry["line"] - 3 <= to["line"] <= last:
            problems.append(f"attachment {aid}: to {to.get('file')}:{to.get('line')} is not {route}, which is {entry['file']}:{entry['line']}")
    for flow in p.flows:
        for n, step in enumerate(flow.get("steps", []), 1):
            if "real" in step:
                problems += p.real(f"flow {flow.get('id')} step {n}", step["real"])
    for item in p.d.get("host_data", []):
        problems += p.real(f"host_data {item.get('name')}", item)
    return problems


def route_matches(route: str, entries: list[dict]) -> set[str]:
    """Which host routes a call to `METHOD /path/{param}` reaches, judged by list_entries.py's own caller matching
    (the line is made up here, inside this check, and never stored or shown)."""
    method, _, path = str(route).partition(" ")
    if not path.startswith("/"):
        return set()
    template = re.sub(r"\{[^}]*\}", lambda m: "${" + m.group(0)[1:-1] + "}", path)
    call = f"fetch(`${{BASE}}{template}`" + ("" if method.upper() == "GET" else f', {{ method: "{method.upper()}" }}') + ")"
    return calls_reached(call, [e for e in entries if e.get("kind") == "route"])


def calls_reached(call: str, entries: list[dict]) -> set[str]:
    """Which host routes list_entries.py would say this one line of front-end code calls."""
    copies = [dict(e) for e in entries]
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        (root / "web").mkdir()
        (root / "web/planned.ts").write_text(call + "\n")
        list_entries.callers(copies, [root / "web"], root)
    return {e["id"] for e in copies if e.get("web_calls")}


def check_crossings(p: Proposal) -> list[str]:
    """Where a flow goes from a planned step to real code, it says which attachment it crosses, and that
    attachment leaves from the part of the step before and lands in the file of the step after."""
    problems = []
    for flow in p.flows:
        steps = flow.get("steps", [])
        for n in range(1, len(steps)):
            before, step = steps[n - 1], steps[n]
            if "part" not in before or "real" not in step:
                continue
            where = f"flow {flow.get('id')} step {n + 1}"
            att = p.attachments.get(step.get("attachment"))
            if not att:
                problems.append(f"{where}: crosses from planned code into the host, so it names the attachment it uses")
            elif att.get("from") != before.get("part") or (att.get("to") or {}).get("file") != step["real"].get("file"):
                problems.append(f"{where}: attachment {att.get('id')} goes {att.get('from')} -> {(att.get('to') or {}).get('file')}, "
                                f"but this crossing goes {before.get('part')} -> {step['real'].get('file')}")
    return problems


def check_coverage(p: Proposal) -> list[str]:
    """Every attachment is crossed by a flow, every part is used by a flow, every spec flow is drawn or left
    out with a reason."""
    problems = []
    used_atts = {s.get("attachment") for f in p.flows for s in f.get("steps", [])}
    for aid in p.attachments:
        if aid not in used_atts:
            problems.append(f"attachment {aid}: no flow step crosses it")
    used_parts = {s.get("part") for f in p.flows for s in f.get("steps", [])}
    for pid, part in p.parts.items():
        if pid not in used_parts and part.get("kind") != "test":
            problems.append(f"part {pid}: no flow uses it (a test part may stand alone)")
    drawn = {f.get("spec_flow") for f in p.flows}
    left = {n.get("spec_flow"): n for n in p.d.get("not_drawn", [])}
    for number, title in p.spec_flows().items():
        if number in drawn:
            continue
        if number not in left:
            problems.append(f"spec flow {number} ({title}): no flow draws it, and not_drawn doesn't say why")
        elif len(squash(str(left[number].get("why", "")))) < 6:
            problems.append(f"spec flow {number} ({title}): not_drawn needs a reason")
    known = p.spec_flows()
    for flow in p.flows:
        if flow.get("spec_flow") not in known:
            problems.append(f"flow {flow.get('id')}: spec_flow {flow.get('spec_flow')!r} is not a numbered item under the spec's Core flows")
    return problems


def check_questions(p: Proposal) -> list[str]:
    """Questions say why they matter; a proposal marked ready has every question answered."""
    problems = []
    for q in p.d.get("questions", []):
        if not q.get("q") or not q.get("why"):
            problems.append(f"question {q.get('id')}: needs q and why")
        if p.d.get("status") == "ready" and not q.get("answer"):
            problems.append(f"question {q.get('id')}: the proposal is marked ready, but this has no answer")
    if p.d.get("status") not in ("draft", "ready"):
        problems.append("status must be 'draft' or 'ready'")
    return problems


CHECKS = [check_shape, check_grounded, check_real, check_crossings, check_coverage, *proposal_data.CHECKS, check_questions]


def check(data: dict, host: pathlib.Path, entries: list[dict], spec_root: pathlib.Path, openapi: dict | None = None) -> tuple[list[str], str]:
    p = Proposal(data, host, entries, spec_root, openapi)
    problems = [problem for run in CHECKS for problem in run(p)]
    crossing = sum(any("real" in s for s in f.get("steps", [])) for f in p.flows)
    summary = (f"proposal {data.get('name')}: {len(p.parts)} parts, {len(p.attachments)} attachments, {len(p.flows)} flows "
               f"({crossing} cross into the host), {p.stats.get('types', 0)} types ({p.stats.get('fields', 0)} fields), {p.stats['quoted']} quoted, {p.stats['assumed']} assumed, "
               f"{sum(not q.get('answer') for q in data.get('questions', []))} questions open: "
               + ("OK" if not problems else f"{len(problems)} problems"))
    return problems, summary


def notes(data: dict) -> list[str]:
    """Advice that is not a problem: printed after the summary, and the exit code stays the same."""
    return [f"note: flow {f.get('id')} has {len(f.get('steps', []))} steps (over {MOST_STEPS}: consider splitting)"
            for f in data.get("flows", []) if len(f.get("steps", [])) > MOST_STEPS]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proposal", required=True, type=pathlib.Path)
    ap.add_argument("--host", required=True, type=pathlib.Path, help="the real repo the proposal attaches to")
    ap.add_argument("--entries", required=True, type=pathlib.Path, help="the host's entries.json from list_entries.py")
    ap.add_argument("--spec-root", required=True, type=pathlib.Path, help="the folder the proposal's spec paths start from")
    ap.add_argument("--openapi", type=pathlib.Path, help="the host API's openapi.json, to check api types against")
    ap.add_argument("--json", action="store_true", help="print {problems, summary} as JSON")
    args = ap.parse_args()
    data = json.loads(args.proposal.read_text())
    problems, summary = check(data, args.host, json.loads(args.entries.read_text()), args.spec_root,
                              json.loads(args.openapi.read_text()) if args.openapi else None)
    if args.json:
        print(json.dumps({"problems": problems, "summary": summary, "notes": notes(data)}, indent=1))
    else:
        for problem in problems:
            print("  - " + problem)
        print(summary)
        for note in notes(data):
            print(note)
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
