"""Paired synthetic follow-ups with no disk probes, accounts, network or model."""
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assistant
import conversation
import mac_checks
import mac_status
import reading_context
import test_boundaries as fixtures
import thread_chat
from verify_followthrough import QUESTIONS, COMPARE


DISK, DEEP, CONTINUE = (entry[1] for entry in QUESTIONS)
READINGS = {
    "disk": "Your Mac has 31.7 GB free out of 1 TB (3.2% free).",
    "audit": ("Your Mac has 31.6 GB free. 4 local Time Machine snapshots on Data. 3 marked purgeable. "
              "Codex 12.3 GB. Partial estimate for 44 other linked worktrees is 16.8 GB. "
              "7 of 42 HEAD logs are 30+ days old. I can compare other large folders next."),
    "sizes": ("Your Mac has 30.1 GB free. Downloads 98.4 GB, Local models 7.1 GB. "
              "Nothing was deleted. I can check snapshots and worktrees next."),
    "snapshots": "2 local Time Machine snapshots on Data. 1 marked purgeable.",
    "worktrees": "Your Mac has 31.6 GB free. Codex 12.3 GB.",
    "downloads": ("I found 300 top-level files in Downloads. Estimated size is 63.2 GB. "
                  "4 files use 1 GB or more (22.8 GB total). "
                  "2 of those were last modified at least 30 days ago (9.8 GB)."),
    "overview": "One-minute system load is 6.1 on 10 logical CPUs.",
    "performance": "One-minute system load is 4.9 on 10 logical CPUs. 32 GiB physical RAM.",
}


