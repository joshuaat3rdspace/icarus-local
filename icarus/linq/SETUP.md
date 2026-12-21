# Set up Icarus by iMessage on a new Mac

For coding tasks, follow-ups, Python tests, one-file approvals and maintenance, see the [paired Terminal guide](TERMINAL.md).

This optional add-on connects one iPhone to one Icarus installation. The Mac runs Muse and initiates an outbound connection to Linq. The owner starts the conversation. No public web server, tunnel, hosted model, access to the Mac's Messages database or Full Disk Access is needed.

**Existing installation?** Start with [upgrade and rollback](#8-upgrade-and-hand-back). The original `v2.1.0` tag predates the bridge. Use the base CLI and adapter from the same reviewed checkout. Check for the actual commands even if the displayed version number is unchanged.

**Use this only for information you are comfortable sharing with a messaging provider.** Linq handles the messages. Its [delivery protocol](https://docs.linqapp.com/channel/imessage/guides/messaging/protocol-selection/) can change per message, including fallback to SMS. A blue bubble does not establish a private channel all the way to Muse. Never text passwords, authentication codes, regulated records, customer data or payment instructions. Consult the [provider's privacy policy](https://linqapp.com/policies/privacy-policy) and [plan limits](https://linqapp.com/pricing) before signup. A managed Mac may require organizational approval.

For local use only, stop after the [base setup](../../SETUP_FOR_AGENTS.md). Terminal runs `icarus quick`, project sessions, file analysis and offline diagnostics directly. The optional bridge exposes a smaller set of [phone requests](README.md). Local authentication is required to grant new access. No phone command gives arbitrary shell access.

## Handoff for a setup assistant

> Set up the optional iMessage add-on from a reviewed public Icarus checkout. Inspect existing launchers, storage, tools and services first. Preserve unrelated work, accounts and Keychain items. Explain the plan and the external data flow before changing the Mac. Complete the base installation and synthetic tests before enrollment. Leave the Terminal to the owner for signup, codes, phone pairing, local authentication, permissions and any real action approvals. Never request those values in chat or copy them into a log, screenshot, ticket, repository or shell command. Do not change a paid plan or an existing integration. Return after the private steps to check only sanitized status and test outcomes. Record the revision, tool versions, pass and skip counts, delivery evidence, optional permissions exercised, remaining gaps and recovery commands. Do not mark a remote capability working solely because its tests passed.

Run the shell blocks **one at a time** in a native Terminal as the Mac owner. Stop on the first error. The blocks assume the permanent clone is at `$HOME/Developer/icarus-local`. Substitute the actual absolute location where needed. Do not use `sudo`, shell tracing, session recording or an agent-controlled terminal for private prompts.

## 1. Prepare a clean base

1. Follow [Set up Icarus on a fresh Mac](../../SETUP_FOR_AGENTS.md) and the [base README](../../README.md). Use a reviewed revision that includes this directory. Keep the checkout named `icarus-local` for the fixed Ultra test suite. Inspect any existing copy before cloning or updating. Do not switch an existing installation to an older tag that lacks the add-on.
2. Use native Apple silicon and macOS 26.2 or later. Plan for at least 32 GB of unified memory and roughly 35 to 40 GB of free space for the base installation. Install the Apple developer command line tools, Homebrew, uv, FFmpeg and Node as described in the base guide. The pinned Linq CLI requires **Node 22 or later and npm 10 or later**, even when the base CLI runs on an older Node. Confirm Swift, code signing and the sandbox are available.
3. Complete the base install, including model verification. The add-on uses the existing Python environment. Keep the computer powered and finish other model sessions before checking inference.

```sh
cd "$HOME/Developer/icarus-local"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
git status --short --branch
git rev-parse HEAD
git ls-files -- icarus/linq
uname -m
sw_vers -productVersion
xcode-select -p
xcrun --find swiftc
test -x /usr/bin/codesign && test -x /usr/bin/sandbox-exec
/opt/homebrew/bin/node --version
/opt/homebrew/bin/npm --version
"$HOME/.local/share/icarus/venv/bin/python" -IB --version
icarus --version
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/linq/install.py --check-cli
icarus doctor --verify
icarus skills
printf '%s\n' 'What is 2 plus 3? Reply with one digit.' | icarus handoff
```

Require a successful `--check-cli`, a verified model and an actual answer of `5`. The listener's launcher at `~/.local/bin/icarus` must support `thread` and the `--dialog` and `--discover` handoff options. The installer repeats its compatibility check before writing the adapter. Local handoffs work without a Linq account. Use the base guide's `bash icarus/verify.sh --live` for a fuller local test. Do not disconnect a remote support session to check offline operation.

Before continuing, check for existing state without opening any credential file.

```sh
for item in "$HOME/.local/bin/icarus-text" "$HOME/.local/share/icarus/linq" \
  "$HOME/Library/LaunchAgents/local.icarus.linq.plist"; do
  if [ -e "$item" ] || [ -L "$item" ]; then printf 'Already present %s\n' "$item"; fi
done
```

If an installation exists, use the maintenance section before doing anything else. Never create a second listener for the same account.

## 2. Stage the locked client and run synthetic tests

Review [bootstrap.py](bootstrap.py), the checked-in [npm manifest](client/package.json) and [lockfile](client/package-lock.json), [relay.mjs](relay.mjs), [enroll.py](enroll.py) and [install.py](install.py). Bootstrap prepares dependencies without creating an account, sending an email or starting a listener.

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/linq/bootstrap.py
"$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus -p 'test_phone_*.py' -v
"$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus/linq -v
```

The listener is pinned to [Linq CLI 2.8.1](https://github.com/linq-team/linq-cli/tree/v2.8.1) and checks the listener file digest. Use the supplied lockfile and keep npm lifecycle scripts disabled. Never fix a mismatch by disabling the digest check, replacing the lock with the latest version or using a global CLI. Record skipped tests separately. Investigate a skipped signed-listener test after bootstrap.

For an optional local Keychain round trip and an isolated Swift organizer probe, review the tests first and obtain consent to create the temporary test item and app. The tests use a separate random Keychain identity and synthetic data.

```sh
ICARUS_LINQ_TEST_VAULT=1 ICARUS_ORGANIZER_TEST_NATIVE=1 \
  "$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus/linq -v
```

Review results for dialogue validation, standby, shared Terminal chat, follow-ups, approval boundaries, diagnostics, profile enrollment and media handling. These tests do not verify a real account, delivery to a phone, Mail submission, access to a calendar or approval by the owner.

## 3. Enroll privately

**Owner only.** Use a separate personal Linq account with one shared iMessage line. The only allowed contact is the owner's mobile number. There must be no existing webhook subscriptions. Avoid reusing a business account, an existing assistant's number or a line with other users. No plan upgrade is part of this procedure.

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/linq/enroll.py
```

1. Choose `new` or `existing`. Enter the iPhone number twice in international format, starting with a plus sign and country code. Do not include spaces. Review the prompt and type `ENROLL` to allow adding this number if the contact list is empty.
2. For **new**, provide the email and name privately. Type `CREATE` only if you want to receive a signup email and create an account. Enter the six-digit code only at the hidden Terminal prompt. Existing accounts must use the other route.
3. For **existing**, enter the expected Linq line number and its dedicated API token at the hidden prompts. Keep both out of command arguments and environment files. The installer verifies account identity with Linq directly.
4. Wait for confirmation that enrollment was verified in the login Keychain. The utility checks the line, contacts and subscriptions and refuses to overwrite an existing Keychain item. It uses the pinned CLI's HTTPS signup flow without printing the token or creating a CLI profile. Never paste raw CLI signup, listener or provider responses into support chat.

Account creation and adding the first contact are external changes. If interrupted after signup, inspect the [Linq dashboard](https://dashboard.linqapp.com/api-tooling/) privately and recover or replace the dedicated token if needed. Use `existing` only when the local Keychain item is absent. If readback failed, inspect the item with Keychain Access first. Do not repeatedly request codes or create accounts.

## 4. Install, start and pair

```sh
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/linq/install.py
icarus-text start
icarus-text status
icarus-text check
```

The installer stages the adapter and compiles native helpers. The per-user launch job lives at `~/Library/LaunchAgents/local.icarus.linq.plist`. The CLI lives at `~/.local/bin/icarus-text`. If the shell cannot find it, check the PATH from step 1. Allow a few seconds for the listener to connect and repeat `icarus-text check`. Look for a ready listener, exactly one verified owner, one active iMessage line and one subscription. A connecting or stale listener is insufficient.

**Owner only.** In a private Terminal, run the next command. The output contains the line and a short-lived pairing phrase.

```sh
icarus-text pair
```

On the enrolled iPhone, start a direct blue iMessage to the displayed line. Send the displayed phrase within 15 minutes from the enrolled phone number. Check the iPhone's Send & Receive settings if it sends from an Apple Account email instead. Wait for a connection reply. A wrap before the code is accepted. Keep commands and approvals on one line. Eligible multiline pastes are conversation only. Do not send the phrase through another app, group, forwarded thread or agent.

Text `What is 2 plus 3? Reply with one digit.` Wait for the real answer. Confirm `5` appears **on the phone in the same thread** and run `icarus-text check` on the Mac. Require active pairing, zero pending jobs and a delivered or read receipt. A receipt for the earlier pairing confirmation alone does not verify the question. Save the contact only after checking the thread.

## 5. Verify routing, approvals and an offline test run

Allow each reply to finish before sending the next command. The listener starts up to six requests in a rolling minute. Further eligible requests can wait in the encrypted queue, with at most three outstanding jobs in total. Input needing safety guidance can still be refused at intake. Waiting does not extend a message's ten-minute deadline or a preview's five-minute approval window. A verified `STOP` bypasses the queue and clears pairing. If status reports `busy`, verify the original outcome before retrying.

1. Text `What can you do?` and `Can you list my skills?`. Compare the workflow list with `icarus skills` in Terminal. Use `more` for the next page. Text `Use the deep-research skill to plan a study of urban shade.` and check that it returns a plan. A skill provides instructions. Public web research is a separate request.
2. Text `What version are you running?`. Check the full preview, then reply with the exact `APPROVE ID` phrase it provides. Compare the response with `icarus --version`. Text `Check Icarus health` and compare its approved summary with `icarus doctor`. See the [diagnostic list](README.md#check-the-installation) for model verification, benchmarking, Chrome registration and signed release checks.
3. Text `Do you have access to my profile?`. A new installation should report no verified profile. Enable it only if the owner wants the opt-in lookup in step 6.
4. Follow [the phone-to-Terminal conversation test](CONVERSATION.md#verify-continuity-with-harmless-text) to verify the correction travels both ways. Confirm `icarus thread` requires local authentication and that its reply stays in Terminal. The paired phone can use ordinary Terminal dialogue as context later.
5. Run `icarus status`, then [check live Mac readings in both sessions](CONVERSATION.md#switch-from-a-profile-question-to-live-mac-status). Ask about free space on the paired phone and use a single size such as `50 GB` for a comparison in `icarus thread`. Check a topic change too. The paired device can receive aggregate measurements through Linq without an approval code.
6. With no approval pending, ask `What's taking up space?` on the phone. When Icarus offers to check snapshots and worktrees, reply `Go for it` in authenticated `icarus thread`. Ask `What do those numbers mean?` and check that the explanation uses the latest reading. Compare with `icarus status --sizes` and `icarus status --deep`. Check [the scope and limitations](CONVERSATION.md#investigate-storage-in-plain-english) before sharing results. The [simulated tests](CONVERSATION.md#reproduce-the-mac-conversation-tests) can also exercise this workflow without a real phone.

### Test a registered checkout

The owner may opt in to the reviewed public checkout. Registration permits local reads of eligible tracked files, including single-file analysis without another approval. Inspect the checkout first. Use a regular owner-controlled Git clone with a real `.git` directory, no symlinked path and no group or world write permission. Verify the prompt on the Mac and authenticate locally.

```sh
icarus-text allow-project icarus "$HOME/Developer/icarus-local"
icarus-text inbox
```

1. Text `projects` and check for the alias `icarus`. Text `Run the Icarus tests`. Read the entire preview. It must describe seven pinned Ultra supervisor tests, an offline sandbox, a temporary copy and a suite fingerprint.
2. First try the cancellation path. Reply `DENY ID`, replacing `ID` with that preview's ten-character identifier. Confirm cancellation and check `pending`. The suite should not run.
3. Text `tests icarus` again. Verify the new preview. If it matches, reply `APPROVE ID` with the **new** identifier in a fresh message from the same paired phone within five minutes. Do not quote or forward the original message. Verify the response reports all seven tests passed. Confirm the source checkout is unchanged with `git status --short`.
4. For this harmless suite only, retry the consumed approval once. It should be rejected. Never retry uncertain email submissions or other external actions as a test.
5. Text `Test icarus/approval.py in project icarus` for a syntax check. Then text `In project icarus, how does approval work?`. Icarus reads small candidate files locally to prepare a preview. Inspect the proposed list of up to three files before approving local analysis, a second review and a screened response. Compare the result with the actual files. No edits are made.

Approval is bound to the specific proposal. The bridge checks delivery of the preview and consumes the ID before execution. A suite fingerprint is different from its approval ID. The suite checks a fixed set of four pinned source files. It does not execute arbitrary commands, run the complete product suite or establish that another project is safe. If the checkout or file hashes differ, check [suites.py](suites.py) and the release revision. Do not weaken the sandbox or repin modified code to clear a failure.

Remove this grant if it was only for testing.

```sh
icarus-text remove-project icarus
```

## 6. Optional integrations and live checks

### A reviewed phone profile

Follow [the profile walkthrough](PROFILE.md) to create a separate, owner-only `~/.config/icarus/phone-profile.json`. Use only non-sensitive sample preferences. In a private Terminal, run `icarus-text profile-enable`, read every entry, type `ENABLE` and authenticate. Text `profile writing` and approve only if the requested topic is correct. Verify that just the selected entry arrived verbatim. The plaintext source stays on the Mac, separate from encrypted phone conversations and normal CLI memory.

By default every lookup needs confirmation. For [direct answers](PROFILE.md#optional-direct-answers-on-the-phone) through Linq, the owner must run `icarus-text profile-direct` locally, review the disclosure, type `DIRECT` and authenticate. This covers all enabled writing, work and decisions entries in the paired one-to-one chat, one topic per explicit request. For related follow-ups, local Muse can use the selected entry. Generated replies can enter the shared chat history. To restore individual approvals, run `icarus-text profile-confirm` and authenticate on the Mac. Other action approvals stay unchanged.

To test full revocation, run `icarus-text profile-disable` and verify a new lookup cannot return an entry. Re-enabling or pairing again requires another local review and a fresh opt-in for direct answers.

### Calendar and Mail

Use only the commands the owner chooses. Each requires the owner at the Mac. Check the configured Apple accounts first. Review prompts for the local Icarus Organizer app in System Settings under Privacy & Security.

| Capability | Local command | Verification |
| --- | --- | --- |
| Calendar metadata | `icarus-text authorize-calendar` | Review the requested calendar access. Text `When am I free tomorrow?` and compare with your calendar. |
| Apple Mail headers | `icarus-text authorize-mail` | Open Apple Mail first. Review Automation access. Text `Check for unread email`. The scan covers up to 100 inbox headers. |
| Outgoing Apple Mail identity | `icarus-text mail-sender ADDRESS` | Replace `ADDRESS` privately with one enabled, unambiguous Apple Mail address. Confirm the selected sender before any send approval. |

The sender address is a command argument and may appear in shell history. Keep that step in a private local Terminal. If necessary, use `read -r sender` on its own line, enter the address, then run `icarus-text mail-sender "$sender"` and `unset sender`. Never enter a password or token there. Review automatic copies and account rules. To exercise a preview without sending anything, draft a harmless message to yourself and deny the matching request. A real send needs separate authorization and confirmation at the destination.

### Test an offline document or media job

For a harmless document check, use an unused alias `app` and a new local sample checkout. Run these commands from the same Terminal. They create one tracked example without a commit or remote.

```sh
sample="$(mktemp -d "$HOME/Developer/icarus-phone-demo.XXXXXX")"
git -C "$sample" init -q
printf '%s\n' 'The sample banner changed from blue to green.' > "$sample/guide.md"
git -C "$sample" add -- guide.md
icarus-text allow-project app "$sample"
```

Text `Research offline app guide.md | What changed?`. Verify the file and question, then approve. Expect a screened excerpt about a change from blue to green or a notice that the excerpt was withheld. Use `icarus-text report ID` to inspect the local result after authenticating. A withheld or wrong result does not establish successful phone delivery of the answer.

For image, speech or video checks, put short, non-sensitive examples you own in that sample checkout and track only the intended files with `git add`. Follow the [media examples and limits](README.md#analyze-a-registered-file). Compare the result with a direct local command, such as `icarus video demo.mp4 'What changed?' --verify` from the sample folder. The phone takes a project alias and relative path. It does not ingest attachments. Preview preparation fingerprints the input locally. Approval covers analysis and an excerpt of up to 400 characters through Linq. Remove the grant with `icarus-text remove-project app` when finished. The sample folder remains on disk.

### Screen summary and supervised work

On the unlocked Mac, close sensitive windows and display a harmless test page on the main screen. Text `What is on my Mac screen?`. Read the capture warning before approving one snapshot. If macOS asks, review Screen Recording access for the actual capturing process in Privacy & Security. A Terminal permission alone may not cover the background listener. If permission was unavailable, verify it locally and request a fresh preview. Check that only a short text description arrived and compare it with the visible page. This read-only step cannot click, type or transmit the image.

For supervision, text `browser Read a public example page`. Check `icarus-text inbox`, then run `icarus-text review ID` to inspect the request. Press Return to decline and use `icarus-text dismiss ID` to remove it. To exercise a real session, make a fresh request, confirm its exact ID and authenticate on the Mac. Review further tool prompts individually. Broader `computer TASK`, `browser TASK`, `work PROJECT TASK` and `mcp SOURCE:NAME TASK` requests expire after 30 minutes. Session results stay on the Mac. A connector listed by `icarus mcp` may require sign-in or its original host.

### Optional external services

Phone Ergo starts disabled. If the owner wants it, install the AWS CLI at `/opt/homebrew/bin/aws` and configure a dedicated named profile authorized for Bedrock. Review the [base AWS setup](../../README.md) first. After phone pairing, run `icarus-text bedrock-profile NAME` with the existing profile name and authenticate on the Mac. Never supply a key or token. This selects a profile for the pairing. It does not test AWS connectivity.

Text `Ask Ergo to explain what a lunar eclipse is.` and deny the first preview. Only if the owner accepts AWS charges and global routing, repeat and approve the new preview. It sends one public question of up to 210 characters to Bedrock through `us-west-2`, without local files or chat history. Treat the answer as unverified. Disable future consultations with `icarus-text bedrock-profile off`. Ordinary local questions do not depend on AWS.

Public research sends explicit search terms to outside services, or fetches the supplied public HTTPS pages. Use non-sensitive inputs. Chrome's phone-approved page preview is an inert excerpt. It does not navigate a signed-in tab or verify the page's claims.

## 7. Daily operation and recovery

The Mac must be awake, online and logged into the enrolled macOS account. The screen can be locked for ordinary questions. Local approvals and some apps require an unlocked session. After a restart, log in and run `icarus-text check`. An incoming text cannot power on the Mac, unlock it or start the user session. Missed messages during sleep or an outage may be lost. Check status and the original destination before repeating anything. Keep the local `icarus` command available for offline work.

| Observation | Next check |
| --- | --- |
| No reply | Check `icarus-text status`, then `icarus-text check`. Verify an active owner, one subscription and the same direct iMessage thread. Give the local model time to load. |
| Missing `thread`, `--dialog` or `--discover` | Run the step 1 CLI check from the new checkout. Update the actual launcher before reinstalling the matching adapter. |
| Unexpected Mac reading or a generic answer | Ask directly for one measurement, such as `How much space is left on my Mac?` Compare it with `icarus status`. Ambiguous wording can be misclassified. `icarus quick` has no live measurements. |
| Follow-up lost context | Use `/last` in a private `icarus thread` session. Check the current pairing, then restate the specific topic. Tool reports are kept outside shared dialogue. |
| Pairing expired, device absent or unfamiliar | Use a fresh message from the enrolled iPhone. [Device metadata](https://docs.linqapp.com/channel/imessage/guides/messaging/sender-devices/) can be absent. Never substitute a screenshot or history read for a signed event. |
| `check_subscriptions` | The listener could not establish exclusive ownership of the relay. Keep the existing pairing. Check for a second listener or an unfamiliar or older registration before restarting. Never remove an unknown subscription. |
| `auth` or `keychain_unavailable` | Check the login Keychain and dedicated Linq account. Preserve credentials. Never rerun signup as a repair step. |
| `unknown`, `unsafe` or `downgrade` | Inspect the phone thread, provider status and any actual action destination. The provider may already have processed the request. Do not resend blindly. |
| New phone or lost device | Pause locally immediately. Review the provider contact and credentials before choosing to pair again. |

**Data and recovery.** The runtime lives under `~/.local/share/icarus/linq/`. Keep this directory private and outside Git, sync folders and support bundles. The queue and phone records use a Keychain-backed encryption key. The Mac, phone and provider have separate storage. This cannot protect a compromised Mac user account or provider. Up to 24 dialogue turns and 12 reports are retained for up to a day. The pairing keeps up to eight encrypted numeric measurement summaries for 15 minutes. Text `clear chat` to remove those summaries along with the shared conversation. See [context and retention](CONVERSATION.md#what-the-bridge-retains). Explicit phone preferences and project grants last until removed or the pairing is cleared. Staged project copies, local profile source, AWS credentials and macOS permissions are separate. Review those independently.

- `icarus-text stop` unloads the listener for this login and preserves the pairing. Use `icarus-text start` to resume. Check that no work is pending before planned stops.
- `icarus-text pause` or a verified `STOP` text **clears the pairing and its phone records**, including saved phone preferences and project grants. It cancels pending work but cannot retract an action already sent. Use the local command if the listener is unreachable. Re-pairing and optional grants must be repeated.
- `icarus-text revoke` clears pairing, unloads the listener and removes the matching login job. It leaves the Linq account, Keychain item and installed software. For permanent retirement revoke the dedicated provider credential, review subscriptions and remove the contact, then remove only the corresponding `local.icarus.linq.v1` item through Keychain Access. Review the organizer's macOS permissions separately. Preserve the base Icarus installation and other accounts.

### Verify recovery after sleep or a network outage

After the Mac wakes and reconnects, run `icarus-text check`. A successful check requires a recent listener heartbeat, a live relay process and a matching active subscription on the verified line. An active pairing or an old delivery receipt alone cannot establish readiness. Send a harmless new question from the paired phone to check delivery.

The listener saves a private ownership record when its pinned client creates or updates a signed relay. When the client exits without cleaning up, the listener can retire only its own matching registration. It checks the owner and line, requires the old process to be gone, confirms the exact subscription twice and checks for an empty list before reconnecting. It never replays a message as a recovery test.

Older installations cannot prove ownership of registrations they left behind. If the listener stops at `check_subscriptions`, check the dedicated Linq account for another active client. Compare the creation time and the signed relay destination with your installation records. If uncertain, contact Linq support. After resolving the conflict, run `icarus-text start` and `icarus-text check`. Do not repeat pairing to fix connectivity.

## 8. Upgrade and hand back

The base launcher and the staged phone adapter update separately. **Update the CLI first**, then check compatibility and reinstall the adapter from the same reviewed revision. Older CLIs can support `thread` and `--dialog` while lacking the bridge's internal `--discover` option. The signed updater cannot deploy this adapter. **Do not repeat enrollment or pairing during a routine upgrade.** A fresh pairing clears existing phone records.

### Check the active installation

From the permanent checkout, record the current commit, original branch or detached state, last known-good adapter revision and any installer options. Inspect the paths locally.

```sh
cd "$HOME/Developer/icarus-local"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
PY="$HOME/.local/share/icarus/venv/bin/python"
git status --short --branch
previous="$(git rev-parse HEAD)"
printf '%s\n' "$previous"
readlink "$HOME/.local/bin/icarus"
test "$HOME/.local/bin/icarus" -ef "$PWD/icarus/icarus"
icarus-text check
icarus-text inbox
```

If the launcher points to a staged release, follow [signed updates and recovery](../../SETUP_FOR_AGENTS.md#updates-and-recovery) first. Do not run the checkout installer over a release or replace links by force. Use the procedure below only for a clean, directly linked source checkout. Preserve modified files, local state, Keychain access and the prior reviewed revision. If this Mac has only the base CLI, omit the existing-listener checks and resume at step 1 after updating the checkout.

### Upgrade a directly linked checkout

Confirm that the trusted origin is the intended public repository. Inspect the candidate from its default branch and verify its provenance. Fetching a branch alone does not verify a signed release.

```sh
git fetch origin
candidate="$(git rev-parse --verify 'origin/HEAD^{commit}')"
git log -1 --oneline "$candidate"
git diff --stat "$previous" "$candidate"
git diff "$previous" "$candidate" -- icarus
```

Proceed only after review. Inspect the launcher, CLI, model runtime, permissions, helper identities, dependency locks and adapter. If dependencies or installation layout changed, follow the compatible release's separate installation guidance. Finish active sessions, close `icarus thread` and confirm there are no pending jobs or approvals. For this code-only upgrade, switch the checked-out files in place so the existing launcher uses the reviewed CLI. This leaves the original branch intact and the checkout detached at the recorded commit.

```sh
icarus-text stop
git checkout --detach --no-overwrite-ignore "$candidate"
"$PY" -IB icarus/linq/install.py --check-cli
icarus doctor --verify
"$PY" -IB icarus/linq/bootstrap.py
"$PY" -IB -m unittest discover -s icarus -p 'test_phone_*.py' -v
"$PY" -IB -m unittest discover -s icarus/linq -v
```

Stop on a failed probe, lockfile mismatch or failing test. Investigate skipped coverage. After checks pass, reuse the reviewed installer options from the working installation, if any.

```sh
"$PY" -IB icarus/linq/install.py
icarus-text start
icarus-text status
icarus-text check
```

Wait for the listener to be ready. Check active pairing, exactly one subscription, a fresh answer on the phone and [continuity in Terminal](CONVERSATION.md#verify-continuity-with-harmless-text). Repeat the [Mac status checks](CONVERSATION.md#switch-from-a-profile-question-to-live-mac-status) on both surfaces. An old receipt cannot verify the upgraded path.

If the owner enabled a non-sensitive writing entry, text `What my writing style is` from the paired phone after the upgrade. Expect a preview by default or just the reviewed entry if direct answers are enabled. Verify the result on the phone without copying it into the handoff.

### Roll back a source upgrade

If the new service is running, finish pending work and run `icarus-text stop`. With the checkout still clean, use `git checkout --detach --no-overwrite-ignore "$previous"` from the same Terminal, or substitute the recorded known-good commit. Verify the launcher and run `icarus doctor --verify`. If the adapter was replaced, reinstall the matching prior adapter using its own reviewed instructions and compatible dependencies. Then run `icarus-text start`, `icarus-text check` and a harmless phone question. Older adapters may lack shared chat. Never use the original `v2.1.0` tag as a phone adapter backup.

If the prior code, state format, helper identity or lockfile cannot be verified, leave the listener stopped while resolving the mismatch. Do not replay a queue backup, discard a Keychain item, bypass signature checks or delete private storage. `icarus rollback` applies only to a recorded signed CLI update. It cannot restore the separately staged adapter or undo sent messages.

Report the exact steps exercised on **this** Mac. Separate dependency installation, synthetic tests, a real model answer, a provider receipt, observation on the phone and each optional permission. A restart test requires logging back in and proving a new reply. A service restart alone is not a reboot test. If the owner has not done a step, mark it unverified and give the next local command. Report no phone numbers, email addresses, tokens, code phrases, approval IDs, message bodies or screenshots.
