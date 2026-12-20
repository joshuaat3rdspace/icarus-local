"""Offline service checks. No real Keychain, launch agent or provider."""
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import service

SUB=dict(subscribed_events=["message.received"],is_active=True,
         target_url="https://webhook.linqapp.com/relay/dev-fixture=%2B?format=signed")
GOOD=dict(line_status="ACTIVE",line_type="iMessage",phone_number="synthetic")
CFG=dict(line="synthetic",token="example",org="owner")


class ServiceChecks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("Offline only")))
        self.enterContext(patch.object(service.vault,"open_sealed",side_effect=AssertionError("No login")))
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(service,'ROOT',root))
        self.p=Mock()
        self.p.check_contacts.return_value=True

    def test_refuse_stale_or_extra_subscriptions(self):
        self.p._request.return_value=dict(subscriptions=[SUB])
        service.verify_listener(self.p)
        variants=[dict(SUB,is_active=False),dict(SUB,subscribed_events=["message.received","message.sent"]),
                  dict(SUB,target_url="https://relay.invalid/relay/line?format=signed"),
                  dict(SUB,target_url="https://webhook.linqapp.com/relay/line?format=plain")]
        for group in [None,[],[None],[SUB,SUB]]+[[item] for item in variants]:
            self.p._request.return_value=dict(subscriptions=group)
            self.assertRaises(service.provider.Error,service.verify_listener,self.p)

    def test_preflight_requires_identity_and_service(self):
        self.p._request.return_value=dict(phone_numbers=[GOOD])
        service.preflight(self.p,CFG)
        for line in [{},dict(GOOD,line_type="SMS"),dict(GOOD,line_status="FLAGGED"),dict(GOOD,phone_number="other")]:
            self.p._request.return_value=dict(phone_numbers=[line])
            self.assertRaises(service.provider.Error,service.preflight,self.p,CFG)
        self.p._request.return_value=dict(phone_numbers=[GOOD])
        self.p.check_contacts.return_value=False
        self.assertRaises(service.provider.Error,service.preflight,self.p,CFG)

    def test_skip_events_when_detached(self):
        self.p._request.side_effect=[dict(phone_numbers=[GOOD]),dict(subscriptions=[]),
                                     dict(subscriptions=[SUB]),dict(subscriptions=[SUB])]
        frames=[dict(received="before"),dict(notice="ready"),dict(received="safe"),
                dict(notice="offline"),dict(received="during"),dict(notice="ready"),
                dict(received="after"),dict(notice="resubscribe")]
        box=Mock(lock=threading.Lock(),db=nullcontext())
        with patch.object(service.transport,"listener",return_value=nullcontext(object())), \
             patch.object(service.transport,"events",return_value=iter(frames)):
            online=threading.Event()
            self.assertTrue(service.session(box,self.p,CFG,threading.Event(),online))
            self.assertFalse(online.is_set())
            self.assertEqual([c.args[0] for c in box.accept.call_args_list],["safe","after"])
            self.assertFalse(service.connected())

    def test_staleness_and_status(self):
        with patch.object(service.time,"time",return_value=100):
            service.record(relay="ready")
            self.assertTrue(service.connected())
        with patch.object(service.time,"time",return_value=140):
            self.assertFalse(service.connected())

    def test_stop_during_queue_processing(self):
        online=threading.Event()
        online.set()
        stop=threading.Event()
        box=Mock()
        def work(_,gate):
            self.assertFalse(gate.is_set())
            online.clear()
            self.assertTrue(gate.is_set())
            stop.set()
            return True
        box.process.side_effect=work
        service.run_jobs(box,self.p,stop,online)
        box.process.assert_called_once()


if __name__=="__main__":
    unittest.main()
