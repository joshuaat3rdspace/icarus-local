# Continue the same conversation on iPhone and Mac

Use the [setup guide](SETUP.md) to pair one phone. For an existing installation, [check compatibility and upgrade both parts](SETUP.md#8-upgrade-and-hand-back). The phone adapter needs a CLI with both `thread` and `handoff --dialog`. The original `v2.1.0` tag is incompatible.

## Pick the right session

| Where | What happens |
| --- | --- |
| Paired iMessage thread | Linq handles messages. The Mac must be awake, online and logged in. Ask a question, request a supported action or respond to a verified preview. |
| `icarus thread` or `icarus-text thread` | An authenticated local window shares ordinary dialogue with the active pairing. It sends no iMessages. A future phone reply may draw on what you type here. |
| `icarus quick` | Separate local chat without the phone conversation. Use it for questions that should stay out of the shared thread. |
| `icarus`, `icarus --web` or `icarus --computer` | Separate interactive project, browser or desktop session with its own permission prompts. |

Open `icarus thread` in a private, interactive Terminal. It requires local authentication and the current pairing. No history is displayed on startup. Use `/last` for the latest shareable exchange, `/last 3` for up to three, `/more` for this window's reply, `/help` or `/exit`. Pairing changes end the session. Keep private material out of Terminal scrollback and the shared dialogue.

The local window can check profile availability. Each [local profile read](PROFILE.md#read-an-entry-only-on-the-mac) requires `READ` and Mac authentication, even with [direct phone answers](PROFILE.md#optional-direct-answers-on-the-phone) enabled. Neither lookup adds the entry to shared conversation history. A phone answer still passes through Linq and can remain in Messages. The local window cannot send email, run phone actions or consume a phone approval. Use the original phone thread for that decision.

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

1. After a writing preference or draft, ask `Great. Whats going on with my computer right now? Looks like we are low on disk space`. The reply should give current free GB, total capacity and the free percentage. No profile lookup, code or model call is needed. The reply comes from the Mac even if the model is busy.
2. Compare the numbers with `icarus status` in Terminal. The adapter reads available bytes on the startup data volume using the filesystem fragment size. Values use decimal GB and TB. A reading below 10% free is marked low, and below 2% very low. These are display thresholds. Available space changes over time and can differ from estimates that include purgeable files.
3. Ask `What's taking up space?` or run `icarus status --sizes`. This estimates allocated space for a short list of local model, build, simulator, cache, runtime and archive folders. A timed-out or unavailable folder is omitted. Results are partial and can count shared blocks. They cannot establish the cause of a full drive or predict what a cleanup would recover. For a wider view, check [Storage in macOS settings](https://support.apple.com/en-us/102624).
4. Ask `And now?` to measure again. Then change subjects. A fresh question should leave the storage discussion behind. An unrelated chat turn also ends the chain of follow-ups that can use a verified profile entry.

The paired phone receives aggregate measurements and fixed category names through Linq. File names, paths and contents stay out of the response. These checks cannot select an arbitrary path, delete data or stop applications. The general overview includes the one-minute load average, which is not a CPU percentage.

## What the bridge retains

* The pairing stores up to 24 encrypted dialogue turns for up to a day. Each turn keeps at most 1,000 characters of the question and 1,500 of the answer. Long replies and earlier exchanges may be incomplete.
* The model gets up to six recent eligible exchanges. It can also receive up to four short excerpts from older owner messages selected for goals, corrections or overlap with the question. This is bounded recall. Restate an important constraint when accuracy matters.
* The bridge keeps up to eight topic records for 30 minutes to interpret short follow-ups. Topic labels and outcome summaries can guide a reply. Tool reports and approval IDs stay out of chat prompts. With direct profile answers enabled, a related phone follow-up can use the most recently selected entry from the reviewed profile. The lookup itself stays out of saved chat turns. Generated replies may reflect that entry. Anything you type back into ordinary chat can become context.
* Saved phone preferences are separate. Text `memories` to inspect them. Text `clear chat` **only if you want to delete the shared conversation, topic context and remaining reply pages**. It leaves preferences, reports and open approvals in place. Use `pending` and a matching `DENY ID` to cancel a request. Clearing chat cannot erase messages already delivered through Linq.
* A safe multiline paste can be flattened for conversation. It cannot trigger a tool or approve an action. Send commands on their own line. Malformed control phrases may be rejected without a reply. Never include secrets, sign-in codes or payment instructions.

The local model may stay loaded for about 90 seconds after a request to speed up follow-ups. It can yield to a foreground session. If standby is unavailable, the bridge can still load the model on demand. A busy model, a cold start, a sleeping Mac or a disconnected listener can delay a reply. Check `icarus-text status` and `icarus-text check` before retrying any action.
