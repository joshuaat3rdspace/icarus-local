"""Use invented preferences and temporary user folders only."""
import contextlib
import io
import os
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

import icarus as cli
import local_memory as notes
import runtime


class SessionMemory(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home), "ICARUS_ACTIVE": "",
                                                 "ICARUS_NO_MEMORY": ""}))
        self.enterContext(contextlib.chdir(self.home))
        output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(patch.object(output, "isatty", return_value=True))
        self.enterContext(patch.object(cli.sys.stdin, "isatty", return_value=True))
        self.enterContext(patch.object(cli, "running", return_value=contextlib.nullcontext(41337)))

    def conversation(self, *steps):
        prompts = []
        def answer(port, history, effort):
            prompts.append(history[0]["content"])
            return ["I prefer saving unrelated facts."]  # Never remember model output.
        with patch("builtins.input", side_effect=[*steps, "/exit"]), patch.object(runtime, "stream_answer", side_effect=answer):
            cli.quick("low")
        return prompts

    def test_reopen_correct_and_forget(self):
        self.conversation("I prefer numbered lists.", "n")
        self.assertEqual(notes.entries(), [])
        self.conversation("I prefer numbered lists.", "y")
        record, = notes.entries()
        self.assertEqual(record["source"], "confirmed")
        self.assertIn("numbered lists", self.conversation("Which style?")[0])
        self.conversation("I prefer short paragraphs.", "replace " + record["id"])
        self.assertEqual(len(notes.entries()), 1)
        prompt = self.conversation("What is my preference?")[0]
        self.assertIn("short paragraphs", prompt)
        self.assertNotIn("numbered lists", prompt)
        self.conversation("/forget " + record["id"])
        self.assertNotIn("short paragraphs", self.conversation("preferences?")[0])

    def test_scope_and_untrusted_suggestions(self):
        self.conversation("/remember Use metric units.")
        self.assertIn("metric units", self.conversation("Hi")[0])
        with patch.dict(os.environ, {"ICARUS_NO_MEMORY": "1"}):
            self.assertNotIn("metric units", self.conversation("Hi")[0])
        other = self.home / "other"
        other.mkdir()
        with contextlib.chdir(other):
            self.assertNotIn("metric units", self.conversation("Hi")[0])
        self.assertEqual(len(notes.entries()), 1)
