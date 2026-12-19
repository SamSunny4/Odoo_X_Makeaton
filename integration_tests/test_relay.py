from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from relay import board, connect, post, wait_for_event


class RelayTests(TestCase):
    def test_wait_observes_a_new_post_without_replaying_old_events(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "relay.sqlite3"
            with closing(connect(path)) as reader, closing(connect(path)) as writer:
                seq = post(writer, "fg/codex", "abc", "Starting")
                self.assertFalse(wait_for_event(reader, seq, 0))
                with patch("relay.time.sleep") as sleep:
                    sleep.side_effect = lambda _: post(
                        writer, "fg/antigravity", "def", "Callback routes ready", "callbacks", "working"
                    )
                    self.assertTrue(wait_for_event(reader, seq, 5))
                    sleep.assert_called_once()

    def test_independent_connections_share_progress_and_filter_by_sequence(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "relay.sqlite3"
            with closing(connect(path)) as codex, closing(connect(path)) as other:
                seq = post(codex, "fg/codex", "abc", "First message", "home", "working")
                post(other, "fg/antigravity", "def", "Received", "intake", "working")
                post(codex, "fg/codex", "ghi", "Checks passed", "home", "done")
                output = StringIO()
                with redirect_stdout(output):
                    board(other, seq)
                self.assertNotIn("First message", output.getvalue())
                self.assertIn("antigravity@def [intake working] Received", output.getvalue())
                self.assertRegex(output.getvalue(), r"codex\s+home\s+done")
                with self.assertRaises(ValueError):
                    post(other, "fg/antigravity", "def", "Wrong owner", "home", "done")
                with self.assertRaises(ValueError):
                    post(other, "main", "def", "Wrong branch")
