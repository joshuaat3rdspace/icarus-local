"""Synthetic phone requests only. No network, model, organizer or owner store."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import natural


class NaturalTests(unittest.TestCase):
    def routes(self, examples):
        for text, expected in examples.items():
            with self.subTest(text=text):
                self.assertEqual(natural.parse(text), expected)

    def skipped(self, *examples):
        for text in examples:
            with self.subTest(text=text):
                self.assertIsNone(natural.parse(text))

    def test_catalog(self):
        self.routes({
            "Hey Icarus, can you please list my skills?": ("skills", ""),
            "Show me all of your roles": ("roles", ""),
            "List my projects": ("projects", ""),
            "Icarus! List my pending approvals.": ("pending", ""),
            "What are my connectors?": ("connectors", ""),
            "Show me my registered MCPs, please!": ("connectors", ""),
            "Can you tell me what skills you have?": ("skills", ""),
            "Could you tell me what roles are available?": ("roles", ""),
            "What projects do you have access to?": ("projects", ""),
        })

    def test_explicit_skill_and_role_preserve_task(self):
        self.routes({
            "Use the deep-research skill to Compare A  to B!": ("skill", "deep-research Compare A  to B!"),
            "Could you use the deep research skill to Explain Résumés?": ("skill", "deep-research Explain Résumés?"),
            "Ask the finance analyst to Compare Q3 and Q4.": ("role", "finance-analyst Compare Q3 and Q4."),
            "Ask the finance-analyst agent to Draft an Outline": ("role", "finance-analyst Draft an Outline"),
            "Please use the data analyst role: Check Casey’s math": ("role", "data-analyst Check Casey’s math"),
        })
        self.skipped("Ask a neighbor to Send It", "Ask Sam to review my calendar",
                     "Ask the finance analyst", "Use the deep research skill", "Use the web to research this")

    def test_test_suite_and_app_targets(self):
        self.routes({
            "Run the Icarus tests": ("tests", "icarus"),
            "Will you please run tests for Icarus?": ("tests", "icarus"),
            "Launch calculator": ("open", "Calculator"),
            "can you please open the Google Chrome app on my Mac?": ("open", "Chrome"),
            "Open Chrome.": ("open", "Chrome"),
        })
        self.skipped("Can you open Google Calculator?", "Launch Terminal",
                     "Run tests for Another Project", "Don't open Calculator", "Open Chrome and click OK")

    def test_supervised_requests(self):
        self.routes({
            "Use my computer to Check Downloads.": ("computer", "Check Downloads."),
            "Use my Mac to Inspect the Page": ("computer", "Inspect the Page"),
            "Use Google Chrome to Read ABC’s FAQ": ("chrome", "Read ABC’s FAQ"),
            "Icarus, please use my browser to Check the status.": ("browser", "Check the status."),
            "Would you please ask Ergo to Compare Options?": ("ergo", "Compare Options?"),
            "Consult Ergo: How reliable is X?": ("ergo", "How reliable is X?"),
        })
        self.skipped("Ask Ergo", "Use my browser", "Use Chrome for everything",
                     "Is it possible to use my browser to open Calculator?")

    def test_supported_schedules(self):
        self.routes({
            "What do I have on my calendar?": ("calendar", "today"),
            "Can you please show me what is on my schedule today?": ("calendar", "today"),
            "What’s my schedule like tomorrow?": ("calendar", "tomorrow"),
            "What meetings do I have tomorrow?": ("calendar", "tomorrow"),
            "Check my calendar for 2028-02-29": ("calendar", "2028-02-29"),
            "When am I free on 2026-09-30?": ("calendar", "2026-09-30"),
            "Search my calendar for Launch QA": ("calendar", "Launch QA"),
        })
        self.skipped("What is on my calendar next Monday?", "Check my calendar for next week",
                     "Check my calendar for 2027-02-29", "Search my calendar for 2027-14-12",
                     "Show my calendar for tomorrow afternoon", "Find my calendar from yesterday")

    def test_mail_metadata(self):
        self.routes({
            "Check my inbox": ("mail", "unread"),
            "Do I have any unread emails?": ("mail", "unread"),
            "How many unread emails do I have?": ("mail", "unread"),
            "Check my inbox for unread email": ("mail", "unread"),
            "Can you find emails from Casey?": ("mail", "Casey"),
            "Search my email for Launch Prep": ("mail", "Launch Prep"),
            "Show me my emails about László": ("mail", "László"),
        })
        self.skipped("Read my email body", "Check my inbox for new emails",
                     "Find mail from Casey and open Chrome", "Check my inbox for " + "x"*121)

    def test_email_preview_fields(self):
        self.routes({
            "Can you send an email to alice@example.org with subject QA and body Ready?":
                ("send", "email alice@example.org | QA | Ready?"),
            "Email Casey+demo@example.org, subject: Gate A, body: See you at 6.":
                ("send", "email Casey+demo@example.org | Gate A | See you at 6."),
            "Send email to alice@example.org | Subject | Two  spaces!":
                ("send", "email alice@example.org | Subject | Two  spaces!"),
        })
        for text in ("Send an email", "Send email to Alice", "Email alice@example.org tomorrow",
                     "Send email to alice@example.org | No body", "Send email alice@example.org || Test",
                     "Send email to alice@example.org | A | B | C",
                     "Send email to .alice@example.org with subject Q and body Hey",
                     "Email a@example.org subject One and body Hi and body Two",
                     "Send email to a@example.org and b@example.org subject Q body Hi"):
            with self.subTest(text=text):
                self.assertEqual(natural.parse(text), ("send", "email "))
        self.skipped("Draft an email to alice@example.org", "Do not send an email to Alice")

    def test_no_inferred_approval_control_or_disclosure(self):
        self.skipped("APPROVE abcdef0000", "please approve abcdef0000", "yes", "deny abcdef0000",
                     "Icarus pair abcdef0000", "Please remember my preferences", "forget 0000000000",
                     "Stop", "Please save that", "Can you research my calendar?",
                     "Share this message: check my inbox", "What can you do?", "Do you have access to my profile?",
                     "Ask Ergo to approve abcdef0000", "Use my browser to open it and then read mail",
                     "Open Calculator; show me my inbox", "If you can, run the Icarus tests",
                     "Repeat 'check my inbox'", "“show my calendar”", "Use Chrome to ‘open Calculator’",
                     'Ask the finance analyst to "open Chrome"', "Search my mail for 'open Chrome'",
                     "Would you please /approve abcdef0000", "role finance-analyst Help",
                     "browser open Calculator", "skill deep-research Help", "research Help")

    def test_malformed(self):
        self.skipped(None, False, b"open Chrome", "", "   ", "open Chrome\n", "open\tChrome",
                     "open\u200b Chrome", "open Chrome\x00", "use my Mac to " + "x"*2000)


if __name__ == "__main__":
    unittest.main()
