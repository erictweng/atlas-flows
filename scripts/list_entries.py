"""List every place the outside world enters a codebase, and where its front end calls each one.

Finds, without running the code:
  - FastAPI / APIRouter routes   (@app.get, @router.post, ... with APIRouter(prefix=...)); @app.websocket("/x") is "WS /x"
  - Flask routes                 (@app.route("/x", methods=[...]))
  - Express / Hono style routes  (app.get("/x", ...), router.post('/x', ...)) in .js/.ts files
  - Typer / Click CLI commands   (@app.command(), @cli.command("name")); argparse subcommands (sub.add_parser("x"))
  - Next.js App Router            (--next <app dir>: route.ts handlers GET/POST/..., and page.tsx pages)
  - Python http.server handlers   (--http-server <file>: do_GET/do_POST and the self.path values they accept)
  - MCP tools                     (--mcp <file>: Go mcp.AddTool(s, &mcp.Tool{Name: ...}), Python @mcp.tool())
  - npm scripts                   (--npm-scripts: package.json scripts that run a file in the repo;
                                   test/lint/typecheck scripts are left out)
and, for each route, the front-end lines that call it (any string literal that matches the path). A
fetch() whose options name a method (method: "POST", on that line or the next few) counts only for that
method; a fetch() with no method counts as GET.

Usage:
  python list_entries.py --repo <repo> --out <flows dir> [--api <dir> ...] [--cli <file> ...]
                         [--next <app dir>] [--http-server <file> ...] [--npm-scripts]
                         [--web <dir> ...] [--openapi <openapi.json>]

  python list_entries.py --repo <repo> --out <flows dir> --again     # a refresh: the options the last run used

Writes <flows dir>/entries.json. With --openapi, every route in the schema must be found (and nothing
extra), or the script stops: that is the check that no entry point was missed.

Every run saves its options (all but --repo and --out; they are paths inside the repo) under "list_entries" in
<flows dir>/atlas.config.json, so a refresh can reuse them with --again instead of retyping them.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import re
import sys

METHODS = ("get", "post", "put", "patch", "delete")


def doc_line(node: ast.AST) -> str:
    return (ast.get_docstring(node) or "").strip().split("\n")[0]  # type: ignore[arg-type]


def parse(path: pathlib.Path) -> ast.Module:
    try:
        return ast.parse(path.read_text())
    except SyntaxError as error:
        sys.exit(f"can't parse {path} ({error.msg}, line {error.lineno}). Run this script with a Python at least as "
                 f"new as the one the code is written for (this is {sys.version.split()[0]}).")


def python_routes(path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    tree = parse(path)
    prefixes: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            name = getattr(func, "id", getattr(func, "attr", ""))
            if name in ("APIRouter", "FastAPI", "Blueprint"):
                prefix = next((k.value.value for k in node.value.keywords if k.arg in ("prefix", "url_prefix") and isinstance(k.value, ast.Constant)), "")
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        prefixes[target.id] = prefix
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and isinstance(deco.func.value, ast.Name)):
                continue
            owner, attr = deco.func.value.id, deco.func.attr
            if owner not in prefixes:
                continue
            sub = deco.args[0].value if deco.args and isinstance(deco.args[0], ast.Constant) else ""
            if attr in METHODS:
                methods = [attr.upper()]
            elif attr == "websocket":  # FastAPI / Starlette WebSocket endpoint
                methods = ["WS"]
            elif attr == "route":
                listed = next((k.value for k in deco.keywords if k.arg == "methods"), None)
                methods = [e.value.upper() for e in listed.elts] if isinstance(listed, (ast.List, ast.Tuple)) else ["GET"]
            else:
                continue
            for method in methods:
                found.append({"id": f"{method} {prefixes[owner]}{sub}", "kind": "route", "handler": node.name,
                              "file": str(path.relative_to(root)), "line": node.lineno, "doc": doc_line(node)})
    return found


JS_ROUTE = re.compile(r"\b(?:app|router|api|server)\.(get|post|put|patch|delete)\(\s*[\"'`](/[^\"'`]*)")


def js_routes(path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    found = []
    for number, line in enumerate(path.read_text(errors="ignore").split("\n"), 1):
        for match in JS_ROUTE.finditer(line):
            route = re.sub(r":(\w+)", r"{\1}", match.group(2))
            found.append({"id": f"{match.group(1).upper()} {route}", "kind": "route", "handler": "",
                          "file": str(path.relative_to(root)), "line": number, "doc": ""})
    return found


def cli_commands(path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    tree = parse(path)
    program = path.parent.name.replace("_cli", "").replace("_", "-")
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            call = deco if isinstance(deco, ast.Call) else None
            func = call.func if call else deco
            if isinstance(func, ast.Attribute) and func.attr == "command":
                named = call.args[0].value if call and call.args and isinstance(call.args[0], ast.Constant) else None
                named = named or next((k.value.value for k in (call.keywords if call else []) if k.arg == "name"), None)
                found.append({"id": f"{program} {named or node.name.replace('_', '-')}", "kind": "command", "handler": node.name,
                              "file": str(path.relative_to(root)), "line": node.lineno, "doc": doc_line(node)})
    return found or argparse_commands(tree, path, root)


def argparse_commands(tree: ast.Module, path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    """argparse subcommands: `sub.add_parser("name")`, also inside `for name in ("a", "b"): sub.add_parser(name)`.
    The entry's line is the `if args.cmd == "name"` branch that runs it when there is one, else the add_parser line."""
    rel, program = str(path.relative_to(root)), f"python {path.relative_to(root)}"
    loops: dict[int, tuple[str, list[str]]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, (ast.Tuple, ast.List)):
            names = [e.value for e in node.iter.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            for inner in ast.walk(node):
                loops[id(inner)] = (node.target.id, names)
    branches: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.left, ast.Attribute) and node.left.attr == "cmd":
            right = node.comparators[0]
            values = [right] if isinstance(right, ast.Constant) else list(getattr(right, "elts", []))
            for value in values:
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    branches.setdefault(value.value, node.lineno)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_parser" and node.args):
            continue
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            names = [arg.value]
        elif isinstance(arg, ast.Name) and id(node) in loops and loops[id(node)][0] == arg.id:
            names = loops[id(node)][1]
        else:
            continue
        for name in names:
            found.append({"id": f"{program} {name}", "kind": "command", "handler": "main", "file": rel,
                          "line": branches.get(name, node.lineno), "doc": ""})
    return sorted(found, key=lambda e: e["line"])


