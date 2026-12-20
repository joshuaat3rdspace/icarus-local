"""MCP and event construction using a synthetic display. No desktop reads or input."""
import asyncio
import base64
import io
import json
import unittest
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session
from PIL import Image

if __package__:
    from . import mac_mcp as mac
else:
    import mac_mcp as mac

Q = mac.Q
TARGET = "org.example.Test"
CAPTURE = "test-image"


class MacTests(unittest.TestCase):
    def setUp(self):
        self.post = self.enterContext(patch.object(Q, "CGEventPost"))
        self.run_cmd = self.enterContext(patch.object(mac.subprocess, "run"))
        self.enterContext(patch.object(mac, "_trusted", return_value=True))
        self.enterContext(patch.object(Q, "CGPreflightPostEventAccess", return_value=True))
        self.enterContext(patch.object(Q, "CGPreflightScreenCaptureAccess", return_value=True))
        self.enterContext(patch.object(Q, "CGMainDisplayID", return_value=1))
        self.enterContext(patch.object(Q, "CGDisplayBounds", return_value=Q.CGRectMake(0, 0, 1920, 1080)))
        self.front = self.enterContext(patch.object(mac, "_front", return_value=TARGET))
        self.field = self.enterContext(patch.object(mac.mac_ax, "check_field", return_value=("window", "input")))
        self.point = self.enterContext(patch.object(mac.mac_capture, "point", side_effect=self.map_point))
        self.capture = self.enterContext(patch.object(mac.mac_capture, "capture"))
        self.enterContext(patch.object(mac, "_refresh_apps"))

    def map_point(self, token, x, y, target):
        self.assertEqual(target, TARGET)
        if token != CAPTURE:
            raise RuntimeError("Stale screenshot")
        if not (0 <= x < 1280 and 0 <= y < 720):
            raise ValueError("Out of bounds")
        return int((x + .5) * 1.5), int((y + .5) * 1.5)

    def events(self):
        return [c.args[1] for c in self.post.call_args_list]

    def test_mcp_catalog_status_and_image(self):
        data = io.BytesIO()
        Image.new("RGB", (320, 180), "blue").save(data, "PNG")
        self.capture.return_value = ({"capture_id": CAPTURE, "window_id": 23}, data.getvalue())

        async def check():
            async with create_connected_server_and_client_session(mac.mcp) as session:
                tools = {item.name: item.inputSchema for item in (await session.list_tools()).tools}
                self.assertEqual(set(tools), {"mac_status", "mac_open_app", "mac_windows", "mac_snapshot",
                                             "mac_action", "mac_screenshot", "mac_pointer", "mac_scroll",
                                             "mac_key", "mac_type"})
                for name in ("mac_pointer", "mac_scroll"):
                    self.assertIn("capture_id", tools[name]["required"])
                result = await session.call_tool("mac_status", {})
                self.assertFalse(result.isError)
                status = result.structuredContent or json.loads(result.content[0].text)
                self.assertEqual(status["frontmost"], TARGET)
                self.assertEqual((status["screenshot_width"], status["screenshot_height"]), (1280, 720))
                for key in ("input", "accessibility", "screen_recording"):
                    self.assertIs(status[key], True)
                result = await session.call_tool("mac_screenshot", {"window_id": 23, "max_edge": 640})
                self.assertFalse(result.isError)
                metadata, image = result.content
                self.assertEqual(json.loads(metadata.text)["capture_id"], CAPTURE)
                self.assertEqual(image.mimeType, "image/png")
                self.assertEqual(base64.b64decode(image.data, validate=True), data.getvalue())
        asyncio.run(check())
        self.capture.assert_called_once_with(None, 23, None, 640)
        self.run_cmd.assert_not_called()

    def test_accessibility_entry_points(self):
        with (patch.object(mac.mac_capture, "windows", return_value=[{"window_id": 23}]),
              patch.object(mac.mac_capture, "displays", return_value=[]),
              patch.object(mac.mac_ax, "snapshot", return_value={"snapshot_id": "view"}) as inspect,
              patch.object(mac.mac_ax, "act", return_value="requested") as act):
            self.assertEqual(mac.mac_windows(TARGET)["windows"], [{"window_id": 23}])
            self.assertEqual(mac.mac_snapshot(TARGET, "tabs", "search", 2, 10)["snapshot_id"], "view")
            inspect.assert_called_once_with(TARGET, "tabs", "search", 2, 10)
            self.assertEqual(mac.mac_action(TARGET, "view", 1, "press"), "requested")
            act.assert_called_once_with(TARGET, "view", 1, "press")
            self.front.return_value = "other.app"
            self.assertRaises(RuntimeError, mac.mac_snapshot, TARGET)
            self.assertRaises(RuntimeError, mac.mac_action, TARGET, "view", 1, "press")
            inspect.assert_called_once()
            act.assert_called_once()

    def test_rejections(self):
        self.capture.side_effect = PermissionError
        self.assertRaises(PermissionError, mac.mac_screenshot)
        with patch.object(mac, "_trusted", return_value=False):
            self.assertRaises(PermissionError, mac.mac_pointer, TARGET, "click", CAPTURE, 1, 1)
        self.assertRaises(RuntimeError, mac.mac_pointer, "wrong.target", "click", CAPTURE, 5, 6)
        self.assertRaises(RuntimeError, mac.mac_scroll, "wrong.target", CAPTURE, 5, 6, 1)
        self.assertRaises(RuntimeError, mac.mac_type, "wrong.target", "abc")
        self.assertRaises(RuntimeError, mac.mac_pointer, TARGET, "click", "old", 5, 6)
        self.assertRaises(RuntimeError, mac.mac_scroll, TARGET, "old", 5, 6, 1)
        self.assertRaises(ValueError, mac.mac_type, TARGET, "a\nb")
        self.assertRaises(ValueError, mac.mac_key, TARGET, "cmd+invalid")
        self.assertRaises(ValueError, mac.mac_pointer, TARGET, "click", CAPTURE, -1, 500)
        self.assertRaises(ValueError, mac.mac_pointer, TARGET, "drag", CAPTURE, 2, 3, 1280, 720)
        self.assertRaises(ValueError, mac.mac_pointer, TARGET, "drag", CAPTURE, 2, 3)
        self.assertRaises(ValueError, mac.mac_scroll, TARGET, CAPTURE, 5, 4, 50)
        self.assertRaises(ValueError, mac.mac_open_app, "-x.com")
        self.assertRaises(ValueError, mac.mac_open_app, "https://example.org")
        self.assertRaises(PermissionError, mac.mac_open_app, "com.apple.Terminal")
        for scheme in ("javascript:", "file:", "chrome-extension:", "data:", "devtools:"):
            self.assertRaises(PermissionError, mac.mac_type, TARGET, scheme)
        for key in ("cmd+v", "cmd+c", "cmd+x", "cmd+o", "cmd+tab", "cmd+option+i"):
            self.assertRaises(PermissionError, mac.mac_key, TARGET, key)
        self.post.assert_not_called()
        self.run_cmd.assert_not_called()

    def test_keyboard(self):
        mac.mac_key(TARGET, "cmd+shift+t")
        down, up = self.events()
        self.assertEqual(Q.CGEventGetType(down), Q.kCGEventKeyDown)
        self.assertEqual(Q.CGEventGetType(up), Q.kCGEventKeyUp)
        self.assertEqual(Q.CGEventGetIntegerValueField(down, Q.kCGKeyboardEventKeycode), 17)
        self.assertEqual(Q.CGEventGetFlags(down), Q.kCGEventFlagMaskCommand | Q.kCGEventFlagMaskShift)
        self.post.reset_mock()
        sample = "Icarus 𝄞 testing"
        mac.mac_type(TARGET, sample)
        text = "".join(Q.CGEventKeyboardGetUnicodeString(e, 32, None, None)[1]
                       for e in self.events()[::2])
        self.assertEqual(text, sample)

    def test_input_stops_on_protected_or_changed_field(self):
        self.field.side_effect = PermissionError
        self.assertRaises(PermissionError, mac.mac_key, TARGET, "enter")
        self.assertRaises(PermissionError, mac.mac_type, TARGET, "sample")
        self.post.assert_not_called()
        self.field.side_effect = ["first", "first", "second"]
        self.assertRaises(RuntimeError, mac.mac_type, TARGET, "12345678remaining")
        self.assertEqual(len(self.events()), 2)
        self.assertEqual(Q.CGEventKeyboardGetUnicodeString(self.events()[0], 32, None, None)[1], "12345678")

    def test_pointer(self):
        mac.mac_pointer(TARGET, "double_click", CAPTURE, 1, 1)
        self.assertEqual([Q.CGEventGetIntegerValueField(e, Q.kCGMouseEventClickState)
                          for e in self.events()[1:]], [1, 1, 2, 2])
        self.post.reset_mock()
        mac.mac_pointer(TARGET, "drag", CAPTURE, 10, 10, 640, 360)
        self.assertEqual(Q.CGEventGetType(self.events()[-1]), Q.kCGEventLeftMouseUp)
        self.assertEqual(tuple(Q.CGEventGetLocation(self.events()[-1])), (960, 540))
        mac.mac_scroll(TARGET, CAPTURE, 2, 10, 5)
        self.assertEqual(Q.CGEventGetType(self.events()[-1]), Q.kCGEventScrollWheel)

    def test_focus_lost_during_drag_releases_mouse(self):
        self.front.side_effect = [TARGET, TARGET, "other.app"]
        self.assertRaises(RuntimeError, mac.mac_pointer, TARGET, "drag", CAPTURE, 10, 10, 640, 360)
        self.assertEqual([Q.CGEventGetType(event) for event in self.events()],
                         [Q.kCGEventMouseMoved, Q.kCGEventLeftMouseDown, Q.kCGEventLeftMouseUp])


if __name__ == "__main__":
    unittest.main()
