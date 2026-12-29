"""plan/openapi_host.py: a host made from an API's OpenAPI document alone."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plan"))
import proposal_check  # noqa: E402

DOC = {"openapi": "3.1.0", "info": {"title": "Items API", "version": "1"}, "paths": {
    "/items": {"get": {"summary": "List items", "operationId": "list_items", "parameters": [{"name": "limit", "in": "query", "required": False}],
                       "responses": {"200": {"content": {"application/json": {"schema": {"type": "array", "items": {"$ref": "#/components/schemas/Item"}}}}}}}},
    "/items/{item_id}": {"patch": {"operationId": "change_item", "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/ItemPatch"}}}},
                                   "responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Item"}}}}, "422": {}}}}},
    "components": {"schemas": {
        "Item": {"type": "object", "required": ["id", "due", "state"], "properties": {
            "id": {"type": "string"}, "due": {"anyOf": [{"type": "string"}, {"type": "null"}], "description": "ISO date"},
            "state": {"type": "string", "enum": ["open", "done"]}}},
        "ItemPatch": {"type": "object", "properties": {"due": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}}}}


class OpenApiHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        (cls.tmp / "doc.json").write_text(json.dumps(DOC))
        cls.made = subprocess.run([sys.executable, str(ROOT / "plan/openapi_host.py"), "--openapi", str(cls.tmp / "doc.json"), "--out", str(cls.tmp / "api")],
                                 capture_output=True, text=True, check=True)
        cls.entries = json.loads((cls.tmp / "api/entries.json").read_text())
        cls.types = {t["name"]: t for t in json.loads((cls.tmp / "api/types.json").read_text())}
        cls.lines = (cls.tmp / "api/host/openapi.json").read_text().split("\n")

    def test_every_route_is_an_entry_point_on_its_own_line(self):
        self.assertEqual([e["id"] for e in self.entries], ["GET /items", "PATCH /items/{item_id}"])
        for entry, method in zip(self.entries, ("get", "patch")):
            self.assertEqual(self.lines[entry["line"] - 1].strip(), f'"{method}": {{')
            self.assertEqual(entry["file"], "openapi.json")
        self.assertEqual((self.entries[0]["returns"], self.entries[1]["takes"], self.entries[1]["errors"]), ("Item[]", "ItemPatch", ["422"]))

    def test_types_carry_optional_nullable_and_values(self):
        item = {f["name"]: f for f in self.types["Item"]["fields"]}
        self.assertEqual(item["due"], {"name": "due", "type": "string", "nullable": True, "note": "ISO date"})
        self.assertEqual(item["state"]["values"], ["open", "done"])
        self.assertEqual(self.types["ItemPatch"]["fields"], [{"name": "due", "type": "string", "optional": True, "nullable": True}])
        self.assertEqual(self.types["Item"]["origin"], "api")

    def test_the_host_is_a_repo_with_a_model_and_a_proposal_can_attach(self):
        host = self.tmp / "api/host"
        self.assertTrue((host / ".git").is_dir() and (host / ".atlas/model.json").is_file())
        self.assertEqual("Contract only", json.loads((host / ".atlas/model.json").read_text())["root"]["children"][0]["summary"])
        self.assertEqual(proposal_check.route_matches("PATCH /items/{id}", self.entries), {"PATCH /items/{item_id}"})
        # the generated types pass the API check as they are (the host's own openapi.json is picked up without a flag)
        p = proposal_check.Proposal({"types": list(self.types.values())}, host, self.entries, self.tmp)
        self.assertEqual([x for x in proposal_check.proposal_data.check_types(p)], [])


if __name__ == "__main__":
    unittest.main()
