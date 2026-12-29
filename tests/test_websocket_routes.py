"""WebSocket routes: list_entries finds them as "WS /path", and a proposal can attach to one."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "plan"))
import proposal_check  # noqa: E402

APP = '''from fastapi import FastAPI, WebSocket

app = FastAPI()


@app.get("/ws")
def not_the_socket():
    return {}


@app.websocket("/live")
async def live(ws: WebSocket):
    await ws.accept()
'''


class WebSocketRoutes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        (cls.tmp / "app.py").write_text(APP)
        subprocess.run([sys.executable, str(ROOT / "scripts/list_entries.py"), "--repo", cls.tmp, "--out", cls.tmp / "flows", "--api", "."],
                       check=True, capture_output=True)
        cls.entries = json.loads((cls.tmp / "flows/entries.json").read_text())

    def test_websocket_route_is_an_entry_point(self):
        ws = [e for e in self.entries if e["id"] == "WS /live"]
        self.assertEqual(len(ws), 1, [e["id"] for e in self.entries])
        self.assertEqual((ws[0]["handler"], ws[0]["line"], ws[0]["kind"]), ("live", 12, "route"))

    def test_a_proposal_attaches_by_ws_method_and_path(self):
        self.assertEqual(proposal_check.route_matches("WS /live", self.entries), {"WS /live"})
        self.assertEqual(proposal_check.route_matches("GET /live", self.entries), set())
        self.assertEqual(proposal_check.route_matches("WS /ws", self.entries), set(), "a GET route of the same path is not the socket")


if __name__ == "__main__":
    unittest.main()
