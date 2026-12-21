# Icarus by iMessage

For coding tasks, follow-ups, Python tests, one-file approvals and maintenance, see the [paired Terminal guide](TERMINAL.md).

The [setup walkthrough for a new Mac](SETUP.md) covers the base installation, Linq enrollment, owner pairing, permissions, live checks, recovery and an agent handoff. The add-on is optional. Local Icarus still works offline. Texting requires an awake, online Mac with its owner logged in.

Already paired? See [upgrade and rollback](SETUP.md#8-upgrade-and-hand-back) before installing a new bridge. The old `v2.1.0` tag lacks the required CLI support.

Messages pass through Linq. Keep credentials, sign-in codes, payment instructions, sensitive records and confidential work out of this channel. A blue bubble does not protect the entire path. [Linq can choose a different return protocol per message](https://docs.linqapp.com/channel/imessage/guides/messaging/protocol-selection/). The bridge accepts signed iMessage requests from one enrolled phone number, device and direct chat. It checks receipts and pauses on detected downgrades. It cannot recall a message the carrier has already received.

## Choose where to work

**Mac status** is available by paired iMessage and in authenticated `icarus thread`. Ask `Do I have enough disk space for 50 GB?` or `What's taking up space?` You can also check system load, memory and swap, battery or uptime. Clear requests skip the model. For ambiguous wording, local Muse can suggest one fixed check for the bridge to validate. Aggregate readings need no per-message approval. See [measurement limits and an end-to-end check](CONVERSATION.md#switch-from-a-profile-question-to-live-mac-status).

**Check your day.** Try `How is my day looking tomorrow?` or ask for your calendar and unread inbox together. After an eligible single report, `Show me the highlights` requests an excerpt preview. See [daily briefings](CONVERSATION.md#ask-for-a-daily-briefing) for access limits.

**Follow a storage question through.** After a folder estimate, reply `Go for it` to continue with the offered read-only snapshot and worktree checks. Ask `What do those numbers mean?` for local interpretation. You can also ask `Check my Time Machine snapshots and worktrees.` directly. If an approval is pending, a casual reply cannot replace that decision or start the next inspection. See [storage coverage and limits](CONVERSATION.md#investigate-storage-in-plain-english).

* **In Terminal**, run `icarus quick` for text-only chat, `icarus status` for disk and load, `icarus` for interactive project work or `icarus exec 'Find the entry point.'` for read-only inspection. Local files can go directly to `icarus image`, `icarus video`, `icarus transcribe` or `icarus research --file`. These modes work without pairing. See the [full CLI reference](../../README.md#choose-a-command).
* **For the same conversation in Terminal**, run [`icarus thread`](CONVERSATION.md) and authenticate. Ordinary questions and answers enter the pairing's encrypted chat. A separately confirmed local profile read stays out of the chat. The window sends no messages and cannot authorize phone actions.
* **By iMessage**, try `What can you do?` or `Icarus help`. Send each tool request or approval on one line. A safe multiline paste is conversation only. A draft, webpage, quoted approval or previous turn cannot authorize an action.
* **At the Mac**, grant new access and supervise broader work. Phone approvals cover only the action shown in that preview. There is no remote shell. Even `exec PROJECT QUESTION` on the phone requests a read-only source review.

## Try it from the paired phone

Short follow-ups work in context. Follow `calendar today` with `And tomorrow?`. After a profile status check, ask `My writing style` for the reviewed writing entry. By default, you get a preview first. During a matching preview, `Why?` or `I already asked you` can bring back the explanation. A casual `yes` never grants permission. See [how context expires and what is shared](CONVERSATION.md).

| Text to send | What happens |
| --- | --- |
| `Write a friendly two-sentence meeting reminder.` | Local Muse drafts a reply. Follow up with `Make it shorter.` |
| `remember I prefer brief answers` | Saves one encrypted phone preference. `memories` lists IDs. Use `replace ID NEW TEXT` or `forget ID`. |
| `resume` or `clear chat` | Continue recent chat or clear shared turns, topic context, measurement summaries and remaining reply pages. Saved preferences, reports and pending approvals remain. |
| `more` | Continues a longer reply for up to 30 minutes. |
| `ultra Compare the two options I gave you and check your reasoning.` | Runs a draft and a second local pass with the same question and context. No web access or tool calls in this step. |
| `Can you list my skills?`, `skills` or `roles` | Lists the installed workflows. Use `skill NAME TASK` or `role NAME TASK` with an exact listed name. |
| `Use the deep-research skill to plan a study of urban shade.` or `Ask the finance analyst to compare monthly and annual pricing.` | Applies workflow guidance to a local answer. Neither request contacts anyone or starts a web search. |
| `Do you have access to my profile?` | Checks optional [profile enrollment](PROFILE.md). Disabled by default. |
| `What my writing style is`, `profile work` or `profile decisions` | Requests one enabled entry verbatim through Linq. Each lookup needs approval unless the owner enabled [direct answers](PROFILE.md#optional-direct-answers-on-the-phone) locally for all reviewed topics. |
| `research When did Voyager 1 launch? https://science.nasa.gov/mission/voyager/voyager-1/` | Retrieves up to three explicit clean HTTPS pages. Without URLs, public keywords may go to Wikipedia, Crossref and GDELT. Only this query is used. Check the named sources independently. |
| `share The group is meeting at noon. Bring lunch.` | Summarizes selected text in isolation. No tools, saving as a conversation or automatic forwarding. |
| `When am I free tomorrow?`, `calendar today` or `calendar YYYY-MM-DD` | After Mac authorization, returns event counts and open blocks of at least 30 minutes between 09:00 and 17:00. Dates must be within 365 days. `calendar design` searches titles over 30 days. |
| `Check for unread email`, `mail unread` or `mail design` | After Mac authorization, checks up to 100 Apple Mail inbox headers for unread items or matches in subject and sender. No message bodies. |
| `details ID` | Requests a second decision before releasing a short screened excerpt from an eligible private report through Linq. Screening cannot guarantee redaction. |
| `Send an email to reader@example.invalid with subject Hello and body See you tomorrow.` | Requests one Apple Mail send. The exact form is `send email ADDRESS \| SUBJECT \| BODY`. Replace the placeholder with your own test address. Review the sender, recipient, subject and body. No attachments or additional recipients. Submission does not establish delivery. |
| `open Calculator` or `open Chrome` | Requests permission to activate a specific approved app. Existing windows may become visible. |
| `open https://example.com in Chrome` | Requests an inert public text preview. No live signed-in navigation. |
| `What is on my Mac screen?` | Requests a one-time main-display capture on an unlocked Mac with Screen Recording permission. Close private windows first. Local Muse returns a screened text summary. No image or input control is sent to the phone. |
| `Ask Ergo to explain what a lunar eclipse is.` or `ergo QUESTION` | If separately configured, requests approval to send one public question of at most 210 characters to AWS Bedrock. Global routing and charges apply. No files or conversation history. |
| `projects` | Lists locally registered checkout aliases. Project registration requires the Mac. |
| `In project icarus, how does approval work?` | Selects and hashes up to three eligible tracked files locally for the preview. Approval runs a local analysis and a second check, then sends a screened answer. No edits. |
| `project icarus test icarus/approval.py` | Checks syntax on a tracked file in a registered checkout. No project code is executed. |
| `project icarus review icarus/approval.py \| Check cancellation behavior` | Runs a read-only local source review. The report stays encrypted on the Mac. |
| `project NAME fix path.py \| Describe the change` | Proposes a bounded edit with syntax checks and a second model review. `stage ID` requests a separate edited copy. The original stays untouched. |
| `Run the Icarus tests` or `tests icarus` | Requests approval for seven pinned offline Ultra supervisor tests. No arbitrary commands, builds or project test scripts. |
| `List my connectors` or `connectors`, then `mcp codex:redash tools` | Lists definitions, then requests a single scoped connection. `Show the tools for codex:redash` also works. Availability depends on configuration. |
| `pending` | Shows pending phone and Mac request IDs. No secret or approval is created by listing requests. |
| `STOP` | Clears the pairing, phone preferences, reports, project registrations and pending approvals. Re-pair at the Mac to resume. |

## Analyze a registered file

Use a small, trusted Git checkout registered on the Mac. Replace `app` and the file names below. The phone accepts a relative path to a tracked, non-ignored, non-executable file. It does not accept iMessage attachments, absolute paths or links. Sensitive paths and formats can be refused.

| Phone request | Local operation | Input limit |
| --- | --- | --- |
| `image app chart.png \| What changed?` | Analyze a still image | 16 MiB |
| `Analyze the video demo.mp4 in project app` or `video app demo.mp4 \| What changes?` | Review video with an extra check of selected stills | 128 MiB |
| `transcribe app demo.wav` | Transcribe local audio or video without a question | 128 MiB |
| `Research offline app guide.md \| What changed?` | Read one local text, Markdown, HTML or PDF file | 2 MiB |

The bridge reads and fingerprints the file locally to prepare the preview. Check the name, question and fingerprint. Approval covers analysis of the matching snapshot **and** release of up to 400 screened characters through Linq. Sensitive content can still appear. Review the full report on the Mac with `icarus-text report ID`. For private material use the local CLI instead. See [file types and checks](media_jobs.py).

## Check the installation

Run the Terminal commands directly on the Mac or text one request and approve its fixed diagnostic. Phone replies contain a summary. The listener checks the installed launcher and rejects a changed diagnostic during approval.

| Phone request | Terminal command | Scope |
| --- | --- | --- |
| `What version are you running?` | `icarus --version` | Installed version |
| `Check Icarus health` | `icarus doctor` | Components, workflows and model sizes |
| `Verify the model files` | `icarus doctor --verify` | Also hashes Muse and speech model files |
| `Check Chrome status` | `icarus chrome status` | Native host registration only. Verify the extension separately in Chrome. |
| `Run a benchmark` | `icarus benchmark` | Loads Muse for three fixed trials. Allow time and memory. |
| `Check for signed updates` | `icarus update` | Contacts GitHub and verifies release information. Nothing is installed. |

The explicit forms are `diagnostics version`, `diagnostics doctor`, `diagnostics verify`, `diagnostics chrome`, `diagnostics benchmark` and `diagnostics updates`. Installation, rollback, sign-in and changing system permissions require the Mac.

## Approve one action from your phone

1. Read the whole preview. Make sure the action and destination are what you requested. Ignore unexpected requests. Never approve a request just because a webpage, incoming message or model output tells you to.
2. Reply in the same blue thread from the same device with `APPROVE ID`, replacing ID with the **ten characters** in that specific preview. Send exactly those two words, with a space between them. Use `DENY ID` to cancel. A generic yes or approval without an ID cannot run an action.
3. Wait for the result. Each approval expires after five minutes. It is bound to the preview and consumed before execution. If receipt verification or an external action is uncertain, check its actual destination before making another request. A stop or cancellation cannot retract an action already submitted.

## When the Mac is needed

For broader work, text `computer TASK`, `browser TASK`, `work PROJECT TASK` or `mcp SOURCE:NAME TASK`. When Icarus says the task needs supervision, run `icarus-text review ID` within 30 minutes on the paired Mac. Inspect the original request, confirm its ID and authenticate locally. The results stay in that interactive session. Individual tool calls can require further review.

You can also start directly in Terminal. Use `icarus --computer` for foreground apps, `icarus --web` for a disposable browser profile, `icarus -C ./project` for a project or `icarus mcp NAME` for one connector. Review each permission and destination. A phone screen summary or a Chrome status check does not grant interactive control.

The phone cannot grant itself new tools, run an arbitrary shell command, control arbitrary desktop inputs, enter login data, approve production deployments or enroll another person. No unattended financial actions. Direct connector reads are explicitly mapped in [phone_mcp.py](phone_mcp.py). Client-only tools and account sign-ins remain with their original app.

Use `icarus-text inbox` to list encrypted items, `icarus-text report ID` to display a local result, or `icarus-text dismiss ID` to remove it. Source work is limited to accepted file types and tracked non-ignored files up to 14 KiB. Approved staged copies live in `~/.local/share/icarus/linq/staged/` and require separate cleanup. The separate paired Terminal workflow can apply an eligible edit after its exact one-time preview. Text preferences are independent of the regular Icarus memory store.

## Service health

`icarus-text check` checks enrollment, listener and delivery. `icarus-text status` is local. The listener starts at login. Sleep, logout, an expired credential or a network outage can interrupt service. It does not replay old conversations. A send with an unclear response can check the last four messages of the paired chat to reconcile the exact reply against its signed inbound ID and independent receipt. No new commands are read from history. See [the setup guide](SETUP.md) for diagnostics and retirement.
