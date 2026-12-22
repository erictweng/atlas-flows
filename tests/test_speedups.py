"""Tests for the speed-up scripts: groups (waiting names, split full flows), review, run_workers, atlas_areas.

Run: python -m unittest discover -s tests      (Python 3.10+)
The atlas_areas tests need node and an Atlas clone: set ATLAS_CLONE=<clone at 1c027e4>, else they skip.
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import textwrap
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"

ROUTES = """\
from app import db

def get_things():
    rows = db.select("things")
    return rows

def add_thing(body):
    row = db.insert("things", body)
    return row

def remove_thing(thing_id):
    db.delete("things", thing_id)
    return None
"""
CLI = """\
import routes

def sync_command():
    routes.add_thing({"name": "synced"})
    print("done")
"""
ENTRIES = [
    {"id": "GET /things", "kind": "route", "file": "api/routes.py", "line": 3},
    {"id": "POST /things", "kind": "route", "file": "api/routes.py", "line": 7},
    {"id": "DELETE /things/{id}", "kind": "route", "file": "api/routes.py", "line": 11},
    {"id": "app sync", "kind": "command", "file": "api/cli.py", "line": 3},
]
ATLAS_HTML = '<script>const DATA={"nodes":[{"name":"things","kind":"table"},{"name":"Mailer","kind":"external"}]}</script>'


def step(layer, file, line, text, does="The thing is read from the table and passed on."):
    return {"layer": layer, "file": file, "line": line, "text": text, "does": does}


def short(tid, entry, line, text):
    return {"id": tid, "title": tid.replace("-", " ").capitalize(), "level": "short", "entries": [entry],
            "sentence": "A request comes in, the table changes, the result goes back.",
            "steps": [step("route", "api/routes.py", line, text), step("store", "api/routes.py", line + 1, text_after[line + 1]),
                      step("route", "api/routes.py", line + 2, text_after[line + 2])],
            "ends": {"tables": [{"name": "things", "how": "reads"}], "outside": [], "returns": "The rows."}}


text_after = {4: "rows = db.select", 5: "return rows", 8: "row = db.insert", 9: "return row", 12: "db.delete(", 13: "return None"}


def full(tid, entries):
    lines = [(3, "def get_things"), (4, "rows = db.select"), (5, "return rows"), (7, "def add_thing"), (8, "row = db.insert"), (9, "return row")]
    return {"id": tid, "title": "Sync", "level": "full", "entries": entries, "sentence": "The command adds a synced thing.",
            "steps": [step("command", "api/cli.py", 3, "def sync_command"), step("command", "api/cli.py", 4, "routes.add_thing")]
            + [step("service", "api/routes.py", n, t) for n, t in lines[3:]] + [step("command", "api/cli.py", 5, 'print("done")')],
            "ends": {"tables": [{"name": "things", "how": "writes"}], "outside": [], "returns": "Prints done."},
            "data": "the new thing", "contract": {"says": "No test found for this flow."},
            "failure": {"question": "What if the insert fails?", "answer": "The error goes up uncaught.", "file": "api/routes.py",
                        "line": 8, "text": "row = db.insert"}, "skipped": []}


def run(script, *args, check=True):
    done = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)], capture_output=True, text=True)
    if check and done.returncode:
        raise AssertionError(f"{script} {args} failed:\n{done.stdout}\n{done.stderr}")
    return done


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.repo, self.flows = self.tmp / "repo", self.tmp / "flows"
        (self.repo / "api").mkdir(parents=True)
        (self.repo / "api/routes.py").write_text(ROUTES)
        (self.repo / "api/cli.py").write_text(CLI)
        self.flows.mkdir()
        (self.flows / "entries.json").write_text(json.dumps(ENTRIES))
        (self.tmp / "atlas.html").write_text(ATLAS_HTML)

    def groups(self):
        return json.loads((self.flows / "groups.json").read_text())

    def write_groups(self, groups):
        (self.flows / "groups.json").write_text(json.dumps(groups))

    def write_traces(self):
        (self.flows / "routes.json").write_text(json.dumps({"traces": [
            short("list-things", "GET /things", 3, "def get_things"), short("add-thing", "POST /things", 7, "def add_thing"),
            short("remove-thing", "DELETE /things/{id}", 11, "def remove_thing")]}))
        (self.flows / "commands.json").write_text(json.dumps({"traces": [full("sync", ["app sync"])]}))

    def verify(self, *groups):
        return run("verify.py", "--flows", self.flows, "--repo", self.repo, *(groups or ["all"]), check=False)


class GroupsTest(Fixture):
    def test_names_wait_for_the_map_then_hand_made_groups_survive(self):
        out = run("make_groups.py", "--flows", self.flows, "--min", "1").stdout
        self.assertIn("waiting for the Atlas map", out)
        groups = self.groups()
        self.assertEqual(groups["_tables"], [])
        self.write_traces()
        result = self.verify("routes")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("names can't be checked yet", result.stdout)
        # The owner renames a group and picks a full flow while Atlas is still running.
        groups["things"] = groups.pop("routes")
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        self.write_groups(groups)
        run("make_groups.py", "--flows", self.flows, "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        self.assertNotIn("_names", groups)
        self.assertEqual(groups["_tables"], ["things"])
        self.assertEqual(groups["_outside"], ["Mailer"])
        self.assertIn("things", groups)
        self.assertEqual(groups["commands"]["full"][0]["title"], "Sync")
        # Names stay known on a later run without the map.
        run("make_groups.py", "--flows", self.flows)
        self.assertEqual(self.groups()["_tables"], ["things"])

    def test_new_and_gone_entry_points_are_followed(self):
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        entries = ENTRIES[1:] + [{"id": "PUT /things/{id}", "kind": "route", "file": "api/routes.py", "line": 11}]
        (self.flows / "entries.json").write_text(json.dumps(entries))
        out = run("make_groups.py", "--flows", self.flows).stdout
        self.assertIn("GET /things", out)
        groups = self.groups()
        self.assertNotIn("GET /things", groups["routes"]["entries"])
        self.assertEqual(groups["new"]["entries"], ["PUT /things/{id}"])

    def test_split_full_gives_each_full_flow_its_own_group_and_is_stable(self):
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        groups["routes"]["full"] = [{"title": "Add a thing", "entries": ["POST /things"]}]
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        self.write_groups(groups)
        run("make_groups.py", "--flows", self.flows, "--split-full")
        groups = self.groups()
        self.assertTrue(groups["_split_full"])
        self.assertEqual(groups["routes"]["entries"], ["GET /things", "DELETE /things/{id}"])
        self.assertEqual(groups["routes--add-a-thing"], {"area": "routes", "entries": ["POST /things"],
                                                         "full": [{"title": "Add a thing", "entries": ["POST /things"]}]})
        self.assertNotIn("commands", groups)  # every entry point of it went into its full flow
        self.assertEqual(groups["commands--sync"]["area"], "commands")
        before = (self.flows / "groups.json").read_text()
        run("make_groups.py", "--flows", self.flows)
        self.assertEqual((self.flows / "groups.json").read_text(), before)

    def test_split_groups_verify_and_build_under_their_area(self):
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        groups["_areas"]["commands"] = "Commands people run"
        self.write_groups(groups)
        run("make_groups.py", "--flows", self.flows, "--split-full")
        self.write_traces()
        (self.flows / "commands--sync.json").write_text((self.flows / "commands.json").read_text())
        (self.flows / "commands.json").unlink()
        result = self.verify()
        self.assertEqual(result.returncode, 0, result.stdout)
        sys.path.insert(0, str(SCRIPTS))
        import build_map  # noqa: E402

        (self.repo / ".atlas").mkdir()
        (self.repo / ".atlas/source.json").write_text(json.dumps({"api/routes.py": {}, "api/cli.py": {}}))
        traces = build_map.load_flows(self.flows, self.repo)
        self.assertEqual({t["id"]: t["area"] for t in traces}["sync"], "Commands people run")

    def test_skipped_must_be_a_list(self):
        # A string here crashed the page (t.skipped.map is not a function): verify.py stops it first.
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        self.write_groups(groups)
        self.write_traces()
        self.assertEqual(self.verify("commands").returncode, 0)
        bad = full("sync", ["app sync"])
        bad["skipped"] = "the retry path"
        (self.flows / "commands.json").write_text(json.dumps({"traces": [bad]}))
        result = self.verify("commands")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("skipped is a list of short strings", result.stdout)


class ReviewTest(Fixture):
    def setUp(self):
        super().setUp()
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        self.write_groups(groups)
        self.write_traces()

    def review(self, action, *groups, check=True):
        return run("review.py", "--flows", self.flows, "--repo", self.repo, action, *groups, check=check)

    def test_review_round_trip_and_stale_verdicts(self):
        self.assertIn("not reviewed yet", self.review("check", "routes", check=False).stdout)
        self.review("start", "routes")
        self.assertTrue((self.flows / "routes.traced.json").exists())
        self.assertIn("no verdict", self.review("check", "routes", check=False).stdout)
        self.assertNotEqual(self.review("stamp", "routes", check=False).returncode, 0)
        # The reviewer fixes one sentence and records verdicts.
        traces = json.loads((self.flows / "routes.json").read_text())
        traces["traces"][1]["steps"][1]["does"] = "A new row for the thing is written to the table."
        (self.flows / "routes.json").write_text(json.dumps(traces))
        verdicts = {"list-things": {"verdict": "ok"}, "add-thing": {"verdict": "fixed", "note": "step 2 said it reads; it writes"},
                    "remove-thing": {"verdict": "flagged", "note": ""}}
        (self.flows / "routes.review.json").write_text(json.dumps({"traces": verdicts}))
        self.review("stamp", "routes")
        out = self.review("check", "routes", check=False).stdout
        self.assertIn("needs a note", out)
        verdicts["remove-thing"]["note"] = "nothing calls this route"
        review = json.loads((self.flows / "routes.review.json").read_text())
        review["traces"]["remove-thing"]["note"] = "nothing calls this route"
        (self.flows / "routes.review.json").write_text(json.dumps(review))
        out = self.review("check", "routes").stdout
        self.assertIn("routes: reviewed (1 ok, 1 fixed, 1 flagged, 1 traces changed, 1 step sentences changed)", out)
        # Editing a trace after its review makes it stale.
        traces["traces"][0]["sentence"] = "Changed later."
        (self.flows / "routes.json").write_text(json.dumps(traces))
        out = self.review("check", "routes", check=False).stdout
        self.assertIn("list-things: changed after its review", out)

    def test_build_shows_verdicts_and_can_require_review(self):
        self.review("start", "routes")
        marks = {"traces": {t: {"verdict": "ok"} for t in ("list-things", "add-thing", "remove-thing")}}
        marks["traces"]["remove-thing"] = {"verdict": "flagged", "note": "nothing calls it"}
        (self.flows / "routes.review.json").write_text(json.dumps(marks))
        self.review("stamp", "routes")
        sys.path.insert(0, str(SCRIPTS))
        import build_map  # noqa: E402

        (self.repo / ".atlas").mkdir()
        (self.repo / ".atlas/source.json").write_text(json.dumps({"api/routes.py": {}, "api/cli.py": {}}))
        traces = {t["id"]: t for t in build_map.load_flows(self.flows, self.repo)}
        self.assertEqual(traces["remove-thing"]["review"], {"verdict": "flagged", "note": "nothing calls it"})
        self.assertNotIn("review", traces["sync"])
        required = {t["id"] for t in build_map.load_flows(self.flows, self.repo, require_review=True)}
        self.assertEqual(required, {"list-things", "add-thing", "remove-thing"})


FAKE_WORKER = textwrap.dedent("""\
    import json, pathlib, subprocess, sys, time
    role, group, flows, good, review_py, repo = sys.argv[1:7]
    flows = pathlib.Path(flows)
    attempts = flows / f"{group}.{role}.attempts"
    n = int(attempts.read_text()) + 1 if attempts.exists() else 1
    attempts.write_text(str(n))
    time.sleep(0.3)
    if role == "trace":
        data = json.loads((pathlib.Path(good) / f"{group}.json").read_text())
        if group == "routes" and n == 1:   # the first try leaves a wrong line
            data["traces"][0]["steps"][0]["line"] = 1
        (flows / f"{group}.json").write_text(json.dumps(data))
    else:
        run = lambda a: subprocess.run([sys.executable, review_py, "--flows", str(flows), "--repo", repo, a, group], check=True)
        run("start")
        review = json.loads((flows / f"{group}.review.json").read_text())
        for mark in review["traces"].values():
            mark["verdict"] = "ok"
        (flows / f"{group}.review.json").write_text(json.dumps(review))
        run("stamp")
