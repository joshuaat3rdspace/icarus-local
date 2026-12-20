"""Synthetic display, window and region tests. No real screenshots or input."""

import io
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, PngImagePlugin

if __package__:
    from . import mac_capture as cap
else:
    import mac_capture as cap

Q = cap.Q


def window(number=19, pid=42, x=-100, y=20, width=400, height=300, layer=0, alpha=1):
    return {Q.kCGWindowNumber: number, Q.kCGWindowOwnerPID: pid,
            Q.kCGWindowBounds: dict(X=x, Y=y, Width=width, Height=height),
            Q.kCGWindowLayer: layer, Q.kCGWindowAlpha: alpha,
            Q.kCGWindowName: "Private title"}


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.rectangles = {1: Q.CGRectMake(0, 0, 1920, 1080),
                           9: Q.CGRectMake(-1600, -90, 1600, 900)}
        self.rows = [window()]
        self.enterContext(patch.object(cap, "_latest", None))
        self.enterContext(patch.object(Q, "CGMainDisplayID", return_value=1))
        self.listing = self.enterContext(patch.object(Q, "CGGetActiveDisplayList",
                                                      return_value=(0, (1, 9), 2)))
        self.enterContext(patch.object(Q, "CGDisplayBounds", side_effect=self.rectangles.__getitem__))
        self.enterContext(patch.object(Q, "CGWindowListCopyWindowInfo", return_value=self.rows))
        self.permission = self.enterContext(patch.object(Q, "CGPreflightScreenCaptureAccess",
                                                         return_value=True))
        app = Mock()
        app.processIdentifier.return_value = 42
        self.apps = self.enterContext(patch.object(cap, "AppKit"))
        self.apps.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = [app]
        self.size = (800, 600)
        self.run_cmd = self.enterContext(patch.object(cap.subprocess, "run", side_effect=self.fixture))

    def fixture(self, command, **kwargs):
        self.assertEqual(command[:4], ["/usr/sbin/screencapture", "-x", "-t", "png"])
        self.assertTrue(kwargs["check"])
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        extra = PngImagePlugin.PngInfo()
        extra.add_text("Private", "do not keep")
        Image.new("RGB", self.size, (12, 128, 220)).save(command[-1], pnginfo=extra)

    def test_inventory(self):
        self.assertEqual(cap.displays(), [
            dict(display_id=1, x=0, y=0, width=1920, height=1080, main=True),
            dict(display_id=9, x=-1600, y=-90, width=1600, height=900, main=False)])
        self.rows.extend([window(20, pid=60), window(21, layer=3), window(22, alpha=0)])
        self.assertEqual(cap.windows("org.example.Test"), [
            dict(window_id=19, pid=42, x=-100, y=20, width=400, height=300)])
        self.assertRaises(ValueError, cap.windows, "https://example.org")
        self.listing.return_value = (1, (), 0)
        self.assertRaises(RuntimeError, cap.displays)
        self.run_cmd.assert_not_called()

    def test_default_and_secondary_screen(self):
        self.size = (1920, 1080)
        meta, _ = cap.capture()
        self.assertEqual(meta["display_id"], 1)
        self.assertIn("-R0,0,1920,1080", self.run_cmd.call_args.args[0])
        self.assertEqual(cap.point(meta["capture_id"], 1279, 719), (1919, 1079))
        secondary, _ = cap.capture(display_id=9, max_edge=1600)
        self.assertIn("-R-1600,-90,1600,900", self.run_cmd.call_args.args[0])
        self.assertRaises(RuntimeError, cap.point, meta["capture_id"], 0, 0)
        token = secondary["capture_id"]
        self.assertEqual(cap.point(token, 0, 0), (-1600, -90))
        self.assertEqual(cap.point(token, 1599, 899), (-1, 809))
        self.rectangles[9] = Q.CGRectMake(-1600, 0, 1600, 900)
        self.assertRaises(RuntimeError, cap.point, token, 0, 0)

    def test_retina_crop_mapping_and_metadata(self):
        meta, png = cap.capture(region=[-530, 42, 400, 300], max_edge=640)
        command = self.run_cmd.call_args.args[0]
        self.assertIn("-R-530,42,400,300", command)
        self.assertFalse(Path(command[-1]).exists())
        self.assertEqual(meta["display_id"], 9)
        self.assertEqual((meta["image_width"], meta["image_height"]), (640, 480))
        with Image.open(io.BytesIO(png)) as decoded:
            self.assertEqual(decoded.size, (640, 480))
            self.assertEqual(decoded.getpixel((101, 102)), (12, 128, 220))
            self.assertEqual(decoded.format, "PNG")
            self.assertNotIn("Private", decoded.info)
        token = meta["capture_id"]
        self.assertEqual(cap.point(token, 320, 240), (-330, 192))
        self.assertEqual(cap.point(token, 639, 479), (-131, 341))
        for x, y in [(-1, 0), (0, -1), (640, 0), (0, 480), (1.2, 0), (0, True)]:
            self.assertRaises(ValueError, cap.point, token, x, y)
        self.assertRaises(RuntimeError, cap.point, token, 0, 0, "org.example.Test")

    def test_window_obstruction_movement_and_reuse(self):
        meta, _ = cap.capture(window_id=19)
        self.assertEqual(self.run_cmd.call_args.args[0][4:-1], ["-o", "-a", "-l19"])
        self.assertEqual((meta["pid"], meta["window_id"]), (42, 19))
        self.assertNotIn("Private", str(meta))
        token = meta["capture_id"]
        self.assertEqual(cap.point(token, 200, 100, "org.example.Test"), (0, 70))
        self.rows.insert(0, window(21, x=0, layer=1))
        self.assertRaises(RuntimeError, cap.point, token, 200, 100)
        self.assertEqual(cap.point(token, 0, 0), (-100, 20))
        for changed in [window(19, pid=77), window(19, x=-99), window(20), window(19, width=405)]:
            self.rows[:] = [changed]
            self.assertRaises(RuntimeError, cap.point, token, 200, 100)
        self.rows.clear()
        self.assertRaises(RuntimeError, cap.point, token, 200, 100)

    def test_expired_offscreen_and_wrong_owner(self):
        self.rows[:] = [window(y=-70)]
        meta, _ = cap.capture(window_id=19)
        token = meta["capture_id"]
        self.assertRaises(RuntimeError, cap.point, token, 799, 0)
        self.apps.NSRunningApplication.runningApplicationsWithBundleIdentifier_.return_value = []
        self.assertRaises(RuntimeError, cap.point, token, 0, 0, "org.example.WrongApp")
        with patch.object(cap.time, "monotonic", return_value=cap._latest.created + 120):
            self.assertRaises(RuntimeError, cap.point, token, 0, 0)

    def test_invalid_selections_and_denial(self):
        for invalid in [dict(display_id=9, window_id=19), dict(display_id=2),
                        dict(display_id=True), dict(window_id=0), dict(window_id=10),
                        dict(window_id="19"), dict(max_edge=10000), dict(max_edge=32),
                        dict(region=[0, 1, 0, 1]), dict(region=[0, 0, 42, 1.0]),
                        dict(region=[-1, 2, 4, 4]), dict(region=[0, 0, 100, 1200]),
                        dict(region=[2, 30]), dict(region="0,0,10,10")]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                cap.capture(**invalid)
        self.permission.return_value = False
        self.assertRaises(PermissionError, cap.capture, window_id=19)
        self.run_cmd.assert_not_called()

    def test_bad_capture_is_discarded(self):
        self.assertRaises(RuntimeError, cap.capture, region=[0, 0, 400, 80])
        self.assertFalse(Path(self.run_cmd.call_args.args[0][-1]).exists())
        with patch.object(cap, "_MAX_PIXELS", 150000):
            self.assertRaises(ValueError, cap.capture, window_id=19)
        with patch.object(cap, "_window", side_effect=[cap._window(19), None]):
            self.assertRaises(RuntimeError, cap.capture, window_id=19)
        self.assertIsNone(cap._latest)

    def test_capture_process_errors_do_not_expose_temporary_paths(self):
        for error in (subprocess.TimeoutExpired(["private-path"], 30),
                      subprocess.CalledProcessError(1, ["private-path"])):
            self.run_cmd.side_effect = error
            with self.assertRaisesRegex(RuntimeError, "Screen capture") as caught:
                cap.capture(window_id=19)
            self.assertNotIn("private-path", str(caught.exception))
            self.assertFalse(Path(self.run_cmd.call_args.args[0][-1]).parent.exists())
            self.assertIsNone(cap._latest)


if __name__ == "__main__":
    unittest.main()
