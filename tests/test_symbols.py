"""Tests for symbols.py, uncovered.py and list_entries.py --again.

Run: python -m unittest tests.test_symbols -v
The TypeScript tests need `cd checks && npm install` (the typescript package); the unplaced-file tests need node and
ATLAS_CLONE=<Atlas clone>. Each skips with a reason when its tool isn't there.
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))
import symbols  # noqa: E402
import uncovered  # noqa: E402

ATLAS = os.environ.get("ATLAS_CLONE", "")
HAS_TS = (ROOT / "checks/node_modules/typescript").is_dir() or bool(os.environ.get("ATLAS_TYPESCRIPT"))

PY = textwrap.dedent('''\
    import os

    LIMIT = 3


    def helper(x):
        return x + 1


    @app.post("/run")
    async def run(request):
        def case_input(case):
            return case["in"]

        body = await request.json()
        return [case_input(c) for c in body]


    class Handler:
        timeout = 5

        def do_POST(self):
            if self.path == "/x":
                return self.reply(200)

        def reply(self, status):
            return status


    START = helper(1)
    ''')
# line numbers of PY, for reading the tests
PY_LINES = {"import": 1, "limit": 3, "helper body": 7, "decorator": 10, "inner body": 13, "after inner": 15,
            "class body": 20, "method body": 24, "other method": 27, "module after class": 30}

TSX = textwrap.dedent('''\
    import { useCallback, memo } from "react";

    export function useThing(on: boolean) {
      const load = useCallback(async () => {
        const res = await fetch("/api/x");
        return res.json();
      }, []);
      return { load };
    }

    export default function Home() {
      const rows = [1, 2].map((n) => {
        return n * 2;
      });
      const submit = async (mode: string) => {
        await fetch("/api/run", { method: "POST" });
      };
      return <button onClick={() => void submit("go")}>{rows}</button>;
    }

    export class Store {
      size = 1;
      async create(row: string) {
        return row;
      }
    }

    const handlers = {
      save: (x: number) => x + 1,
    };

    export const Card = memo(function Card() {
      return null;
    });
    ''')
TSX_LINES = {"useCallback body": 5, "map callback": 13, "arrow const body": 16, "jsx onClick": 18, "class field": 22,
             "method body": 24, "object property": 29, "memo body": 33, "import": 1}


def write(root: pathlib.Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


class PythonSymbolsTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp())
        write(self.repo, {"app.py": PY})

    def names(self, lines):
        found = symbols.python_enclosing(self.repo, "app.py", list(lines.values()))
        return {key: ".".join(found[line][0]) or symbols.MODULE for key, line in lines.items()}

    def test_ranges(self):
        found = symbols.python_enclosing(self.repo, "app.py", [PY_LINES["inner body"], PY_LINES["after inner"], 1])
        self.assertEqual(found[PY_LINES["inner body"]][1:], (12, 13))   # the inner def's own lines
        self.assertEqual(found[PY_LINES["after inner"]][1:], (11, 16))  # run(): def line to last line
        self.assertEqual(found[1], ([], 0, 0))

    def test_innermost_function_with_exact_ranges(self):
        self.assertEqual(self.names(PY_LINES), {
            "import": "(module)", "limit": "(module)", "helper body": "helper",
            "decorator": "run",                # a decorator line belongs to its function
            "inner body": "run.case_input",
            "after inner": "run",              # back in the outer function after a nested def ends
            "class body": "Handler", "method body": "Handler.do_POST", "other method": "Handler.reply",
            "module after class": "(module)",  # module code after a function isn't in that function
        })


@unittest.skipUnless(HAS_TS, "cd checks && npm install (the typescript package) to run the TypeScript tests")
class TypeScriptSymbolsTest(unittest.TestCase):
    def test_named_scopes_only(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        write(repo, {"page.tsx": TSX})
        found = symbols.ts_enclosing(repo, {"page.tsx": sorted(TSX_LINES.values())})["page.tsx"]
        names = {key: ".".join(found[line][0]) or symbols.MODULE for key, line in TSX_LINES.items()}
        self.assertEqual(names, {
            "useCallback body": "useThing.load",   # through the useCallback wrapper
            "map callback": "Home",                # .map's callback isn't "rows"
            "arrow const body": "Home.submit",
            "jsx onClick": "Home",                 # anonymous handlers belong to the component
            "class field": "Store", "method body": "Store.create",
            "object property": "save",          # a function in an object literal is named by its key
            "memo body": "Card",                # memo(function Card() {...}) is one scope, not two
            "import": "(module)",
        })
        self.assertEqual(found[TSX_LINES["arrow const body"]][1:], (15, 17))  # the scope's first and last line


GRAPH = {"built_at_commit": "abc", "nodes": [
    {"id": "app_helper", "label": "helper()", "source_file": "app.py", "source_location": "L6", "_callable": True},
    {"id": "app_run", "label": "run()", "source_file": "app.py", "source_location": "L11", "_callable": True},
    {"id": "app_handler", "label": "Handler", "source_file": "app.py", "source_location": "L19", "_callable": True, "_callable_class": True},
    {"id": "app_handler_do_post", "label": ".do_POST()", "source_file": "app.py", "source_location": "L22", "_callable": True},
    {"id": "app_handler_run", "label": ".run()", "source_file": "app.py", "source_location": "L26", "_callable": True},
    {"id": "main_go_serve", "label": "serve()", "source_file": "main.go", "source_location": "L3", "_callable": True},
], "links": []}


class TagTest(unittest.TestCase):
    def test_ids_nearest_fallback_and_untagged(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        write(repo, {"app.py": PY, "main.go": "package main\n\nfunc serve() {\n\treturn\n}\n", "q.sql": "select 1;\n"})
        traces = [{"id": "t", "steps": [
            {"file": "app.py", "line": 10}, {"file": "app.py", "line": 13}, {"file": "app.py", "line": 24},
            {"file": "app.py", "line": 30}, {"file": "main.go", "line": 4}, {"file": "q.sql", "line": 1}, {"layer": "outside"}]}]
        counts = symbols.tag(traces, repo, GRAPH)
        got = [(s.get("symbol"), s.get("symbol_id"), s.get("symbol_conf")) for s in traces[0]["steps"]]
        self.assertEqual(got, [
            ("run", "app_run", "exact"),                          # decorator line 10, def on 11: joined by line, not
                                                                  # by name (the file has two `run`s in graphify)
            ("run.case_input", "", "exact"),                      # graphify has no node for the inner function
            ("Handler.do_POST", "app_handler_do_post", "exact"),
            ("(module)", "", "exact"),
            ("serve", "main_go_serve", "nearest"),                # no parser for Go: graphify's guess, marked as one
            (None, None, None), (None, None, None)])              # SQL has no symbols; a step with no file is skipped
        self.assertEqual(counts["tagged"], 5)
        self.assertEqual(counts["with id"], 3)

    def test_id_join_by_start_line(self):
        index = symbols.Graph({"nodes": [
            {"id": "a", "label": "run()", "source_file": "x.ts", "source_location": "L10", "_callable": True},
            {"id": "b", "label": ".run()", "source_file": "x.ts", "source_location": "L40", "_callable": True}], "links": []})
        self.assertEqual(index.id_for("x.ts", "run", 9), "a")     # a line or two off (a decorator, `export` above)
        self.assertEqual(index.id_for("x.ts", "run", 41), "b")
        self.assertEqual(index.id_for("x.ts", "run", 25), "")     # two candidates, neither close: no id, not a guess
        self.assertEqual(index.id_for("x.ts", "go", 5), "")

    def test_retag_replaces_old_fields(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        write(repo, {"app.py": PY})
        traces = [{"id": "t", "steps": [{"file": "app.py", "line": 7, "symbol": "stale", "symbol_id": "x", "symbol_conf": "nearest"}]}]
        symbols.tag(traces, repo, None)
        self.assertEqual(traces[0]["steps"][0], {"file": "app.py", "line": 7, "symbol": "helper", "symbol_id": "", "symbol_conf": "exact"})


class BusyTest(unittest.TestCase):
    def graph(self):
        node = lambda i, label, f, **kw: {"id": i, "label": label, "source_file": f, "source_location": "L1", "_callable": True, **kw}  # noqa: E731
        nodes = [node("lib_store", "getStore()", "lib/store.ts"), node("lib_fmt", "fmt()", "lib/fmt.ts"),
                 node("lib_err", "StoreError", "lib/err.ts", _callable_class=True), node("lib_local", "local()", "lib/local.ts"),
                 node("lib_once", "once()", "lib/once.ts")]
        links = [{"source": "c0", "target": "lib_once", "relation": "calls"}] * 6  # 6 calls, but from one file
        for i in range(5):  # getStore, fmt and StoreError called from 5 files; local() 9 times from its own file
            caller = node(f"c{i}", f"f{i}()", f"app/f{i}.ts")
            nodes.append(caller)
            links += [{"source": caller["id"], "target": t, "relation": "calls"} for t in ("lib_store", "lib_fmt", "lib_err")]
        for i in range(3):  # and from tests, which don't count
            t = node(f"t{i}", f"test{i}()", f"tests/t{i}.test.ts")
            nodes.append(t)
            links.append({"source": t["id"], "target": "lib_store", "relation": "calls"})
        nodes.append(node("l2", "user()", "lib/local.ts"))
        links += [{"source": "l2", "target": "lib_local", "relation": "calls"}] * 9
        return {"nodes": nodes, "links": links}

    def test_counts_caller_files_and_skips_traced(self):
        graph = self.graph()
        found = uncovered.busy_untraced(graph, [], 3)
        self.assertEqual([(b["symbol"], b["caller_files"]) for b in found], [("fmt", 5), ("getStore", 5)])
        # A step sitting in getStore, or a step whose line calls fmt(), takes them off the list.
        traces = [{"id": "t", "steps": [{"file": "lib/store.ts", "line": 2, "symbol": "getStore", "symbol_id": "lib_store", "text": "x"},
                                        {"file": "app/f0.ts", "line": 3, "symbol": "f0", "text": "const s = fmt(n)"}]}]
        self.assertEqual(uncovered.busy_untraced(graph, traces, 3), [])
        self.assertEqual(len(uncovered.busy_untraced(graph, [], 5)), 0)  # "busy" is more than the limit

    def test_ignore_list(self):
        for path in ("supabase/migrations/1_init.sql", ".github/workflows/ci.yml", "next.config.ts", "package.json",
                     "playwright.festival.config.ts", "docs/a.md", "tests/test_x.py", "lib/a.test.ts", "next-env.d.ts"):
            self.assertTrue(uncovered.ignored(path), path)
        for path in ("scripts/pylearn_import/import_pylearn.py", "lib/config.ts", "app/api/run/route.ts"):
            self.assertFalse(uncovered.ignored(path), path)


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


MODEL = {"name": "Tiny", "publish": False, "root": {"id": "world", "kind": "world", "name": "Tiny", "children": [
    {"id": "app", "kind": "system", "name": "Tiny", "summary": "A tiny app", "children": [
        {"id": "server", "kind": "container", "name": "Server", "summary": "Server", "children": [
            {"id": "api", "name": "API", "summary": "Routes", "paths": ["api/**"]}]},
        {"id": "tools", "kind": "container", "name": "Tools", "summary": "Scripts", "children": [
            {"id": "build", "name": "Build", "summary": "Builds", "paths": ["scripts/build.py"]}]}]}]},
    "links": [], "notes": {}}


@unittest.skipUnless(ATLAS, "set ATLAS_CLONE to an Atlas clone to run the unplaced-file tests")
class UnplacedTest(unittest.TestCase):
    def test_new_folder_is_unplaced_with_a_suggestion(self):
        repo = pathlib.Path(tempfile.mkdtemp()) / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        git(repo, "config", "user.name", "T")
        git(repo, "config", "user.email", "t@example.com")
        write(repo, {"api/run.py": "# Runs code.\ndef run():\n    return 1\n", "scripts/build.py": "# Builds.\nprint(1)\n"})
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "one")
        first = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        write(repo, {"scripts/pack_import/importer.py": "# Imports packs.\ndef main():\n    pass\n",
                     "scripts/pack_import/rules.py": "# Rules.\nX = 1\n", "next.config.ts": "export default {};\n"})
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "two")
        index, unplaced = uncovered.atlas_index(pathlib.Path(ATLAS), MODEL, repo)
        self.assertIn("scripts/pack_import/importer.py", unplaced)
        suggestions = uncovered.suggest([f for f in unplaced if not uncovered.ignored(f)], index, MODEL, None)
        self.assertEqual([(s["folder"], s["parent"], s["box"]["id"], s["box"]["name"], s["box"]["paths"]) for s in suggestions],
                         [("scripts/pack_import", "tools", "pack-import", "Pack Import", ["scripts/pack_import/*"])])
        self.assertEqual(uncovered.new_folders(repo, first), ["scripts/pack_import"])


class ListEntriesAgainTest(unittest.TestCase):
    def run_it(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / "list_entries.py"), *args], capture_output=True, text=True)

    def test_saved_options_are_reused(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        out = repo.parent / (repo.name + "-flows")
        write(repo, {"tools/a.py": "def main():\n    pass\n\nif __name__ == '__main__':\n    main()\n",
                     "tools/b.py": "if __name__ == '__main__':\n    print(1)\n"})
        first = self.run_it("--repo", str(repo), "--out", str(out), "--scripts", "tools")
        self.assertEqual(first.returncode, 0, first.stderr)
        saved = json.loads((out / "atlas.config.json").read_text())["list_entries"]
        self.assertEqual(saved["scripts"], ["tools"])
        entries = (out / "entries.json").read_text()
        (out / "entries.json").unlink()
        again = self.run_it("--repo", str(repo), "--out", str(out), "--again")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("--scripts tools", again.stdout)
        self.assertEqual((out / "entries.json").read_text(), entries)
        mixed = self.run_it("--repo", str(repo), "--out", str(out), "--again", "--npm-scripts")
        self.assertNotEqual(mixed.returncode, 0)
        self.assertIn("give it only --repo and --out", mixed.stderr)

    def test_again_without_a_saved_run(self):
        repo = pathlib.Path(tempfile.mkdtemp())
        run = self.run_it("--repo", str(repo), "--out", str(repo / "flows"), "--again")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no saved options", run.stderr)


if __name__ == "__main__":
    unittest.main()
