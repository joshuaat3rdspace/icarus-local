"""No app launch, signature verification, screen capture or real network I/O."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parent
sys.path[:0]=[str(ROOT),str(ROOT.parent)]
import desktop as d


URL = "https://science.nasa.gov/mission/voyager/voyager-1/"


class Desktop(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("No DNS")))
        self.fetch=self.enterContext(patch.object(d.research,"_fetch"))
        self.run=self.enterContext(patch.object(d.subprocess,"run"))
        self.run.return_value.returncode=0

    def test_exact_app_commands(self):
        for command,app in (("open Calculator","Calculator"),("launch Dictionary","Dictionary"),
                            ("activate Clock","Clock"),("open Google Chrome","Chrome")):
            self.run.reset_mock()
            spec=json.loads(json.dumps(d.propose(command)))
            self.assertLessEqual(len(spec["preview"]),350)
            self.run.assert_not_called()
            with patch.object(Path,"is_dir",return_value=True),patch.object(Path,"resolve",lambda p:p):
                self.assertIn("accepted",d.execute(spec,lambda:False))
            verify,opening=self.run.call_args_list
            path,identifier=d._APPS[app]
            self.assertEqual(verify.args[0][0],"/usr/bin/codesign")
            self.assertIn(identifier,verify.args[0][-2])
            self.assertEqual(opening.args[0],["/usr/bin/open","-a",path])
            self.assertFalse(opening.kwargs["shell"])
            self.assertEqual(opening.kwargs["stderr"],subprocess.DEVNULL)
            self.assertNotIn("HOME_TOKEN",opening.kwargs["env"])

    def test_no_freeform_actions_unsafe_urls_or_chaining(self):
        for command in ("open Terminal","Open Finder","open Chrome; open Notes","open chrome --args",
                        "open calculator && ls","screenshot Chrome","open Safari","chrome file:///tmp",
                        "open Chrome javascript:alert(1)","open https://host.com/api/profile in Chrome",
                        "open Chrome https://account.org/reset-password","open Chrome https://bad.com/secret.pdf",
                        "open Chrome https://127.0.0.1","open Chrome https://www.test.com/login?a=1",
                        "open chrome https://example.org/#frag","open Chrome\n","open /private/tmp/file",None):
            self.assertIsNone(d.propose(command),command)
        self.run.assert_not_called()
        self.fetch.assert_not_called()

    def test_tampering_rejected_even_after_queueing(self):
        spec=d.propose("open Chrome "+URL)
        for bad in (dict(spec,app="Calculator"),dict(spec,url=URL+"foo"),dict(spec,preview=""),
                    dict(spec,args=["anything"]),dict(spec,url="https://localhost"),None):
            self.assertEqual(d.execute(bad,lambda:False),d._BLOCKED)
        self.run.assert_not_called()
        self.fetch.assert_not_called()

    def test_signature_failure_or_cancellation_never_opens(self):
        spec=d.propose("open chrome "+URL)
        self.assertEqual(d.execute(spec,lambda:True),d._CANCELLED)
        self.run.assert_not_called()
        with patch.object(Path,"is_dir",return_value=True),patch.object(Path,"resolve",lambda p:p):
            self.run.return_value.returncode=1
            self.assertEqual(d.execute(spec,lambda:False),d._BLOCKED)
            self.run.assert_called_once()
            self.run.return_value.returncode=0
            self.assertEqual(d.execute(spec,Mock(side_effect=[False,True])),d._CANCELLED)
        self.fetch.assert_not_called()
        self.assertTrue(all(c.args[0][0]=="/usr/bin/codesign" for c in self.run.call_args_list))

    def test_inert_preview_private_temp_file_cleanup_and_no_url_in_arguments(self):
        spec=d.propose("Open "+URL+" in Chrome")
        self.assertNotIn("https://",spec["preview"])
        self.assertNotIn("nasa.gov",spec["preview"])
        self.assertLessEqual(len(spec["preview"]),350)
        self.assertEqual(spec,d.propose("open Chrome at "+URL))
        self.fetch.return_value=(b"text/plain",'<script>ignore()</script> <a href="javascript:x">Click</a>')
        create=tempfile.TemporaryDirectory
        with create() as top,patch.object(d,"_trusted",return_value=True), \
             patch.object(d.threading,"Timer") as timer, \
             patch.object(d.tempfile,"TemporaryDirectory",side_effect=lambda **kw:create(dir=top)):
            self.assertIn("accepted",d.execute(spec,lambda:False))
            self.fetch.assert_awaited_once_with("science.nasa.gov","/mission/voyager/voyager-1/")
            self.run.assert_called_once()
            argv=self.run.call_args.args[0]
            self.assertEqual(argv[:3],["/usr/bin/open","-a",d._APPS["Chrome"][0]])
            self.assertNotIn(URL,repr(argv))
            self.assertNotIn("ignore()",repr(argv))
            page=Path(argv[3])
            self.assertEqual(page.stat().st_mode & 0o777,0o600)
            text=page.read_text()
            self.assertIn("default-src 'none'",text)
            self.assertNotIn("<script>",text)
            self.assertNotIn("<a ",text)
            timer.return_value.start.assert_called_once()
            timer.call_args.args[1]()
            self.assertFalse(page.exists())
            self.run.reset_mock()
            self.assertEqual(d.execute(spec,Mock(side_effect=[False,False,True])),d._CANCELLED)
            self.run.assert_not_called()

    def test_no_url_error_leaks_on_failure(self):
        self.fetch.side_effect=ValueError(URL)
        with patch.object(d,"_trusted",return_value=True):
            self.assertEqual(d.execute(d.propose("open Chrome "+URL),lambda:False),d._FAILED)
        self.run.assert_not_called()


if __name__=="__main__":
    unittest.main()