""")


class WhyTest(ReviewTest):
    """A trace's why line: quoted from the repo, or marked inferred; never a bare claim."""

    def problems(self, why, *flags):
        data = json.loads((self.flows / "routes.json").read_text())
        data["traces"][0].pop("why", None)
        if why is not None:
            data["traces"][0]["why"] = why
        (self.flows / "routes.json").write_text(json.dumps(data))
        (self.repo / "NOTES.md").write_text("# Notes\nManagers approve changes before everyone sees them.\n")
        out = run("verify.py", "--flows", self.flows, "--repo", self.repo, "routes", *flags, check=False).stdout
        return [line for line in out.split("\n") if "why" in line]

    def test_quoted_inferred_and_refused(self):
        quoted = {"text": "Managers approve changes first.", "source": "NOTES.md:2", "quote": "Managers approve changes before everyone sees them."}
        self.assertEqual(self.problems(quoted), [])
        self.assertEqual(self.problems({"text": "Managers approve changes first.", "inferred": "the route's name and its checks"}), [])
        self.assertEqual(self.problems(None), [])  # optional unless asked for
        self.assertIn("needs `text`", self.problems(None, "--require-why")[0])
        self.assertIn("does not contain", self.problems({**quoted, "quote": "Anyone can approve changes."})[0])
        self.assertIn("has no line", self.problems({**quoted, "source": "NOTES.md:99"})[0])
        self.assertIn("at most 12 words", self.problems({**quoted, "text": " ".join(["word"] * 13)})[0])
        self.assertIn("inferred from", self.problems({"text": "Managers approve changes first."})[0])
        self.assertIn("not both", self.problems({**quoted, "inferred": "the route's name too"})[0])

    def test_adding_a_why_keeps_a_review_verdict(self):
        verdicts = {t: {"verdict": "ok"} for t in ("list-things", "add-thing", "remove-thing")}
        self.review("start", "routes")
        (self.flows / "routes.review.json").write_text(json.dumps({"traces": verdicts}))
        self.review("stamp", "routes")
        self.problems({"text": "People see their things.", "inferred": "the route's name"})
        self.assertIn("reviewed", self.review("check", "routes").stdout)
        data = json.loads((self.flows / "routes.json").read_text())
        data["traces"][0]["sentence"] += " More."
        (self.flows / "routes.json").write_text(json.dumps(data))
        self.assertNotEqual(self.review("check", "routes", check=False).returncode, 0)  # a real change still undoes it


