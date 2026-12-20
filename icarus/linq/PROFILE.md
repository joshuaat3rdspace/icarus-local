# Optional phone profile

Icarus can return one short, reviewed preference to the owner of a paired iMessage thread. This feature starts **off**. Follow the [messaging setup](SETUP.md) first and confirm that the paired phone can receive a reply.

The owner chooses the exact words that may leave the Mac. By default, you confirm each lookup before Icarus sends one entry verbatim through Linq. You can opt in to [direct answers](#optional-direct-answers-on-the-phone). A lookup itself uses no model, project, general memory store, address book or live document. The computer needs an internet connection for iMessage delivery. Treat both the message thread and the relay as places where a copy of the answer can remain.

## Prepare a small, separate profile

Use a trusted local Mac account. Keep existing private workspaces and notebooks separate. Write only preferences you are comfortable seeing in a phone notification. Do not copy a whole personal profile, identifying information, customer details, medical or financial information, credentials, links or instructions to act. Screening can miss sensitive information.

The only source is `~/.config/icarus/phone-profile.json`. The following example creates a new file and refuses to overwrite an existing one. Run it in Terminal on the Mac. If you already have a file, review it locally instead.

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB - <<'PY'
import json, os
from pathlib import Path
os.umask(0o077)
folder = Path.home() / ".config/icarus"
if folder.resolve() != folder:
    raise SystemExit("Use a real configuration directory without symlinks.")
folder.mkdir(parents=True, exist_ok=True)
if folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o022:
    raise SystemExit("Check configuration directory ownership and permissions.")
with (folder / "phone-profile.json").open("x", encoding="utf-8") as out:
    json.dump({
        "writing": "Lead with the conclusion. Keep sentences short.",
        "work": "Start with a small example and test it.",
        "decisions": "Describe the tradeoffs and recommend one option."
    }, out, indent=2)
PY
```

Edit this example locally before enabling it. You may omit any of the three fields. Keep at least one. Each key must appear once, with a single plain string of up to 300 characters, starting with a letter. Use English letters, spaces, commas, periods, question marks, exclamation points, apostrophes, parentheses and hyphens. Digits and other punctuation are excluded. The safety filter can also reject sensitive words and commands. The file must be no larger than 4096 bytes, owned by you, mode `0600`, and free of hard links and symlinks. If an editor changes permissions, inspect the path and file before correcting them.

## Enable and test

1. Run `icarus-text profile-enable` in an interactive Terminal with the pairing active. Read every displayed entry in private. Press Return to cancel, or type `ENABLE` and complete Mac authentication. No entry is sent at this step.
2. Text `Do you have access to my profile?` in the paired thread. This checks the pairing, enrollment and file metadata without reading the entries. Check that the answer lists only the topics you enabled.
3. Follow up with `My writing style`, or ask a complete question such as `What does my profile say about how I work?`. You can also send `profile decisions`. Choose one enabled topic. The preview names it without exposing the entry.
4. Verify the topic, destination and disclosure. Send the exact `DENY` phrase shown to cancel or the exact `APPROVE` phrase to release it. A new request needs a new approval. An expired, repeated or unrelated confirmation cannot grant access.
5. Verify that only the selected entry arrived. Try denying another request and check that no entry follows.

If you ask about access and a specific topic together, try `You should have access now. What does my profile say about my writing style?`. Expect the writing preview. An unclear request such as `What's in my profile?` should prompt for a topic. A reminder like `I already asked you` cannot approve disclosure. After changing topics, use a complete question. The lookup itself stays out of [shared conversation history](CONVERSATION.md). Generated replies to follow-ups and text you type can enter that history.

The public commands use “profile” and “my profile.” A custom workspace name does not grant access. To bring over a private workflow, manually rewrite a few non-sensitive preferences into the three supported entries. A message cannot choose a file, point to a folder or add a field.

## Optional direct answers on the phone

This setting covers **every enabled, reviewed topic** among writing, work and decisions. Someone controlling the paired phone could request each entry without another preview. Leave individual confirmations on if any entry should require a fresh decision.

1. After `icarus-text profile-enable`, run `icarus-text profile-direct` in a private Terminal on the Mac. Review the disclosure, type `DIRECT` and authenticate locally. A text cannot change this setting.
2. Text `Do you have access to my profile?` from the paired device in the original one-to-one iMessage thread. Check that the reply lists the topics available for direct answers. Each lookup still requires an explicit request for one topic.
3. With writing enabled, text `What my writing style is`. Expect just the reviewed writing entry through Linq without an approval prompt.
4. To restore individual approvals, run `icarus-text profile-confirm` on the Mac and authenticate. Repeat the same question and verify a preview appears. Deny it to finish the test without sending the entry again.

To test a follow-up, after step 3 ask `Give me two examples of how I’d say that a project is delayed until Tuesday.` Then try `Make the second one warmer. Keep it short.`, `Actually use the first one. Just add a quick thanks.` and `Why do you think that sounds like me?` Check the date, selected draft and reasoning against your writing preference. Switch to `How much space is left on my Mac?` and check for a fresh reading. After a topic change, ask for the writing entry again to use it in another follow-up.

In direct mode, local Muse can use the last selected entry for a related follow-up on the phone, such as an example or revision. This is limited to the recent topic window, up to six topic records within 30 minutes. The adapter checks the current enrollment again before using that entry. It does not save the lookup as a chat turn. Generated drafts and explanations can reflect the entry and become part of the shared conversation. They can also be wrong. Re-pairing or running `icarus-text profile-enable` again requires a fresh direct opt-in. Other actions retain their approval requirements.

## Read an entry only on the Mac

In a private Terminal, run `icarus thread` and authenticate. Ask `Do you have access to my profile?`, then `What does my profile say about my writing style?` if writing is enabled. Check the requested topic. Press Return to decline, or type `READ` and complete the separate Mac authentication for this one lookup, even if direct phone answers are on. The entry appears in Terminal. It is excluded from shared dialogue and is not messaged to the phone. Terminal scrollback may still show it. Closing a window does not erase recordings or screenshots.

## Update, disable or move to a new Mac

Run `icarus-text profile-disable` locally to revoke the profile and invalidate its outstanding previews. This leaves the source file and existing delivered messages intact. It cannot retract a reply already in transit. Edit the file and run `icarus-text profile-enable` again to approve a new version. Editing, replacing or re-enabling the file invalidates earlier previews. A new pairing requires a new local enrollment.

The source is **plaintext on the Mac**. Protect the Mac account and backups. A separate encrypted record under `~/.local/share/icarus/linq/profile.pin` binds the reviewed file to this pairing. There is no profile content in the pin. Keep both files out of Git and support logs. On a new Mac, pair the phone first, recreate only the vetted preferences, then repeat the local review. Do not transfer the pin or reuse an old approval.

If enrollment fails, confirm the active pairing, file format, ownership, permissions and Terminal authentication. Avoid weakening permission checks. If the source changes, verify its contents again before enabling it. As with other local tools, this assumes the account, software and OS are trusted.

## Offline developer check

From the public repository root, run the following in the installed environment.

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus/linq -p test_brain.py
```

These tests use temporary files, an in-memory queue and synthetic enrollment. Live device delivery and Mac authentication require the separate checks above.
