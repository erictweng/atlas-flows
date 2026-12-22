"""The data side of a proposal: its types, who holds what, what moves at each step, and where data rests.

Used by proposal_check.py (these checks run with the others). The keys they read, all top-level in the
proposal JSON unless noted:

  types: [{name, origin, fields: [{name, type, optional?, nullable?, values?, note?}], summary?, ...}]
      origin "api":     checked field by field against --openapi (schema: "<its name there>" if different);
                        every field of the API's schema must be listed, with the same optional / nullable / values
      origin "host":    defined in the host's code: real: {file, line, text}
      origin "planned": a name the spec proposes: GROUND (source + quote, or assumed)
  state: [{name, type, part, initial?, derived?: true, from?: [names], GROUND}]   what each planned part holds
  stores: [{id, name, kind: memory | table | file | browser, holds: [type names], real: {file, line, text}}]
  unused: [{field: "Type.field", why}]          API fields the plan deliberately doesn't touch
  overview: {problem: {text, GROUND}, users?: [{name, wants, GROUND}], build_order?: [{text, GROUND}],
             cut_first?: {text, GROUND}, decisions?: [{text, GROUND}]}
  flow steps: in?, out? (type expressions: "Page<Equipment>", "Equipment[]", "Tier | null", or free text with a
              lowercase prefix: "user: date, note"), uses?: [names], changes?: [names], store?: <store id>

A name is a type ("Equipment"), a field ("Equipment.promised_delivery") or a state item ("rows").
"""
from __future__ import annotations

import re

PRIMITIVES = {"string", "number", "integer", "boolean", "null", "date", "datetime", "void", "unknown", "object", "Map", "Array", "Set"}
ORIGINS = ("api", "host", "planned")
STORE_KINDS = ("memory", "table", "file", "browser")
WRITE_LAYERS = {"store", "database"}


def free_text(expr: str) -> bool:
    return bool(re.match(r"[a-z][a-z ]*:", str(expr)))