class Followthrough(unittest.TestCase):
    def setUp(self):
        self.phone=fixtures.ApprovalBoundaries()
        self.addCleanup(self.phone.doCleanups)
        self.phone.setUp()
        self.store=self.phone.store
        self.model=self.phone.model
        self.model.return_value="Review Downloads first."
        self.report=self.enterContext(patch.object(mac_status,"report",side_effect=READINGS.__getitem__))

    def ask(self,text):
        self.phone.send(text)
        return self.phone.reply()

    def terminal(self,text):
        return thread_chat._ask(self.store,text,lambda:True)[0]

    def results(self):
        return " ".join(json.loads(self.model.call_args.args[0])["activity"])

    def test_investigation_through_both_surfaces_then_topic_change(self):
        self.assertIn("31.7",self.ask(DISK))
        self.assertIn("4 local",self.ask(DEEP))
        follow=self.ask(CONTINUE)
        self.assertIn("review Downloads first",follow)
        self.assertNotIn("next",follow)
        self.assertEqual([c.args[0] for c in self.report.call_args_list],["disk","audit","sizes"])
        self.model.assert_not_called()
        self.assertFalse(self.store.rows("turn"))
        self.assertEqual(self.terminal(COMPARE),self.model.return_value)
        for fact in ("98.4","16.8","30.1","snapshots 4","partial","30d+ 7","dated HEAD logs 42"):
            self.assertIn(fact,self.results())
        for fact in ("31.6","31.7"):
            self.assertNotIn(fact,self.results())
        self.ask("What does that mean?")
        self.assertIn("98.4",self.results())
        self.ask("What's a good recipe for dinner?")
        self.assertNotIn("Earlier Mac reading",self.results())
        self.phone.now+=70
        self.ask("Go for it")
        self.assertEqual(self.report.call_count,3)
        self.assertIsNone(reading_context.active(self.store))
        self.assertFalse(self.store.rows("confirm"))

    def test_terminal_to_phone_and_no_repeated_scans(self):
        self.terminal("What's taking up space?")
        result=self.ask("Sure, go ahead.")
        self.assertIn("4 local",result)
        self.assertIn("review Downloads first",result)
        self.assertIn("300 top-level",self.ask("Go for it"))
        self.assertEqual(self.report.call_count,3)
        self.ask("What do those numbers mean?")
        for fact in ("63.2","22.8","9.8","98.4","16.8"):
            self.assertIn(fact,self.results())
        self.ask("Go for it")
        self.assertEqual(self.report.call_count,3)

    def test_receipt_anchors_and_expiry(self):
        self.ask(DEEP)
        row=reading_context.active(self.store)
        self.assertEqual(row["kind"],"audit")
        mid=self.store.rows("topic")[0][1]["mid"]
        with self.phone.box.db as db:
            db.execute("UPDATE jobs SET state='failed' WHERE mid=?",(mid,))
        self.assertIsNone(reading_context.active(self.store))
        self.assertIsNone(reading_context.next_check(self.store,CONTINUE))
        self.terminal(DEEP)
        self.phone.now+=901
        self.assertFalse(self.store.rows("reading"))
        self.assertIsNone(reading_context.reference(self.store,"What do those numbers mean?"))
        self.assertIsNone(reading_context.next_check(self.store,CONTINUE))

    def test_no_automatic_approval(self):
        key=self.phone.draft()
        self.ask(DEEP)
        for text in ("go ahead",CONTINUE):
            answer=self.ask(text)
            self.assertNotIn(key,answer)
            self.assertIn(key,dict(self.store.rows("confirm")))
        self.report.assert_called_once_with("audit")
        self.phone.submit.assert_not_called()
        self.model.assert_not_called()

    def test_only_numeric_known_facts_are_carried(self):
        reading_context.save(self.store,"synthetic","audit",READINGS["audit"]+" private/path Canary")
        self.assertNotIn("Canary",str(self.store.rows("reading")))
        self.ask(DEEP)
        self.ask("Clear chat")
        self.assertFalse(self.store.rows("reading"))
        self.assertFalse(self.store.rows("topic"))

    def test_fresh_observations_take_precedence_over_denial(self):
        self.ask(DEEP)
        self.model.return_value="I don't have a tool or access in this chat."
        reply=self.ask("How many were older than 30 days?")
        self.assertNotIn("access",reply)
        self.assertIn("30d+ 7",reply)
        self.assertNotIn("discover",self.model.call_args.kwargs)

    def test_legacy_recovery_is_only_from_delivered_owner_questions(self):
        for text,denial in ((DEEP,"I do not have the storage details from that earlier reply."),
                            (CONTINUE,"I don't have a tool or access in this chat.")):
            self.ask("How are you?")
            key,turn=self.store.rows("turn")[0]
            self.store.put("turn",dict(turn,user=text,assistant=denial),replace=key)
        self.assertFalse(conversation.history(self.store))
        self.assertEqual(reading_context.next_check(self.store,CONTINUE),"audit")
        self.assertIn("4 local",self.ask(CONTINUE))
        self.report.assert_called_once_with("audit")

    def test_never_replay_model_words_or_pasted_text(self):
        self.ask("How are you?")
        key,turn=self.store.rows("turn")[0]
        self.store.put("turn",dict(turn,assistant="I don't have a tool or access. "+DEEP),replace=key)
        self.assertIsNone(reading_context.next_check(self.store,CONTINUE))
        self.store.put("turn",dict(turn,user=DEEP,assistant="I don't have a tool or access."),replace=key)
        with self.phone.box.db as db:
            db.execute("UPDATE jobs SET kind='chat' WHERE mid=?",(turn["mid"],))
        self.assertIsNone(reading_context.next_check(self.store,CONTINUE))
        self.report.assert_not_called()

    def test_interpretation_uses_evidence_not_another_scan(self):
        self.terminal(DEEP)
        for question in ("What do those numbers mean?", "Can you compare those two?", "What does that mean?",
                         "What should we do next?", "Is that bad?", "How many are older than 30 days?"):
            with self.subTest(question=question):
                self.terminal(question)
                self.assertIn("16.8",self.results())
        self.report.assert_called_once_with("audit")

    def test_fresh_requests_do_not_consume_stale_values(self):
        self.terminal(DEEP)
        for q in ("How much room is left on the laptop?", "What is the space station?",
                  "How much RAM does this Mac have?", "Is my laptop charging?"):
            self.assertIsNone(reading_context.reference(self.store,q),q)

    def test_interrupted_review_drops_context(self):
        self.ask(DEEP)
        def interrupt(*args,**kwargs):
            self.store.put("topic",dict(name="mail",phase="preview",mid=None))
            return "Prioritize the 16.8 GB."
        self.model.side_effect=interrupt
        self.assertNotIn("16.8",self.terminal(COMPARE))
        self.assertFalse(self.store.rows("turn"))

    def test_new_reading_comparison_in_both_directions(self):
        self.ask(DISK)
        self.report.side_effect=None
        self.report.return_value="Your Mac has 34.0 GB free."
        self.assertIn("free space is up 2.3 GB",self.terminal("Has that improved since we checked?"))
        self.report.return_value="Your Mac has 31.5 GB free."
        self.assertIn("free space is down 2.5 GB",self.ask("What changed since then?"))
        self.assertIn("free space is unchanged",self.terminal("Is it better now?"))
        self.model.assert_not_called()

    def test_app_troubleshooting_is_conversation(self):
        for text in ("Chrome keeps freezing. How can I fix it?", "Calendar is out of sync. Why?",
                     "Mail isn’t loading. What can I try?"):
            self.assertTrue(thread_chat._question(text))
            self.assertEqual(self.ask(text),self.model.return_value)
            self.assertFalse(self.store.rows("confirm"))
            self.assertFalse(self.store.rows("review"))
        self.report.assert_not_called()
        self.assertEqual(assistant._request("calendar tomorrow"),("calendar","tomorrow"))
        self.assertEqual(assistant._request("mail unread")[0],"mail")

    def test_no_action_explanation_and_mixed_symptoms(self):
        self.terminal("Investigate why my Mac is slow. Is it RAM or low disk space?")
        self.report.assert_called_once_with("performance")
        self.ask("Don’t change anything. What do those numbers mean?")
        self.assertIn("RAM GiB 32",self.results())
        self.report.assert_called_once()
        self.assertFalse(self.store.rows("confirm"))

    def test_memory_load_deep_dive(self):
        self.terminal("How is my Mac doing?")
        self.assertIn("32 GiB",self.ask("Let's dig deeper"))
        self.assertEqual([c.args[0] for c in self.report.call_args_list],["overview","performance"])

    def test_indirect_mentions_and_profile_change(self):
        for q in ("Please prune my old worktrees", "Clean up those Time Machine snapshots",
                  "Draft a note about old worktrees", "Imagine a Mac with old worktrees",
                  "Check Time Machine on our cloud server", "What are worktrees?",
                  "Don't check my worktrees", "How does Time Machine work?",
                  "Translate “check my worktrees”", "Check the battery on my friend's laptop"):
            self.assertIsNone(mac_checks.explicit(q,"storage"),q)
            self.assertFalse(mac_checks.candidates(q,"storage"),q)
        for q,kind in ((DEEP,"audit"), ("Check worktrees and snapshots","audit"),
                       ("Check my work trees","worktrees"), ("Check my Time Machine snapshots","snapshots"),
                       ("Investigate why my Mac is slow","performance")):
            self.assertEqual(mac_checks.explicit(q),kind,q)
        self.ask(DEEP)
        for q in ("What does it say about my writing style?", "What should we do this weekend?",
                  "What does that calendar invite mean?", "What does that mean for my battery?"):
            self.assertIsNone(reading_context.reference(self.store,q),q)


class StorageReview(unittest.TestCase):
    def test_missing_sizes_preserve_verified_counts(self):
        import storage_audit
        import linked_usage
        pools={name:dict(state="timeout",folders=None,bytes=None) for name,_ in storage_audit._POOLS}
        with patch.object(storage_audit,"facts",return_value=dict(snapshots=dict(count=None,purgeable=None),worktrees=pools)), \
             patch.object(linked_usage,"facts",return_value=dict(count=44,older=2,dated=41,partial=True,bytes=None)), \
             patch.object(mac_status,"_disk_bytes",side_effect=OSError("Canary")):
            reply=mac_status.report("audit")
        self.assertIn("44 other linked worktrees",reply)
        self.assertIn("2 of 41 HEAD logs",reply)
        self.assertNotIn("Canary",reply)
        self.assertNotIn("0.0 GB",reply)
        self.assertLessEqual(len(reply),500)
