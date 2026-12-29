"""Tests for timeline.py on a small git repo built here (needs node and ATLAS_CLONE=<Atlas clone>).

Run: ATLAS_CLONE=<clone> python -m unittest tests.test_timeline -v
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
ATLAS = os.environ.get("ATLAS_CLONE", "")

MODEL = {"name": "Tiny", "publish": False, "exclude": ["tests/**", "**/__init__.py"], "root": {"id": "world", "kind": "world", "name": "Tiny", "children": [
    {"id": "app", "kind": "system", "name": "Tiny", "summary": "A tiny app", "children": [
        {"id": "web", "kind": "container", "name": "Web", "summary": "Pages", "paths": ["web/**"]},
        {"id": "api", "kind": "container", "name": "API", "summary": "Server", "paths": ["api/**"]}]}]},
    "links": [{"from": "web/c.ts", "to": "api/b.py", "label": "HTTPS"}], "notes": {}}


@unittest.skipUnless(ATLAS, "set ATLAS_CLONE to an Atlas clone to run the timeline tests")
class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp()) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "t@example.com")
        self.commit({"web/a.ts": "// Page A.\nexport const a = 1;\n"}, "Add page A")
        self.commit({"api/b.py": "# Server B.\nB = 2\n", "tests/test_b.py": "# test\n"}, "Add server B")
        self.commit({"docs/notes.md": "notes\n"}, "Docs only")
        # A PR on a branch: rename a.ts to c.ts and add d.ts that imports it; merged with --no-ff.
        self.git("checkout", "-q", "-b", "feat")
        self.git("mv", "web/a.ts", "web/c.ts")
        self.commit({"web/d.ts": "// Page D.\nimport { a } from './c';\nexport const d = a;\n"}, "Rename and add D")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "feat", "-m", "Merge pull request #7 from tester/feat", "-m", "Rename A to C, add D")
        self.git("rm", "-q", "api/b.py")
        self.git("commit", "-q", "-m", "Remove server B")
        self.commit({"api/e.py": "# Server E.\nE = 5\n"}, "Add server E")
        # Files Atlas leaves off the map: an excluded name, a TypeScript declaration, a root file no box claims.
        self.commit({"api/__init__.py": "\n", "web/types.d.ts": "export type T = 1;\n", "x.ts": "// X.\nexport const x = 1;\nexport const y = 2;\n"},
                    "Add files off the map")
        # One commit: x.ts moves onto the map, c.ts moves to api/ and a new, different web/c.ts takes its place.
        self.git("mv", "x.ts", "web/x.ts")
        self.git("mv", "web/c.ts", "api/c.ts")
        self.git("config", "user.name", "T. Ester")
        self.git("config", "user.email", "T@Example.com")
        self.commit({"web/c.ts": "// The new C, nothing like the old one.\nexport function a() {\n  return 3;\n}\nexport const z = 0;\n"},
                    "Shuffle files")
        (self.repo / ".atlas").mkdir()
        (self.repo / ".atlas/model.json").write_text(json.dumps(MODEL))
        self.flows = self.repo.parent / "flows"
        self.flows.mkdir()
        (self.flows / "groups.json").write_text(json.dumps({"_tables": [], "_outside": [], "g": {"entries": [], "full": []}}))
        step = lambda f: {"file": f, "line": 1, "text": "x", "does": "x", "layer": "route"}  # noqa: E731
        (self.flows / "g.json").write_text(json.dumps({"traces": [{"id": "d-flow", "steps": [step("web/d.ts"), step("web/c.ts")]},
                                                                  {"id": "e-flow", "steps": [step("api/e.py"), step("docs/notes.md")]}]}))
        run = subprocess.run([sys.executable, str(SCRIPTS / "timeline.py"), "--atlas", ATLAS, "--repo", str(self.repo),
                              "--flows", str(self.flows), "--out", str(self.repo.parent / "t.json")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.out = run.stdout
        self.frames = json.loads((self.repo.parent / "t.json").read_text())["frames"]

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def commit(self, files, message):
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def test_one_frame_per_first_parent_commit_with_pr_titles(self):
        self.assertEqual([f["title"] for f in self.frames],
                         ["Add page A", "Add server B", "Docs only", "Rename A to C, add D", "Remove server B", "Add server E",
                          "Add files off the map", "Shuffle files"])
        self.assertEqual([f["pr"] for f in self.frames], [None, None, None, 7, None, None, None, None])

    def test_boxes_are_born_and_emptied(self):
        self.assertEqual([f["alive"] for f in self.frames],
                         [{"web": 1}, {"api": 1, "web": 1}, {"api": 1, "web": 1}, {"api": 1, "web": 2}, {"web": 2}, {"api": 1, "web": 2},
                          {"api": 1, "web": 2}, {"api": 2, "web": 3}])
        self.assertEqual([f["born"] for f in self.frames], [["web"], ["api"], [], [], [], [], [], []])
        self.assertEqual(self.frames[6]["changed"], {})  # __init__.py, .d.ts and an unclaimed root file don't count
        self.assertEqual(self.frames[4]["emptied"], ["api"])
        self.assertEqual(self.frames[2]["changed"], {})  # docs and tests aren't on the map
        self.assertEqual(self.frames[1]["changed"], {"api": {"add": 2, "del": 0, "files": 1}})

    def test_files_and_arrows(self):
        merge = self.frames[3]
        self.assertEqual(sorted(merge["files_born"]), ["f:web/c.ts", "f:web/d.ts"])
        self.assertIn(["f:web/d.ts", "f:web/c.ts"], merge["arrows_add"])  # the import arrives with the PR
        self.assertEqual(self.frames[0]["files_born"], [])  # a.ts isn't on today's map: it counts, but has no box
        self.assertEqual(self.frames[5]["files"], 3)
        self.assertEqual(self.frames[5]["lines"], 2 + 3 + 2)  # c.ts, d.ts, e.py
        last = self.frames[-1]
        self.assertEqual(sorted(last["files_born"]), ["f:api/c.ts", "f:web/x.ts"])  # web/c.ts was alive already
        # x.ts came from off the map: its 3 lines are counted from the file, not lost with its history
        self.assertEqual(last["lines"], 5 + 3 + 3 + 2 + 2)  # web/c.ts, d.ts, x.ts, api/e.py, api/c.ts

    def test_flows_born_when_all_their_files_exist(self):
        self.assertEqual([f["flows_born"] for f in self.frames], [[], [], [], ["d-flow"], [], ["e-flow"], [], []])

    def test_self_check_stops_on_a_history_that_does_not_add_up(self):
        sys.path.insert(0, str(SCRIPTS))
        import timeline  # noqa: E402

        data = timeline.atlas_data(pathlib.Path(str(ATLAS)), self.repo)
        log = timeline.first_parent_log(self.repo)
        data["history"]["commits"][5]["files"] = []  # pretend e.py was never added
        with self.assertRaises(SystemExit) as stop:
            timeline.build(data, log, {})
        self.assertIn("missing ['api/e.py']", str(stop.exception))

    def test_one_name_per_person(self):
        sys.path.insert(0, str(SCRIPTS))
        import timeline  # noqa: E402

        self.assertEqual(timeline.person("122854008+ErictWeng@users.noreply.github.com"), "github:erictweng")
        self.assertEqual(timeline.person("erictweng@users.noreply.github.com"), "github:erictweng")
        self.assertEqual(timeline.person(" A@Example.com"), "a@example.com")
        # The fixture's last commit is by "Tester" under a second spelling of the same address.
        self.assertEqual({f["author"] for f in self.frames}, {"T. Ester"})

    def test_summary_line(self):
        self.assertIn("8 frames, 0 -> 5 files in 2 boxes, 1 boxes emptied on the way, 2 frames change nothing", self.out)


BARE_MODEL = {"name": "Bare", "publish": False, "root": {"id": "world", "kind": "world", "name": "Bare", "children": [
    {"id": "app", "kind": "system", "name": "Bare", "summary": "An app", "children": [
        {"id": "web", "kind": "container", "name": "Web", "summary": "Pages", "paths": ["web/**"]},
        {"id": "styles", "kind": "container", "name": "Styles", "summary": "CSS", "paths": ["css/**"]}]}]},
    "links": [], "notes": {}}


@unittest.skipUnless(ATLAS, "set ATLAS_CLONE to an Atlas clone to run the timeline tests")
class BareBoxTest(TimelineTest):
    """A box whose files Atlas draws no file box for (a stylesheet): its files make it appear, and add no code."""

    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp()) / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "t@example.com")
        self.commit({"web/a.ts": "// Page A.\nexport const a = 1;\n"}, "Add page A")
        self.commit({"css/site.css": "body { margin: 0; }\nh1 { color: red; }\n"}, "Add the stylesheet")
        self.commit({"css/site.css": "body { margin: 0; }\n"}, "Trim the stylesheet")
        (self.repo / ".atlas").mkdir()
        (self.repo / ".atlas/model.json").write_text(json.dumps(BARE_MODEL))
        run = subprocess.run([sys.executable, str(SCRIPTS / "timeline.py"), "--atlas", ATLAS, "--repo", str(self.repo),
                              "--out", str(self.repo.parent / "t.json")], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.frames = json.loads((self.repo.parent / "t.json").read_text())["frames"]

    def test_bare_box_appears_with_its_files(self):
        self.assertEqual([f["alive"] for f in self.frames], [{"web": 1}, {"styles": 1, "web": 1}, {"styles": 1, "web": 1}])
        self.assertEqual([f["born"] for f in self.frames], [["web"], ["styles"], []])
        self.assertEqual(self.frames[2]["changed"], {"styles": {"add": 0, "del": 1, "files": 1}})  # it still glows when changed
        self.assertEqual([(f["files"], f["lines"]) for f in self.frames], [(1, 2)] * 3)  # code only

    # the fixture tests of the parent class don't apply to this repo
    test_one_frame_per_first_parent_commit_with_pr_titles = test_boxes_are_born_and_emptied = test_files_and_arrows = None
    test_flows_born_when_all_their_files_exist = test_self_check_stops_on_a_history_that_does_not_add_up = None
    test_one_name_per_person = test_summary_line = None


if __name__ == "__main__":
    unittest.main()