class RunWorkersTest(Fixture):
    def test_tracers_then_reviewers_with_a_retry(self):
        run("make_groups.py", "--flows", self.flows, "--min", "1", "--atlas-html", self.tmp / "atlas.html")
        groups = self.groups()
        groups["commands"]["full"] = [{"title": "Sync", "entries": ["app sync"]}]
        self.write_groups(groups)
        good = self.tmp / "good"
        good.mkdir()
        self.write_traces()
        for name in ("routes.json", "commands.json"):
            (self.flows / name).rename(good / name)
        (self.flows / "BRIEF.md").write_text("brief")
        (self.flows / "REVIEW.md").write_text("review")
        (self.tmp / "worker.py").write_text(FAKE_WORKER)
        launcher = f"{sys.executable} {self.tmp / 'worker.py'} {{role}} {{group}} {{flows}} {good} {SCRIPTS / 'review.py'} {self.repo}"
        done = run("run_workers.py", "--flows", self.flows, "--repo", self.repo, "--launcher", launcher, "--jobs", "2", "--review")
        self.assertIn("every group passes", done.stdout)
        report = json.loads((self.flows / "run.json").read_text())
        runs = [(w["group"], w["role"], w["attempt"], w["ok"]) for w in report["workers"]]
        self.assertIn(("routes", "trace", 1, False), runs)
        self.assertIn(("routes", "trace", 2, True), runs)
        self.assertIn(("routes", "review", 1, True), runs)
        self.assertIn(("commands", "review", 1, True), runs)
        first = {(w["group"], w["role"]): w for w in report["workers"]}
        # commands' reviewer starts as soon as its tracer passes, while routes is still being retried.
        self.assertLess(first[("commands", "review")]["started"], first[("routes", "trace")]["ended"])
        # A second run has nothing left to do.
        again = run("run_workers.py", "--flows", self.flows, "--repo", self.repo, "--launcher", launcher, "--review")
        self.assertIn("already done, skipped: routes, commands", again.stdout)


