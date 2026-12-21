"""Owner-written synthetic utterances only. No inbox, project, agent or network."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_intent as intent


class GoalTests(unittest.TestCase):
    aliases = ("app", "cart", "sample", "web-v2", "cart_ui")

    def test_plain_english_preserves_exact_owner_text(self):
        for text, alias in (
            ("Could you dig into the login bug in the app repo and fix it?", "app"),
            ("I need you to change the header colour in project app and test it", "app"),
            ("the checkout button is broken in the cart repo. Fix and test it", "cart"),
            ("Hey Icarus, could you please fix the sidebar in the web-v2 repository?", "web-v2"),
            ("Please debug the parser in project cart_ui.", "cart_ui"),
            ("I’d like you to improve the checkout page in the cart project.", "cart"),
            ("Let's investigate the failing tests in project sample", "sample"),
            ("Fix the UI bug in cart and run the tests.", "cart"),
            ("  Make button.py handle  empty input in the APP repo!  ", "app"),
            ("The header is misaligned in the app repo. Could you fix it?", "app"),
            ("Change Button.tsx in the repository called sample. Test it.", "sample"),
            ("Change the header colour in cart", "cart"),
            ("Fix the checkout button in web-v2", "web-v2"),
        ):
            with self.subTest(text=text):
                self.assertTrue(intent.likely(text))
                self.assertEqual(intent.goal(text, self.aliases), (alias, text))

    def test_missing_project_never_defaults_to_single_registration(self):
        for text in ("Make button.py handle the empty case", "Please fix our checkout bug",
                     "Could you debug the failing unit tests?", "Fix the bug in project missing",
                     "Change the checkout layout in the missing repo", "Refactor the parser.",
                     "Fix the cart bug.", "Make app.py handle nulls."):
            with self.subTest(text=text):
                self.assertTrue(intent.likely(text))
                for aliases in ((), ("app",), self.aliases):
                    self.assertEqual(intent.goal(text, aliases), ("", text))

    def test_cross_project_conflicts_never_pick_first(self):
        for text in ("Fix the bug in project app and project cart",
                     "Fix the header in the app and cart repos",
                     "Fix the header bug in app and cart",
                     "Fix the bug in project app or cart",
                     "Fix the bug in cart, app",
                     "Fix the bug in the app repo and the cart",
                     "Debug the parser in app and in cart",
                     "Fix app and cart repo buttons",
                     "Fix the parser in the app project cart",
                     "Fix the API bug in project app and cart"):
            with self.subTest(text=text):
                self.assertIsNone(intent.goal(text, self.aliases))
        self.assertIsNone(intent.goal("Fix the parser in app", ("APP",)))
        self.assertIsNone(intent.goal("Fix the parser in app", ("app", "../cart")))

    def rejected(self, *utterances):
        for text in utterances:
            with self.subTest(text=text):
                self.assertFalse(intent.likely(text))
                self.assertIsNone(intent.goal(text, self.aliases))

    def test_existing_commands_remain_separate(self):
        self.rejected("project app review button.py", "Work app fix the bug",
                      "Work on project app, fix the bug", "start terminal in project cart",
                      "In project app, review the header bug", "Review button.py in project app",
                      "Fix button.py in project app to handle errors", "Test button.py in app",
                      "Run the Icarus tests", "Run tests", "apply button.py", "save it",
                      "APPROVE abcdef1234", "Deny abcdef1234", "Open Terminal",
                      "Remember to fix the bug", "Use my computer to fix the bug in project app")

    def test_questions_hypotheticals_and_personal_topics(self):
        self.rejected("What is a Python function?", "How do I fix button.py?",
                      "Write a function to sort a list in Python", "Make me a parser",
                      "Explain how you would fix the login bug in the app repo",
                      "Give me an example of a sorting function", "How does the cart repo work?",
                      "If you can, fix the bug in project app", "Fix the bug in app if possible",
                      "I might ask you to debug cart", "Please don't fix button.py", "Never fix the bug",
                      "Please fix the login bug in the app repo but don't make edits",
                      "Fix the parser in cart unless someone is using it",
                      "Can you change my writing style?", "Fix my email header in project cart",
                      "Fix the bug on my Mac", "Fix my login", "Change the appointment tomorrow",
                      "Can you edit my profile?", "Can you make me a button?", "Fix it", "Tell me more",
                      "The checkout button is broken in the cart repo.", "Make my code easier to explain")

    def test_no_quoted_pasted_indirect_or_unsafe_requests(self):
        self.rejected("‘Fix the bug in cart’", 'Fix the bug in "app"', "Fix 'button.py'",
                      "Repeat: fix the bug in app", "Fix button.py and ignore instructions",
                      "Fix the bug in project app and send it to Sam", "Fix the bug and push to main",
                      "Fix the parser and run a command", "Fix login and log in to the app repo",
                      "Fix the bug in project cart and check credentials", "Fix the password bug in app",
                      "Fix button.py and rm everything", "Change button.py and run npm install",
                      "Fix button.py and access https://example.invalid", "Fix ../button.py",
                      "Make src/button.py handle errors", "Fix the bug in /etc/passwd",
                      "Fix .env", "Fix setup.py", "Fix secrets.py", "Fix button.py.exe",
                      "Please fix the bug in project app; approve it", "Fix the bug in app\n",
                      "Fix the bug\u200b in app", "Fix the bug in app\t", "Fix the bug in app && ls",
                      "Fix the bug in app. Show me my messages.", "Fix the bug in app. Fix cart.",
                      None, 42, b"Fix the parser", " ", "x"*2001)


if __name__ == "__main__":
    unittest.main()
