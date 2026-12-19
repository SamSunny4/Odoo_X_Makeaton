import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import runtime
from build_notebook import TARGET, build
from receptionist import FAQ, HANDOFF, PRIVATE, draft, save, validate


class CallTests(unittest.TestCase):
    def setUp(self):
        self.app = object.__new__(runtime.Receptionist)
        self.app.pool = ThreadPoolExecutor(3)
        self.addCleanup(self.app.pool.shutdown)
        self.app.key = "fake"
        self.app.cooldown = 0
        self.app.cache = {}
        self.app.voice_retry = 0
        self.app.stt = Future()
        self.app.local = Future()
        self.app.reset()

    def test_notebook_is_current_and_standalone(self):
        notebook = json.loads(TARGET.read_text(encoding="utf8"))
        self.assertEqual(build(), notebook)
        for cell in notebook["cells"][1:]:
            code = "".join(cell["source"])
            compile(code, cell["id"], "exec")
            if cell["id"] == "package":
                with tempfile.TemporaryDirectory() as folder:
                    subprocess.run([sys.executable, "-I", "-X", "utf8", "-"],
                                   input=("import sys\n" + code + "\nassert callable(launch)").encode(),
                                   cwd=folder, check=True)

    def test_faq_audio_is_cached(self):
        self.app.cache[FAQ["car"]] = [b"audio"]
        result = self.app.turn("How much is Car Learner?")
        self.assertEqual(result["reply"], FAQ["car"])
        self.assertTrue(result["done"])
        self.assertEqual(result["data"], "YXVkaW8=")
        self.assertFalse(self.app.poll(1)["data"])

    def test_timeout_keeps_transcript(self):
        async def broken(text, chunks):
            raise TimeoutError
        with patch.object(runtime, "speak", broken):
            result = self.app.turn("What are your hours?")
            self.assertEqual(result["reply"], FAQ["hours"])
            with self.assertRaises(TimeoutError):
                self.app.playback.result()
            self.assertTrue(self.app.poll(0)["failed"])
            self.assertEqual(self.app.history[-1]["content"], FAQ["hours"])

    def test_cloud_cooldown_local_and_office_fallback(self):
        self.app.local.set_result(lambda messages: "Welcome to Pune.")
        with patch.object(runtime, "flash", side_effect=TimeoutError) as flash:
            for _ in range(2):
                self.assertEqual(self.app.turn("Where are you?", voice=False)["engine"], "Local Qwen")
            flash.assert_called_once()
            self.app.local = None
            self.assertEqual(self.app.turn("Where are you?", voice=False)["reply"], HANDOFF)

    def test_transcription_errors_and_sensitive_input(self):
        self.app.stt.set_exception(RuntimeError())
        self.assertIn("error", self.app.turn("", "YQ=="))
        self.assertIn("error", self.app.turn(""))
        self.assertEqual(self.app.turn("My phone is 9876543210", voice=False)["reply"], PRIVATE)
        self.assertFalse(self.app.history)

    def test_audio_question(self):
        def transcribe(audio, **options):
            self.assertEqual(audio.read(), b"a")
            self.assertEqual(options["beam_size"], 1)
            self.assertTrue(options["vad_filter"])
            return [SimpleNamespace(text="How much is the refresher course?")], None
        self.app.stt.set_result((SimpleNamespace(transcribe=transcribe), "cpu"))
        result = self.app.turn("", "YQ==", voice=False)
        self.assertEqual(result["reply"], FAQ["refresh"])

    def test_stream_retry(self):
        attempts = []
        class Fake:
            def __init__(self, *args):
                attempts.append(args)

            async def stream(self):
                if len(attempts) == 1:
                    raise ConnectionError
                yield {"type": "audio", "data": b"one"}
                yield {"type": "audio", "data": b"two"}
        chunks = []
        with patch.dict(sys.modules, {"edge_tts": SimpleNamespace(Communicate=Fake)}):
            asyncio.run(runtime.speak("Hello", chunks))
        self.assertEqual(chunks, [b"one", b"two"])
        self.assertEqual(len(attempts), 2)

    def test_reviewed_lead_and_duplicate_export(self):
        for line in ["I'd like a trial", "My name is Test Caller", "000 123 4567",
                     "Car plus Licence", "Morning", "Yes"]:
            result = self.app.turn(line, voice=False)
        lead = dict(result["fields"], callback_reason="enquiry")
        self.assertEqual(lead["course_code"], "plus")
        self.assertTrue(lead["has_ll"] and lead["wants_trial"])
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):
                self.assertEqual(save(lead, Path(folder)), 1)
            self.assertIn("0001234567", (Path(folder)/"captured_leads.csv").read_text())
        for key, value in [("name", "=formula"), ("phone", "1234567890"), ("course_code", "bad"),
                           ("preferred_time", "Midnight"), ("wants_trial", "false"), ("has_ll", 1)]:
            with self.assertRaises(ValueError):
                validate(dict(lead, **{key: value}))
        self.app.reset()
        self.assertEqual(draft(self.app.history), {})
