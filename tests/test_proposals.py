"""plan/proposal_check.py: a proposal is checked against its spec and the real code it attaches to.

One small fixture: a 2-route FastAPI host, a spec with 3 core flows, and a proposal that passes. Each test
breaks one thing in a copy of it and expects that check to say so.
"""
import copy
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plan"))
import proposal_check  # noqa: E402

APP = '''from fastapi import FastAPI

app = FastAPI()
items = {}


@app.get("/items")
def list_items():
    return list(items.values())


@app.patch("/items/{item_id}")
def change_item(item_id: str, body: dict):
    items[item_id]["due"] = body["due"]
    return items[item_id]
'''

SPEC = '''# Due dates board

## Core flows
1. **See the list.** `GET /items`, then show every item with its due date.
2. **Change a date.** Type a date, Save, PATCH `/items/{id}`; on 200 replace the row.
3. **Print it.** A print button. Not in v1.

## Files
- `src/api.ts`: every fetch.
- `src/List.tsx`: the list and the date input.

## Pitch
People miss due dates because the list lives in a spreadsheet.

## State
- `rows: Item[]` in the list, from the load.
- `DateChange`: `{ due }`, what Save sends.

## Users
- Pat, the planner: "Which items are due this week?"
'''


def good():
    q = lambda line, text: {"source": f"spec.md:{line}", "quote": text}  # noqa: E731
    return {
        "name": "due-board", "title": "Due dates board", "status": "draft", "branch": None, "spec": ["spec.md"],
        "parts": [
            {"id": "api", "name": "API layer", "kind": "client", "summary": "Every fetch", "files": ["src/api.ts"], **q(9, "every fetch")},
            {"id": "list", "name": "List", "kind": "screen", "summary": "The list and the date input", "files": ["src/List.tsx"],
             **q(10, "the list and the date input")},
        ],
        "attachments": [
            {"id": "get-items", "from": "api", "route": "GET /items",
             "to": {"file": "app.py", "line": 7, "text": '@app.get("/items")'}, "label": "GET /items", **q(4, "`GET /items`")},
            {"id": "patch-item", "from": "api", "route": "PATCH /items/{id}",
             "to": {"file": "app.py", "line": 12, "text": '@app.patch("/items/{item_id}")'}, "label": "PATCH /items/{id}",
             **q(5, "PATCH `/items/{id}`")},
        ],
        "host_data": [{"name": "Item", "file": "app.py", "line": 4, "text": "items = {}"}],
        "types": [
            {"name": "Item", "origin": "host", "real": {"file": "app.py", "line": 4, "text": "items = {}"},
             "fields": [{"name": "id", "type": "string"}, {"name": "due", "type": "string", "nullable": True}]},
            {"name": "DateChange", "origin": "planned", "fields": [{"name": "due", "type": "string"}], **q(17, "`DateChange`: `{ due }`")},
        ],
        "state": [{"name": "rows", "type": "Item[]", "part": "list", **q(16, "`rows: Item[]` in the list")}],
        "stores": [{"id": "items", "name": "Items", "kind": "memory", "holds": ["Item"], "real": {"file": "app.py", "line": 4, "text": "items = {}"}}],
        "unused": [],
        "overview": {"problem": {"text": "People miss due dates.", **q(13, "People miss due dates")},
                     "users": [{"name": "Pat", "wants": "Which items are due this week?", **q(20, "Which items are due this week?")}]},
        "sample": {"name": "Item 7", "note": "Made-up values, to show what the data looks like.",
                   "values": {"Item.id": "7", "Item.due": "2027-01-05", "DateChange.due": "2027-01-12"}},
        "flows": [
            {"id": "see-the-list", "title": "See the list", "spec_flow": 1, "level": "short", "reads": ["Item"], "writes": ["rows"],
             "why": {"text": "Pat sees every due date before one is missed.", "user": "Pat", **q(13, "People miss due dates")},
             **q(4, "show every item with its due date"), "steps": [
                 {"part": "list", "layer": "screen", "does": "The page opens and asks for the items.", **q(4, "See the list")},
                 {"part": "api", "layer": "client", "does": "The API layer sends GET /items.", "out": "request: GET /items", **q(4, "`GET /items`")},
                 {"real": {"file": "app.py", "line": 9, "text": "return list(items.values())"}, "layer": "route",
                  "does": "The host returns every item.", "attachment": "get-items", "out": "Item[]", "store": "items", "uses": ["Item.id"]},
                 {"part": "list", "layer": "screen", "does": "The list keeps the items and shows each due date.", "in": "Item[]",
                  "changes": ["rows"], "uses": ["Item.due"], "example": "Item 7 · due 2027-01-05",
                  **q(4, "show every item with its due date")}]},
            {"id": "change-a-date", "title": "Change a date", "spec_flow": 2, "level": "short", "reads": [], "writes": ["Item.due"],
             "why": {"text": "Pat fixes a date in the list, not a spreadsheet.", "user": "Pat",
                     "assumed": "the spec gives no reason for changing a date"},
             **q(5, "Change a date"), "steps": [
                 {"part": "list", "layer": "screen", "does": "The user types a date and presses Save.", **q(5, "Type a date, Save")},
                 {"part": "api", "layer": "client", "does": "The API layer sends the PATCH.", "out": "DateChange", "uses": ["DateChange.due"],
                  "assumed": "the spec names the call, not the function"},
                 {"real": {"file": "app.py", "line": 14, "text": 'items[item_id]["due"] = body["due"]'}, "layer": "store",
                  "does": "The host saves the new due date.", "attachment": "patch-item", "in": "DateChange", "out": "Item",
                  "store": "items", "changes": ["Item.due"]},
                 {"part": "list", "layer": "screen", "does": "The returned row replaces the old one.", "in": "Item", "changes": ["rows"],
                  "picture": {"kind": "bar", "unit": "days", "marks": [{"label": "old due", "value": 5}, {"label": "new due", "value": 12}],
                              "gap": "7 days later"},
                  **q(5, "on 200 replace the row")}]},
        ],
        "not_drawn": [{"spec_flow": 3, "why": "the spec says it is not in v1"}],
        "questions": [{"id": "empty", "q": "What shows when there are no items?", "why": "the spec has no empty state"}],
    }


class ProposalCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.host, cls.spec_root = cls.tmp / "host", cls.tmp / "plans"
        cls.host.mkdir()
        cls.spec_root.mkdir()
        (cls.host / "app.py").write_text(APP)
        (cls.spec_root / "spec.md").write_text(SPEC)
        # entries.json comes from the real lister, so the attachment checks see what a real run sees
        subprocess.run([sys.executable, str(ROOT / "scripts/list_entries.py"), "--repo", cls.host, "--out", cls.tmp / "flows", "--api", "."],
                       check=True, capture_output=True)
        cls.entries = json.loads((cls.tmp / "flows/entries.json").read_text())

    def problems(self, data):
        return proposal_check.check(data, self.host, self.entries, self.spec_root)[0]

    def broken(self, change, expect):
        data = copy.deepcopy(good())
        change(data)
        found = self.problems(data)
        self.assertTrue(any(expect in p for p in found), f"expected a problem with {expect!r}, got {found}")

    def test_the_good_proposal_passes_with_a_summary(self):
        problems, summary = proposal_check.check(good(), self.host, self.entries, self.spec_root)
        self.assertEqual(problems, [])
        self.assertEqual(summary, "proposal due-board: 2 parts, 2 attachments, 2 flows (2 cross into the host), "
                                  "2 types (3 fields), 16 quoted, 2 assumed, 1 questions open: OK")

    def test_the_fixture_routes_are_real_entry_points(self):
        self.assertEqual(sorted(e["id"] for e in self.entries), ["GET /items", "PATCH /items/{item_id}"])

    # shape
    def test_planned_step_carries_no_code(self):
        self.broken(lambda d: d["flows"][0]["steps"][0].update(file="src/List.tsx", line=3), "a planned step has no code")

    def test_part_says_what_it_does(self):
        self.broken(lambda d: d["parts"][0].pop("summary"), "says in a few words what it does")

    def test_step_both_planned_and_real(self):
        self.broken(lambda d: d["flows"][0]["steps"][2].update(part="api"), "either planned")

    def test_unknown_part_and_duplicate_id(self):
        self.broken(lambda d: d["attachments"][0].update(**{"from": "nope"}), "from 'nope' is not a part")
        self.broken(lambda d: d["parts"][1].update(id="api"), "id must be unique")

    # grounded
    def test_quote_not_on_its_spec_line(self):
        self.broken(lambda d: d["parts"][0].update(quote="every request"), "spec.md:9 does not contain")

    def test_source_outside_the_spec_list(self):
        self.broken(lambda d: d["parts"][0].update(source="notes.md:2"), "is not one of the proposal's spec files")

    def test_neither_quoted_nor_assumed(self):
        self.broken(lambda d: [d["parts"][0].pop(k) for k in ("source", "quote")], "needs source + quote")

    # real
    def test_real_line_that_moved(self):
        self.broken(lambda d: d["flows"][0]["steps"][2]["real"].update(line=10), "app.py:10 does not contain")

    def test_route_that_isnt_an_entry_point(self):
        self.broken(lambda d: d["attachments"][1].update(route="DELETE /items/{id}"), "matches no host route")

    def test_route_with_the_wrong_path_or_method(self):
        self.broken(lambda d: d["attachments"][1].update(route="PATCH /item/{id}"), "matches no host route")
        self.broken(lambda d: d["attachments"][0].update(route="POST /items"), "matches no host route")

    def test_route_is_matched_whatever_the_parameter_is_called(self):
        data = good()
        proposal_check.check(data, self.host, self.entries, self.spec_root)
        self.assertEqual(data["attachments"][1]["host_route"], "PATCH /items/{item_id}")

    def test_attachment_lands_away_from_its_route(self):
        self.broken(lambda d: d["attachments"][0].update(to={"file": "app.py", "line": 14, "text": 'items[item_id]["due"]'}),
                    "is not GET /items")

    def test_host_data_line_checked(self):
        self.broken(lambda d: d["host_data"][0].update(text="items = []"), "app.py:4 does not contain")

    # crossings
    def test_crossing_without_an_attachment(self):
        self.broken(lambda d: d["flows"][1]["steps"][2].pop("attachment"), "names the attachment it uses")

    def test_crossing_through_the_wrong_attachment(self):
        def change(d):
            d["parts"].append({"id": "other", "name": "Other", "kind": "screen", "summary": "Another screen", "assumed": "for this test only"})
            d["flows"][1]["steps"][1].update(part="other")
        self.broken(change, "but this crossing goes other -> app.py")

    # coverage
    def test_attachment_no_flow_crosses(self):
        self.broken(lambda d: d["flows"][1]["steps"][2].update(attachment="get-items"), "attachment patch-item: no flow step crosses it")

    def test_part_no_flow_uses(self):
        self.broken(lambda d: d["parts"].append({"id": "chart", "name": "Chart", "kind": "screen", "summary": "A chart",
                                                 "assumed": "for this test only"}), "part chart: no flow uses it")

    def test_spec_flow_neither_drawn_nor_left_out(self):
        self.broken(lambda d: d.update(not_drawn=[]), "spec flow 3 (Print it): no flow draws it")

    def test_flow_pointing_at_a_spec_flow_that_doesnt_exist(self):
        self.broken(lambda d: d["flows"][0].update(spec_flow=9), "spec_flow 9 is not a numbered item")

    # data: types, state, stores, what moves at each step, coverage, overview (plan/proposal_data.py)
    def test_no_data_dictionary(self):
        self.broken(lambda d: d.update(types=[]), "the data dictionary is empty")

    def test_field_type_that_isnt_declared(self):
        self.broken(lambda d: d["types"][1]["fields"][0].update(type="Datee"), "type 'Datee' uses ['Datee']")

    def test_planned_type_needs_its_spec_words_and_host_type_its_line(self):
        self.broken(lambda d: d["types"][1].update(quote="not in the spec at all"), "type DateChange: spec.md:17 does not contain")
        self.broken(lambda d: d["types"][0]["real"].update(line=5), "type Item: app.py:5 does not contain")

    def test_api_type_needs_the_contract(self):
        self.broken(lambda d: d["types"][0].update(origin="api"), "origin 'api' needs --openapi")

    def test_state_sits_in_a_part_with_a_known_type(self):
        self.broken(lambda d: d["state"][0].update(part="nowhere"), "state rows: part 'nowhere' is not a part")
        self.broken(lambda d: d["state"][0].update(type="Thing[]"), "state rows: type 'Thing[]' must use declared types")
        self.broken(lambda d: d["state"].append({"name": "late", "type": "Item[]", "part": "list", "derived": True, "assumed": "for this test"}),
                    "state late: derived, so `from` lists")

    def test_store_and_real_store_steps(self):
        self.broken(lambda d: d["stores"][0].update(holds=["Thing"]), "store items: holds 'Thing'")
        self.broken(lambda d: d["flows"][1]["steps"][2].pop("store"), "a real store step names the store it touches")
        self.broken(lambda d: d["flows"][1]["steps"][2].update(store=None, layer="route"), "writes Item.due, held by store ['items'], but no step names that store")

    def test_step_takes_in_something_nothing_put_out(self):
        self.broken(lambda d: d["flows"][1]["steps"][2].update({"in": "Item"}) or d["flows"][1]["steps"][1].pop("out"),
                    "crosses into the host next, so `out` says what is sent")
        self.broken(lambda d: d["flows"][0]["steps"][3].update({"in": "DateChange"}), "takes in DateChange, which no earlier step")
        self.broken(lambda d: d["flows"][0]["steps"][2].pop("out"), "this run of host steps has no `out`")
        self.broken(lambda d: d["flows"][0]["steps"][3].pop("in"), "first planned step after the host, so `in` says what it receives")
        self.broken(lambda d: d["flows"][0]["steps"][2].update(out="Itemz[]"), "out 'Itemz[]' uses ['Itemz']")

    def test_step_names_a_field_that_doesnt_exist(self):
        self.broken(lambda d: d["flows"][0]["steps"][3].update(uses=["Item.colour"]), "uses 'Item.colour' Item has no field 'colour'")

    def test_every_field_is_used_or_listed_unused(self):
        self.broken(lambda d: d["flows"][0]["steps"][2].update(uses=[]), "field Item.id: no step uses or changes it")
        data = good()
        data["flows"][0]["steps"][2]["uses"] = []
        data["unused"] = [{"field": "Item.id", "why": "never shown on this board"}]
        self.assertEqual(self.problems(data), [])
        self.broken(lambda d: d.update(unused=[{"field": "Item.id", "why": "never shown on this board"}]), "unused Item.id: but a step uses it")

    def test_reads_and_writes_are_real_names_loaded_in_order(self):
        self.broken(lambda d: d["flows"][0].update(writes=["Item.colour"]), "writes 'Item.colour' Item has no field 'colour'")
        self.broken(lambda d: d["flows"][0].update(reads=["Vendor"]), "reads 'Vendor' is not a declared type")
        self.broken(lambda d: (d["flows"][0].update(writes=[]), d["flows"][1].update(reads=["rows"], writes=["Item.due"])),
                    "flow change-a-date: reads rows, which no earlier flow loads")

    def test_overview_needs_the_problem_in_the_specs_words(self):
        self.broken(lambda d: d.pop("overview"), "overview: needs `problem`")
        self.broken(lambda d: d["overview"]["problem"].update(quote="nothing like this"), "overview problem: spec.md:13 does not contain")

    def test_api_types_are_checked_field_by_field(self):
        contract = {"components": {"schemas": {"Item": {"type": "object", "required": ["id", "due"], "properties": {
            "id": {"type": "string"}, "due": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}}}}
        data = good()
        data["types"][0] = {"name": "Item", "origin": "api", "fields": [{"name": "id", "type": "string"}, {"name": "due", "type": "string", "nullable": True}]}
        check = lambda d: proposal_check.check(d, self.host, self.entries, self.spec_root, contract)[0]  # noqa: E731
        self.assertEqual(check(data), [])
        for change, expect in ((lambda f: f[1].pop("nullable"), "Item.due: the API says it is nullable"),
                               (lambda f: f[0].update(optional=True), "Item.id: the API says it is not optional"),
                               (lambda f: f.pop(0), "the API's field 'id' is not listed"),
                               (lambda f: f.append({"name": "colour", "type": "string"}), "Item.colour: the API's Item has no such field"),
                               (lambda f: f[0].update(type="number"), "Item.id: the API's type is 'string'"),
                               (lambda f: f[0].update(values=["a"]), "Item.id: allowed values are None in the API")):
            broken = copy.deepcopy(data)
            change(broken["types"][0]["fields"])
            broken["unused"] = [{"field": "Item.colour", "why": "for this test only"}] if "colour" in expect else []
            self.assertTrue(any(expect in p for p in check(broken)), f"{expect!r} not in {check(broken)}")

    # meaning with little text: a why per flow, a sample row, examples and pictures, the word budget
    def test_every_flow_says_why_it_exists(self):
        self.broken(lambda d: d["flows"][0].pop("why"), "flow see-the-list: needs a `why`")
        self.broken(lambda d: d["flows"][0]["why"].update(text=""), "flow see-the-list: needs a `why`")

    def test_why_is_twelve_words_at_most(self):
        self.broken(lambda d: d["flows"][0]["why"].update(text="Pat sees every single due date on the list well before one is missed."),
                    "why.text is one line of at most 12 words")
        data = good()
        data["flows"][0]["why"]["text"] = "Pat sees every due date on the list before one is missed."  # 12 words
        self.assertEqual(self.problems(data), [])

    def test_why_is_grounded_and_an_assumed_why_is_counted(self):
        self.broken(lambda d: d["flows"][0]["why"].update(quote="nothing like this"), "flow see-the-list why: spec.md:13 does not contain")
        self.broken(lambda d: [d["flows"][0]["why"].pop(k) for k in ("source", "quote")], "flow see-the-list why: needs source + quote")
        data = good()
        data["flows"][1]["why"] = {"text": "Pat fixes a date in the list.", **{"source": "spec.md:13", "quote": "the list lives in a spreadsheet"}}
        summary = proposal_check.check(data, self.host, self.entries, self.spec_root)[1]
        self.assertIn("17 quoted, 1 assumed", summary)

    def test_why_user_is_one_of_the_overview_users(self):
        self.broken(lambda d: d["flows"][0]["why"].update(user="Sam"), "why.user 'Sam' is not one of overview.users ['Pat']")
        data = good()
        data["flows"][0]["why"].pop("user")
        self.assertEqual(self.problems(data), [], "a why may leave out the user")

    def test_does_is_fifteen_words_at_most(self):
        self.broken(lambda d: d["flows"][0]["steps"][0].update(does="The page opens and right away asks the API layer for every item it has today."),
                    "`does` is one plain sentence of at most 15 words")
        data = good()
        data["flows"][0]["steps"][0]["does"] = "The page opens and right away asks the API layer for every item · today."  # 15 words, · is not one
        self.assertEqual(self.problems(data), [])

    def test_example_is_fourteen_words_at_most(self):
        self.broken(lambda d: d["flows"][0]["steps"][3].update(example="Item 7 is due on 2027-01-05 and item 8 is due on 2027-01-09 too, today"),
                    "`example` is one line of at most 14 words")
        self.broken(lambda d: d["flows"][0]["steps"][3].update(example=["Item 7"]), "`example` is one line of real-looking values")
        data = good()
        data["flows"][0]["steps"][3]["example"] = "Item 7 = due 2027-01-05 · item 8 = due 2027-01-09 · item 9 = due 2027-01-12"  # 12 words, 18 tokens
        self.assertEqual(self.problems(data), [])

    def test_sample_names_declared_fields_with_allowed_values(self):
        self.broken(lambda d: d["sample"]["values"].update({"Item.colour": "red"}), "sample value 'Item.colour' Item has no field 'colour'")
        self.broken(lambda d: d["sample"]["values"].update({"nope": 1}), "sample value 'nope' is not a declared type")
        self.broken(lambda d: d["types"][0]["fields"][0].update(values=["A1", "B2"]), "sample value Item.id: '7' is not one of its allowed values")
        data = good()
        data["types"][0]["fields"][1]["values"] = ["2027-01-05"]
        data["sample"]["values"]["Item.due"] = None  # nullable, so null is allowed too
        data["sample"]["values"]["rows"] = "1 item"  # a state item
        self.assertEqual(self.problems(data), [])

    def test_sample_has_a_name_a_note_and_values(self):
        self.broken(lambda d: d["sample"].pop("name"), "sample: needs a name (which row it is) and a note")
        self.broken(lambda d: d["sample"].pop("note"), "sample: needs a name (which row it is) and a note")
        self.broken(lambda d: d["sample"].update(values={}), "sample: values maps Type.field or state names")

    def test_a_plan_with_types_shows_one_sample_row(self):
        self.broken(lambda d: d.pop("sample"), "a plan with types shows one sample row")

    def test_picture_is_a_bar_with_two_or_three_short_numeric_marks(self):
        pic = lambda d: d["flows"][1]["steps"][3]["picture"]  # noqa: E731
        self.broken(lambda d: pic(d).update(kind="pie"), "flow change-a-date step 4 picture: kind must be 'bar'")
        self.broken(lambda d: pic(d)["marks"].pop(), "picture: has 2 or 3 marks")
        self.broken(lambda d: pic(d)["marks"].extend([{"label": "a", "value": 1}, {"label": "b", "value": 2}]), "picture: has 2 or 3 marks")
        self.broken(lambda d: pic(d)["marks"][0].update(label="the old due date"), "picture mark 1: label is 1 to 3 words")
        self.broken(lambda d: pic(d)["marks"][1].update(value="12"), "picture mark 2: value is a number")
        self.broken(lambda d: pic(d).update(unit="%") or pic(d)["marks"][1].update(value=120), "picture mark 2: a percent is from 0 to 100, got 120")
        data = good()
        pic(data)["marks"].append({"label": "today", "value": 8})
        pic(data)["marks"][1]["value"] = 120  # not a percent, so any number
        self.assertEqual(self.problems(data), [])

    def test_a_flow_with_a_rule_step_shows_an_example_or_a_picture(self):
        def rule_without_example(d):
            d["flows"][0]["steps"][0]["layer"] = "service"
            d["flows"][0]["steps"][3].pop("example")
        self.broken(rule_without_example, "flow see-the-list: has a rule step (layer service), so one step shows an example or a picture")
        data = good()
        data["flows"][0]["steps"][0]["layer"] = "service"
        self.assertEqual(self.problems(data), [], "the example on step 4 is enough")
        data["flows"][1]["steps"][1]["layer"] = "service"
        self.assertEqual(self.problems(data), [], "a picture is enough too")

    def test_a_long_flow_is_a_note_not_a_problem(self):
        data = good()
        data["flows"][0]["steps"] += [{"part": "list", "layer": "screen", "does": f"The list shows extra row {i}.",
                                       "assumed": "for this test only"} for i in range(5)]
        self.assertEqual(self.problems(data), [])
        self.assertEqual(proposal_check.notes(data), ["note: flow see-the-list has 9 steps (over 8: consider splitting)"])
        data["flows"][0]["steps"].pop()
        self.assertEqual(proposal_check.notes(data), [], "8 steps is inside the budget")
        data["flows"][0]["steps"].append(data["flows"][0]["steps"][-1])
        path = self.tmp / "long.json"
        path.write_text(json.dumps(data))
        run = subprocess.run([sys.executable, str(ROOT / "plan/proposal_check.py"), "--proposal", path, "--host", self.host,
                              "--entries", self.tmp / "flows/entries.json", "--spec-root", self.spec_root], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        lines = run.stdout.strip().split("\n")
        self.assertTrue(lines[-2].endswith(": OK"), lines)
        self.assertEqual(lines[-1], "note: flow see-the-list has 9 steps (over 8: consider splitting)")

    # questions
    def test_ready_needs_every_answer(self):
        self.broken(lambda d: d.update(status="ready"), "marked ready, but this has no answer")
        data = good()
        data["status"] = "ready"
        data["questions"][0]["answer"] = "A line saying there are no items yet."
        self.assertEqual(self.problems(data), [])

    def test_command_line_exit_codes(self):
        path = self.tmp / "p.json"
        path.write_text(json.dumps(good()))
        args = [sys.executable, str(ROOT / "plan/proposal_check.py"), "--proposal", path, "--host", self.host,
                "--entries", self.tmp / "flows/entries.json", "--spec-root", self.spec_root]
        ok = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertTrue(ok.stdout.strip().endswith("OK"))
        bad = good()
        bad["not_drawn"] = []
        path.write_text(json.dumps(bad))
        fail = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(fail.returncode, 1)
        self.assertIn("1 problems", fail.stdout)


if __name__ == "__main__":
    unittest.main()
