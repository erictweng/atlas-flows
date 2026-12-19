"""List every place the outside world enters a codebase, and where its front end calls each one.

Finds, without running the code:
  - FastAPI / APIRouter routes   (@app.get, @router.post, ... with APIRouter(prefix=...))
  - Flask routes                 (@app.route("/x", methods=[...]))
  - Express / Hono style routes  (app.get("/x", ...), router.post('/x', ...)) in .js/.ts files
  - Typer / Click CLI commands   (@app.command(), @cli.command("name"))
and, for each route, the front-end lines that call it (any string literal that matches the path).

Usage:
  python list_entries.py --repo <repo> --out <flows dir> [--api <dir> ...] [--cli <file> ...]
                         [--web <dir> ...] [--openapi <openapi.json>]

Writes <flows dir>/entries.json. With --openapi, every route in the schema must be found (and nothing
extra), or the script stops: that is the check that no entry point was missed.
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
    return found


def callers(entries: list[dict], web_dirs: list[pathlib.Path], root: pathlib.Path) -> None:
    """For each route, the front-end lines whose string literal is that path (params match anything)."""
    lines = []
    for folder in web_dirs:
        for path in sorted(folder.rglob("*")):
            if path.suffix in (".ts", ".tsx", ".js", ".jsx", ".vue", ".svelte") and ".test." not in path.name and "node_modules" not in path.parts:
                for number, text in enumerate(path.read_text(errors="ignore").split("\n"), 1):
                    lines.append((f"{path.relative_to(root)}:{number}", text))
    fixed = {e["id"].split(" ", 1)[1] for e in entries if e["kind"] == "route" and "{" not in e["id"]}
    for entry in entries:
        if entry["kind"] != "route":
            entry["web_calls"] = []
            continue
        method, route = entry["id"].split(" ", 1)
        pattern = re.escape(route)
        pattern = re.sub(r"\\\{[^}]*\\\}", r"(?:\\{[^}]*\\}|\\$\\{[^}]*\\}|[^\"'`/?]+)", pattern)
        literal = re.compile(r"[\"'`]" + pattern + r"(?:[?\"'`]|\$\{)")
        typed = re.compile(r"\b" + method + r"\(\s*[\"'`]" + pattern + r"[\"'`]")  # openapi-fetch style api.POST("/x")
        # A route with {params} must not claim a call to a fixed route it happens to match (/cards/junk vs /cards/{key}).
        other = [f for f in fixed if f != route]
        def mine(text: str) -> bool:
            return not any(re.search(r"[\"'`]" + re.escape(f) + r"[?\"'`]", text) for f in other)
        hits = [where for where, text in lines if typed.search(text) and mine(text)]
        typed_other = re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\(\s*[\"'`]" + pattern + r"[\"'`]")  # same path, other method
        entry["web_calls"] = hits or [where for where, text in lines if literal.search(text) and mine(text) and not typed_other.search(text)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--api", action="append", default=[], help="folder with route files (repeatable)")
    ap.add_argument("--cli", action="append", default=[], help="CLI entry file (repeatable)")
    ap.add_argument("--web", action="append", default=[], help="front-end source folder (repeatable)")
    ap.add_argument("--openapi", help="openapi.json to cross-check the routes against")
    args = ap.parse_args()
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
    routes = [e for e in unique if e["kind"] == "route"]
    print(f"{len(unique)} entry points: {len(routes)} routes, {len(unique) - len(routes)} commands; "
          f"{sum(not e['web_calls'] for e in routes)} routes with no front-end caller -> {args.out / 'entries.json'}")


if __name__ == "__main__":
    main()
