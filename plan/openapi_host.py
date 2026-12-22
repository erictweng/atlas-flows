"""Make a host from an API's OpenAPI document alone: no server code, no tracing. About a second.

    python plan/openapi_host.py --openapi <openapi.json or http://host/openapi.json> --out <dir> [--name "Their API"]

Writes into <out>/host (a small git repo, so the map builder can read it):
  openapi.json          the contract, one key per line, so every route and field has a line to point at
  .atlas/model.json     one system, "<name> (contract only)", holding the contract file
and next to it:
  <out>/entries.json    every route as an entry point: {id: "GET /x", file: "openapi.json", line}
  <out>/types.json      every schema as a proposal `types` entry (origin "api"), ready to paste into a proposal
  <out>/routes.md       one line per route: what goes in, what comes back

A proposal then attaches to these routes exactly as it would to real code (plan/proposal_check.py --host
<out>/host --entries <out>/entries.json). What the map can honestly say about such a host is its contract:
routes, types and allowed values. Where it stores data is unknown, and the map says so.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import proposal_data  # noqa: E402

METHODS = ("get", "post", "put", "patch", "delete")


def ref_name(schema: dict | None) -> str:
    """A response or body schema as a short type expression."""
    if not schema:
        return ""
    if "$ref" in schema:
        return schema["$ref"].rsplit("/", 1)[1]
    if schema.get("type") == "array":
        return ref_name(schema.get("items")) + "[]"
    return schema.get("type", "")


def body_of(part: dict | None) -> str:
    return ref_name((((part or {}).get("content") or {}).get("application/json") or {}).get("schema"))


def routes(doc: dict, text: str) -> list[dict]:
    """Every method of every path, with the line of its method key in the pretty-printed document."""
    lines, found = text.split("\n"), []
    for path, item in doc.get("paths", {}).items():
        at = next(i for i, line in enumerate(lines) if line.rstrip().rstrip("{").rstrip() == f'  {json.dumps(path)}:')
        for method, op in item.items():
            if method not in METHODS:
                continue
            line = next(i for i in range(at + 1, len(lines)) if lines[i].startswith(f'   "{method}":'))
            ok = next((r for code, r in sorted(op.get("responses", {}).items()) if code.startswith("2")), None)
            params = [f"{p['name']}{'' if p.get('required') else '?'}" for p in op.get("parameters", []) if p.get("in") == "query"]
            found.append({"id": f"{method.upper()} {path}", "kind": "route", "handler": op.get("operationId", ""), "file": "openapi.json",
                          "line": line + 1, "doc": op.get("summary", ""), "web_calls": [],
                          "takes": body_of(op.get("requestBody")), "query": params, "returns": body_of(ok),
                          "errors": sorted(code for code in op.get("responses", {}) if not code.startswith("2"))})
    return found


def types(doc: dict) -> list[dict]:
    out = []
    for name, schema in ((doc.get("components") or {}).get("schemas") or {}).items():
        if schema.get("type") != "object" and "properties" not in schema:
            continue
        fields = []
        for field, f in proposal_data.api_fields(schema).items():
            item = {"name": field, "type": f["type"]}
            item.update({k: True for k in ("optional", "nullable") if f[k]})
            if f["values"]:
                item["values"] = f["values"]
            note = schema["properties"][field].get("description")
            if note:
                item["note"] = note
            fields.append(item)
        out.append({"name": name, "origin": "api", "fields": fields})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--openapi", required=True, help="a file path or an http(s) URL")
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--name")
    args = ap.parse_args()
    raw = urllib.request.urlopen(args.openapi, timeout=20).read().decode() if args.openapi.startswith("http") else pathlib.Path(args.openapi).read_text()
    doc = json.loads(raw)
    text = json.dumps(doc, indent=1, ensure_ascii=False)
    name = args.name or doc.get("info", {}).get("title", "API")
    host = args.out / "host"
    if host.exists():
        shutil.rmtree(host)
    (host / ".atlas").mkdir(parents=True)
    (host / "openapi.json").write_text(text + "\n")
    found, kinds = routes(doc, text), types(doc)
    model = {"name": name, "publish": False, "editorUrl": "", "open": ["world", "api"], "root": {"id": "world", "kind": "world", "name": name, "children": [
        {"id": "api", "kind": "system", "name": f"{name} (contract only)",
         "summary": f"Known from its OpenAPI document alone: {len(found)} routes, {len(kinds)} types. Its code and storage are not known.",
         "children": [{"id": "contract", "name": "API contract", "summary": f"{len(found)} routes and {len(kinds)} types, as the API publishes them",
                       "paths": ["openapi.json"]}]}]}, "links": []}
    (host / ".atlas/model.json").write_text(json.dumps(model, indent=1))
    for git in (["init", "-q"], ["add", "-A"], ["-c", "user.name=atlas", "-c", "user.email=atlas@localhost", "commit", "-qm", "API contract"]):
        subprocess.run(["git", *git], cwd=host, check=True, capture_output=True)
    (args.out / "entries.json").write_text(json.dumps(found, indent=1))
    (args.out / "types.json").write_text(json.dumps(kinds, indent=1, ensure_ascii=False))
    rows = [f"- `{r['id']}`" + (f" query `{', '.join(r['query'])}`" if r["query"] else "") + (f" takes `{r['takes']}`" if r["takes"] else "")
            + (f" returns `{r['returns']}`" if r["returns"] else "") + (f" errors {', '.join(r['errors'])}" if r["errors"] else "") + f" (openapi.json:{r['line']})"
            for r in found]
    (args.out / "routes.md").write_text(f"# {name}: routes\n\n" + "\n".join(rows) + "\n")
    print(f"{name}: {len(found)} routes, {len(kinds)} types ({sum(len(k['fields']) for k in kinds)} fields) -> {host}")


if __name__ == "__main__":
    main()
