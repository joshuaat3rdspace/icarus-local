"""Synthetic media checks without external services or model loading."""
import argparse
import contextlib
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import icarus
import media


class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(dir="/private/tmp"))
        self.enterContext(contextlib.chdir(temp))
        self.tmp = Path(temp)
        self.clip = self.tmp / "silent clip.mp4"
        self.enterContext(patch.object(media, "running", return_value=contextlib.nullcontext(4567)))
        self.answer = self.enterContext(patch.object(media, "complete",
            return_value=(dict(content="Synthetic verified outcome"), {})))

    def create(self):
        subprocess.run([media.FFMPEG, "-v", "error", "-nostdin", "-f", "lavfi",
                        "-i", "color=c=red:s=128x96:r=12:d=2,drawbox=x=0:y=0:w=iw:h=ih:c=yellow:"
                        "t=fill:enable='between(n,9,11)'", "-c:v", "libx264", str(self.clip)],
                       timeout=15, check=True)

    def test_ranges(self):
        self.assertEqual(media.interval(60, 4, None), (4, 60))
        for args in [(1, -1, 1), (60, 5, 3), (1, 5, None), (1, 0, 3),
                     (1800, 0, None), (8, float('nan'), None), (9, 0, float('inf'))]:
            with self.assertRaises(ValueError):
                media.interval(*args)

    def test_silent_and_cut_evidence(self):
        self.create()
        with self.assertRaisesRegex(ValueError, "No audio"):
            media._probe(self.clip, self.tmp, True)
        opts = argparse.Namespace(mode="video", start=.5, end=1.5, no_speech=False,
                                  prompt="Review changes", effort="low")
        with contextlib.redirect_stdout(io.StringIO()) as out, patch.object(media, "transcribe") as stt:
            media.analyze(opts, self.clip)
            stt.assert_not_called()
        self.assertIn("no audio stream", out.getvalue())
        self.assertIn("0.750s, 1.000s", out.getvalue())
        parts = self.answer.call_args.args[1][-1]["content"]
        self.assertTrue(parts[0]["video_url"]["url"].startswith("data:video/mp4;base64,"))
        self.assertEqual(sum(p["type"] == "image_url" for p in parts), 3)
        self.assertIn("0.750s", parts[3]["text"])

    def test_speech_failure_is_disclosed(self):
        self.create()
        source = media.Source(self.clip, 0, 1, 2)
        with patch.object(media, "_audio", side_effect=RuntimeError("No speech model")):
            _, evidence = media._segment(4567, source, 0, 2, "Describe this",
                                         argparse.Namespace(no_speech=False, effort="low"))
        self.assertIn("speech unavailable", evidence)
        self.assertIn("No speech model", evidence)

    def test_reject_bad_input_and_playlists(self):
        for raw in [b"corrupt movie", b"#EXTM3U\n#EXTINF:1\nhttps://example.invalid/test.ts\n"]:
            self.clip.write_bytes(raw)
            with self.assertRaises((RuntimeError, ValueError)):
                media._probe(self.clip, self.tmp, False)
        with self.assertRaises(ValueError):
            media._image(self.clip, "question", "low")
        self.answer.assert_not_called()

    def test_original_time_ranges(self):
        opts = argparse.Namespace(mode="video", start=10, end=131, no_speech=False, prompt="Review",
                                  effort="medium")
        with patch.object(media, "_probe", return_value=media.Source(self.clip, 0, None, 131)), \
             patch.object(media, "_segment", return_value=("summary", "evidence")) as segment, \
             contextlib.redirect_stdout(io.StringIO()):
            self.clip.touch()
            media.analyze(opts, self.clip)
            self.assertEqual([call.args[2:4] for call in segment.call_args_list],
                             [(10, 70), (70, 130), (130, 131)])
            self.answer.assert_called_once()

    def test_image_does_not_pass_local_path(self):
        photo = self.tmp / "frame.png"
        Image.new("RGB", (640, 360), "blue").save(photo)
        with contextlib.redirect_stdout(io.StringIO()):
            media._image(photo, "Read", "low")
        parts = self.answer.call_args.args[1][-1]["content"]
        self.assertTrue(parts[0]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        self.assertNotIn(str(photo), str(parts))

    def test_video_reuses_attachment_protections(self):
        with patch("sys.argv", ["icarus", "video", "../hidden.mp4"]), self.assertRaises(ValueError):
            icarus.main()
        with patch("sys.argv", ["icarus", "--ergo", "video", "demo.mp4"]), \
             contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            icarus.main()
        self.answer.assert_not_called()

    def test_visual_candidate_cap(self):
        candidates = "".join(f"pts_time:{i}\nlavfi.scene_score=0.{i}\n" for i in range(1, 9))
        self.assertEqual(media._changes(candidates.encode(), 9), ([4, 5, 6, 7, 8], 8))


if __name__ == "__main__":
    unittest.main()