def run_scripts(folder: pathlib.Path, root: pathlib.Path) -> list[dict]:
    """Files a person runs directly: Python with an `if __name__ == "__main__"` guard, and Node .mjs files that are
    not imported by another file in the folder. The entry is the command; its line is `def main` (or the guard)."""
    found, files = [], sorted(p for p in folder.rglob("*") if p.is_file() and "node_modules" not in p.parts and "test" not in p.name)
    imported = {m for p in files if p.suffix in (".mjs", ".js") for m in re.findall(r"""from\s+["']\./([\w.-]+)["']""", p.read_text(errors="replace"))}
    for path in files:
        rel = str(path.relative_to(root))
        if path.suffix == ".py":
            tree = parse(path)
            guard = next((n for n in tree.body if isinstance(n, ast.If) and isinstance(n.test, ast.Compare) and isinstance(n.test.left, ast.Name)
                          and n.test.left.id == "__name__"), None)
            if guard is None:
                continue
            main_def = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "main"), None)
            doc = (ast.get_docstring(tree) or "").strip().split("\n")[0]
            found.append({"id": f"python {rel}", "kind": "command", "handler": "main" if main_def else "", "file": rel,
                          "line": (main_def or guard).lineno, "doc": doc})
        elif path.suffix == ".mjs" and path.name not in imported:
            lines = path.read_text(errors="replace").split("\n")
            first = next((i for i, text in enumerate(lines, 1) if text.strip() and not text.lstrip().startswith(("//", "#!", "/*", "*"))), 1)
            doc = next((text.lstrip("/ ").strip() for text in lines if text.startswith("//")), "")
            found.append({"id": f"node {rel}", "kind": "command", "handler": "", "file": rel, "line": first, "doc": doc})
    return found


MCP_TOOL_GO = re.compile(r'AddTool\(\s*\w+\s*,\s*&mcp\.Tool\{\s*Name:\s*"([\w.-]+)"')


