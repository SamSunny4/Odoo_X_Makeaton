"""Automated tests for the isolated FirstGear chatbox assistant and HTTP server."""

import json
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from chatbox.assistant import reply_to_message
from chatbox.server import make_server


class AssistantLogicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.leads_path = Path(self.tmp.name) / "leads.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_course_comparison_matches_school_pricing(self):
        res = reply_to_message("Compare all courses", leads_path=self.leads_path)
        self.assertFalse(res["blocked"])
        for expected in ("Two-Wheeler", "₹3,500", "Car Learner", "₹7,500", "Car + Licence", "₹10,500", "Refresher", "₹700", "₹450"):
            self.assertIn(expected, res["reply"])

    def test_negation_and_fictional_phone(self):
        state = {}
        for step in ["Request a callback", "Demo Student", "0000000817", "Car", "Morning",
                     "No, I don't have one"]:
            state = reply_to_message(step, state, leads_path=self.leads_path)["state"]
        self.assertFalse(json.loads(self.leads_path.read_text())[0]["has_ll"])
        broken = {"flow": "cb_ll", "lead": None}
        self.assertIsNone(reply_to_message("no", broken)["state"]["flow"])
        real = reply_to_message("9876543210", {"flow":"cb_phone", "lead":{"name":"Demo"}})
        self.assertEqual(real["state"]["flow"], "cb_phone")

    def test_precise_course_answers_and_cost_estimates(self):
        self.assertIn("8,400", reply_to_message("Car Learner and 2 extra lessons")["reply"])
        self.assertIn("2,100", reply_to_message("3 refresher lessons")["reply"])
        self.assertIn("700", reply_to_message("Tell me about refresher")["reply"])
        self.assertNotIn("Hello!", reply_to_message("this is a test")["reply"])

    def test_timings_and_cancel_rule(self):
        res = reply_to_message("What are the timings and cancellation rule?", leads_path=self.leads_path)
        self.assertIn("06:00 to 20:00", res["reply"])
        self.assertIn("3 hours", res["reply"])

    def test_privacy_guard_blocks_aadhaar_pan_and_dl(self):
        for bad in ("1234 5678 9012", "ABCDE1234F", "MH1220200012345"):
            res = reply_to_message(bad, leads_path=self.leads_path)
            self.assertTrue(res["blocked"], f"Expected sensitive ID {bad} to be blocked")
            self.assertIn("do not enter", res["reply"].lower())

    def test_guided_callback_capture_saves_isolated_lead(self):
        state = {}
        r1 = reply_to_message("Request a callback", state, leads_path=self.leads_path)
        self.assertEqual(r1["state"]["flow"], "cb_name")

        r2 = reply_to_message("Meera Joshi", r1["state"], leads_path=self.leads_path)
        self.assertEqual(r2["state"]["flow"], "cb_phone")

        # Invalid phone stays on cb_phone
        r_bad_phone = reply_to_message("123", r2["state"], leads_path=self.leads_path)
        self.assertEqual(r_bad_phone["state"]["flow"], "cb_phone")

        r3 = reply_to_message("0000000817", r2["state"], leads_path=self.leads_path)
        self.assertEqual(r3["state"]["flow"], "cb_course")

        r4 = reply_to_message("Car + Licence", r3["state"], leads_path=self.leads_path)
        self.assertEqual(r4["state"]["flow"], "cb_time")

        r5 = reply_to_message("Morning", r4["state"], leads_path=self.leads_path)
        self.assertEqual(r5["state"]["flow"], "cb_ll")

        r6 = reply_to_message("No, need Form 2", r5["state"], leads_path=self.leads_path)
        self.assertIsNone(r6["state"]["flow"])
        self.assertIn("Meera Joshi", r6["reply"])
        self.assertIn("Car + Licence", r6["reply"])

        saved = json.loads(self.leads_path.read_text(encoding="utf-8"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0]["phone"], "0000000817")
        self.assertEqual(saved[0]["course_code"], "plus")
        self.assertEqual(saved[0]["preferred_time"], "Morning")
        self.assertFalse(saved[0]["has_ll"])
        self.assertEqual(saved[0]["source"], "call")


class SandboxServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = TemporaryDirectory()
        cls.leads_path = Path(cls.tmp.name) / "leads.json"
        cls.server = make_server(host="127.0.0.1", port=0, leads_path=cls.leads_path)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_sandbox_pages_and_assets_load(self):
        for path, marker in (
            ("/", b"FirstGear Chatbox"),
            ("/static/chatbox.css", b".fg-chat-panel"),
            ("/static/chatbox.js", b"fg-chat-toggle"),
            ("/api/health", b'"ok": true'),
            ("/api/leads", b"[]"),
        ):
            with urlopen(self._url(path)) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn(marker, resp.read())

    def test_api_chat_roundtrip_and_invalid_json(self):
        req = Request(
            self._url("/api/chat"),
            data=json.dumps({"message": "How much is Car Learner?", "state": {}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            body = json.loads(resp.read().decode("utf-8"))
        self.assertIn("₹7,500", body["reply"])

        bad_req = Request(
            self._url("/api/chat"),
            data=b"{not-json",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with self.assertRaises(HTTPError) as ctx:
            urlopen(bad_req)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
