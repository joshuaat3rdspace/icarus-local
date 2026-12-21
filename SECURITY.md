# Security

## Optional iMessage adapter

The [relay recovery procedure](icarus/linq/SETUP.md#verify-recovery-after-sleep-or-a-network-outage) binds the signed destination and subscription ID to a private record for this account and listener process. The record contains a keyed fingerprint and the child process ID. An unknown, additional or changed subscription blocks automatic recovery. Keep the phone adapter's private state out of backups shared with others and out of source control.

Read the [enrollment and recovery guide](icarus/linq/SETUP.md) before connecting a phone. The Mac receives provider-signed events and checks a single sender, device and thread. A separate approval covers one specific protected action for five minutes and is consumed before use. A compromised phone, Mac or provider remains a risk. Linq handles content and can select another delivery protocol. Never send credentials or confidential data through this channel.

The paired phone can receive [aggregate Mac measurements](icarus/linq/CONVERSATION.md#switch-from-a-profile-question-to-live-mac-status) through Linq without a preview. For an ambiguous question, a separate local classifier sees only that question and a fixed label for the last relevant measurement, if any. It can suggest one check. The bridge validates the choice and runs a built-in check. The classifier cannot supply arguments, choose paths, inspect processes, approve requests or change permissions. A mistaken classification can still return a measurement you did not intend to request.

Only the paired owner should be able to use the Mac account. Software running under that account could access the Keychain through the same interpreter. Review local tools and protect account access. For a lost phone, run `icarus-text pause` on the Mac immediately, revoke the dedicated Linq credential and check other active sessions. Redact all request IDs, message bodies, pairing details, relay URLs, addresses and tokens from reports.

Treat [shared conversation](icarus/linq/CONVERSATION.md) as information that can reach the phone. An ordinary question or answer in `icarus thread` can influence future iMessages. Use `icarus quick` for a separate conversation. Keep sensitive data out of scrollback. A local profile read needs a separate confirmation and local authentication. Its answer is excluded from shared history.

The [phone profile](icarus/linq/PROFILE.md#optional-direct-answers-on-the-phone) starts disabled. Enrollment requires approval for each lookup by default. After local authentication, `icarus-text profile-direct` lets anyone controlling the paired device request each enabled entry through Linq without another preview. Only enable it if all reviewed entries are safe to disclose. A direct lookup uses no model or project files. Local Muse can use the selected entry for a related phone follow-up. Generated replies can reflect that information and enter shared chat history. Delivered messages can remain with Linq and on devices. Authenticate locally with `icarus-text profile-confirm` to restore individual approvals. Re-pairing or re-enrollment requires a fresh opt-in.

The listener checks [Linq sender-device metadata](https://docs.linqapp.com/channel/imessage/guides/messaging/sender-devices/) against the paired device. History, model answers, pasted paragraphs and short conversational replies cannot authorize an action. The bridge verifies the original preview delivery and consumes a matching one-time decision separately. See [OWASP guidance on agent memory and authorization](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html). A compromised device can still make requests or confirm previews.

## Report privately

Use **Security → Report a vulnerability** on this repository. Include the affected revision, macOS version, observed behavior and a minimal reproduction using invented data. Keep access tokens, transcripts, private documents, account screenshots and configuration dumps out of issues. The current main branch is the supported development version.

## Local inference and data

- Use a trusted Mac, account and workspace. The local worker listens on a random loopback port. Other local software can reach it. Never forward it. Ending the owning session can interrupt borrowers.
- The model worker and default local project client restrict direct outbound IP connections to loopback. Filesystem access, local services, other processes and approved tools still matter. The restriction covers those processes only. External services, browser activity, updates and package downloads can go online.
- Treat files, websites, screenshots, tool descriptions and returned text as untrusted data. Check destinations, inputs, costs and consequences in the approval interface. Decline unexpected requests. Follow [OWASP’s AI agent guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) when granting access.
- The project client can save conversations and tool output. Handoff hosts may send data to their own providers. Review each attachment yourself. Use `ICARUS_NO_MEMORY=1 icarus quick` for a fresh local conversation with no project tools or preference recall. Terminal scrollback and system backups may still retain information.
- [Approved preferences](MEMORY.md) are plaintext JSON on disk. Recalled preferences enter the local OpenCode configuration and may be visible to child processes. They cannot confer authority. Save only preferences you can repeat safely. If you suspect [memory poisoning](https://genai.owasp.org/agentic-applications-2026/asi06-memory-context-poisoning/), review both scopes, remove suspect notes and start a new session with memory disabled. Deleting notes leaves prior histories and backups intact.
- Automated repair runs trusted checks that may import model-edited code. Use a disposable worktree. Checks receive a read-only project, temporary writable directory and loopback-only direct IP access. Review the diff and test behavior independently.
- Process only authorized media. The decoder runs with network access denied. Temporary video and audio can remain after a crash. Protect transcripts like the source. Organizational privacy and regulatory obligations still apply.

## Supervised connections

**Web, desktop and MCP sessions keep conversation context in memory.** Use `/exit` to close one. Clearing context leaves existing browser state, app edits and service-side activity intact. Icarus asks for individual actions. Read-only observations such as browser snapshots, web screenshots, listing tabs and Mac app or window status can occur without another prompt. Neither the model nor a prior user approval establishes that a later action is safe.

| Surface | Access and limits |
| --- | --- |
| `--web` | Disposable Chrome profile for public HTTPS sites. The loopback [proxy](icarus/web_proxy.py) restricts requests routed through it to accepted DNS names on port 443, checks all returned addresses and connects to a checked IP. It does not decrypt traffic, inspect tunnel contents or control other processes. Sites and subresources can communicate externally. See [Playwright MCP security](https://github.com/microsoft/playwright-mcp#security). |
| `--computer` | macOS Accessibility and screen controls can affect real signed-in apps. Focus, windows and fields can change during review. Confirm the actual app, account, control and proposed input every time. Limit captures to the smallest useful region and close sensitive windows. Handle sign-in challenges directly. Never approve input into a password manager, security prompt or confirmation dialog. |
| Chrome side panel | Invoking the toolbar action grants [temporary access](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) to the selected tab. Page text, control labels and an optional visible screenshot go to the local [native host](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging). Filters can miss secrets, particularly in screenshots. Skip sensitive pages. Recheck the origin and target before approval. A single click can submit data or make a lasting change. |
| `icarus mcp NAME` | The approved connector starts with its configured access. A local server is executable software. A remote service receives approved tool arguments and may retain them. Inspect configuration, code, dependencies and permissions before connecting. The displayed fingerprint helps detect changes to the launch plan. It does not authenticate the publisher or cover every dependency, environment value or remote behavior. Review the [MCP security practices](https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices). |
| `--ergo` | A separate, network-enabled client profile restricts tools to project reads, skills and the confirmed consultation. Use a least-privilege Bedrock profile. Inspect the exact question and named profile. Approval may send data to another region and incur costs. Do not include private information. |

Never paste passwords, session tokens or security codes into Icarus. If a credential leaks, revoke or rotate it using the issuing service. If an action times out, check the actual destination before considering a retry.

## Releases and removal

Review the installer, dependency locks, model digests and source checkout before running code. Establish trust in the initial release and pinned signer independently. Signed updates authenticate release bytes relative to that key. They cannot establish that the code is harmless. The updater runs candidate tests before switching launchers. Keep the original checkout, release directories and handoff links private and protected against modification.

The [update and recovery guide](SETUP_FOR_AGENTS.md#updates-and-recovery) covers version checks and rollback. Restoring a launcher does not undo account actions or data changes. Remove the Chrome extension separately and unregister its native host before removing Icarus. Keep credentials, installation data, model caches, user histories and preferences out of public bundles.
