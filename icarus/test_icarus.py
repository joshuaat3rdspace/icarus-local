"""Offline regression checks for the local launcher, boundaries and citations."""
import contextlib
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import icarus as cli
import runtime
import terminal


class IcarusTests(unittest.TestCase):
    def test_catalog(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, "CONFIG", Path(tmp).resolve()):
            skill = cli.CONFIG / "skills/inspect/SKILL.md"
            role = cli.CONFIG / "agents/auditor.md"
            for path, name in ((skill, "inspect"), (role, "auditor")):
                path.parent.mkdir(parents=True)
                path.write_text(f"---\nname: {name}\ndescription: Test\n---\nInspect the evidence.")
            with patch.object(subprocess, "check_output", side_effect=AssertionError("No Git required")):
                skills, roles = cli.catalog()
            self.assertIn("deep-research", skills)
            self.assertIn("verification", skills)
            self.assertIn("store-access", skills)
            self.assertIn("media-review", skills)
            self.assertIn("code-review-deep", skills)
            self.assertIn("work-coordinator", roles)
            self.assertIn("inspect", skills)
            self.assertIn("auditor", roles)
            self.assertNotIn("icarus", skills)
            self.assertIn("verifier", terminal.config(42000, roles, False, "low", "")["agents"])

    def test_unsafe_workflows(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(cli, "CONFIG", Path(tmp).resolve()):
            agents, skills = cli.CONFIG / "agents", cli.CONFIG / "skills"
            agents.mkdir()
            skills.mkdir()
            (agents / "loop.md").symlink_to("loop.md")
            (skills / "linked").symlink_to(cli.SOURCE_ROOT / "skills/deep-research")
            (skills / "dangling").mkdir()
            (skills / "dangling/SKILL.md").symlink_to("missing")
            valid, roles = cli.catalog()
            self.assertNotIn("loop", roles)
            self.assertNotIn("linked", valid)
            for name in ("verifier", "title", "icarus"):
                invalid = agents / (name + ".md")
                invalid.write_text(f"---\nname: {name}\ndescription: Test\n---\nOverride.")
                with self.assertRaises(ValueError):
                    cli.catalog()
                invalid.unlink()

    def test_no_repository_required_for_attachments(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp):
            Path("sample.txt").write_text("sample")
            with patch.object(subprocess, "run", side_effect=AssertionError("Unexpected Git invocation")):
                self.assertEqual(cli.attachment("sample.txt"), Path("sample.txt"))

    def test_ergo_requires_explicit_profile(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            terminal.config(42000, {}, False, "low", "", ergo=True)

    @patch.dict(os.environ, {"ICARUS_BEDROCK_PROFILE": "test-profile"})
    def test_config_is_local(self):
        for desktop, ergo, allowed in [(False, False, set()),
                                       (False, True, {"ergo"})]:
            cmd, env = terminal.launch(42831, {}, desktop, "medium", cli.SAFETY, ergo=ergo)
            cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
            self.assertEqual(set(cfg["mcp"]["servers"]), allowed)
            self.assertEqual(list(cfg["providers"]), ["muse-inference"])
            self.assertIn("--standalone", cmd)
            self.assertEqual(cmd[0] == "/usr/bin/sandbox-exec", not allowed)
            self.assertFalse(json.loads(env["OPENCODE_CLI_CONFIG_CONTENT"])["prompt"]["editor"])
            self.assertEqual(cfg["providers"]["muse-inference"]["settings"]["baseURL"],
                             "http://127.0.0.1:42831/v1")
            for action in ["integration.use", "provider.use"]:
                self.assertEqual([(r["effect"], r["resource"]) for r in cfg["policies"]
                                  if r["action"] == action], [("deny", "*"), ("allow", "muse-inference")])

    def test_no_opencode_desktop(self):
        with self.assertRaises(ValueError):
            terminal.config(42831, {}, True, "medium", "")

    def test_no_credential_inheritance(self):
        banned = {"AWS_PROFILE", "AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY",
                  "HTTPS_PROXY", "MUSE_TRANSPORT_TRACE", "OPENCODE_CONFIG_CONTENT", "HF_TOKEN"}
        with patch.dict(os.environ, dict.fromkeys(banned, "test")):
            env = runtime.environment()
            self.assertTrue(banned.isdisjoint(env))
            self.assertEqual(env["HF_HUB_OFFLINE"], "1")

    def test_launch_with_verified_runtime_port(self):
        port = runtime.VerifiedPort(44223, 1234)
        cmd, env = terminal.launch(port, {}, False, "low", cli.SAFETY)
        self.assertIn("/usr/bin/sandbox-exec", cmd)
        cfg = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(cfg["providers"]["muse-inference"]["settings"]["baseURL"],
                         "http://127.0.0.1:44223/v1")
        for invalid in (True, False, 0, 65536, "80"):
            with self.assertRaises(ValueError):
                terminal.config(invalid, {}, False, "low", "")

    def test_attachments(self):
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            subprocess.run(["/usr/bin/git", "init", "-q"], check=True)
            Path(".gitignore").write_text("excluded.txt\n")
            Path("note.txt").write_text("ok")
            Path("link.txt").symlink_to("note.txt")
            self.assertEqual(cli.attachment("note.txt"), Path("note.txt"))
            for name in (".env", ".env.local", "credentials.json", "data.pem", "excluded.txt"):
                Path(name).write_text("fixture")
            for name in (".env", ".env.local", "credentials.json", "data.pem", "excluded.txt",
                         "link.txt", "../note.txt", str(Path("note.txt").absolute())):
                with self.assertRaises(ValueError):
                    cli.attachment(name)

    def test_recursion_and_empty_task(self):
        with patch.dict(os.environ, {"ICARUS_ACTIVE": "1"}), self.assertRaises(ValueError):
            cli.read_only(None, {}, {})
        for text in (" ", "x" * 45001, "test\0"):
            with self.assertRaises(ValueError):
                cli.get_task(text)

    def test_nested_repository_attachment_fails_closed(self):
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            subprocess.run(["/usr/bin/git", "init", "-q", "project"], check=True)
            Path("project/.gitignore").write_text("ignored.txt\n")
            Path("project/ignored.txt").write_text("synthetic")
            with self.assertRaisesRegex(ValueError, "Ignored"):
                cli.attachment("project/ignored.txt")
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 128)):
                with self.assertRaisesRegex(ValueError, "Ignored"):
                    cli.attachment("project/ignored.txt")

    def test_evidence_labels(self):
        evidence = 'S1 = "source.txt"\nSelection truncated.\n[S1 L2-L6]\n> example'
        notes = cli.source_notes("Result [S1 L2-L6]", evidence)
        self.assertIn("source.txt", notes)
        self.assertIn("truncated", notes)
        self.assertNotIn("manually", notes)
        for answer in ["Unsupported", "Wrong [S2 L2-L6]", "Made up [S1 p. 7]"]:
            self.assertIn("manually", cli.source_notes(answer, evidence))

    def test_unverified_listener(self):
        with self.assertRaises(RuntimeError):
            runtime.active_port(StringIO(""))
        with patch.object(runtime, "owns_port", return_value=False), self.assertRaises(RuntimeError):
            runtime.active_port(StringIO("1234 8000"))
        with patch.object(runtime, "owns_port", return_value=True), \
             patch.object(subprocess, "check_output", return_value="/tmp/other"), \
             self.assertRaises(RuntimeError):
            runtime.active_port(StringIO("1234 8000"))

    def test_borrower_never_sends_to_another_listener(self):
        with patch.object(runtime.http.client, "HTTPConnection") as client, \
             patch.object(runtime, "owns_port", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "No prompt sent"):
                runtime.complete(runtime.VerifiedPort(42001, 1001), [])
            client.return_value.request.assert_not_called()
            client.return_value.close.assert_called_once()

    def test_stream_only_finished_visible_text(self):
        events = [b'data: {"choices":[{"delta":{"reasoning_content":"private"}}]}\n',
                  b'data: {"choices":[{"delta":{"content":"Hello\\u001b"}}]}\n',
                  b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n',
                  b'data: [DONE]\n']
        with patch.object(runtime.http.client, "HTTPConnection") as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.__iter__.return_value = events
            self.assertEqual("".join(runtime.stream_answer(12345, [], "low")), "Hello")
            response.__iter__.return_value = events[:-2]
            with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                list(runtime.stream_answer(12345, [], "low"))

    def test_quick_clear(self):
        with patch.object(cli.sys.stdin, "isatty", return_value=True), \
             patch.object(cli, "running", return_value=contextlib.nullcontext(42001)), \
             patch.object(runtime, "stream_answer", return_value=["OK"]) as answer, \
             patch("builtins.input", side_effect=["one", "two", "/clear", "three", "/exit"]), \
             contextlib.redirect_stdout(StringIO()) as output, \
             patch.object(output, "isatty", return_value=True):
            cli.quick("low")
            self.assertEqual([len(call.args[1]) for call in answer.call_args_list], [2, 4, 2])

    def test_unsupported_combination(self):
        for args in [["--web","--ergo"], ["--web","--computer"], ["--web","exec"], ["--computer","resume"], ["--computer", "handoff"], ["--ergo", "exec"], ["--ergo", "--computer"]]:
            with patch("sys.argv", ["icarus"] + args), contextlib.redirect_stderr(StringIO()), \
                 self.assertRaises(SystemExit) as status:
                cli.main()
            self.assertEqual(status.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
