"""Tests for repoint.py, atlas_query.py and hook.py on a small git repo built here (needs git; the query's
who-calls test reads a hand-made graph).

Run: python -m unittest tests.test_repoint -v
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
sys.path.insert(0, str(SCRIPTS))
import review  # noqa: E402
import verify  # noqa: E402

SERVER_V1 = textwrap.dedent('''\
    import worker


    def handle(request):
        user = request.user
        if not user:
            return 401
        return grade(request.code)


    def grade(code):
        result = worker.run(code)
        return result


    def report(code):
        result = worker.run(code)
        return result
    ''')
# v2: a docstring and a new function above everything (every line moves), report() moves to reports.py,
# grade() is edited near its step, and handle()'s 401 line is reworded (gone).
SERVER_V2 = textwrap.dedent('''\
    """The server."""
    import worker


    def health():
        return 200


    def handle(request):
        user = request.user
        if not user:
            return 403
        return grade(request.code)


    def grade(code):
        code = code.strip()
        result = worker.run(code)
        return result
    ''')
REPORTS_V2 = textwrap.dedent('''\
    import worker


    def report(code):
        result = worker.run(code)
        return result
    ''')


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def step(line, text, does="It does a thing.", file="server.py", layer="service"):
    return {"layer": layer, "file": file, "line": line, "text": text, "does": does}


class Fixture(unittest.TestCase):
    def setUp(self):
        base = pathlib.Path(tempfile.mkdtemp())
        self.repo, self.flows = base / "repo", base / "flows"
        self.repo.mkdir()
        self.flows.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "T")
        git(self.repo, "config", "user.email", "t@example.com")
        (self.repo / "server.py").write_text(SERVER_V1)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "v1")
        self.v1 = git(self.repo, "rev-parse", "HEAD")
        (self.flows / "entries.json").write_text(json.dumps([
            {"id": "POST /grade", "kind": "route", "file": "server.py", "line": 4, "web_calls": []},
            {"id": "python report", "kind": "command", "file": "server.py", "line": 16, "web_calls": []}]))
        (self.flows / "groups.json").write_text(json.dumps({"_tables": [], "_outside": [], "g": {"entries": ["POST /grade", "python report"], "full": []}}))
        self.traces = [
            {"id": "grade", "title": "Grade code", "sentence": "The server grades code.", "level": "short", "entries": ["POST /grade"],
             "steps": [step(5, "user = request.user", "The server reads who is asking.", layer="route"),
                       step(7, "return 401", "Nobody signed in gets a 401.", layer="route"),
                       step(12, "result = worker.run(code)", "The code runs in a worker.")],
             "ends": {"tables": [], "outside": [], "returns": "the result"}},
            {"id": "report", "title": "Write a report", "sentence": "A report is made.", "level": "short", "entries": ["python report"],
             "steps": [step(16, "def report(code):", "The report starts.", layer="command"),
                       step(17, "result = worker.run(code)", "The code runs in a worker."),
                       step(18, "return result", "The result goes back.")],
             "ends": {"tables": [], "outside": [], "returns": "the report"}}]
        (self.flows / "g.json").write_text(json.dumps({"traces": self.traces}))
        verify.load(self.flows, self.repo)
        self.assertEqual(verify.check("g"), [])
        (self.flows / "g.review.json").write_text(json.dumps({"traces": {
            t["id"]: {"verdict": "ok", "note": "", "sha": review.fingerprint(t)} for t in self.traces}}))

    def change_code(self):
        (self.repo / "server.py").write_text(SERVER_V2)
        (self.repo / "reports.py").write_text(REPORTS_V2)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "v2")

    def run_script(self, name, *args, env=None):
        return subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, text=True,
                              env={**os.environ, **(env or {})})

    def stale(self):
        report = json.loads((self.flows / "stale.json").read_text())
        return {(r["trace"], r["where"]): r for r in report["steps"]}, report


class RepointTest(Fixture):
    def test_moves_follow_their_function_and_nothing_is_guessed(self):
        self.change_code()
        run = self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)  # one step is broken
        rows, report = self.stale()
        self.assertEqual(report["counts"], {"confirmed": 0, "re-pointed": 5, "broken": 1, "changed": 2})
        got = {k: (r["status"], r["file"], r["line"]) for k, r in rows.items()}
        self.assertEqual(got[("grade", "step 1")], ("re-pointed", "server.py", 10))
        self.assertEqual(got[("grade", "step 2")], ("broken", "server.py", 7))          # 401 -> 403: the text is gone
        self.assertIn("no longer in handle", rows[("grade", "step 2")]["why"])
        # the same line is in grade() and in report(): each step follows its own function, report() into reports.py
        self.assertEqual(got[("grade", "step 3")], ("re-pointed", "server.py", 18))
        self.assertEqual(got[("report", "step 2")], ("re-pointed", "reports.py", 5))
        self.assertEqual(got[("report", "step 1")], ("re-pointed", "reports.py", 4))
        self.assertIn("grade was edited", rows[("grade", "step 3")]["changed"])          # code.strip() was added
        self.assertIn("handle was edited", rows[("grade", "step 1")]["changed"])         # 401 -> 403 in its function
        self.assertNotIn("changed", rows[("report", "step 2")])                           # moved to a new file, not edited
        self.assertEqual(report["patch"], ["g"])
        # Without --write, nothing in the flows changed.
        self.assertEqual(json.loads((self.flows / "g.json").read_text())["traces"], self.traces)

    def test_without_since_only_unique_text_moves(self):
        self.change_code()
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo))
        rows, report = self.stale()
        self.assertEqual(rows[("grade", "step 1")]["status"], "re-pointed")   # unique in server.py
        # worker.run(code) is once in server.py now, but also in reports.py: without --since that's not enough
        self.assertEqual(rows[("grade", "step 3")]["status"], "broken")
        self.assertIn("also in reports.py", rows[("grade", "step 3")]["why"])
        self.assertEqual(rows[("report", "step 2")]["status"], "broken")
        self.assertEqual(rows[("report", "step 1")]["status"], "broken")      # gone from server.py
        self.assertIsNone(report["since"])
        self.assertNotIn("changed", rows[("grade", "step 1")])               # no --since: no edit check

    def test_write_saves_moves_and_carries_only_whole_reviews(self):
        self.change_code()
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1, "--write")
        traces = {t["id"]: t for t in json.loads((self.flows / "g.json").read_text())["traces"]}
        self.assertEqual([(s["file"], s["line"]) for s in traces["report"]["steps"]], [("reports.py", 4), ("reports.py", 5), ("reports.py", 6)])
        self.assertEqual(traces["grade"]["steps"][1]["line"], 7)  # the broken step is left alone
        verify.load(self.flows, self.repo)
        marks = json.loads((self.flows / "g.review.json").read_text())["traces"]
        self.assertEqual(marks["report"]["sha"], review.fingerprint(traces["report"]))   # carried: only moves
        self.assertIn("3 lines moved by repoint.py", marks["report"]["repointed"])
        self.assertNotEqual(marks["grade"]["sha"], review.fingerprint(traces["grade"]))  # not carried: a step is broken
        config = json.loads((self.flows / "atlas.config.json").read_text())
        self.assertEqual(config["checked_at"], git(self.repo, "rev-parse", "HEAD"))
        # The next run starts from here; the changed step stays flagged until its `does` is rewritten.
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo))
        rows, _ = self.stale()
        self.assertIn("(an earlier run)", rows[("grade", "step 3")]["changed"])
        self.assertEqual(rows[("grade", "step 2")]["status"], "broken")
        traces["grade"]["steps"][2]["does"] = "The trimmed code runs in a worker."
        (self.flows / "g.json").write_text(json.dumps({"traces": list(traces.values())}))
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo))
        rows, _ = self.stale()
        self.assertNotIn(("grade", "step 3"), rows)

    def test_same_line_twice_in_one_function_keeps_its_place(self):
        (self.repo / "server.py").write_text("def go(x):\n    x = x + 1\n    log(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "commit", "-qam", "twice")
        since = git(self.repo, "rev-parse", "HEAD")
        traces = [{"id": "go", "title": "Go", "sentence": "s", "level": "short", "entries": [],
                   "steps": [step(4, "x = x + 1", "The second add.")], "ends": {"returns": "x"}}]
        (self.flows / "g.json").write_text(json.dumps({"traces": traces}))
        (self.repo / "server.py").write_text("# go\n\ndef go(x):\n    x = x + 1\n    log(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "commit", "-qam", "shift")
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", since)
        rows, _ = self.stale()
        self.assertEqual((rows[("go", "step 1")]["status"], rows[("go", "step 1")]["line"]), ("re-pointed", 6))  # not 4

    def test_unchanged_line_follows_the_diff(self):
        (self.repo / "server.py").write_text("def go(x):\n    x = x + 1\n    log(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "commit", "-qam", "twice")
        since = git(self.repo, "rev-parse", "HEAD")
        traces = [{"id": "go", "title": "Go", "sentence": "s", "level": "short", "entries": [],
                   "steps": [step(4, "x = x + 1", "The second add.")], "ends": {"returns": "x"}}]
        (self.flows / "g.json").write_text(json.dumps({"traces": traces}))
        # a line added inside go(), above the step: its offset in the function changes, so only the diff can tell
        (self.repo / "server.py").write_text("def go(x):\n    x = x + 1\n    log(x)\n    check(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "commit", "-qam", "edit")
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", since)
        rows, _ = self.stale()
        r = rows[("go", "step 1")]
        self.assertEqual((r["status"], r["line"]), ("re-pointed", 5))
        self.assertEqual(r["changed"], "go was edited")

    def test_moved_function_with_a_repeated_line(self):
        (self.repo / "server.py").write_text("def keep():\n    pass\n\n\ndef go(x):\n    x = x + 1\n    log(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "commit", "-qam", "twice")
        since = git(self.repo, "rev-parse", "HEAD")
        traces = [{"id": "go", "title": "Go", "sentence": "s", "level": "short", "entries": [],
                   "steps": [step(8, "x = x + 1", "The second add.")], "ends": {"returns": "x"}}]
        (self.flows / "g.json").write_text(json.dumps({"traces": traces}))
        (self.repo / "server.py").write_text("def keep():\n    pass\n")
        (self.repo / "moved.py").write_text("import log\n\n\ndef go(x):\n    x = x + 1\n    log(x)\n    x = x + 1\n    return x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "move go")
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", since)
        rows, _ = self.stale()
        r = rows[("go", "step 1")]
        self.assertEqual((r["status"], r["file"], r["line"]), ("re-pointed", "moved.py", 7))  # the second one, by offset

    def test_a_why_quote_follows_its_line(self):
        (self.repo / "README.md").write_text("# App\n\nGraders need fast feedback on submitted code.\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "readme")
        since = git(self.repo, "rev-parse", "HEAD")
        data = json.loads((self.flows / "g.json").read_text())
        data["traces"][0]["why"] = {"text": "Graders need fast feedback.", "source": "README.md:3",
                                    "quote": "Graders need fast feedback on submitted code."}
        (self.flows / "g.json").write_text(json.dumps(data))
        (self.repo / "README.md").write_text("# App\n\nIntro.\n\nGraders need fast feedback on submitted code.\n")
        git(self.repo, "commit", "-qam", "intro")
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", since, "--write")
        why = json.loads((self.flows / "g.json").read_text())["traces"][0]["why"]
        self.assertEqual(why["source"], "README.md:5")
        rows, _ = self.stale()
        self.assertNotIn("changed", rows[("grade", "why")])  # a quote isn't a claim about the code

    def test_nothing_moved(self):
        run = self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        self.assertEqual(run.returncode, 0, run.stderr)
        _, report = self.stale()
        self.assertEqual(report["counts"], {"confirmed": 6, "re-pointed": 0, "broken": 0, "changed": 0})


class QueryTest(Fixture):
    def ask(self, *args):
        run = self.run_script("atlas_query.py", "--flows", str(self.flows), "--repo", str(self.repo), *args)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_flow_touches_step_and_status(self):
        out = self.ask("flow", "grade code")
        self.assertTrue(out.startswith("Grade code  [short, id grade; 3 steps: 3 confirmed]"), out)
        self.assertIn("review: ok", out)
        self.assertIn("2. route server.py:7 in handle: Nobody signed in gets a 401.", out)
        both = self.ask("flow", "report code")
        self.assertTrue(both.startswith("Write a report"), both)
        self.assertIn("other matches: Grade code (grade)", both)
        touches = self.ask("touches", "grade")
        self.assertIn("step 3 in: service server.py:12 in grade", touches)
        self.assertIn("1 steps in 1 flows", touches)
        self.assertIn("Write a report", self.ask("touches", "server.py:17"))
        near = self.ask("step", "server.py:6")
        self.assertIn("-> 2. route server.py:7", near)
        self.assertIn("1. route server.py:5", near)
        # After a change and a repoint run (not written), statuses show up.
        self.change_code()
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        out = self.ask("flow", "grade")
        self.assertIn("2. route server.py:7  [broken]", out)
        self.assertIn("1. route server.py:5  [moved to server.py:10 (repoint.py found it", out)
        self.assertIn("2 moved, 1 broken", out.split("\n")[0])
        self.assertIn("review: ok", out)  # nothing written yet, so the review still covers the trace
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1, "--write")
        out = self.ask("flow", "grade")
        self.assertIn("1. route server.py:10 in handle  [changed (handle was edited)]", out)
        self.assertIn("2. route server.py:7  [broken]", out)
        self.assertIn("review: changed after its review", out)  # moved with a broken step: the review isn't carried
        saved = json.loads((self.flows / "atlas.config.json").read_text())["query"]
        self.assertEqual(saved["repo"], str(self.repo.resolve()))

    def test_who_calls_with_a_graph(self):
        graph = {"nodes": [
            {"id": "s_grade", "label": "grade()", "source_file": "server.py", "source_location": "L11", "_callable": True},
            {"id": "s_handle", "label": "handle()", "source_file": "server.py", "source_location": "L4", "_callable": True},
            {"id": "t_one", "label": "test_grade()", "source_file": "tests/test_server.py", "source_location": "L3", "_callable": True}],
            "links": [{"source": "s_handle", "target": "s_grade", "relation": "calls"},
                      {"source": "t_one", "target": "s_grade", "relation": "calls"}]}
        (self.repo / "graph.json").write_text(json.dumps(graph))
        out = self.ask("--graph", str(self.repo / "graph.json"), "who-calls", "grade")
        self.assertIn("grade  server.py:11  (defined here)", out)
        self.assertIn("<- handle  server.py:4", out)
        self.assertIn("<- and 1 test", out)
        self.assertIn("Grade code (grade), steps 1-3:", out)
        self.assertIn("(a call graphify sees)", out)


class HookTest(Fixture):
    def test_install_runs_after_commit_and_uninstalls_cleanly(self):
        hook = pathlib.Path(git(self.repo, "rev-parse", "--absolute-git-dir")) / "hooks" / "post-commit"
        hook.write_text("#!/bin/sh\necho other hook\n")
        hook.chmod(0o755)
        run = self.run_script("hook.py", "install", "--repo", str(self.repo), "--flows", str(self.flows))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("echo other hook", hook.read_text())
        # the first good run pins checked_at
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        (self.repo / "server.py").write_text(SERVER_V2)
        (self.repo / "reports.py").write_text(REPORTS_V2)
        git(self.repo, "add", "-A")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "v2"], check=True, capture_output=True,
                       env={**os.environ, "ATLAS_HOOK_WAIT": "1"})
        traces = {t["id"]: t for t in json.loads((self.flows / "g.json").read_text())["traces"]}
        self.assertEqual(traces["report"]["steps"][1]["file"], "reports.py")  # written by the hook
        self.assertTrue((self.flows / "verify.log").exists())
        self.assertIn("broken", (self.flows / "repoint.log").read_text())
        self.run_script("hook.py", "uninstall", "--repo", str(self.repo))
        self.assertEqual(hook.read_text().strip(), "#!/bin/sh\necho other hook")

    def test_tracked_hooks_folder_stays_out_of_git(self):
        (self.repo / ".githooks").mkdir()
        (self.repo / ".githooks/pre-push").write_text("#!/bin/sh\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "hooks")
        git(self.repo, "config", "core.hooksPath", ".githooks")
        self.run_script("hook.py", "install", "--repo", str(self.repo), "--flows", str(self.flows))
        self.assertTrue((self.repo / ".githooks/post-commit").exists())
        self.assertEqual(git(self.repo, "status", "--short"), "")
        self.run_script("hook.py", "uninstall", "--repo", str(self.repo))
        self.assertFalse((self.repo / ".githooks/post-commit").exists())


if __name__ == "__main__":
    unittest.main()
