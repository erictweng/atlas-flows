"""plan/proposal_compare.py: a proposal against the code built from it."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plan"))
sys.path.insert(0, str(ROOT / "tests"))
import proposal_compare  # noqa: E402
from test_proposals import APP, good  # noqa: E402

API_TS = '''const BASE = "http://localhost:8000";
export interface Item { id: string; due: string | null }
export async function listItems(): Promise<Item[]> { return (await fetch(`${BASE}/items`)).json(); }
'''
LIST_TSX = '''import { listItems } from "./api";
export function List() { const [rows, setRows] = useState([]); return null; }
'''


class CompareTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        (cls.tmp / "host").mkdir()
        (cls.tmp / "host/app.py").write_text(APP)
        subprocess.run([sys.executable, str(ROOT / "scripts/list_entries.py"), "--repo", cls.tmp / "host", "--out", cls.tmp / "flows", "--api", "."],
                       check=True, capture_output=True)
        cls.entries = json.loads((cls.tmp / "flows/entries.json").read_text())

    def built(self, files: dict) -> dict:
        root = pathlib.Path(tempfile.mkdtemp())
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return proposal_compare.compare(good(), root, self.entries)

    def test_nothing_built_is_all_missing(self):
        report = self.built({})
        self.assertEqual({v["status"] for g in ("parts", "types", "state", "routes") for v in report[g].values()}, {"missing"})
        self.assertEqual(report["counts"]["built"], 0)

    def test_half_built(self):
        report = self.built({"src/api.ts": API_TS, "src/components/List.tsx": LIST_TSX, "src/Chart.tsx": "export const Chart = 1;", "src/main.tsx": "//"})
        self.assertEqual(report["parts"]["api"]["status"], "built")
        self.assertEqual(report["parts"]["list"], {"status": "differs", "note": "src/List.tsx is at src/components/List.tsx"})
        self.assertEqual(report["types"]["Item"]["status"], "built")
        self.assertEqual(report["types"]["DateChange"]["status"], "missing")
        self.assertEqual(report["state"]["rows"]["status"], "built")  # found in the moved file
        self.assertEqual(report["routes"]["get-items"]["status"], "built")
        self.assertEqual(report["routes"]["patch-item"]["status"], "missing")  # the plan's PATCH is never called
        self.assertEqual(report["extra"], ["src/Chart.tsx"])  # main.tsx is plumbing, not a surprise
        self.assertEqual(report["counts"], {"built": 4, "differs": 1, "missing": 2})

    def test_type_declared_without_a_planned_field(self):
        report = self.built({"src/api.ts": API_TS.replace("due: string | null", "dueDate: string | null")})
        self.assertEqual(report["types"]["Item"], {"status": "differs", "note": "in src/api.ts; no due"})


if __name__ == "__main__":
    unittest.main()
