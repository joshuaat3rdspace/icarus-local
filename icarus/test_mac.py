"""Only preflight reads the real desktop state. Capture and input are intercepted."""

import asyncio
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

if __package__:
    from . import mac_mcp as mac
else:
    import mac_mcp as mac

Q = mac.Q


async def preflight():
    server = StdioServerParameters(command=sys.executable, args=["-B", str(Path(mac.__file__))])
    async with stdio_client(server) as streams, ClientSession(*streams) as session:
        await session.initialize()
        names = {item.name for item in (await session.list_tools()).tools}
        result = await session.call_tool("mac_status", {})
        if result.isError:
            raise RuntimeError("mac_status failed")
        return names, result.structuredContent or json.loads(result.content[0].text)


class MacTests(unittest.TestCase):
    def setUp(self):
        self.post = self.enterContext(patch.object(Q, "CGEventPost"))
        self.run_cmd = self.enterContext(patch.object(mac.subprocess, "run"))
        self.enterContext(patch.object(mac, "_trusted", return_value=True))
        self.enterContext(patch.object(Q, "CGPreflightPostEventAccess", return_value=True))
        self.enterContext(patch.object(mac, "_front", return_value="org.example.Test"))
        self.enterContext(patch.object(Q, "CGDisplayBounds",
                                      return_value=Q.CGRectMake(0, 0, 1920, 1080)))

    def events(self):
        return [c.args[1] for c in self.post.call_args_list]

    def test_capture(self):
        def fixture(command, **kwargs):
            mac.PIL.new("RGB", (3840, 2160), "blue").save(command[-1])

        self.run_cmd.side_effect = fixture
        with patch.object(Q, "CGPreflightScreenCaptureAccess", return_value=True):
            image = mac.mac_screenshot()
        self.assertFalse(Path(self.run_cmd.call_args.args[0][-1]).exists())
        with mac.PIL.open(io.BytesIO(image.data)) as frame:
            self.assertEqual(frame.size, (1280, 720))
        self.assertEqual(mac._point(640, 360), (960, 540))
        self.assertEqual(mac._point(1279, 719), (1919, 1079))

    def test_rejections(self):
        with patch.object(Q, "CGPreflightScreenCaptureAccess", return_value=False):
            self.assertRaises(PermissionError, mac.mac_screenshot)
        with patch.object(mac, "_trusted", return_value=False):
            self.assertRaises(PermissionError, mac.mac_pointer, "org.example.Test", "click", 1, 1)
        self.assertRaises(RuntimeError, mac.mac_pointer, "wrong.target", "click", 5, 6)
        self.assertRaises(RuntimeError, mac.mac_scroll, "wrong.target", 5, 6, 1)
        self.assertRaises(RuntimeError, mac.mac_type, "wrong.target", "abc")
        self.assertRaises(ValueError, mac.mac_type, "org.example.Test", "a\nb")
        self.assertRaises(ValueError, mac.mac_key, "org.example.Test", "cmd+invalid")
        self.assertRaises(ValueError, mac.mac_pointer, "org.example.Test", "click", -1, 500)
        self.assertRaises(ValueError, mac.mac_pointer, "org.example.Test", "drag", 2, 3, 1280, 720)
        self.assertRaises(ValueError, mac.mac_scroll, "org.example.Test", 5, 4, 50)
        self.assertRaises(ValueError, mac.mac_open_app, "-x.com")
        self.assertRaises(ValueError, mac.mac_open_app, "https://example.org")
        self.post.assert_not_called()
        self.run_cmd.assert_not_called()

    def test_keyboard(self):
        mac.mac_key("org.example.Test", "cmd+shift+t")
        down, up = self.events()
        self.assertEqual(Q.CGEventGetType(down), Q.kCGEventKeyDown)
        self.assertEqual(Q.CGEventGetType(up), Q.kCGEventKeyUp)
        self.assertEqual(Q.CGEventGetIntegerValueField(down, Q.kCGKeyboardEventKeycode), 17)
        self.assertEqual(Q.CGEventGetFlags(down), Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskShift)
        self.post.reset_mock()
        sample = "Icarus 𝄞 testing"
        mac.mac_type("org.example.Test", sample)
        text = "".join(Q.CGEventKeyboardGetUnicodeString(e, 32, None, None)[1]
                       for e in self.events()[::2])
        self.assertEqual(text, sample)

    def test_pointer(self):
        mac.mac_pointer("org.example.Test", "double_click", 1, 1)
        self.assertEqual([Q.CGEventGetIntegerValueField(e, Q.kCGMouseEventClickState)
                          for e in self.events()[1:]], [1, 1, 2, 2])
        self.post.reset_mock()
        mac.mac_pointer("org.example.Test", "drag", 10, 10, 640, 360)
        self.assertEqual(Q.CGEventGetType(self.events()[-1]), Q.kCGEventLeftMouseUp)
        self.assertEqual(tuple(Q.CGEventGetLocation(self.events()[-1])), (960, 540))
        mac.mac_scroll("org.example.Test", 2, 10, 5)
        self.assertEqual(Q.CGEventGetType(self.events()[-1]), Q.kCGEventScrollWheel)

    def test_stdio(self):
        names, status = asyncio.run(asyncio.wait_for(preflight(), 30))
        self.assertEqual(names, {"mac_status", "mac_open_app", "mac_screenshot", "mac_pointer",
                                 "mac_scroll", "mac_key", "mac_type"})
        for key in ("input", "accessibility", "screen_recording"):
            self.assertIsInstance(status[key], bool)


if __name__ == "__main__":
    unittest.main()
