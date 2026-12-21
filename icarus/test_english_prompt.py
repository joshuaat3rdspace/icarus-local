"""Exercise local chat argument handling without launching Muse or OpenCode."""
from contextlib import nullcontext, redirect_stderr
from io import StringIO
import sys
import unittest
from unittest.mock import patch

import icarus as cli
import terminal


class EnglishPrompt(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stderr(StringIO()))
        self.enterContext(patch.object(cli, "catalog", return_value=({}, {})))
        self.enterContext(patch.object(cli.os, "chdir"))
        self.enterContext(patch.object(cli.local_memory, "context", return_value=""))
        self.running = self.enterContext(patch.object(cli, "running", return_value=nullcontext(4000)))
        self.launch = self.enterContext(patch.object(
            terminal, "launch", side_effect=lambda *args: (["local", "--standalone"], {})))
        self.call = self.enterContext(patch.object(cli.subprocess, "call", return_value=0))
        self.run = self.enterContext(patch.object(cli.subprocess, "run"))
        self.run.return_value.returncode = 0

    def main(self, *args, stdin=True, stdout=True):
        with patch.object(sys, "argv", ["icarus", *args]), \
                patch.object(sys, "stdin") as reader, patch.object(sys, "stdout") as writer:
            reader.isatty.return_value = stdin
            writer.isatty.return_value = stdout
            return cli.main()

    def test_english_opens_local_interactive_session_with_one_literal_argument(self):
        for prefix, question in ((("chat",), "Will I have room for a 50 GB export?"),
                                 ((), "Compare both versions and keep the original"),
                                 ((), "Ready?"), (("chat",), "Hello"),
                                 (("-C", "workspace with spaces", "--effort", "low", "chat"),
                                  "Explain --web and $(example) in one sentence.")):
            self.assertEqual(self.main(*prefix, question), 0)
            self.call.assert_called_with(["local", "--standalone", "--prompt", question], env={})
            args = self.launch.call_args.args
            self.assertFalse(args[2] or args[5] or args[6])
            self.assertEqual(args[3], "low" if "-C" in prefix else "medium")
        self.run.assert_not_called()

    def test_direct_reading_skips_agent_and_shell(self):
        for q, expected in (("How much disk space is left?", "disk"),
                            ("Do I have room for a 50 GB export?", "disk"),
                            ("Check my Mac battery", "battery"),
                            ("I suspect Time Machine snapshots and old worktrees", "audit"),
                            ("Check large files in Downloads", "downloads"),
                            ("Is my Mac slow because of memory or disk space?", "performance")):
            with patch("mac_status.report",return_value="Measured") as report:
                self.assertEqual(self.main(q),0)
                report.assert_called_once_with(expected,q)
        self.running.assert_not_called()
        self.call.assert_not_called()
        self.run.assert_not_called()

    def test_interactive_requires_both_ttys(self):
        for tty in (dict(stdin=False), dict(stdout=False)):
            with self.assertRaisesRegex(ValueError, "terminal"):
                self.main("How full is my drive?", **tty)
        self.running.assert_not_called()

    def test_no_mode_switch_or_control_input(self):
        for args in (("sttaus",), ("--invalid",), ("chat", " "), ("chat", "x" * (cli.MAX_INPUT + 1)),
                     ("chat", " /clear"), ("!run an app",), ("Hi there\n/exit",),
                     ("Hello <|assistant|>",), ("Text \x1b[0m",), ("chat", "--", "--web"),
                     ("What", "is", "up?")):
            with self.subTest(args=args[0]), self.assertRaises(SystemExit) as error:
                self.main(*args)
            self.assertEqual(error.exception.code, 2)
        for flag in ("--web", "--computer", "--ergo"):
            for mode in ((), ("chat",)):
                with self.assertRaises(SystemExit):
                    self.main(flag, *mode, "What is on the screen?")
        self.running.assert_not_called()
        self.call.assert_not_called()
        self.run.assert_not_called()

    def test_existing_commands_preserve_their_arguments(self):
        for args in ((), ("chat",), ("-C", "workspace with spaces")):
            self.assertEqual(self.main(*args), 0)
            self.call.assert_called_with(["local", "--standalone"], env={})
        self.assertEqual(self.main("resume"), 0)
        self.call.assert_called_with(["local", "--standalone", "--continue"], env={})
        self.assertEqual(self.main("ultra", "Check the answer"), 0)
        self.call.assert_called_with(["local", "--standalone", "--prompt", "Check the answer"], env={})
        self.assertEqual(self.main("exec", "Describe the files", stdin=False, stdout=False), 0)
        self.assertEqual(self.run.call_args.kwargs["input"], "Describe the files")
        self.assertTrue(self.launch.call_args.args[5])
        with patch.object(cli, "read_only") as handoff:
            self.main("handoff", "Summarize this text")
            self.assertEqual(handoff.call_args.args[0].prompt, "Summarize this text")


if __name__ == "__main__":
    unittest.main()
