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
        "flows": [
            {"id": "see-the-list", "title": "See the list", "spec_flow": 1, "level": "short", "reads": ["Item"], "writes": [],
             **q(4, "show every item with its due date"), "steps": [
                 {"part": "list", "layer": "screen", "does": "The page opens and asks for the items.", **q(4, "See the list")},
                 {"part": "api", "layer": "client", "does": "The API layer sends GET /items.", **q(4, "`GET /items`")},
                 {"real": {"file": "app.py", "line": 9, "text": "return list(items.values())"}, "layer": "route",
                  "does": "The host returns every item.", "attachment": "get-items"}]},
            {"id": "change-a-date", "title": "Change a date", "spec_flow": 2, "level": "short", "reads": [], "writes": ["Item.due"],
             **q(5, "Change a date"), "steps": [
                 {"part": "list", "layer": "screen", "does": "The user types a date and presses Save.", **q(5, "Type a date, Save")},
                 {"part": "api", "layer": "client", "does": "The API layer sends the PATCH.", "assumed": "the spec names the call, not the function"},
                 {"real": {"file": "app.py", "line": 14, "text": 'items[item_id]["due"] = body["due"]'}, "layer": "store",
                  "does": "The host saves the new due date.", "attachment": "patch-item"},
                 {"part": "list", "layer": "screen", "does": "The returned row replaces the old one.", **q(5, "on 200 replace the row")}]},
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
                                  "10 quoted, 1 assumed, 1 questions open: OK")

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

    # data
    def test_write_without_a_store_step(self):
        self.broken(lambda d: d["flows"][0].update(writes=["Item.colour"]), "writes ['Item.colour'] but no step is a store or database")

    def test_read_nobody_writes(self):
        self.broken(lambda d: d["flows"][0].update(reads=["Vendor"]), "reads 'Vendor', which no flow writes")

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
