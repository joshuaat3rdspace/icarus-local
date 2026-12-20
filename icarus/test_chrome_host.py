"""Exercise framing, validation and proposal-only behavior without a model or live site."""
import base64
import contextlib
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chrome_host as host


def frame(value):
    data = json.dumps(value, ensure_ascii=False).encode("utf-8")
    return host.HEADER.pack(len(data)) + data


def request(**changes):
    result = {"type": "ask", "prompt": "Describe this page.", "page": {
        "origin": "https://example.com", "title": "Résumé", "text": "Untrusted text",
        "controls": [{"id": 1, "kind": "button", "label": "Expand details"},
                     {"id": 2, "kind": "input", "label": "Search"}]}}
    return {**result, **changes}


def action(kind, index, text=""):
    return {"kind": kind, "id": index, "text": text}


def call(value):
    return {"function": {"name": "propose_action", "arguments": json.dumps(value)}}


class ChromeHostTest(unittest.TestCase):
    def setUp(self):
        self.runtime = Mock()
        self.runtime.running.side_effect = lambda reuse: contextlib.nullcontext(34567)
        self.runtime.complete.return_value = ({"content": "café"}, {})

    def exchange(self, *items):
        incoming = io.BytesIO(b"".join(item if isinstance(item, bytes) else frame(item) for item in items))
        outgoing = io.BytesIO()
        host.serve(incoming, outgoing, self.runtime)
        outgoing.seek(0)
        results = []
        while header := outgoing.read(4):
            size, = host.HEADER.unpack(header)
            results.append(json.loads(outgoing.read(size).decode("utf-8")))
        return results

    def test_native_ping_and_origin_pin(self):
        manifest = json.loads((host.ROOT / "extension/manifest.json").read_text())
        digest = hashlib.sha256(base64.b64decode(manifest["key"], validate=True)).hexdigest()[:32]
        extension_id = "".join(chr(ord("a") + int(c, 16)) for c in digest)
        origin = f"chrome-extension://{extension_id}/"
        for caller, valid in ((origin, True), (origin + "child", False), ("https://example.com", False)):
            with self.subTest(caller=caller):
                response = subprocess.run(
                    [sys.executable, "-IB", str(Path(host.__file__)), caller],
                    input=frame({"type": "ping"}) * 2, capture_output=True, timeout=10)
                self.assertEqual(response.returncode == 0, valid)
                self.assertEqual(response.stdout, frame({"type": "pong"}) * 2 if valid else b"")
                self.assertEqual(response.stderr, b"")

    def test_multiple_requests_and_optional_image(self):
        image = io.BytesIO()
        Image.new("RGB", (100, 80), "cyan").save(image, "JPEG")
        url = host.JPEG + base64.b64encode(image.getvalue()).decode("ascii")
        responses = self.exchange({"type": "ping"}, request(screenshot=url), request())
        self.assertEqual(responses, [{"type": "pong"}] +
                         [{"type": "result", "answer": "café", "action": None}] * 2)
        self.runtime.running.assert_called_once_with(reuse=True)
        first, second = self.runtime.complete.call_args_list
        self.assertEqual(first.args[1][-1]["content"][-1]["image_url"]["url"], url)
        self.assertNotIn(url, str(second.args))
        self.assertEqual(first.kwargs["tools"], [host.PROPOSAL])

    def test_invalid_inputs_do_not_start_inference(self):
        requests = [request(prompt=""), request(prompt="x" * 3001), request(type="shell"),
                    request(screenshot=host.JPEG + "not-a-jpeg"), request(extra=1),
                    request(screenshot=host.JPEG + "x" * host.MAX_IMAGE)]
        for changes in [{"origin": "http://example.com"}, {"origin": "https://user@example.invalid/"},
                        {"origin": "https://example.com/path"}, {"text": "x" * 9001},
                        {"controls": request()["page"]["controls"] * 2},
                        {"controls": [{"id": True, "kind": "button", "label": "bad"}]}]:
            requests.append(request(page={**request()["page"], **changes}))
        self.assertEqual(self.exchange(*requests), [host.INVALID] * len(requests))
        self.assertEqual(self.exchange(host.HEADER.pack(host.MAX_FRAME + 1)), [host.INVALID])
        self.assertEqual(self.exchange(b"\x05\0\0\0abc"), [])
        duplicate = b'{"type":"ask","type":"ping"}'
        self.assertEqual(self.exchange(host.HEADER.pack(len(duplicate)) + duplicate), [host.INVALID])
        self.runtime.running.assert_not_called()

    def test_one_proposal_no_side_effects(self):
        for proposed in [action("click", 1), action("fill", 2, "piano"), action("scroll", 0, "down")]:
            self.runtime.complete.return_value = ({"tool_calls": [call(proposed)]}, {})
            response, = self.exchange(request(prompt="Please perform the selected action."))
            self.assertEqual(response["action"], proposed)
            self.assertEqual(response["type"], "result")

    def test_reject_unsafe_or_ambiguous_output(self):
        _, controls = host.prepare(request())
        controls[3] = {"id": 3, "kind": "input", "label": "Passcode"}
        for proposed in [action("click", True), action("click", 9), action("click", 1, "later"),
                         action("fill", 1, "text"), action("fill", 3, "text"),
                         action("execute", 1), action("scroll", 1, "up"), action("scroll", 0, "left")]:
            with self.assertRaises(ValueError):
                host.proposal({"tool_calls": [call(proposed)]}, controls)
        self.runtime.complete.return_value = ({"tool_calls": [call(action("click", 1))] * 2}, {})
        self.assertEqual(self.exchange(request()), [host.UNAVAILABLE])
        self.runtime.complete.side_effect = RuntimeError("sensitive error details")
        self.assertEqual(self.exchange(request()), [host.UNAVAILABLE])


if __name__ == "__main__":
    unittest.main()
