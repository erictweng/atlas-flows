"""Tests for list_entries.py's Next.js, http.server and npm-script listers, fetch-method callers, and group keys.

Run: python -m unittest discover -s tests
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import make_groups  # noqa: E402
import list_entries  # noqa: E402

FILES = {
    "app/api/things/route.ts": "import x from 'y';\n\nexport async function GET() {\n  return 1;\n}\n\n/** Adds a thing. */\nexport async function POST(r: Request) {\n  return 2;\n}\n",
    "app/api/things/[id]/route.ts": "export const DELETE = async () => 1;\n",
    "app/(shop)/cart/route.ts": "async function PUT() {}\nexport { PUT };\n",
    "app/page.tsx": "\"use client\";\n// The home page.\nexport default function Home() { return null; }\n",
    "app/admin/[...slug]/page.tsx": "export default function Admin() { return null; }\n",
    "components/things.tsx": (
        "export async function load() { return fetch(\"/api/things\"); }\n"
        "export async function add() {\n  return fetch(\"/api/things\", {\n    method: \"POST\",\n    body: \"{}\",\n  });\n}\n"
        "export const drop = (id: string) => fetch(`/api/things/${id}`, { method: \"DELETE\" });\n"
        "export const cfg = { endpoint: \"/api/things\" };\n"
        "export const link = <a href=\"/\">home</a>;\n"
    ),
    "lib/client.ts": "export const run = (base: string) => fetch(`${base}/v1/runs`, { method: \"POST\" });\n",
    "runner/service/app.py": (
        "from http.server import BaseHTTPRequestHandler\n\nclass Handler(BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n        if self.path not in {\"/health\", \"/ready\"}:\n            return None\n\n"
        "    def do_POST(self):\n        \"\"\"Grade one run.\"\"\"\n        if self.path != \"/v1/runs\":\n            return None\n\n\ndef main():\n    pass\n"
    ),
    "scripts/build.py": "import sys\n\n\ndef main():\n    print('built')\n",
    "package.json": json.dumps({"scripts": {"build:packs": "python3 scripts/build.py", "test:packs": "python3 scripts/build.py --check",
                                            "dev": "next dev", "serve": "python3 runner/service/app.py"}}),
}


class ListEntriesTest(unittest.TestCase):
    def setUp(self):
        self.repo = pathlib.Path(tempfile.mkdtemp()) / "repo"
        for name, text in FILES.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text)
        out = self.repo.parent / "flows"
        run = subprocess.run([sys.executable, str(SCRIPTS / "list_entries.py"), "--repo", str(self.repo), "--out", str(out),
                              "--next", "app", "--http-server", "runner/service/app.py", "--npm-scripts",
                              "--web", "components", "--web", "lib", "--web", "app"], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.entries = {e["id"]: e for e in json.loads((out / "entries.json").read_text())}

    def test_next_routes_and_pages(self):
        self.assertEqual(self.entries["GET /api/things"]["line"], 3)
        self.assertEqual(self.entries["POST /api/things"]["doc"], "Adds a thing.")
        self.assertIn("DELETE /api/things/{id}", self.entries)
        self.assertIn("PUT /cart", self.entries)  # (shop) is a route group, export { PUT } counts
        self.assertEqual(self.entries["PAGE /"]["kind"], "page")
        self.assertEqual(self.entries["PAGE /"]["doc"], "The home page.")
        self.assertIn("PAGE /admin/{slug}", self.entries)

    def test_fetch_methods_decide_the_caller(self):
        calls = lambda e: [c.split(":")[1] for c in self.entries[e]["web_calls"]]  # noqa: E731
        self.assertEqual(calls("GET /api/things"), ["1", "9"])  # the plain fetch, and the config object (any method)
        self.assertEqual(calls("POST /api/things"), ["3", "9"])  # method on a later line
        self.assertEqual(calls("DELETE /api/things/{id}"), ["8"])
        self.assertEqual(self.entries["PAGE /"]["web_calls"], ["components/things.tsx:10"])  # only the link, not every "/"
        self.assertEqual(self.entries["POST /v1/runs"]["web_calls"], ["lib/client.ts:1"])  # `${base}/v1/runs`

    def test_http_server_and_npm_scripts(self):
        self.assertEqual({k for k in self.entries if k.startswith(("GET /h", "GET /r", "POST /v"))}, {"GET /health", "GET /ready", "POST /v1/runs"})
        self.assertEqual(self.entries["POST /v1/runs"]["doc"], "Grade one run.")
        self.assertEqual(self.entries["npm run build:packs"]["file"], "scripts/build.py")
        self.assertEqual(self.entries["npm run build:packs"]["line"], 4)
        self.assertEqual(self.entries["npm run serve"]["file"], "runner/service/app.py")
        self.assertNotIn("npm run test:packs", self.entries)
        self.assertNotIn("npm run dev", self.entries)

    def test_group_keys_skip_framework_file_names(self):
        key = lambda i: make_groups.group_key(self.entries[i])  # noqa: E731
        self.assertEqual(key("GET /api/things"), "things")
        self.assertEqual(key("DELETE /api/things/{id}"), "things")
        self.assertEqual(key("PUT /cart"), "cart")
        self.assertEqual(key("PAGE /"), "pages")
        self.assertEqual(key("POST /v1/runs"), "runner")
        self.assertEqual(key("npm run serve"), "commands")


if __name__ == "__main__":
    unittest.main()


class RunScriptsTest(unittest.TestCase):
    """--scripts lists the files a person runs directly."""

    def test_python_guards_and_node_files(self):
        repo = pathlib.Path(tempfile.mkdtemp()) / "repo"
        files = {
            "tools/build.py": '"""Build the thing.\n\nMore."""\nimport sys\n\n\ndef helper():\n    pass\n\n\ndef main():\n    helper()\n\n\nif __name__ == "__main__":\n    main()\n',
            "tools/lib.py": "def shared():\n    return 1\n",
            "tools/quick.py": 'if __name__ == "__main__":\n    print(1)\n',
            "checks/check.mjs": '// Check a built page.\n//   node check.mjs <file>\nimport { helper } from "./util.mjs";\nhelper();\n',
            "checks/util.mjs": "export const helper = () => 1;\n",
        }
        for name, text in files.items():
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text(text)
        out = repo.parent / "flows"
        run = subprocess.run([sys.executable, str(SCRIPTS / "list_entries.py"), "--repo", str(repo), "--out", str(out), "--scripts", "tools", "--scripts", "checks"],
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        entries = {e["id"]: e for e in json.loads((out / "entries.json").read_text())}
        self.assertEqual(sorted(entries), ["node checks/check.mjs", "python tools/build.py", "python tools/quick.py"])  # lib.py and the imported util.mjs are not run
        self.assertEqual((entries["python tools/build.py"]["line"], entries["python tools/build.py"]["doc"], entries["python tools/build.py"]["handler"]), (11, "Build the thing.", "main"))
        self.assertEqual(entries["python tools/quick.py"]["line"], 1)  # no main(): the guard itself
        self.assertEqual((entries["node checks/check.mjs"]["line"], entries["node checks/check.mjs"]["doc"]), (3, "Check a built page."))


class ArgparseCliTest(unittest.TestCase):
    """--cli also lists argparse subcommands, including ones made in a loop, at their dispatch branch."""

    def test_add_parser_and_loops(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "scripts").mkdir()
            (root / "scripts/tool.py").write_text(
                "import argparse\n"
                "def main():\n"
                "    p = argparse.ArgumentParser()\n"
                "    sub = p.add_subparsers(dest='cmd')\n"
                "    sub.add_parser('plan')\n"
                "    for name in ('step', 'confirm'):\n"
                "        sub.add_parser(name)\n"
                "    a = p.parse_args()\n"
                "    if a.cmd == 'plan':\n"
                "        return 1\n"
                "    if a.cmd in ('step', 'confirm'):\n"
                "        return 2\n")
            found = {e["id"]: e for e in list_entries.cli_commands(root / "scripts/tool.py", root)}
        self.assertEqual(set(found), {"python scripts/tool.py plan", "python scripts/tool.py step", "python scripts/tool.py confirm"})
        self.assertEqual(found["python scripts/tool.py plan"]["line"], 9)
        self.assertEqual(found["python scripts/tool.py step"]["line"], 11)


class McpToolsTest(unittest.TestCase):
    """--mcp lists the tools an MCP server registers."""

    def test_go_and_python(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            (root / "tools.go").write_text('func reg(s *mcp.Server) {\n\tmcp.AddTool(s, &mcp.Tool{Name: "muse_chat", Description: x},\n\t\th)\n}\n')
            (root / "srv.py").write_text("@mcp.tool()\ndef search(q):\n    \"\"\"Search it.\"\"\"\n")
            go = list_entries.mcp_tools(root / "tools.go", root)
            py = list_entries.mcp_tools(root / "srv.py", root)
        self.assertEqual([(e["id"], e["line"]) for e in go], [("MCP muse_chat", 2)])
        self.assertEqual([(e["id"], e["doc"]) for e in py], [("MCP search", "Search it.")])
