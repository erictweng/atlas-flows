"""Tests for M3: graphify's calls in the tracer brief (calltree.py, make_brief.py --graph), patch runs (patch.py,
run_workers.py --patch) and the same-PR check (check_traces.py, hook.py --pre-push), on the small repo that
tests/test_repoint.py builds.

Run: python -m unittest tests.test_patch -v
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import textwrap
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from test_repoint import SCRIPTS, Fixture, git  # noqa: E402

import review  # noqa: E402
import verify  # noqa: E402

FAKE = textwrap.dedent('''\
    import json, pathlib, re, sys
    role, flows, prompt = sys.argv[1], pathlib.Path(sys.argv[2]), sys.argv[3]
    for job in re.findall(r"`([\\w-]+~[\\w-]+)`", prompt):
        d = flows / "patch"
        if role == "patch":
            t = json.loads((d / f"{job}.trace.json").read_text())
            t["steps"][1].update(line=12, text="return 403", does="Nobody signed in gets a 403.")
            (d / f"{job}.trace.json").write_text(json.dumps(t))
            (d / f"{job}.result.json").write_text(json.dumps({"result": "patched", "note": "step 2: 401 is 403 now"}))
        else:
            (d / f"{job}.review.json").write_text(json.dumps({"verdict": "ok", "note": ""}))
    print(json.dumps({"type": "result", "total_cost_usd": 0.5, "num_turns": 4,
                      "modelUsage": {"m": {"inputTokens": 7, "outputTokens": 3, "cacheReadInputTokens": 90,
                                           "cacheCreationInputTokens": 0}}}))
    ''')


class PatchFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.change_code()
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1, "--write")
        entries = json.loads((self.flows / "entries.json").read_text())
        entries[1].update(file="reports.py", line=4)  # the lister would find report() in its new file
        (self.flows / "entries.json").write_text(json.dumps(entries))
        self.run_script("make_brief.py", "--repo", str(self.repo), "--flows", str(self.flows), "--app", "a test app", "--no-graph")

    def patch(self, *args):
        return self.run_script("patch.py", "--flows", str(self.flows), "--repo", str(self.repo), *args)

    def job_files(self, job):
        return self.flows / "patch" / f"{job}.trace.json", self.flows / "patch" / f"{job}.result.json"


class PatchTest(PatchFixture):
    def test_jobs_give_only_the_stale_steps_and_their_diff(self):
        out = self.patch("jobs").stdout.split()
        self.assertEqual(out, ["g~grade"])  # report() only moved: no job
        text = (self.flows / "patch" / "g~grade.md").read_text()
        self.assertIn("## step 2: BROKEN", text)
        self.assertIn("## step 3: CHANGED: grade was edited", text)
        self.assertIn("+        return 403", text)          # the diff around the broken step
        self.assertIn("+    code = code.strip()", text)      # and around the changed one
        self.assertNotIn("A report is made", text)            # nothing from other traces

    def test_apply_takes_listed_steps_only_and_keeps_the_group_on_failure(self):
        self.patch("jobs")
        trace_path, result_path = self.job_files("g~grade")
        before = json.loads((self.flows / "g.json").read_text())
        trace = json.loads(trace_path.read_text())
        result_path.write_text(json.dumps({"result": "patched", "note": "n"}))
        rows_path = self.flows / "patch" / "g~grade.rows.json"
        rows = json.loads(rows_path.read_text())
        rows_path.write_text(json.dumps([r for r in rows if r["where"] == "step 2"]))  # as if only step 2 were stale
        trace["steps"][0]["does"] = "Someone reads the user."                          # step 1 isn't listed now
        trace_path.write_text(json.dumps(trace))
        self.assertIn("weren't listed", self.patch("apply", "g~grade").stdout)
        rows_path.write_text(json.dumps(rows))
        trace["id"] = "grading"
        trace_path.write_text(json.dumps(trace))
        self.assertIn("the trace's id changed", self.patch("apply", "g~grade").stdout)
        trace = json.loads((self.flows / "patch" / "g~grade.before.json").read_text())
        trace["steps"][1].update(line=12, text="return 404")                   # listed, but not on that line
        trace_path.write_text(json.dumps(trace))
        run = self.patch("apply", "g~grade")
        self.assertEqual(run.returncode, 1)
        self.assertIn("step 2", run.stdout)
        self.assertEqual(json.loads((self.flows / "g.json").read_text()), before)  # the group is as it was
        trace["steps"][1].update(line=12, text="return 403", does="Nobody signed in gets a 403.")
        trace_path.write_text(json.dumps(trace))
        self.assertEqual(self.patch("apply", "g~grade").returncode, 0)
        self.assertEqual(json.loads((self.flows / "g.json").read_text())["traces"][0]["steps"][1]["text"], "return 403")

    def test_accept_stamps_that_trace_alone_and_clears_its_stale_steps(self):
        self.patch("jobs")
        trace_path, result_path = self.job_files("g~grade")
        trace = json.loads(trace_path.read_text())
        trace["steps"][1].update(line=12, text="return 403", does="Nobody signed in gets a 403.")
        trace_path.write_text(json.dumps(trace))
        result_path.write_text(json.dumps({"result": "patched", "note": "n"}))
        self.assertEqual(self.patch("apply", "g~grade").returncode, 0)
        review_path = self.flows / "patch" / "g~grade.review.json"
        review_path.write_text(json.dumps({"verdict": "fixed"}))
        self.assertIn("needs a note", self.patch("accept", "g~grade").stdout)
        review_path.write_text(json.dumps({"verdict": "ok", "note": ""}))
        self.assertEqual(self.patch("accept", "g~grade").returncode, 0)
        verify.load(self.flows, self.repo)
        problems, counts = review.status("g")
        self.assertEqual(problems, [])
        marks = json.loads((self.flows / "g.review.json").read_text())["traces"]
        self.assertIn("3 stale steps patched", marks["grade"]["patched"])
        self.assertNotIn("patched", marks["report"])
        stale = json.loads((self.flows / "stale.json").read_text())
        self.assertEqual([r for r in stale["steps"] if r["trace"] == "grade"], [])
        self.assertEqual(stale["patch"], [])

    def test_rewalk_applies_nothing(self):
        self.patch("jobs")
        before = (self.flows / "g.json").read_text()
        self.job_files("g~grade")[1].write_text(json.dumps({"result": "rewalk", "note": "the gate moved to middleware"}))
        self.assertEqual(self.patch("apply", "g~grade").returncode, 0)
        self.assertEqual((self.flows / "g.json").read_text(), before)
        self.assertEqual(json.loads((self.flows / "stale.json").read_text())["rewalk"], {"g/grade": "the gate moved to middleware"})

    def test_run_workers_patch_end_to_end_with_tokens(self):
        fake = self.flows.parent / "fake.py"
        fake.write_text(FAKE)
        run = self.run_script("run_workers.py", "--flows", str(self.flows), "--repo", str(self.repo), "--patch",
                              "--launcher", f"{sys.executable} {fake} {{role}} {{flows}} {{prompt}}")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads((self.flows / "run.json").read_text())
        self.assertEqual([w["role"] for w in report["workers"]], ["patch", "patch-review"])
        self.assertEqual(report["tokens"], {"input": 14, "cache_write": 0, "cache_read": 180, "output": 6, "cost_usd": 1.0, "turns": 8})
        verify.load(self.flows, self.repo)
        self.assertEqual(verify.check("g"), [])
        self.assertEqual(review.status("g")[0], [])


class CheckTracesTest(Fixture):
    def check(self, *args):
        return self.run_script("check_traces.py", "--flows", str(self.flows), "--repo", str(self.repo), *args)

    def test_the_same_pr_rule(self):
        git(self.repo, "branch", "base")
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)  # checked_at
        self.change_code()
        run = self.check("--base", "base")
        self.assertEqual(run.returncode, 1)
        self.assertIn("moved    grade:step 1 server.py:5 -> server.py:10: run repoint.py --write", run.stdout)
        self.assertIn("broken   grade:step 2", run.stdout)
        # the agent saves the moves, fixes the broken step, rewrites one changed step and rereads the other
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--write")
        data = json.loads((self.flows / "g.json").read_text())
        data["traces"][0]["steps"][1].update(line=12, text="return 403", does="Nobody signed in gets a 403.")
        data["traces"][0]["steps"][2]["does"] = "The trimmed code runs in a worker."
        (self.flows / "g.json").write_text(json.dumps(data))
        run = self.check("--base", "base")
        self.assertEqual(run.returncode, 1)
        self.assertIn("changed  grade:step 1", run.stdout)
        self.assertNotIn("grade:step 3", run.stdout)
        self.assertNotIn("grade:step 2", run.stdout)
        self.check("--reread", "grade:step 1")
        run = self.check("--base", "base", "--markdown")
        self.assertEqual(run.returncode, 0, run.stdout)
        self.assertIn("- **Grade code** (`grade`, 3 steps): ", run.stdout)
        self.assertIn("2 traces touched since base", run.stdout)
        # rereading holds on the next commit's check too
        (self.repo / "notes.txt").write_text("x")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "unrelated")
        self.assertEqual(self.check("--base", "base").returncode, 0)

    def test_a_reread_holds_while_the_edit_is_still_new(self):
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        git(self.repo, "branch", "base")
        code = (self.repo / "server.py").read_text().replace("    return result\n", "    return result  # graded\n", 1)
        (self.repo / "server.py").write_text(code)  # below grade()'s step: nothing moves, the function changed
        git(self.repo, "commit", "-qam", "log the result")
        run = self.check("--base", "base")
        self.assertIn("changed  grade:step 3", run.stdout)
        self.check("--reread", "grade:step 3")
        self.assertEqual(self.check("--base", "base").returncode, 0)
        # a later run from before the edit finds it again; the reread still holds for the same words
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", git(self.repo, "rev-parse", "base"))
        row = next(r for r in json.loads((self.flows / "stale.json").read_text())["steps"] if r["where"] == "step 3" and r["trace"] == "grade")
        self.assertNotIn("changed", row)
        self.assertIn("grade was edited", row["reread"])

    def test_only_traces_the_branch_touches(self):
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        self.change_code()
        git(self.repo, "branch", "base")
        (self.repo / "other.py").write_text("print(1)\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "untraced file")
        run = self.check("--base", "base")
        self.assertEqual(run.returncode, 0, run.stdout)   # server.py's stale steps aren't this branch's
        self.assertIn("0 traces touched since base", run.stdout)

    def test_pre_push_hook(self):
        self.run_script("repoint.py", "--flows", str(self.flows), "--repo", str(self.repo), "--since", self.v1)
        git(self.repo, "branch", "base")
        self.change_code()
        self.run_script("hook.py", "install", "--repo", str(self.repo), "--flows", str(self.flows), "--pre-push", "--base", "base")
        hook = pathlib.Path(git(self.repo, "rev-parse", "--absolute-git-dir")) / "hooks" / "pre-push"
        run = subprocess.run([str(hook)], cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(run.returncode, 1)
        self.assertIn("fix the traces above", run.stderr)
        self.run_script("hook.py", "uninstall", "--repo", str(self.repo), "--pre-push")
        self.assertFalse(hook.exists())


class CallTreeTest(Fixture):
    GRAPH = {"built_at_commit": "", "nodes": [
        {"id": "h", "label": "handle()", "source_file": "server.py", "source_location": "L4", "_callable": True},
        {"id": "g", "label": "grade()", "source_file": "server.py", "source_location": "L11", "_callable": True},
        {"id": "w", "label": "run()", "source_file": "worker.py", "source_location": "L1", "_callable": True},
        {"id": "e", "label": "BadInput", "source_file": "server.py", "source_location": "L1", "_callable": True},
        {"id": "E", "label": "GradeError", "source_file": "server.py", "source_location": "L2", "_callable": True},
        {"id": "json", "label": "json", "_callable": True},
        {"id": "t", "label": "test_grade()", "source_file": "tests/test_server.py", "source_location": "L1", "_callable": True}],
        "links": [{"source": "h", "target": "g", "relation": "calls"}, {"source": "g", "target": "w", "relation": "calls"},
                  {"source": "h", "target": "json", "relation": "calls"}, {"source": "h", "target": "E", "relation": "calls"},
                  {"source": "h", "target": "t", "relation": "calls"}]}

    def test_brief_with_and_without_the_graph(self):
        graph = self.repo / "graph.json"
        graph.write_text(json.dumps(self.GRAPH))
        run = self.run_script("make_brief.py", "--repo", str(self.repo), "--flows", str(self.flows), "--app", "x", "--graph", str(graph))
        self.assertEqual(run.returncode, 0, run.stderr)
        calls = (self.flows / "calls" / "g.md").read_text()
        self.assertIn("## POST /grade  (server.py:4)\nhandle  server.py:4\n  -> grade  server.py:11\n    -> run  worker.py:1", calls)
        for left_out in ("json", "GradeError", "test_grade"):
            self.assertNotIn(left_out, calls)
        self.assertIn("## python report  (server.py:16)\ngraphify has no function here.", calls)  # no node for report()
        brief = (self.flows / "BRIEF.md").read_text()
        self.assertIn("## Calls already known (from graphify)", brief)
        self.assertLess(brief.index("Calls already known"), brief.index("## Method"))
        self.run_script("make_brief.py", "--repo", str(self.repo), "--flows", str(self.flows), "--app", "x", "--no-graph")
        self.assertNotIn("Calls already known", (self.flows / "BRIEF.md").read_text())
        self.assertFalse((self.flows / "calls").exists())
        self.assertIn("check_traces.py", (self.flows / "AGENTS-traces.md").read_text())


if __name__ == "__main__":
    unittest.main()