def named_types(expr: str, types: dict) -> tuple[set[str], list[str]]:
    """The declared types an expression names, and the words in it that are neither a type nor a primitive."""
    rest, found = str(expr), set()
    for name in sorted(types, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(name) + r"(?!\w)"
        if re.search(pattern, rest):
            found.add(name)
            rest = re.sub(pattern, " ", rest)
    return found, [w for w in re.findall(r"[A-Za-z_]\w*", rest) if w not in PRIMITIVES]


class Data:
    """Lookups over the proposal's data keys."""

    def __init__(self, d: dict):
        self.types = {t.get("name"): t for t in d.get("types", [])}
        self.state = {s.get("name"): s for s in d.get("state", [])}
        self.stores = {s.get("id"): s for s in d.get("stores", [])}
        self.held = {name for s in self.stores.values() for name in s.get("holds", [])} | {h.get("name") for h in d.get("host_data", [])}

    def fields(self, type_name: str) -> set[str]:
        return {f.get("name") for f in self.types.get(type_name, {}).get("fields", [])}

    def resolve(self, name: str) -> str | None:
        """None when the name is a declared type, field or state item; else what is wrong with it."""
        name = str(name)
        if name in self.types or name in self.state:
            return None
        owner, _, field = name.rpartition(".")
        if owner in self.types:
            return None if field in self.fields(owner) else f"{owner} has no field {field!r}"
        return "is not a declared type, Type.field or state item"

    def type_of(self, name: str) -> str | None:
        owner = str(name).rpartition(".")[0]
        return name if name in self.types else owner if owner in self.types else None


def api_fields(schema: dict) -> dict[str, dict]:
    """An OpenAPI object schema as {field: {type, optional, nullable, values}}."""
    required, out = set(schema.get("required", [])), {}

    def kind(s: dict) -> str:
        if "$ref" in s:
            return s["$ref"].rsplit("/", 1)[1]
        if s.get("type") == "array":
            return kind(s.get("items", {})) + "[]"
        return s.get("type", "unknown")

    for name, s in schema.get("properties", {}).items():
        options = s.get("anyOf") or [s]
        real = [o for o in options if o.get("type") != "null"]
        out[name] = {"type": " | ".join(kind(o) for o in real) or "null", "optional": name not in required,
                     "nullable": len(real) < len(options), "values": next((o["enum"] for o in real if "enum" in o), None)}
    return out


def check_types(p) -> list[str]:
    """The data dictionary: every type has fields; API types match the API's own schema field by field."""
    data, problems = Data(p.d), []
    if not data.types:
        return ["types: the data dictionary is empty. List every type the flows move (name, origin, fields)"]
    schemas = ((p.openapi or {}).get("components") or {}).get("schemas") or {}
    for name, t in data.types.items():
        where = f"type {name}"
        fields = t.get("fields") or []
        names = [f.get("name") for f in fields]
        if not name or not fields or len(set(names)) != len(names) or not all(names):
            problems.append(f"{where}: needs a name and a list of uniquely named fields")
        for f in fields:
            unknown = named_types(f.get("type", ""), data.types)[1] if f.get("type") else ["(no type)"]
            if unknown:
                problems.append(f"{where}.{f.get('name')}: type {f.get('type')!r} uses {unknown}, not a declared type or a primitive")
        origin = t.get("origin")
        if origin == "planned":
            problems += p.grounded(where, t)
        elif origin == "host":
            problems += p.real(where, t.get("real"))
        elif origin == "api":
            if p.openapi is None:
                problems.append(f"{where}: origin 'api' needs --openapi to check it against")
                continue
            schema = schemas.get(t.get("schema", name))
            if schema is None:
                problems.append(f"{where}: the API has no schema {t.get('schema', name)!r} (it has {sorted(schemas)})")
                continue
            real = api_fields(schema)
            for missing in sorted(set(real) - set(names)):
                problems.append(f"{where}: the API's field {missing!r} is not listed")
            for f in fields:
                r = real.get(f.get("name"))
                if r is None:
                    problems.append(f"{where}.{f.get('name')}: the API's {t.get('schema', name)} has no such field")
                    continue
                for key, label in (("optional", "optional (may be left out)"), ("nullable", "nullable (may be null)")):
                    if bool(f.get(key)) != r[key]:
                        problems.append(f"{where}.{f['name']}: the API says it is {'' if r[key] else 'not '}{label}")
                if (f.get("values") or None) != r["values"]:
                    problems.append(f"{where}.{f['name']}: allowed values are {r['values']} in the API, {f.get('values')} here")
                if squash_type(f.get("type")) != squash_type(r["type"]):
                    problems.append(f"{where}.{f['name']}: the API's type is {r['type']!r}, not {f.get('type')!r}")
        else:
            problems.append(f"{where}: origin must be one of {ORIGINS}")
    p.stats["types"] = len(data.types)
    p.stats["fields"] = sum(len(t.get("fields") or []) for t in data.types.values())
    return problems


def squash_type(text) -> str:
    return re.sub(r"\s+", "", str(text)).replace("integer", "number")


def check_state(p) -> list[str]:
    """Who holds what: each state item sits in a planned part, has a known type, and derived items say from what."""
    data, problems = Data(p.d), []
    for name, s in data.state.items():
        where = f"state {name}"
        if s.get("part") not in p.parts:
            problems.append(f"{where}: part {s.get('part')!r} is not a part")
        if not s.get("type") or (not free_text(s["type"]) and named_types(s["type"], data.types)[1]):
            problems.append(f"{where}: type {s.get('type')!r} must use declared types or primitives")
        if name in data.types:
            problems.append(f"{where}: a state item can't share a type's name")
        if s.get("derived"):
            if not s.get("from"):
                problems.append(f"{where}: derived, so `from` lists what it is computed from")
            for src in s.get("from", []):
                wrong = data.resolve(src)
                if wrong:
                    problems.append(f"{where}: from {src!r} {wrong}")
        problems += p.grounded(where, s)
    return problems


def check_stores(p) -> list[str]:
    """Where data rests: each store names the types it holds and a real line; real store steps say which store."""
    data, problems = Data(p.d), []
    for sid, s in data.stores.items():
        where = f"store {sid}"
        if not re.fullmatch(r"[a-z0-9-]+", str(sid)) or not s.get("name") or s.get("kind") not in STORE_KINDS:
            problems.append(f"{where}: needs an id, a name and a kind (one of {STORE_KINDS})")
        for held in s.get("holds") or ["(nothing)"]:
            if held not in data.types:
                problems.append(f"{where}: holds {held!r}, which is not a declared type")
        problems += p.real(where, s.get("real"))
    for flow in p.flows:
        used = {s.get("store") for s in flow.get("steps", [])}
        for n, step in enumerate(flow.get("steps", []), 1):
            where = f"flow {flow.get('id')} step {n}"
            if step.get("store") and step["store"] not in data.stores:
                problems.append(f"{where}: store {step['store']!r} is not a store")
            elif "real" in step and step.get("layer") in WRITE_LAYERS and data.stores and not step.get("store"):
                problems.append(f"{where}: a real {step['layer']} step names the store it touches")
        for name in flow.get("writes", []):
            owner = data.type_of(name)
            holders = {sid for sid, s in data.stores.items() if owner in s.get("holds", [])}
            if holders and not holders & used:
                problems.append(f"flow {flow.get('id')}: writes {name}, held by store {sorted(holders)}, but no step names that store")
    return problems


def check_steps(p) -> list[str]:
    """What moves at each step: in / out are known types, a step's input was produced earlier in the flow (or is
    held in state), and every crossing into the host says what is sent and what comes back."""
    data, problems = Data(p.d), []
    state_types = set().union(*[named_types(s.get("type", ""), data.types)[0] for s in data.state.values()]) if data.state else set()
    for flow in p.flows:
        steps, produced = flow.get("steps", []), set()
        for n, step in enumerate(steps, 1):
            where = f"flow {flow.get('id')} step {n}"
            for key in ("in", "out"):
                expr = step.get(key)
                if expr is None or free_text(expr):
                    continue
                found, unknown = named_types(expr, data.types)
                if unknown or not str(expr).strip():
                    problems.append(f"{where}: {key} {expr!r} uses {unknown or 'nothing'}; name declared types, or start free text with a word and a colon")
                if key == "in":
                    for name in sorted(found - produced - state_types):
                        problems.append(f"{where}: takes in {name}, which no earlier step of this flow puts out and no state holds")
                else:
                    produced |= found
            for key in ("uses", "changes"):
                for name in step.get(key, []):
                    wrong = data.resolve(name)
                    if wrong:
                        problems.append(f"{where}: {key} {name!r} {wrong}")
            if n > 1 and "real" in step and "part" in steps[n - 2]:  # a crossing into the host
                if not steps[n - 2].get("out"):
                    problems.append(f"flow {flow.get('id')} step {n - 1}: crosses into the host next, so `out` says what is sent")
                run = n - 1
                while run < len(steps) and "real" in steps[run]:
                    run += 1
                if not any(s.get("out") for s in steps[n - 1:run]):
                    problems.append(f"{where}: this run of host steps has no `out`: say what comes back")
                if run < len(steps) and not steps[run].get("in"):
                    problems.append(f"flow {flow.get('id')} step {run + 1}: first planned step after the host, so `in` says what it receives")
        if not any(s.get(k) for s in steps for k in ("in", "out", "uses", "changes")):
            problems.append(f"flow {flow.get('id')}: no step says what data it takes, gives, uses or changes")
    return problems


def check_field_coverage(p) -> list[str]:
    """Every field is used by some step or listed as unused; reads and writes are real names; whatever a flow reads
    was loaded by an earlier flow, starts with an initial value, or is held by the host."""
    data, problems = Data(p.d), []
    touched = {name for f in p.flows for s in f.get("steps", []) for key in ("uses", "changes") for name in s.get(key, [])}
    whole = {t for t in touched if t in data.types}  # naming a type alone doesn't use its fields
    unused = {u.get("field"): u for u in p.d.get("unused", [])}
    for field, u in unused.items():
        wrong = data.resolve(field) if "." in str(field) else "must be Type.field"
        if wrong:
            problems.append(f"unused {field!r}: {wrong}")
        elif len(str(u.get("why", "")).strip()) < 6:
            problems.append(f"unused {field}: say why in a few words")
        elif field in touched:
            problems.append(f"unused {field}: but a step uses it")
    for name, t in data.types.items():
        for f in t.get("fields") or []:
            ref = f"{name}.{f.get('name')}"
            if ref not in touched and ref not in unused:
                problems.append(f"field {ref}: no step uses or changes it, and `unused` doesn't say why"
                                + (" (a step names the whole type; name the fields)" if name in whole else ""))
    order = sorted(p.flows, key=lambda f: (f.get("spec_flow") if isinstance(f.get("spec_flow"), int) else 10**6))
    loaded = set()
    for flow in order:
        for key in ("reads", "writes"):
            for name in flow.get(key, []):
                wrong = data.resolve(name)
                if wrong:
                    problems.append(f"flow {flow.get('id')}: {key} {name!r} {wrong}")
        loaded |= set(flow.get("writes", []))
        for name in flow.get("reads", []):
            item = data.state.get(name)
            served = data.types.get(data.type_of(name) or "", {}).get("origin") == "api"  # the API itself serves its own types
            if name in loaded or served or data.type_of(name) in data.held or (item and (item.get("derived") or "initial" in item)):
                continue
            if data.resolve(name) is None:
                problems.append(f"flow {flow.get('id')}: reads {name}, which no earlier flow loads, no store holds, and has no initial value")
    return problems


def check_overview(p) -> list[str]:
    """The first screen: the problem in the spec's words; users, build order, first cut and decisions when given."""
    over, problems = p.d.get("overview") or {}, []
    if not (over.get("problem") or {}).get("text"):
        return ["overview: needs `problem` (a sentence or two, with its spec quote): it is the map's first screen"]
    items = [("problem", over["problem"])] + ([("cut_first", over["cut_first"])] if over.get("cut_first") else [])
    for key in ("users", "build_order", "decisions"):
        items += [(f"{key}[{i}]", item) for i, item in enumerate(over.get(key) or [], 1)]
    for label, item in items:
        if not (item.get("text") or (item.get("name") and item.get("wants"))):
            problems.append(f"overview {label}: needs text (users: name + wants)")
        problems += p.grounded(f"overview {label}", item)
    return problems


CHECKS = [check_types, check_state, check_stores, check_steps, check_field_coverage, check_overview]
