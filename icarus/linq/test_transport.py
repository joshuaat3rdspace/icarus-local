"""Synthetic pipe tests and network-denied tests of the pinned Linq listener."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

if __package__:
    from . import transport
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import transport


TOKEN = "synthetic-pipe-input"


def frames(raw):
    return list(transport.events(Mock(stdout=io.BytesIO(raw))))


class PipeTests(unittest.TestCase):
    def test_only_stdin_receives_credential(self):
        hostile = {key: "synthetic-untrusted" for key in (
            "NODE_OPTIONS", "NODE_PATH", "NODE_EXTRA_CA_CERTS", "NODE_TLS_REJECT_UNAUTHORIZED",
            "LINQ_RELAY_WS_URL", "LINQ_RELAY_URL", "LINQ_TOKEN", "LINQ_TELEMETRY",
            "LINQ_PROFILE", "HTTPS_PROXY", "AWS_PROFILE", "HOME", "PATH")}
        output = io.StringIO()
        with (patch.dict(os.environ, hostile), patch.object(subprocess, "Popen") as spawn,
              redirect_stderr(output), redirect_stdout(output)):
            proc = spawn.return_value.__enter__.return_value
            proc.poll.return_value = 0
            with transport.listener(TOKEN) as active:
                self.assertIs(active, proc)
                proc.stdin.write.assert_called_once_with(TOKEN.encode("ascii"))
                proc.stdin.close.assert_called_once()
            self.assertEqual(spawn.call_count, 1)
            args, opts = spawn.call_args
            self.assertEqual(args, (["/opt/homebrew/bin/node", transport.SCRIPT],))
            self.assertNotIn(TOKEN, repr(spawn.call_args))
            self.assertNotIn("synthetic-untrusted", repr(opts))
            self.assertEqual(opts["cwd"], transport.ROOT / "client")
            self.assertEqual(opts["env"]["HOME"], str(transport.ROOT / "cli-home"))
            self.assertEqual(opts["env"]["LINQ_TELEMETRY"], "0")
            self.assertEqual(opts["env"]["ICARUS_RELAY_PARENT"],str(os.getpid()))
            self.assertEqual(opts["stdin"], subprocess.PIPE)
            self.assertEqual(opts["stdout"], subprocess.PIPE)
            self.assertEqual(opts["stderr"], subprocess.DEVNULL)
            self.assertEqual(opts["umask"], 0o077)
            self.assertFalse(opts.get("shell"))
            self.assertTrue(opts["close_fds"])
            self.assertTrue(opts["start_new_session"])
            proc.send_signal.assert_not_called()
        self.assertEqual(output.getvalue(), "")

    def test_shutdown_on_consumer_failure_and_stuck_child(self):
        for stuck in (True, False):
            with patch.object(subprocess, "Popen") as spawn:
                proc = spawn.return_value.__enter__.return_value
                proc.poll.return_value = None
                if stuck:
                    proc.wait.side_effect = [subprocess.TimeoutExpired("fixture", 15), 0]
                with self.assertRaises(EOFError):
                    with transport.listener(TOKEN):
                        raise EOFError("fixture")
                proc.send_signal.assert_called_once_with(signal.SIGTERM)
                self.assertEqual(proc.wait.call_args_list[0].kwargs, {"timeout": 15})
                self.assertEqual(proc.kill.called, stuck)
                self.assertEqual(proc.wait.call_count, 2 if stuck else 1)

    def test_broken_pipe_still_reaps_child(self):
        with patch.object(subprocess, "Popen") as spawn:
            proc = spawn.return_value.__enter__.return_value
            proc.poll.return_value = None
            proc.stdin.write.side_effect = BrokenPipeError()
            with self.assertRaises(BrokenPipeError):
                with transport.listener(TOKEN):
                    self.fail("Unexpected active transport after failed credential pipe")
            proc.send_signal.assert_called_once_with(signal.SIGTERM)
            proc.wait.assert_called_once_with(timeout=15)

    def test_frames_and_limits(self):
        rows = [{"notice": n} for n in ("ready", "offline", "resubscribe")]
        rows.append({"binding":"abcdef01"*8})
        rows.append({"received": {"event_type": "message.received", "data": {"text": "demo"}}})
        encoded = b"".join(json.dumps(row).encode() + b"\n" for row in rows)
        self.assertEqual(frames(encoded), rows)
        self.assertEqual(frames(b""), [])
        for line in (b'{"notice":"ready"}', b'{"notice":"unknown"}\n',
                     b'{"binding":"bad"}\n', b'{"binding":null}\n',
                     b'{"binding":"' + b'A'*64 + b'"}\n',
                     b'{"binding":"' + b'a'*63 + b'"}\n',
                     b'{"binding":"' + b'a'*65 + b'"}\n',
                     b'{"binding":"' + b'a'*64 + b'","notice":"ready"}\n',
                     b'{"notice":"ready","received":{}}\n', b'{"log":"test"}\n',
                     b'{"notice":"ready","notice":"offline"}\n', b'{"received":null}\n',
                     b'{"received":{"id":"one","id":"two"}}\n', b'{"received":[]}\n',
                     b'not json\n', b'[]\n', b'{}\n', b'\xff\n', b'\n',
                     b'{"received":{"text":"' + b'a'*65536 + b'"}}\n'):
            with self.assertRaises(ValueError):
                frames(line)


# Load the installed class and replace only network operations in its run path.
# The real SDK parses the token flags, formats startup logs, verifies signed
# relay frames and filters events. The actual relay.mjs implements log isolation.
_FIXTURE = r"""
import path from "node:path";
import {pathToFileURL} from "node:url";
import {createHmac, randomBytes} from "node:crypto";
import assert from "node:assert/strict";
const entry = path.resolve("node_modules/@linqapp/cli/dist/commands/webhooks/listen.js");
const Listener = (await import(pathToFileURL(entry))).default;
const mode = process.env.MOCK_SCENARIO;
Listener.prototype.run = async function() {
  const {flags} = await this.parse(Listener);
  assert.equal(flags.token, "synthetic-pipe-input");
  assert.equal(flags.json, true);
  assert.equal(flags.events, "message.received");
  assert.equal(flags["forward-to"], undefined);
  assert(!process.argv.includes(flags.token));
  assert(!Object.values(process.env).includes(flags.token));
  if (mode === "orphan") {
    // Simulate a missing parent without touching another process.
    await new Promise(resolve => {
      let checked = false;
      process.kill = (pid, signal) => {
        if (pid === process.ppid && signal === 0) {
          checked = true;
          throw Object.assign(new Error("absent"), {code:"ESRCH"});
        }
        assert(checked);
        assert.equal(pid, process.pid);
        assert.equal(signal, "SIGTERM");
        clearTimeout(deadline);
        resolve();
      };
      const deadline = setTimeout(() => process.exit(78), 6000);
    });
    return;
  }
  const key = randomBytes(32);
  const fixture = {id:"bfa6102a-3555-40ef-9e51-048c71f672e3", signing_secret:"whsec_"+key.toString("base64"),
                   subscribed_events:["message.received"]};
  const target = suffix => "https://webhook.linqapp.com/relay/"+suffix+"?format=signed";
  if (mode === "missing-secret") delete fixture.signing_secret;
  if (mode === "invalid-id") fixture.id = "untrusted";
  this.client = {webhookSubscriptions:{
    create:async () => fixture,
    update:async (id, row) => {
      assert.equal(id, fixture.id);
      if (row.target_url === target("unreachable")) throw new Error("hidden-error");
      assert.equal(row.target_url, target("second"));
    }
  }};
  await this.createWebhook(mode === "wrong-url" ? "https://example.invalid" : target("first"), fixture.subscribed_events);
  let receive;
  this.ws = {readyState:1,addEventListener:(name, handler) => {assert.equal(name,"message"); receive=handler;}};
  this.log("Listening for events... hidden-startup-details");
  this.log("Webhook ID: hidden-identifier");
  this.logToStderr("hidden-diagnostic");
  this.log(JSON.stringify({event_type:"message.received",event_id:"not-ready"}));
  if (mode === "closed") this.ws.readyState = 3;
  this.setupMessageHandler(fixture.subscribed_events, true);
  if (mode !== "normal") {
    assert.equal(receive, undefined);
    return;
  }
  const delivery = (id, type="message.received", age=0, text=undefined) => {
    const stamp = String(Math.floor(Date.now()/1000) - age);
    const body = JSON.stringify({event_type:type,event_id:id,text});
    const signature = createHmac("sha256", key).update(id+"."+stamp+"."+body).digest("base64");
    return {payload:body,headers:{"webhook-id":id,"webhook-timestamp":stamp,
                                  "webhook-signature":"v1,"+signature}};
  };
  const emit = frame => receive({data:JSON.stringify(frame)});
  receive({data:"unparseable-fixture"});
  emit({payload:"no signature"});
  emit(delivery("expired","message.received",600));
  emit(delivery("future","message.received",-600));
  const changed = delivery("before");
  changed.payload = delivery("after").payload;
  emit(changed);
  emit(delivery("outgoing","message.sent"));
  emit(delivery("too-many-bytes","message.received",0,"☕".repeat(22000)));
  emit(delivery("accepted"));
  this.log("Disconnected. Reconnecting in 1s...");
  emit(delivery("offline"));
  this.log("Reconnect failed: hidden-error");
  emit(delivery("failed"));
  this.log("Reconnected to relay");
  emit(delivery("before-update"));
  await this.updateWebhookTarget(target("second"));
  emit(delivery("before-handler"));
  this.setupMessageHandler(fixture.subscribed_events, true);
  emit(delivery("recovered"));
  this.log("Disconnected. Reconnecting in 1s...");
  this.log("Reconnected to relay");
  await this.updateWebhookTarget(target("unreachable"));
  this.setupMessageHandler(fixture.subscribed_events, true);
  emit(delivery("blocked"));
};
await import(pathToFileURL(process.argv[2]));
"""


_CLIENT = transport.ROOT / "client"
_LISTENER = _CLIENT / "node_modules/@linqapp/cli/dist/commands/webhooks/listen.js"
_POLICY = """
(version 1)
(allow default)
(deny network*)
(deny mach-lookup (global-name "com.apple.securityd") (global-name "com.apple.security.agent"))
(deny file-read-data file-write* (subpath (param "USER_HOME")))
(allow file-read-data (subpath (param "CLIENT")) (literal (param "RELAY")))
"""


@unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file()
                     and Path(transport.NODE).is_file() and _LISTENER.is_file(),
                     "Requires local pinned Linq CLI, Node and macOS sandbox")
class RelayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = dict(HOME=str(self.tmp), TMPDIR=str(self.tmp), LANG="en_US.UTF-8",
                        NO_COLOR="1", LINQ_TELEMETRY="0", NO_UPDATE_NOTIFIER="1",
                        ICARUS_RELAY_PARENT=str(os.getpid()), MOCK_SCENARIO="normal",
                        PATH="/opt/homebrew/bin:/usr/bin:/bin")
        self.command = ["/usr/bin/sandbox-exec", "-D", "USER_HOME="+str(Path.home()),
                        "-D", "CLIENT="+str(_CLIENT), "-D", "RELAY="+str(transport.SCRIPT),
                        "-p", _POLICY, transport.NODE]

    def offline(self, *, fixture=False, data=TOKEN.encode(), stdin=None, stdout=subprocess.PIPE,
                client=_CLIENT):
        args = self.command.copy()
        if fixture:
            # The fixture imports the installed module before relay.mjs does.
            # Apply the same pin before that initial import.
            self.assertEqual(hashlib.sha256(_LISTENER.read_bytes()).hexdigest(),
                             "a6f95759ea450158b4bb132224ca0efb33f6b0673b2fa80e60a441bc70777e97")
            script = self.tmp / "fixture.mjs"
            script.write_text(_FIXTURE)
            args.append(script)
        return subprocess.run([*args, transport.SCRIPT], cwd=client, env=self.env,
                              input=data, stdin=stdin, stdout=stdout, stderr=subprocess.PIPE,
                              timeout=15, close_fds=True)

    def test_signed_receipt_and_no_startup_leaks(self):
        result = self.offline(fixture=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(frames(result.stdout), [
            self.binding("first"),
            {"notice": "ready"},
            {"received": {"event_type": "message.received", "event_id": "accepted"}},
            {"notice": "offline"}, {"notice": "offline"},
            self.binding("second"), {"notice": "ready"},
            {"received": {"event_type": "message.received", "event_id": "recovered"}},
            {"notice": "offline"}, {"notice": "resubscribe"},
        ])

    def binding(self, suffix):
        body = "bfa6102a-3555-40ef-9e51-048c71f672e3\nhttps://webhook.linqapp.com/relay/"+suffix+"?format=signed"
        return {"binding":hashlib.sha256(body.encode()).hexdigest()}

    def test_no_ready_if_registration_or_handler_invalid(self):
        for mode in ("wrong-url", "missing-secret", "invalid-id", "closed"):
            with self.subTest(mode=mode):
                self.env["MOCK_SCENARIO"] = mode
                result = self.offline(fixture=True)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stderr, b"")
                expected = [self.binding("first")] if mode == "closed" else []
                self.assertEqual(frames(result.stdout), expected+[{"notice":"resubscribe"}])

    def test_orphan_signals_itself_for_sdk_cleanup(self):
        self.env["MOCK_SCENARIO"] = "orphan"
        result = self.offline(fixture=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_changed_parent_before_startup_exits_before_connecting(self):
        self.env["ICARUS_RELAY_PARENT"] = "1"
        result = self.offline(fixture=True)
        self.assertEqual(result.returncode, 75)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_bad_pipe_credential_exits_silently(self):
        for value in (b"", b"two words", b"broken\nline", b"x"*4097):
            result = self.offline(data=value)
            self.assertEqual(result.returncode, 73)
            self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_replaced_listener_refused(self):
        package = self.tmp / "node_modules/@linqapp/cli"
        folder = package / "dist/commands/webhooks"
        folder.mkdir(parents=True)
        (package / "package.json").write_text('{"version":"2.8.1"}')
        (folder / "listen.js").write_text("process.exit(9)")
        result = self.offline(client=self.tmp)
        self.assertEqual(result.returncode, 72)
        self.assertEqual((result.stdout, result.stderr), (b"", b""))

    def test_terminal_input_or_output_refused(self):
        master, slave = os.openpty()
        try:
            for args in (dict(stdin=slave, data=None), dict(stdout=slave)):
                result = self.offline(**args)
                self.assertEqual(result.returncode, 72)
                self.assertFalse(result.stdout or result.stderr)
        finally:
            os.close(slave)
            os.close(master)


if __name__ == "__main__":
    unittest.main()
