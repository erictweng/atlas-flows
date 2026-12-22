"""plan/proposal_build.py: a checked proposal becomes boxes, arrows and flows with no code in them."""
import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plan"))
sys.path.insert(0, str(ROOT / "tests"))
import proposal_build  # noqa: E402
from test_proposals import good  # noqa: E402

HOST = {"name": "Host", "open": ["world"], "root": {"id": "world", "kind": "world", "children": [
    {"id": "host", "kind": "system", "name": "Host", "children": [{"id": "api", "name": "API", "paths": ["app.py"]}]}]}, "links": []}


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.proposal = good()
        self.proposal["attachments"][1]["host_route"] = "PATCH /items/{item_id}"  # what the checker records

    def test_one_box_per_part_outside_the_host_and_no_files(self):
        model = proposal_build.add_to_model(HOST, self.proposal)
        top = {c["id"]: c for c in model["root"]["children"]}
        self.assertIn("proposal:due-board", top)
        system = top["proposal:due-board"]
        self.assertEqual(system["name"], "proposal: due-board · draft")
        self.assertEqual(system["proposal"], "due-board")
        self.assertEqual({c["id"] for c in system["children"]}, {"p:due-board:api", "p:due-board:list"})
        for child in system["children"]:
            self.assertNotIn("paths", child)  # a planned part owns no files: nothing on the map can show code for it
            self.assertEqual(child["proposal"], "due-board")
        self.assertIn("proposal:due-board", model["open"])
        self.assertEqual(len(HOST["root"]["children"]), 1, "the host model passed in is left alone")

    def test_the_part_that_calls_the_host_comes_first(self):
        self.proposal["parts"].reverse()  # list first, api second
        system = proposal_build.add_to_model(HOST, self.proposal)["root"]["children"][1]
        self.assertEqual(system["children"][0]["id"], "p:due-board:api")

    def test_arrows_between_parts_and_into_the_host(self):
        links = proposal_build.add_to_model(HOST, self.proposal)["links"]
        pairs = {(l["from"], l["to"]): l["label"] for l in links}
        self.assertEqual(pairs[("p:due-board:list", "p:due-board:api")], "")
        self.assertEqual(pairs[("p:due-board:api", "app.py")], "2 routes")  # GET + PATCH share one arrow
        self.proposal["attachments"].pop()
        one = {(l["from"], l["to"]): l["label"] for l in proposal_build.add_to_model(HOST, self.proposal)["links"]}
        self.assertEqual(one[("p:due-board:api", "app.py")], "GET /items")
        self.assertEqual(len(links), len(pairs), "each arrow once")

    def test_planned_flows_carry_no_code(self):
        traces = proposal_build.planned_traces(self.proposal)
        self.assertEqual([t["id"] for t in traces], ["due-board--see-the-list", "due-board--change-a-date"])
        change = traces[1]
        self.assertTrue(change["planned"])
        self.assertEqual(change["entries"], ["PATCH /items/{item_id}"])
        for step in change["steps"]:
            if step.get("planned"):
                self.assertTrue(step["box"].startswith("p:due-board:"))
                self.assertFalse({"file", "line", "text"} & set(step), step)
            else:
                self.assertEqual((step["file"], step["line"]), ("app.py", 14))
        self.assertEqual(change["ends"]["returns"], "Writes Item.due")

    def test_each_store_is_a_box_beside_the_file_that_holds_it(self):
        model = proposal_build.add_to_model(HOST, self.proposal)
        host = model["root"]["children"][0]
        store = next(c for c in host["children"] if c["id"] == "store:due-board:items")
        self.assertEqual((store["kind"], store["ref"], store["summary"]), ("datastore", "app.py:4", "Holds Item · in memory"))
        self.assertIn({"from": "app.py", "to": "store:due-board:items", "label": "keeps"}, model["links"])

    def test_steps_carry_their_data_and_store_steps_sit_on_the_store(self):
        see, change = proposal_build.planned_traces(self.proposal)
        self.assertEqual((see["steps"][1]["out"], see["steps"][3]["in"], see["steps"][3]["changes"]), ("request: GET /items", "Item[]", ["rows"]))
        saved = change["steps"][2]
        self.assertEqual((saved["box"], saved["file"], saved["line"], saved["changes"]), ("store:due-board:items", "app.py", 14, ["Item.due"]))
        self.assertNotIn("planned", saved)  # a real step: its code still shows

    def test_page_summary_carries_the_data_dictionary_and_overview(self):
        info = proposal_build.summary(self.proposal, {"quoted": 10, "assumed": 1})
        self.assertEqual([t["name"] for t in info["types"]], ["Item", "DateChange"])
        self.assertEqual(info["state"][0]["box"], "p:due-board:list")
        self.assertEqual(info["stores"]["store:due-board:items"]["holds"], ["Item"])
        self.assertEqual(info["overview"]["problem"]["text"], "People miss due dates.")
        self.assertEqual([f["id"] for f in info["flows"]], ["due-board--see-the-list", "due-board--change-a-date"])
        self.assertFalse(info["contract_only"])

    def test_page_summary_has_counts_questions_and_no_code(self):
        info = proposal_build.summary(self.proposal, {"quoted": 10, "assumed": 1})
        self.assertEqual((info["quoted"], info["assumed"], len(info["questions"])), (10, 1, 1))
        self.assertEqual(info["parts"]["p:due-board:list"]["files"], ["src/List.tsx"])
        self.assertNotIn("text", json.dumps(info["parts"]))


if __name__ == "__main__":
    unittest.main()
