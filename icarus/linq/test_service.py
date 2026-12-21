"""Offline service checks. No real Keychain, launch agent or provider."""
from contextlib import nullcontext,redirect_stdout
from io import StringIO
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

sys.path.insert(0,str(Path(__file__).resolve().parent))
import service
import relay_owner

SUB=dict(id="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",subscribed_events=["message.received"],is_active=True,
         target_url="https://webhook.linqapp.com/relay/dev-fixture=%2B?format=signed")
GOOD=dict(line_status="ACTIVE",line_type="iMessage",phone_number="synthetic")
CFG=dict(line="synthetic",token="example",org="owner",owner="local")
BINDING=hashlib.sha256((SUB["id"]+"\n"+SUB["target_url"]).encode()).hexdigest()


class ServiceChecks(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("Offline only")))
        self.enterContext(patch.object(service.vault,"open_sealed",side_effect=AssertionError("No login")))
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(service,'ROOT',root))
        self.p=Mock()
        self.p.check_contacts.return_value=True
        self.p.retire_relay.return_value=True
        self.pid=os.getpid()
        self.path=root/"relay-owner.json"

    def pin(self):
        relay_owner.remember(service.ROOT,CFG,self.pid,BINDING)

    def test_refuse_stale_or_extra_subscriptions(self):
        self.p._request.return_value=dict(subscriptions=[SUB])
        self.assertRaises(relay_owner.Conflict,service.verify_listener,self.p,CFG)
        self.pin()
        service.verify_listener(self.p,CFG)
        self.assertRaises(relay_owner.Conflict,service.verify_listener,self.p,CFG,self.pid+1)
        variants=[dict(SUB,is_active=False),dict(SUB,subscribed_events=["message.received","message.sent"]),
                  dict(SUB,target_url="https://relay.invalid/relay/line?format=signed"),
                  dict(SUB,target_url="https://webhook.linqapp.com/relay/line?format=plain")]
        for group in [None,[],[None],[SUB,SUB]]+[[item] for item in variants]:
            self.p._request.return_value=dict(subscriptions=group)
            self.assertRaises(relay_owner.Conflict,service.verify_listener,self.p,CFG)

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
        frames=[dict(received="before"),dict(binding=BINDING),dict(notice="ready"),dict(received="safe"),
                dict(notice="offline"),dict(received="during"),dict(binding=BINDING),dict(notice="ready"),
                dict(received="after"),dict(notice="resubscribe")]
        box=Mock(lock=threading.Lock(),db=nullcontext())
        with patch.object(service.transport,"listener",return_value=nullcontext(Mock(pid=self.pid))), \
             patch.object(service.transport,"events",return_value=iter(frames)):
            online=threading.Event()
            self.assertTrue(service.session(box,self.p,CFG,threading.Event(),online))
            self.assertFalse(online.is_set())
            self.assertEqual([c.args[0] for c in box.accept.call_args_list],["safe","after"])
            self.assertFalse(service.connected())

    def test_recovery_only_after_verified_child_exit(self):
        self.pin()
        saved=self.path.read_text()
        for value in (CFG["token"],SUB["id"],SUB["target_url"],BINDING):
            self.assertNotIn(value,saved)
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        rows=dict(subscriptions=[SUB])
        self.p._request.return_value=rows
        self.assertFalse(relay_owner.prepare(service.ROOT,CFG,self.p))
        self.p.retire_relay.assert_not_called()
        self.p._request.side_effect=[rows,rows,dict(subscriptions=[])]
        with patch.object(relay_owner,"_alive",return_value=False):
            self.assertTrue(relay_owner.prepare(service.ROOT,CFG,self.p))
        self.p.retire_relay.assert_called_once_with(SUB["id"])

    def test_never_retire_unknown_changed_extra_or_replaced_registration(self):
        rows=dict(subscriptions=[SUB])
        self.p._request.return_value=rows
        prepare=lambda cfg=CFG:relay_owner.prepare(service.ROOT,cfg,self.p)
        with patch.object(relay_owner,"_alive",return_value=False):
            self.assertRaises(relay_owner.Conflict,prepare)
            self.pin()
            for key in CFG:
                self.assertRaises(relay_owner.Conflict,prepare,dict(CFG,**{key:"other"}))
            for sub in (dict(SUB,id="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"),
                        dict(SUB,target_url=SUB["target_url"].replace("fixture","replacement")),
                        dict(SUB,phone_numbers=["unrecognized"]),dict(SUB,is_active=False),
                        dict(SUB,routing_id_header="other"),dict(SUB,subscribed_events=["message.sent"])):
                self.p._request.side_effect=[rows,dict(subscriptions=[sub])]
                self.assertRaises(relay_owner.Conflict,prepare)
            self.p._request.side_effect=[dict(subscriptions=[SUB,SUB])]
            self.assertRaises(relay_owner.Conflict,prepare)
            self.p._request.side_effect=None
            self.path.chmod(0o644)
            self.assertRaises(relay_owner.Conflict,prepare)
            self.path.write_text("{}")
            self.path.chmod(0o600)
            self.assertRaises(relay_owner.Conflict,prepare)
            other=self.path.rename(self.path.with_suffix(".other"))
            self.path.symlink_to(other)
            self.assertRaises(relay_owner.Conflict,prepare)
        self.p.retire_relay.assert_not_called()

    def test_uncertain_removal_checks_final_state_once(self):
        self.pin()
        rows=dict(subscriptions=[SUB])
        with patch.object(relay_owner,"_alive",return_value=False):
            for outcome in ([SUB],[]):
                self.p.retire_relay.reset_mock()
                self.p.retire_relay.side_effect=service.provider.Error("unknown")
                self.p._request.side_effect=[rows,rows,dict(subscriptions=outcome)]
                if outcome:
                    self.assertRaises(relay_owner.Conflict,relay_owner.prepare,service.ROOT,CFG,self.p)
                else:
                    self.assertTrue(relay_owner.prepare(service.ROOT,CFG,self.p))
                self.p.retire_relay.assert_called_once_with(SUB["id"])

    def test_offline_line_is_not_a_passing_check(self):
        service.record(relay="check_subscriptions")
        box=Mock()
        box.db.execute.return_value.fetchone.return_value=(0,)
        with redirect_stdout(StringIO()) as shown:
            self.assertEqual(service.report(box,self.p,True),1)
        self.assertIn("offline",shown.getvalue())
        self.p.receipt.assert_not_called()
        self.p._request.assert_not_called()

    def test_ready_without_fresh_binding_does_not_admit_events(self):
        self.pin()
        self.p._request.side_effect=[dict(phone_numbers=[GOOD]),dict(subscriptions=[])]
        box=Mock(lock=threading.Lock(),db=nullcontext())
        frames=[dict(notice="ready"),dict(received="before")]
        with patch.object(service.transport,"listener",return_value=nullcontext(Mock(pid=self.pid))), \
             patch.object(service.transport,"events",return_value=iter(frames)):
            self.assertRaises(relay_owner.Conflict,service.session,box,self.p,CFG,
                              threading.Event(),threading.Event())
        box.accept.assert_not_called()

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
