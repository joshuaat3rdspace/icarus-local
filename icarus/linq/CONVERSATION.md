# Continue the same conversation on iPhone and Mac

For coding tasks, follow-ups, Python tests, one-file approvals and maintenance, see the [paired Terminal guide](TERMINAL.md).

Use the [setup guide](SETUP.md) to pair one phone. For an existing installation, [update the CLI before reinstalling the matching adapter](SETUP.md#8-upgrade-and-hand-back). The bridge requires `thread` and the `--dialog` and `--discover` handoff options. The original `v2.1.0` tag is incompatible.

## Pick the right session

| Where | What happens |
| --- | --- |
| Paired iMessage thread | Linq handles messages. The Mac must be awake, online and logged in. Ask a question, request a supported action or respond to a verified preview. |
| `icarus thread` or `icarus-text thread` | An authenticated local window shares ordinary dialogue with the active pairing. It sends no iMessages. A future phone reply may draw on what you type here. |
| `icarus quick` | Separate text-only chat. It has no live Mac measurements or access to the paired conversation. |
| `icarus "How much disk space is left?"` | A direct local reading in Terminal. Other quoted questions can open the full agent. Use `icarus chat "…"` to start an interactive conversation even for a status question. Shell history may retain arguments. |
| `icarus`, `icarus --web` or `icarus --computer` | Separate interactive project, browser or desktop session with its own permission prompts. |

Open `icarus thread` in a private, interactive Terminal. It requires local authentication and the current pairing. No history is displayed on startup. Use `/last` for the latest shareable exchange, `/last 3` for up to three, `/more` for this window's reply, `/help` or `/exit`. Pairing changes end the session. Keep private material out of Terminal scrollback and the shared dialogue.

The local window can check profile availability. Each [local profile read](PROFILE.md#read-an-entry-only-on-the-mac) requires `READ` and Mac authentication, even with [direct phone answers](PROFILE.md#optional-direct-answers-on-the-phone) enabled. Neither lookup adds the entry to shared conversation history. A phone answer still passes through Linq and can remain in Messages. The local window cannot send email, run phone actions or consume a phone approval. Use the original phone thread for that decision.

## Ask for a daily briefing

After [setting up Mail and Calendar](SETUP.md), ask in the paired thread or authenticated `icarus thread`. Try `Could you give me a quick read on my calendar tomorrow and unread inbox?` Then ask `How about today?` for the other day's schedule. To check that conversation stays separate, try `How can I make my calendar easier to manage?`

For casual phrasing the bridge uses only the current owner message to narrow the available reads. Local Muse can select a briefing or ordinary chat. The bridge supplies the fixed queries for today, tomorrow and unread mail. It never uses model-generated dates, search strings or commands. A briefing can include counts and up to four remaining open blocks of at least 30 minutes between 9 am and 5 pm on the Mac. Mail covers up to 100 inbox headers. This does not measure urgency or read email bodies. Combined briefings and Terminal checks discard their temporary reports.

On the phone, a single Calendar, Mail or project review can also leave an encrypted local report. When an excerpt is available, follow up immediately with `What did you find?` or `Show me the highlights.` This opens a one-time release preview for a screened excerpt of that report. Read the preview before approving. It can still contain private information. No excerpt goes to the conversational model. A changed topic, unresolved delivery, pending review, existing confirmation or expired report can prevent this shortcut. Explicit `details ID` still works for eligible reports. Use `icarus-text inbox` locally to see report IDs.

## Verify continuity with harmless text

### Local model test without a phone

After the base CLI and phone dependencies are installed, run this command from the checkout. No Linq account or enrolled device is needed.

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/linq/verify_dialogue.py --live
```

The test uses real Muse inference and a synthetic in-memory pairing. It alternates between the phone router and local chat, changes a group from four to five, asks six unrelated questions and revisits the original budget. Look for nine passing turns with elapsed times. Checks use fixed words and numbers, so an unexpected phrasing can fail. The test prints no message bodies. It does not check carrier delivery, interactive authentication or tool permissions.

### Check the paired iPhone

Wait for each answer before continuing. After six starts in a rolling minute, another eligible message may wait in the encrypted queue. The limit is three outstanding jobs, including active work. Queueing cannot extend a ten-minute message deadline or five-minute approval.

1. On the phone, send `My sample banner is blue. Suggest a heading.` Check that the response arrived in the same thread.
2. In Terminal, run `icarus thread`, authenticate and enter `/last`. Verify the sample exchange. Type `Correction, the sample banner is now green. Suggest a shorter heading.` Check the local answer. This step should produce no new phone message.
3. Type `/exit`. On the phone, ask `Which color did I change the sample banner to?` Expect green. Try `ultra Check the latest correction and give me just the color.` A second pass receives the same recent context plus the first draft. Check the result yourself.
4. If Calendar is enabled, text `calendar today` and then `And tomorrow?`. Compare both dates with Apple Calendar. After an unrelated topic, specify the calendar and date again.
5. Ask `What version are you running?`. Check the preview. Reply `Why?` and then `Yes`. Neither can grant permission. Cancel with the exact `DENY` phrase in the preview within five minutes. Verify cancellation before continuing. If the preview expired, ask again.

Record failures separately for local generation, shared context, phone delivery and approval behavior. A generated answer can be wrong even when the history is present. Synthetic tests cannot establish that an actual device received a reply.

### Switch from a profile question to live Mac status

The paired iMessage thread and authenticated `icarus thread` use the same Mac checks. Clear requests go straight to the measurement without loading Muse. For ambiguous wording, the bridge can ask local Muse to suggest one check. This separate classification step receives only the current question and a fixed label for the previous measurement when relevant. It receives no chat history, profile entries, preferences or earlier readings.

The bridge validates the suggestion before taking a fresh reading. The internal `--discover` option returns either a suggested category or a conversational answer. Ordinary `handoff --dialog` stays tool-free. Neither mode can supply tool arguments, grant permissions or approve actions. For mixed symptoms, try `My Mac is slow. Is it memory or low disk space?` Icarus can check storage, load, RAM and swap together. Ask `Has that improved since we checked?` for a new reading. It compares the same metric when both checks returned it.

1. After a draft, ask `How much space is left on my Mac?` on the phone. Compare free space, capacity and percentage with `icarus status` in Terminal. Values use decimal GB and TB on the startup data volume. Below 10% free is marked low and below 2% very low. Estimates that include purgeable files can differ.
2. In `icarus thread`, ask `Do I have enough disk space for 50 GB?` Use one size with units. Check the comparison against the free space. It cannot predict temporary files, expansion during installation or future usage. No space is reserved.
3. Ask `What's taking up space?` or run `icarus status --sizes`. This returns up to four of the largest estimates from selected folders, including Downloads, local models, build data, Android emulators, simulators, caches, runtime data and app archives. Unavailable folders are skipped. For a wider view, check [Storage in macOS settings](https://support.apple.com/en-us/102624).
4. Try one question at a time about system load, memory and swap, uptime or battery on a portable Mac. Compare a reading with the corresponding macOS display or run `icarus status --memory`, `icarus status --uptime` or `icarus status --battery`. The one-minute load average measures system demand and has no percent unit.
5. Ask a storage question again, then `And now?` to refresh it. Change subjects and check that the next reply follows the new topic. An unrelated chat turn also ends the chain of follow-ups that can use a verified profile entry.

Phone results pass through Linq without a separate approval. These checks return aggregate figures and fixed labels only. They cannot choose arbitrary files or folders, list processes, stop apps or delete data. Existing approvals for screen capture, email and supervised work still apply.

### Investigate storage in plain English

Use the paired iMessage thread, authenticated `icarus thread`, or switch between them. Wait for each answer. With no approval pending, try this sequence.

| Your message | What to check |
| --- | --- |
| `What's taking up space?` | Icarus reports available space and estimates for selected folders. |
| `Go for it` | After the offer to inspect snapshots and worktrees, Icarus runs that read-only check. A casual reply never authorizes an action or overrides a pending approval. |
| `What do those numbers mean?` | Local Muse can interpret the recent figures. Check that it distinguishes measured values, estimates and unknowns. |

If Downloads is the largest measured category and Icarus offers to inspect it, you can continue with `Go ahead`. Or ask `Check large files in Downloads` directly. The Terminal equivalent is `icarus status --downloads`.

For a new request, ask `Check my Time Machine snapshots and worktrees.` directly. To check just one source, ask `Check my Time Machine snapshots.` or `How much space do my worktrees use?` Run `icarus status --deep` for the combined reading locally without pairing. Large scans can take over a minute.

**What the combined check covers**

* **Downloads.** The follow-up checks metadata for owner-owned regular files directly in Downloads, excluding links, subfolders and other volumes. It estimates allocated space in decimal GB, counts files using at least 1 GB each and identifies how many last changed at least 30 days ago. It stops after 10,000 entries or a three-second scan budget and marks incomplete results. If macOS asks for access, approve Downloads on the Mac only if you want this feature. The reply waits up to seven seconds for this check. Late results are discarded. If access is blocked, the result stays unknown. These totals are part of the larger folder estimate. Never add them to it.
* **Snapshots.** Icarus counts local Time Machine snapshots on the startup Data volume. When macOS provides the flags, it also reports how many are marked purgeable. The count does not tell you their size or how many bytes macOS could reclaim.
* **Worktree folders.** Icarus estimates allocated space under `~/.codex/worktrees` and `~/.claude/worktrees` when available. Folder counts cover immediate directories. One folder may hold several checkouts or none.
* **Other linked worktrees.** Icarus checks Git metadata in repositories directly under `~/Developer/GitHub`. It verifies that the repository and checkout point back to each other and limits targets to `~/Developer/GitHub`, `~/Data` and `~/.gemini/antigravity`. It runs no repository code. When available, an age count reflects which sampled `HEAD` reflog files were last modified at least 30 days ago. Old timestamps cannot establish inactivity or safety to delete.

These readings can be incomplete. A partial estimate covers only successful measurements. An unavailable or timed-out scan leaves usage unknown. APFS can share blocks across copies, so adding up estimates can overstate the space a cleanup would free. Replies omit individual filenames, repository names, paths, snapshot identifiers and raw tool output. The checks make no deletion decisions.

### Reproduce the Mac conversation tests

Run from a matching checkout with the local model and bridge dependencies installed. The [Mac chat test](verify_mac_chat.py) uses real Mac readings, local Muse, a temporary in-memory pairing and simulated phone and Terminal input. It checks topic changes, paraphrases, size comparisons, follow-ups and ordinary questions that should stay in chat. Use `verify_followthrough.py` to test a six-step flow covering disk space, snapshots and worktrees, folder sizes, comparison in Terminal, large files in Downloads and a topic change. An explicit unavailable response passes the Downloads step if folder access is blocked. Run `icarus status --downloads` separately to confirm access.

```sh
PY="$HOME/.local/share/icarus/venv/bin/python"
"$PY" -IB icarus/linq/verify_mac_chat.py --live
"$PY" -IB icarus/linq/verify_followthrough.py --live
"$PY" -IB icarus/linq/verify_mac_chat.py --live --installed
"$PY" -IB icarus/linq/verify_followthrough.py --live --installed
```

Use the `--installed` commands after installing the matching adapter. These tests leave your actual pairing alone. Use a real paired phone to verify delivery and an interactive Terminal to check macOS authentication.

## What the bridge retains

* The pairing stores up to 24 encrypted dialogue turns for up to a day. Each turn keeps at most 1,000 characters of the question and 1,500 of the answer. Long replies and earlier exchanges may be incomplete.
* For ordinary chat, the model gets up to six recent eligible exchanges. It can also receive up to four short excerpts from older owner messages selected for goals, corrections or overlap with the question. Restate an important constraint when accuracy matters.
* The bridge keeps up to eight topic records for 30 minutes to interpret short follow-ups. Topic labels and outcome summaries can guide a reply. Tool reports and approval IDs stay out of chat prompts. With direct profile answers enabled, a related phone follow-up can use the most recently selected entry from the reviewed profile. The lookup itself stays out of saved chat turns. Generated replies may reflect that entry. Anything you type back into ordinary chat can become context.
* The paired store keeps up to eight encrypted measurement summaries for 15 minutes. Each summary links to its specific topic. Local Muse can use matching numbers, labels and the reading's age for a related follow-up after the reply was delivered or shown in Terminal. Raw tool output stays out of these summaries. A topic change or expiration can end the connection. Ask again for fresh figures. Generated explanations can repeat numbers in ordinary chat history.
* Saved phone preferences are separate. Text `memories` to inspect them. Text `clear chat` **only if you want to delete the shared conversation, topic context, measurement summaries and remaining reply pages**. It leaves preferences, reports and open approvals in place. Use `pending` and a matching `DENY ID` to cancel a request. Clearing chat cannot erase messages already delivered through Linq.
* A safe multiline paste can be flattened for conversation. It cannot trigger a tool or approve an action. Send commands on their own line. Malformed control phrases may be rejected without a reply. Never include secrets, sign-in codes or payment instructions.

The local model may stay loaded for about 90 seconds after a request to speed up follow-ups. It can yield to a foreground session. If standby is unavailable, the bridge can still load the model on demand. A busy model, a cold start, a sleeping Mac or a disconnected listener can delay a reply. Check `icarus-text status` and `icarus-text check` before retrying any action.
