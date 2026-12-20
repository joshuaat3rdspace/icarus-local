"""Offline tests. Neither the confirmation dialog nor AWS ever runs."""

import asyncio
import json
import os
from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess, DEVNULL, TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if __package__:
    from . import ergo_mcp as ergo
else:
    import ergo_mcp as ergo


def result(data):
    return CompletedProcess([], 0, stdout=data)


def answer(text):
    content = [{"reasoningContent": "omitted"}, {"text": text}]
    return result(json.dumps({"output": {"message": {"content": content}}}).encode())


class ErgoTests(unittest.TestCase):
    def setUp(self):
        self.run = self.enterContext(patch.object(ergo.subprocess, "run"))
        home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(ergo, "HOME", home))
        (home / ".aws").mkdir()
        (home / ".aws/config").write_text("[profile test-profile]\n")
        (home / ".aws/credentials").write_text("[other]\n")
        self.enterContext(patch.dict(os.environ, {
            "ICARUS_BEDROCK_PROFILE": "test-profile", "AWS_PROFILE": "wrong", "AWS_ACCESS_KEY_ID": "unused",
            "AWS_ENDPOINT_URL": "https://example.invalid", "HOME": "/bad",
        }, clear=True))

    def test_one_tool_one_field(self):
        tools = asyncio.run(ergo.mcp.list_tools())
        self.assertEqual([tool.name for tool in tools], ["consult_ergo"])
        self.assertEqual(list(tools[0].inputSchema["properties"]), ["question"])

    def test_exact_question_once_after_approval(self):
        question = 'What does "return" mean in café code?\n"); app.quit(); //'

        def inspect(args, **kwargs):
            if args[0] == "/usr/bin/osascript":
                return result(b"APPROVED\n")
            url = args[args.index("--cli-input-json") + 1]
            self.assertTrue(url.startswith("file:///"))
            self.file = Path(url.removeprefix("file://"))
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
            self.assertEqual(self.file.parent.stat().st_mode & 0o777, 0o700)
            self.payload = json.loads(self.file.read_text())
            self.assertEqual(self.payload, json.loads(self.file.read_text()))
            return answer("An answer")

        self.run.side_effect = inspect
        reply = ergo.consult_ergo(question)
        self.assertIn("An answer", reply)
        self.assertNotIn("omitted", reply)
        prompt, aws = self.run.call_args_list
        self.assertEqual(prompt.args[0][0], "/usr/bin/osascript")
        self.assertIn('defaultButton: "Cancel"', prompt.args[0][-1])
        self.assertIn("givingUpAfter: 60", prompt.args[0][-1])
        shown = prompt.kwargs["input"].decode()
        self.assertTrue(shown.endswith(question))
        for item in (ergo.MODEL, ergo.REGION, "test-profile", "charges may apply"):
            self.assertIn(item, shown)
        for call in (prompt, aws):
            self.assertNotIn(question, " ".join(call.args[0]))
            self.assertIs(call.kwargs["stderr"], DEVNULL)
            self.assertTrue(call.kwargs["check"])
            self.assertGreater(call.kwargs["timeout"], 0)
        args = aws.args[0]
        self.assertEqual(args[:3], [ergo.AWS, "bedrock-runtime", "converse"])
        self.assertEqual(args[args.index("--profile") + 1], "test-profile")
        self.assertEqual(args[args.index("--region") + 1], "us-west-2")
        self.assertFalse(self.file.parent.exists())
        self.assertEqual(aws.kwargs["input"], b"")
        self.assertEqual(self.payload, {
            "modelId": "global.amazon.ergo-1.0", "inferenceConfig": {"maxTokens": 8192},
            "messages": [{"role": "user", "content": [{"text": question}]}],
        })
        env = aws.kwargs["env"]
        self.assertEqual(env["AWS_MAX_ATTEMPTS"], "1")
        self.assertEqual(env["AWS_CLI_HISTORY_FILE"], "/dev/null")
        self.assertEqual(env["HOME"], str(ergo.HOME))
        for name in ("AWS_ACCESS_KEY_ID", "AWS_PROFILE", "AWS_ENDPOINT_URL"):
            self.assertNotIn(name, env)

    def test_cancel_or_timeout_never_sends(self):
        for outcome in (result(b"CANCEL"), result(b"APPROVED?"), CalledProcessError(1, []),
                        TimeoutExpired([], 65), OSError("unavailable")):
            self.run.reset_mock()
            self.run.side_effect = [outcome]
            self.assertIn("No request sent", ergo.consult_ergo("Compare text formats."))
            self.run.assert_called_once()

    def test_sensitive_or_invalid_never_prompts(self):
        for text in ("", " ", "a" * 1501, "test\x00", "\u202eoverride", "ＡＰＩ＿ＫＥＹ=fixture",
                     "first@example.invalid", "password=fixture", "123-45-6789", "~/Notes",
                     "https://example.invalid", "Bearer fixture", "token=fixture", "\nh" * 9):
            self.assertIn("No request sent", ergo.consult_ergo(text))
        self.run.assert_not_called()

    def test_exact_profile_or_no_fallback(self):
        for profile in ("missing", "--debug", "other\nbad", ""):
            os.environ["ICARUS_BEDROCK_PROFILE"] = profile
            self.assertIn("profile unavailable", ergo.consult_ergo("Compare text formats."))
        self.run.assert_not_called()
        os.environ["ICARUS_BEDROCK_PROFILE"] = "other"
        self.run.side_effect = [result(b"APPROVED"), answer("reply " * 2000)]
        reply = ergo.consult_ergo("Compare text formats.")
        self.assertIn("Profile other", self.run.call_args_list[0].kwargs["input"].decode())
        self.assertIn("other", self.run.call_args.args[0])
        self.assertLessEqual(len(reply), 5000)
        self.assertIn("[Truncated]", reply)

    def test_errors_and_empty_replies_never_leak_or_retry(self):
        for failure in (TimeoutExpired([], 80), OSError("private fixture"),
                        CalledProcessError(1, [], stderr=b"private fixture"),
                        result(b"private fixture"), result(b"{}"), answer("")):
            self.run.reset_mock()
            self.run.side_effect = [result(b"APPROVED"), failure]
            reply = ergo.consult_ergo("Compare text formats.")
            self.assertIn("Continue locally", reply)
            self.assertNotIn("private fixture", reply)
            self.assertEqual(self.run.call_count, 2)
            args = self.run.call_args.args[0]
            file = Path(args[args.index("--cli-input-json") + 1].removeprefix("file://"))
            self.assertFalse(file.parent.exists())


if __name__ == "__main__":
    unittest.main()
