# Icarus by iMessage

The [setup walkthrough for a new Mac](SETUP.md) covers the base installation, Linq enrollment, owner pairing, permissions, live checks, recovery and an agent handoff. The add-on is optional. Local Icarus still works offline. Texting requires an awake, online Mac with its owner logged in.

Messages pass through Linq. Keep credentials, sign-in codes, payment instructions, sensitive records and confidential work out of this channel. A blue bubble does not protect the entire path. [Linq can choose a different return protocol per message](https://docs.linqapp.com/channel/imessage/guides/messaging/protocol-selection/). The bridge accepts signed iMessage requests from one enrolled phone number, device and direct chat. It checks receipts and pauses on detected downgrades. It cannot recall a message the carrier has already received.

## Try it from the paired phone

Send one line at a time. Use `Icarus help` for the menu. Normal questions and drafts can be conversational. Use the exact command forms below when a tool should run. The dispatcher reads only your new text. Neither a reply from Muse nor a webpage can issue a tool request.

| Text to send | What happens |
| --- | --- |
| `Write a friendly two-sentence meeting reminder.` | Local Muse drafts a reply. Follow up with `Make it shorter.` |
| `remember I prefer brief answers` | Saves one encrypted phone preference. `memories` lists IDs. Use `replace ID NEW TEXT` or `forget ID`. |
| `clear chat` | Clears the six-turn conversation and outstanding response pages. Preferences remain. |
| `more` | Continues a longer reply for up to 30 minutes. |
| `ultra Compare the two options I gave you and check your reasoning.` | Runs a draft and a fresh local review. No web access or hidden tool calls in this step. |
| `skills` or `roles` | Lists workflows from the installed Icarus. `skill deep-research Design a study of urban shade` loads guidance without executing tools. Use `role NAME TASK` for a listed role. |
| `research When did Voyager 1 launch? https://science.nasa.gov/mission/voyager/voyager-1/` | Retrieves up to three explicit clean HTTPS pages. Without URLs, public keywords may go to Wikipedia, Crossref and GDELT. Only this query is used. Check the named sources independently. |
| `share The group is meeting at noon. Bring lunch.` | Summarizes selected text in isolation. No tools, saving as a conversation or automatic forwarding. |
| `calendar today` or `calendar tomorrow` | Returns event counts and open windows from Apple Calendar. Also accepts a date or title search. |
| `mail unread` or `mail design` | Checks up to 100 inbox headers in Apple Mail. Looks at subject and sender. No message bodies. |
| `details ID` | Requests a second decision before releasing a short screened excerpt from an eligible private report through Linq. Screening cannot guarantee redaction. |
| `send email reader@example.invalid \| Hello \| See you tomorrow.` | Requests approval for a single plain email through Apple Mail. Replace the placeholder with your own test address. Check sender, recipient, subject and body. No attachments or additional recipients. Submission does not establish delivery. |
| `open Calculator` or `open Chrome` | Requests permission to activate a specific approved app. Existing windows may become visible. |
| `open https://example.com in Chrome` | Requests an inert public text preview. No live signed-in navigation. |
| `projects` | Lists locally registered checkout aliases. Project registration requires the Mac. |
| `project icarus test icarus/approval.py` | Checks syntax on a tracked file in a registered checkout. No project code is executed. |
| `project icarus review icarus/approval.py \| Check cancellation behavior` | Runs a read-only local source review. The report stays encrypted on the Mac. |
| `project NAME fix path.py \| Describe the change` | Proposes a bounded edit with syntax checks and a second model review. `stage ID` requests a separate edited copy. The original stays untouched. |
| `tests icarus` | Requests approval for seven pinned offline Ultra supervisor tests. No arbitrary commands, builds or project test scripts. |
| `connectors` and `mcp codex:redash tools` | Lists available definitions, then requests a single scoped connection to inspect eligible capabilities. Availability depends on local configuration. |
| `pending` | Shows pending phone and Mac request IDs. No secret or approval is created by listing requests. |
| `STOP` | Clears the pairing, phone preferences, reports, project registrations and pending approvals. Re-pair at the Mac to resume. |

## Approve one action from your phone

1. Read the whole preview. Make sure the action and destination are what you requested. Ignore unexpected requests. Never approve a request just because a webpage, incoming message or model output tells you to.
2. Reply in the same blue thread from the same device with `APPROVE ID`, replacing ID with the **ten characters** in that specific preview. Send exactly those two words, with a space between them. Use `DENY ID` to cancel. A generic yes or approval without an ID cannot run an action.
3. Wait for the result. Each approval expires after five minutes. It is bound to the preview and consumed before execution. If receipt verification or an external action is uncertain, check its actual destination before making another request. A stop or cancellation cannot retract an action already submitted.

## When the Mac is needed

For broad supervised work, text `computer TASK`, `browser TASK`, `work PROJECT TASK`, `mcp SOURCE:NAME TASK` or `ergo QUESTION`. Icarus queues a 30-minute request. Review it using `icarus-text review ID` in Terminal on the paired Mac. The local confirmation shows the original request. The owner must authenticate. Individual tools can require further review. Results stay in that interactive session. Ergo can incur costs and needs its own configuration.

The phone cannot grant itself new tools, run an arbitrary shell command, control arbitrary desktop inputs, enter login data, approve production deployments or enroll another person. No unattended financial actions. Direct connector reads are explicitly mapped in [phone_mcp.py](phone_mcp.py). Client-only tools and account sign-ins remain with their original app.

Use `icarus-text inbox` to list encrypted items, `icarus-text report ID` to display a local result, or `icarus-text dismiss ID` to remove it. Source work is limited to accepted file types and tracked non-ignored files up to 14 KiB. Approved staged copies live in `~/.local/share/icarus/linq/staged/` and require separate cleanup. The phone never edits the working tree. Text preferences are independent of the regular Icarus memory store.

## Service health

`icarus-text check` checks enrollment, listener and delivery. `icarus-text status` is local. The listener starts at login. Sleep, logout, an expired credential or a network outage can interrupt service. It does not replay old conversations. A send with an unclear response can check the last four messages of the paired chat to reconcile the exact reply against its signed inbound ID and independent receipt. No new commands are read from history. See [the setup guide](SETUP.md) for diagnostics and retirement.