ATLAS = os.environ.get("ATLAS_CLONE")


@unittest.skipUnless(ATLAS, "set ATLAS_CLONE to an Atlas clone to run the atlas_areas tests")
class AtlasAreasTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        repo = self.tmp / "repo"
        files = {"web/pages/home.ts": "// The home page.\nimport { list } from '../data/things';\nexport const home = () => list();\n",
                 "web/pages/thing.ts": "// One thing.\nimport { one } from '../data/things';\nexport const thing = () => one();\n",
                 "web/data/things.ts": "export const list = () => fetch('/api/things');\nexport const one = () => fetch('/api/one');\n",
                 "api/routes.py": "# The HTTP routes.\nfrom api import store\n",
                 "api/store.py": "# Reads and writes the things table.\n"}
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        (repo / ".atlas").mkdir()
        self.skeleton = repo / ".atlas/skeleton.json"
        self.skeleton.write_text(json.dumps({"name": "Things", "publish": False, "root": {"id": "world", "kind": "world", "name": "Things", "children": [
            {"id": "app", "kind": "system", "name": "Things", "summary": "Keeps a list of things", "children": [
                {"id": "web", "kind": "container", "name": "Website", "summary": "What people see", "area": True, "paths": ["web/**"]},
                {"id": "api", "kind": "container", "name": "Server", "summary": "The API", "paths": ["api/**"]}]}]},
            "links": [], "labels": [], "notes": {}}))
        self.work = self.tmp / "work"

    def areas(self, action, *more, check=True):
        return run("atlas_areas.py", action, *more, "--atlas", ATLAS, "--skeleton", self.skeleton, "--work", self.work, check=check)

    def part(self, children, notes=None):
        (self.work / "web.json").write_text(json.dumps({"children": children, "notes": notes or {}}))

    def test_split_check_merge(self):
        out = self.areas("split").stdout
        self.assertIn("web: 3 files, 1 without a summary", out)
        self.assertIn("**(an area)**", (self.work / "AREA.md").read_text())
        pages = {"id": "web-pages", "name": "Pages", "summary": "The screens", "paths": ["web/pages/**"]}
        data = {"id": "web-data", "name": "Data calls", "summary": "Calls the API", "paths": ["web/data/**"]}
        self.part([pages, data])
        out = self.areas("check", "web", check=False).stdout
        self.assertIn("web/data/things.ts has no summary", out)
        self.part([pages, data], {"web/data/things.ts": "Fetches things from the API."})
        self.assertIn("web: OK", self.areas("check", "web").stdout)
        out = self.areas("merge").stdout
        self.assertIn("0 unplaced", out)
        model = json.loads((self.skeleton.parent / "model.json").read_text())
        web = model["root"]["children"][0]["children"][0]
        self.assertEqual([c["id"] for c in web["children"]], ["web-pages", "web-data"])
        self.assertNotIn("area", web)
        self.assertNotIn("paths", web)

    def test_check_catches_stolen_unplaced_and_wordy_groups(self):
        self.areas("split")
        notes = {"web/data/things.ts": "Fetches things from the API."}
        greedy = {"id": "web-all", "name": "Everything", "summary": "All of it", "paths": ["**"]}
        self.part([greedy], notes)
        self.assertIn("takes api/routes.py from api", self.areas("check", "web", check=False).stdout)
        self.part([{"id": "web-pages", "name": "Pages", "summary": "The screens", "paths": ["web/pages/**"]}], notes)
        self.assertIn("web/data/things.ts is unplaced", self.areas("check", "web", check=False).stdout)
        self.part([{"id": "web-pages", "name": "All the pages of the site", "summary": "s", "paths": ["web/**"]},
                   {"id": "web-empty", "name": "Empty", "summary": "Nothing", "paths": ["web/nothing/**"]}], notes)
        out = self.areas("check", "web", check=False).stdout
        self.assertIn("name is 1 to 3 words", out)
        self.assertIn("web-empty owns no files", out)


if __name__ == "__main__":
    unittest.main()