def mcp_tools(path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    """MCP tools a server registers: Go `mcp.AddTool(s, &mcp.Tool{Name: "x", ...})`, Python `@mcp.tool()` functions."""
    rel, found = str(path.relative_to(root)), []
    if path.suffix == ".go":
        for number, text in enumerate(path.read_text(errors="replace").split("\n"), 1):
            for name in MCP_TOOL_GO.findall(text):
                found.append({"id": f"MCP {name}", "kind": "command", "handler": "", "file": rel, "line": number, "doc": ""})
    elif path.suffix == ".py":
        for node in ast.walk(parse(path)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for deco in node.decorator_list:
                    func = deco.func if isinstance(deco, ast.Call) else deco
                    if isinstance(func, ast.Attribute) and func.attr == "tool":
                        found.append({"id": f"MCP {node.name}", "kind": "command", "handler": node.name, "file": rel,
                                      "line": node.lineno, "doc": doc_line(node)})
    return found


NEXT_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
NEXT_EXPORT = re.compile(r"^export\s+(?:async\s+)?function\s+(" + "|".join(NEXT_METHODS) + r")\b|^export\s+const\s+(" + "|".join(NEXT_METHODS) + r")\s*=")


def next_path(parts: tuple[str, ...]) -> str:
    """App Router folders to a URL: (groups) and @slots vanish, [id] / [...id] / [[...id]] become {id}."""
    out = []
    for part in parts:
        if part.startswith("(") and part.endswith(")") or part.startswith("@"):
            continue
        out.append(re.sub(r"^\[{1,2}(?:\.\.\.)?([^\]]+)\]{1,2}$", r"{\1}", part))
    return "/" + "/".join(out)


def js_doc(lines: list[str], index: int) -> str:
    """First line of the /** ... */ or // comment right above lines[index]."""
    i = index - 1
    if i >= 0 and lines[i].strip().endswith("*/"):
        while i > 0 and "/*" not in lines[i]:
            i -= 1
        block = [re.sub(r"\s*\*/\s*$", "", re.sub(r"^\s*(/\*\*?|\*/?)\s?", "", ln)).strip() for ln in lines[i:index]]
        return next((b for b in block if b and b != "/"), "")
    if i >= 0 and lines[i].strip().startswith("//"):
        return lines[i].strip().lstrip("/").strip()
    return ""


def next_entries(app: pathlib.Path, root: pathlib.Path) -> list[dict]:
    found = []
    for path in sorted(app.rglob("*")):
        if "node_modules" in path.parts or path.suffix not in (".ts", ".tsx", ".js", ".jsx"):
            continue
        url = next_path(path.relative_to(app).parent.parts)
        lines = path.read_text(errors="ignore").split("\n")
        if path.stem == "route":
            for number, line in enumerate(lines, 1):
                match = NEXT_EXPORT.match(line)
                if match:
                    found.append({"id": f"{match.group(1) or match.group(2)} {url}", "kind": "route", "handler": match.group(1) or match.group(2),
                                  "file": str(path.relative_to(root)), "line": number, "doc": js_doc(lines, number - 1)})
            for match in re.finditer(r"^export\s*\{([^}]*)\}", "\n".join(lines), re.M):
                for name in [n.strip().split(" as ")[-1].strip() for n in match.group(1).split(",")]:
                    if name in NEXT_METHODS:
                        number = "\n".join(lines)[: match.start()].count("\n") + 1
                        found.append({"id": f"{name} {url}", "kind": "route", "handler": name, "file": str(path.relative_to(root)),
                                      "line": number, "doc": ""})
        elif path.stem == "page":
            number = next((n for n, ln in enumerate(lines, 1) if ln.startswith("export default")), 1)
            found.append({"id": f"PAGE {url}", "kind": "page", "handler": "", "file": str(path.relative_to(root)),
                          "line": number, "doc": js_doc(lines, number - 1)})
    return found


def http_server_routes(path: pathlib.Path, root: pathlib.Path) -> list[dict]:
    """BaseHTTPRequestHandler style: each do_<METHOD> and the literal self.path values it compares against."""
    tree = parse(path)
    is_path = lambda n: isinstance(n, ast.Attribute) and n.attr == "path" and isinstance(n.value, ast.Name) and n.value.id == "self"  # noqa: E731
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("do_")):
            continue
        method, paths = node.name[3:].upper(), []
        for sub in ast.walk(node):
            values = []
            if isinstance(sub, ast.Compare) and is_path(sub.left):
                values = sub.comparators
            elif isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "startswith" and is_path(sub.func.value):
                values = sub.args
            for value in values:
                items = value.elts if isinstance(value, (ast.Set, ast.Tuple, ast.List)) else [value]
                paths += [i.value for i in items if isinstance(i, ast.Constant) and isinstance(i.value, str) and i.value not in paths]
        for route in paths:
            found.append({"id": f"{method} {route}", "kind": "route", "handler": node.name, "file": str(path.relative_to(root)),
                          "line": node.lineno, "doc": doc_line(node)})
    return found


SCRIPT_FILE = re.compile(r"(?<![\w./-])((?:\./)?[\w./-]+\.(?:py|mjs|cjs|js|ts))\b")


def npm_scripts(root: pathlib.Path, skip: str) -> list[dict]:
    """package.json scripts that run a file of this repo (not `next build` or `playwright test`)."""
    package = json.loads((root / "package.json").read_text())
    found = []
    for name, command in package.get("scripts", {}).items():
        if re.match(skip, name):
            continue
        files = [f.removeprefix("./") for f in SCRIPT_FILE.findall(command) if (root / f.removeprefix("./")).is_file()]
        if not files:
            continue
        file = files[0]
        lines = (root / file).read_text(errors="ignore").split("\n")
        number = next((n for n, ln in enumerate(lines, 1) if re.match(r"(def main\b|if __name__|async function main\b|function main\b)", ln)), 1)
        found.append({"id": f"npm run {name}", "kind": "command", "handler": "", "file": file, "line": number, "doc": command})
    return found


def fetch_method(lines: list[tuple[str, str]], index: int) -> str | None:
    """The HTTP method of a fetch() on this line: from `method: "X"` on it or the next 4 lines, else GET.
    None when the line has no fetch( (a path in a config object, a link): it may be any method."""
    text = lines[index][1]
    if "fetch(" not in text:
        return None
    window = [text] + [t for _, t in lines[index + 1 : index + 5]]
    for number, line in enumerate(window):
        if number and "fetch(" in line:
            break
        match = re.search(r"\bmethod\s*:\s*[\"'`](\w+)[\"'`]", line)
        if match:
            return match.group(1).upper()
        if number and re.search(r"\}\s*\)", line):
            break
    return "GET"


def callers(entries: list[dict], web_dirs: list[pathlib.Path], root: pathlib.Path) -> None:
    """For each route, the front-end lines whose string literal is that path (params match anything)."""
    lines: list[tuple[str, str]] = []
    for folder in web_dirs:
        for path in sorted(folder.rglob("*")):
            if path.suffix in (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte") and ".test." not in path.name and "node_modules" not in path.parts:
                for number, text in enumerate(path.read_text(errors="ignore").split("\n"), 1):
                    lines.append((f"{path.relative_to(root)}:{number}", text))
    fixed = {e["id"].split(" ", 1)[1] for e in entries if e["kind"] in ("route", "page") and "{" not in e["id"]}
    methods = [fetch_method(lines, i) for i in range(len(lines))]
    for entry in entries:
        if entry["kind"] not in ("route", "page"):
            entry["web_calls"] = []
            continue
        method, route = entry["id"].split(" ", 1)
        pattern = re.escape(route)
        pattern = re.sub(r"\\\{[^}]*\\\}", r"(?:\\{[^}]*\\}|\\$\\{[^}]*\\}|[^\"'`/?]+)", pattern)
        # "/x", or `${base}/x` (a base URL from config in front of the path)
        literal = re.compile(r"(?:[\"'`]|`[^`]*?\$\{[^}]*\})" + pattern + r"(?:[?\"'`]|\$\{)")
        typed = re.compile(r"\b" + method + r"\(\s*[\"'`]" + pattern + r"[\"'`]")  # openapi-fetch style api.POST("/x")
        # A route with {params} must not claim a call to a fixed route it happens to match (/cards/junk vs /cards/{key}).
        other = [f for f in fixed if f != route]
        def mine(text: str) -> bool:
            return not any(re.search(r"[\"'`]" + re.escape(f) + r"[?\"'`]", text) for f in other)
        if route == "/":  # every quoted "/" would match: only links and router calls count for the home page
            literal = re.compile(r"(?:href=|push\(|replace\(|redirect\()\s*\{?\s*[\"'`]/[\"'`]")
        hits = [where for where, text in lines if typed.search(text) and mine(text)]
        typed_other = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\(\s*[\"'`]" + pattern + r"[\"'`]")  # same path, other method
        same_method = lambda i: entry["kind"] == "page" or methods[i] in (None, method)  # noqa: E731
        entry["web_calls"] = hits or [where for i, (where, text) in enumerate(lines)
                                      if literal.search(text) and mine(text) and not typed_other.search(text) and same_method(i)]


# The options a refresh reuses (--again); --repo and --out are where, not what.
SAVED = ("api", "cli", "web", "next", "http_server", "scripts", "mcp", "npm_scripts", "npm_skip", "openapi")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--api", action="append", default=[], help="folder with route files (repeatable)")
    ap.add_argument("--cli", action="append", default=[], help="CLI entry file (repeatable)")
    ap.add_argument("--web", action="append", default=[], help="front-end source folder (repeatable)")
    ap.add_argument("--next", action="append", default=[], help="Next.js App Router app/ folder (repeatable)")
    ap.add_argument("--http-server", action="append", default=[], help="Python http.server handler file (repeatable)")
    ap.add_argument("--scripts", action="append", default=[], help="folder of files run directly: python x.py, node x.mjs (repeatable)")
    ap.add_argument("--mcp", action="append", default=[], help="MCP server file registering tools (repeatable)")
    ap.add_argument("--npm-scripts", action="store_true", help="package.json scripts that run a repo file")
    ap.add_argument("--npm-skip", default=r"^(test|lint|typecheck)", help="regex of script names to leave out")
    ap.add_argument("--openapi", help="openapi.json to cross-check the routes against")
    ap.add_argument("--again", action="store_true", help="reuse the options the last run saved in <out>/atlas.config.json")
    args = ap.parse_args()
    config_path = args.out / "atlas.config.json"
    config = json.loads(config_path.read_text()) if config_path.exists() else {}
    if args.again:
        if any(getattr(args, key) != ap.get_default(key) for key in SAVED):
            sys.exit("--again reuses the saved options: give it only --repo and --out")
        if "list_entries" not in config:
            sys.exit(f"--again: no saved options in {config_path} (run once with the options first)")
        for key in SAVED:
            setattr(args, key, config["list_entries"].get(key, ap.get_default(key)))
        print("options from " + str(config_path) + ": " + " ".join(
            f"--{k.replace('_', '-')}" + ("" if v is True else f" {v}") for k in SAVED
            for v in (getattr(args, k) if isinstance(getattr(args, k), list) else [getattr(args, k)])
            if v not in (False, None) and getattr(args, k) != ap.get_default(k)))
    root = args.repo.resolve()
    entries: list[dict] = []
    for folder in args.api:
        for path in sorted((root / folder).rglob("*")):
            if "node_modules" in path.parts or "test" in path.name:
                continue
            if path.suffix == ".py":
                entries += python_routes(path, root)
            elif path.suffix in (".js", ".ts", ".mjs"):
                entries += js_routes(path, root)
    for file in args.cli:
        entries += cli_commands(root / file, root)
    for file in args.mcp:
        entries += mcp_tools(root / file, root)
    for folder in args.next:
        entries += next_entries(root / folder, root)
    for file in args.http_server:
        entries += http_server_routes(root / file, root)
    for folder in args.scripts:
        entries += run_scripts(root / folder, root)
    if args.npm_scripts:
        entries += npm_scripts(root, args.npm_skip)
    seen, unique = set(), []
    for entry in entries:
        if entry["id"] not in seen:
            seen.add(entry["id"])
            unique.append(entry)
    callers(unique, [root / w for w in args.web], root)
    if args.openapi:
        spec = json.loads((root / args.openapi).read_text())
        want = {f"{m.upper()} {p}" for p, ops in spec["paths"].items() for m in ops if m in METHODS}
        have = {e["id"] for e in unique if e["kind"] == "route"}
        if want != have:
            sys.exit(f"routes don't match the OpenAPI schema. missing: {sorted(want - have)} extra: {sorted(have - want)}")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "entries.json").write_text(json.dumps(unique, indent=1))
    config["list_entries"] = {key: getattr(args, key) for key in SAVED}
    config_path.write_text(json.dumps(config, indent=1) + "\n")
    routes = [e for e in unique if e["kind"] == "route"]
    pages = [e for e in unique if e["kind"] == "page"]
    print(f"{len(unique)} entry points: {len(routes)} routes, " + (f"{len(pages)} pages, " if pages else "")
          + f"{len(unique) - len(routes) - len(pages)} commands; "
          f"{sum(not e['web_calls'] for e in routes)} routes with no front-end caller -> {args.out / 'entries.json'}")
    for entry in routes + pages:
        if not entry["web_calls"]:
            print(f"  no front-end caller: {entry['id']}  ({entry['file']}:{entry['line']})")


if __name__ == "__main__":
    main()
