"""Exercise protocol boundaries without a real provider or an authenticated device."""
import io
import json
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_boundaries as fixtures
import agent_acp as acp
import conversation
import thread_chat


class Protocol(unittest.TestCase):
    def setUp(self):
        self.output = io.BytesIO()
        self.channel = acp.Channel(SimpleNamespace(stdin=self.output), lambda: False)

    def test_sandbox_and_local_provider_are_mandatory(self):
        with patch.dict("os.environ", {"EXAMPLE_CLOUD_SECRET": "canary"}):
            cmd, env = acp._launch(Path("/private/tmp/example"), 42123)
        self.assertEqual(cmd[0], "/usr/bin/sandbox-exec")
        self.assertNotIn("--auto", cmd)
        self.assertIn("acp", cmd)
        self.assertNotIn("canary", str(env))
        self.assertIn("(deny default)", cmd[cmd.index("-p")+1])
        config = json.loads(env["OPENCODE_CONFIG_CONTENT"])
        self.assertEqual(set(config["providers"]), {"muse-inference"})
        self.assertEqual(config["mcp"]["servers"], {})
        self.assertFalse(config["skills"])
        self.assertTrue(any(p["resource"] == "shell:*" and p["effect"] == "deny"
                            for p in config["policies"]))

    def test_refuse_extra_permission_and_ignore_other_sessions_and_thoughts(self):
        def event(sid, kind, text):
            return dict(method="session/update", params=dict(sessionId=sid, update=dict(
                sessionUpdate=kind, content=dict(type="text", text=text))))
        events = [
            dict(method="session/request_permission", id=6, params={"options": [{"kind": "allow_always"}]}),
            dict(method="fs/read_text_file", id=7, params={}),
            event("mine", "agent_thought_chunk", "hidden"),
            event("other", "agent_message_chunk", "foreign"),
            event("mine", "agent_message_chunk", "preamble"),
            event("mine", "tool_call", "private"),
            event("mine", "agent_message_chunk", "answer"),
            dict(id=3, result={"stopReason": "end_turn"})]
        with patch.object(self.channel, "receive", side_effect=events):
            _, answer = self.channel.request(3, "session/prompt", sessionId="mine")
        self.assertEqual(answer, "answer")
        records = [json.loads(line) for line in self.output.getvalue().splitlines()]
        self.assertEqual(records[1]["result"]["outcome"], {"outcome": "cancelled"})
        self.assertEqual(records[2]["error"]["code"], -32601)

    def test_no_user_prompt_to_other_model(self):
        with patch.object(self.channel, "receive", side_effect=[
            dict(id=1, result={"protocolVersion": 1}),
            dict(id=2, result={"sessionId": "ses_example", "configOptions": [{"id":"model","currentValue":"cloud"}]})
        ]):
            with self.assertRaises(RuntimeError):
                self.channel.turn(Path("/private/tmp"), None, "fixture")
        self.assertNotIn(b"fixture", self.output.getvalue())

    def test_cancel_and_transport_retry_abort(self):
        self.channel.cancelled = lambda: True
        with self.assertRaises(RuntimeError):
            self.channel.send(id=0)
        self.assertFalse(self.output.getvalue())
        self.channel.cancelled = lambda: False
        with patch.object(self.channel, "receive", return_value=dict(method="session/update", params={
            "sessionId":"mine", "update":{"_meta":{"opencode/retry":{"attempt": 2}}}})):
            with self.assertRaises(RuntimeError):
                self.channel.request(3, "session/prompt", sessionId="mine")


class Conversation(unittest.TestCase):
    def test_both_surfaces_reject_false_denial_without_running_tools(self):
        phone = fixtures.ApprovalBoundaries()
        self.addCleanup(phone.doCleanups)
        phone.setUp()
        for question in ("So can you do more than just chat?", "Do you have tools here?", "Are you just a chatbot?"):
            phone.send(question)
            self.assertEqual(phone.reply(), conversation.POWER)
            self.assertEqual(thread_chat._ask(phone.store, question, lambda: True)[0], conversation.POWER)
        self.assertFalse(phone.store.rows("confirm"))
        phone.model.assert_not_called()
        phone.model.return_value = "I don't have tools or external actions available in this chat."
        phone.send("Tell me about the things you handle.")
        self.assertEqual(phone.reply(), conversation.POWER)
        self.assertFalse(phone.store.rows("turn"))


if __name__ == "__main__":
    unittest.main()
