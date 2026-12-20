"""Synthetic tests for offline speech. Set ICARUS_TEST_SPEECH=1 for real local inference."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import wave

import speech


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(dir="/private/tmp")))
        self.path = self.tmp / "private label.wav"
        self.audio()

    def audio(self, rate=16000, sample=b"\x00\x04"):
        with wave.open(str(self.path), "wb") as stream:
            stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            stream.writeframes(sample * rate)

    def test_dedicated_environment_takes_precedence(self):
        fallback = self.tmp / ".local/bin/whisper"
        fallback.parent.mkdir(parents=True)
        fallback.touch(mode=0o700)
        self.assertEqual(speech._whisper_cli(self.tmp), fallback)
        dedicated = self.tmp / ".local/share/icarus/speech-venv/bin/whisper"
        dedicated.parent.mkdir(parents=True)
        self.assertEqual(speech._whisper_cli(self.tmp), dedicated)
        dedicated.touch(mode=0o700)
        self.assertEqual(speech._whisper_cli(self.tmp), dedicated)

    def test_invalid_audio_and_silence(self):
        with patch.object(speech, "_verify") as verify, patch.object(subprocess, "Popen") as launch:
            self.audio(sample=b"\0\0")
            self.assertEqual(speech.transcribe(self.path), "")
            self.audio(rate=8000)
            with self.assertRaises(RuntimeError):
                speech.transcribe(self.path)
            self.audio()
            with patch.object(speech, "MAX_FRAMES", 15999), self.assertRaises(RuntimeError):
                speech.transcribe(self.path)
            self.path.write_bytes(self.path.read_bytes()[:-8])
            with self.assertRaisesRegex(RuntimeError, "Incomplete"):
                speech.transcribe(self.path)
            self.path.write_bytes(b"bad")
            with self.assertRaises(RuntimeError):
                speech.transcribe(self.path)
            verify.assert_not_called()
            launch.assert_not_called()

    def test_no_download(self):
        model = self.tmp / "missing.pt"
        with patch.object(speech, "WHISPER", Path("/usr/bin/true")), patch.object(speech, "MODEL", model), \
             patch.object(subprocess, "Popen") as launch:
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                speech.transcribe(self.path)
            model.write_bytes(b"incorrect")
            with self.assertRaisesRegex(RuntimeError, "verification"):
                speech.transcribe(self.path)
            with patch.object(speech, "MODEL_BYTES", model.stat().st_size), \
                 self.assertRaisesRegex(RuntimeError, "verification"):
                speech.transcribe(self.path)
            launch.assert_not_called()

    def test_sandbox_and_cleanup(self):
        with patch.object(speech, "_verify"), patch.object(subprocess, "Popen") as launch, \
             patch.dict(os.environ, {"HF_TOKEN": "synthetic", "AWS_PROFILE": "example"}):
            def respond(timeout):
                args = launch.call_args.args[0]
                options = launch.call_args.kwargs
                self.assertEqual(args[0], "/usr/bin/sandbox-exec")
                self.assertIn("(deny network*)", args[args.index("-p") + 1])
                self.assertEqual(args[args.index("--model") + 1], str(speech.MODEL))
                self.assertNotIn(str(self.path), args)
                self.assertTrue(options["start_new_session"])
                self.assertEqual(timeout, speech.TIMEOUT)
                self.assertTrue({"HF_TOKEN", "AWS_PROFILE"}.isdisjoint(options["env"]))
                work = Path(options["cwd"])
                self.assertEqual(options["env"]["HOME"], str(work))
                self.assertTrue((work / "clip.wav").exists())
                result = {"segments": [{"start": .125, "end": 1.2, "text": "One\nline.\x1b"}]}
                (work / "clip.json").write_text(json.dumps(result))
                return 0
            launch.return_value.__enter__.return_value.wait.side_effect = respond
            self.assertEqual(speech.transcribe(self.path), "[00:00.125-00:01.000] One line.")
            self.assertFalse(Path(launch.call_args.kwargs["cwd"]).exists())

    def test_timeout_and_cleanup(self):
        with patch.object(speech, "_verify"), patch.object(subprocess, "Popen") as launch, \
             patch.object(speech, "terminate_group") as terminate:
            child = launch.return_value.__enter__.return_value
            child.returncode = None
            child.wait.side_effect = subprocess.TimeoutExpired("whisper", 1)
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                speech.transcribe(self.path)
            terminate.assert_called_once_with(child)
            self.assertFalse(Path(launch.call_args.kwargs["cwd"]).exists())

    def test_missing_result(self):
        with patch.object(speech, "_verify"), patch.object(subprocess, "Popen") as launch:
            launch.return_value.__enter__.return_value.wait.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "no usable transcript"):
                speech.transcribe(self.path)

    @unittest.skipUnless(os.environ.get("ICARUS_TEST_SPEECH") == "1", "opt-in offline Whisper check")
    def test_local_whisper(self):
        env = speech.environment()
        env.update(HOME=str(self.tmp), TMPDIR=str(self.tmp))
        for args in [
            ["/usr/bin/say", "-v", "Samantha", "-r", "155", "-o", "voice.aiff",
             "The blue bicycle is parked by the red bridge. Please bring five yellow flowers tomorrow morning."],
            ["/opt/homebrew/bin/ffmpeg", "-nostdin", "-y", "-i", "voice.aiff", "-ar", "16000",
             "-ac", "1", "-c:a", "pcm_s16le", self.path.name],
        ]:
            subprocess.run(["/usr/bin/sandbox-exec", "-p", speech.LOCAL_NETWORK + "(deny network*)", *args],
                           check=True, env=env, cwd=self.tmp, timeout=30, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        start = time.monotonic()
        result = speech.transcribe(self.path)
        print(f"Whisper synthetic example in {time.monotonic() - start:.2f}s\n{result}")
        for words in ("blue bicycle", "red bridge", "yellow flowers", "tomorrow morning"):
            self.assertIn(words, result.lower())
        for line in result.splitlines():
            self.assertRegex(line, r"^\[00:0[0-5]\.\d{3}-00:0[0-5]\.\d{3}\] ")


if __name__ == "__main__":
    unittest.main()
