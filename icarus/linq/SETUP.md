# Set up Icarus by iMessage on a new Mac

This optional add-on connects one iPhone to one Icarus 2.1 installation. The Mac runs Muse and initiates an outbound connection to Linq. The owner starts the conversation. No public web server, tunnel, hosted model, access to the Mac's Messages database or Full Disk Access is needed.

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
icarus doctor --verify
icarus skills
printf '%s\n' 'What is 2 plus 3? Reply with one digit.' | icarus handoff
```

Require a verified model and an actual answer of `5`. The local handoff should work without a Linq account. Use the base guide's `bash icarus/verify.sh --live` for a fuller local test. Do not disconnect a remote support session to check offline operation.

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
"$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus/linq -v
```

The listener is pinned to [Linq CLI 2.8.1](https://github.com/linq-team/linq-cli/tree/v2.8.1) and checks the listener file digest. Use the supplied lockfile and keep npm lifecycle scripts disabled. Never fix a mismatch by disabling the digest check, replacing the lock with the latest version or using a global CLI. Record skipped tests separately. Investigate a skipped signed-listener test after bootstrap.

For an optional local Keychain round trip and an isolated Swift organizer probe, review the tests first and obtain consent to create the temporary test item and app. The tests use a separate random Keychain identity and synthetic data.

```sh
ICARUS_LINQ_TEST_VAULT=1 ICARUS_ORGANIZER_TEST_NATIVE=1 \
  "$HOME/.local/share/icarus/venv/bin/python" -IB -m unittest discover -s icarus/linq -v
```

Review results for routing, approval boundaries, diagnostics, profile enrollment and media handling. These tests do not verify a real account, delivery to a phone, Mail submission, access to a calendar or approval by the owner.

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

On the enrolled iPhone, start a direct blue iMessage to the displayed line. Send the displayed phrase within 15 minutes from the enrolled phone number. Check the iPhone's Send & Receive settings if it sends from an Apple Account email instead. Wait for a connection reply. A wrap before the code is accepted. Keep normal commands on one line. Do not send the phrase through another app, group, forwarded thread or agent.

Text `What is 2 plus 3? Reply with one digit.` Wait for the real answer. Confirm `5` appears **on the phone in the same thread** and run `icarus-text check` on the Mac. Require active pairing, zero pending jobs and a delivered or read receipt. A receipt for the earlier pairing confirmation alone does not verify the question. Save the contact only after checking the thread.

## 5. Verify routing, approvals and an offline test run

Allow each reply to finish before sending the next command. The listener admits at most six requests in a rolling minute and three outstanding jobs. Space the checks across multiple minutes. If status reports `busy`, wait for capacity and verify the original outcome before retrying.

1. Text `What can you do?` and `Can you list my skills?`. Compare the workflow list with `icarus skills` in Terminal. Use `more` for the next page. Text `Use the deep-research skill to plan a study of urban shade.` and check that it returns a plan. A skill provides instructions. Public web research is a separate request.
2. Text `What version are you running?`. Check the full preview, then reply with the exact `APPROVE ID` phrase it provides. Compare the response with `icarus --version`. Text `Check Icarus health` and compare its approved summary with `icarus doctor`. See the [diagnostic list](README.md#check-the-installation) for model verification, benchmarking, Chrome registration and signed release checks.
3. Text `Do you have access to my profile?`. A new installation should report no verified profile. Enable it only if the owner wants the opt-in lookup in step 6.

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

Follow [the profile walkthrough](PROFILE.md) to create a separate, owner-only `~/.config/icarus/phone-profile.json`. Use only non-sensitive sample preferences. In private Terminal, run `icarus-text profile-enable`, read every entry, type `ENABLE` and authenticate. Text `profile writing` and approve only if the requested topic is correct. Verify that just the selected entry arrived verbatim. Run `icarus-text profile-disable` and verify a new lookup cannot return it. Re-enable only after reviewing the entries again. The plaintext source stays on the Mac, separate from encrypted phone conversations and normal CLI memory.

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
| Pairing expired, device absent or unfamiliar | Use a fresh message from the enrolled iPhone. [Device metadata](https://docs.linqapp.com/channel/imessage/guides/messaging/sender-devices/) can be absent. Never substitute a screenshot or history read for a signed event. |
| `check_subscriptions` | Check the dedicated account for a stale listener after a crash. Investigate unfamiliar subscriptions before restarting. Never remove an unknown subscription automatically. |
| `auth` or `keychain_unavailable` | Check the login Keychain and dedicated Linq account. Preserve credentials. Never rerun signup as a repair step. |
| `unknown`, `unsafe` or `downgrade` | Inspect the phone thread, provider status and any actual action destination. The provider may already have processed the request. Do not resend blindly. |
| New phone or lost device | Pause locally immediately. Review the provider contact and credentials before choosing to pair again. |

**Data and recovery.** The runtime lives under `~/.local/share/icarus/linq/`. Keep this directory private and outside Git, sync folders and support bundles. The queue and phone records use a Keychain-backed encryption key. The Mac, phone and provider have separate storage. This cannot protect a compromised Mac user account or provider. Up to six recent turns and twelve reports are retained for up to a day. Explicit phone preferences and project grants last until removed or the pairing is cleared. Staged project copies, local profile source, AWS credentials and macOS permissions are separate. Review those independently.

- `icarus-text stop` unloads the listener for this login and preserves the pairing. Use `icarus-text start` to resume. Check that no work is pending before planned stops.
- `icarus-text pause` or a verified `STOP` text **clears the pairing and its phone records**, including saved phone preferences and project grants. It cancels pending work but cannot retract an action already sent. Use the local command if the listener is unreachable. Re-pairing and optional grants must be repeated.
- `icarus-text revoke` clears pairing, unloads the listener and removes the matching login job. It leaves the Linq account, Keychain item and installed software. For permanent retirement revoke the dedicated provider credential, review subscriptions and remove the contact, then remove only the corresponding `local.icarus.linq.v1` item through Keychain Access. Review the organizer's macOS permissions separately. Preserve the base Icarus installation and other accounts.

## 8. Upgrade and hand back

The phone adapter has its own installed copy. A base model or launcher update alone does not update it. Record the working revision and review the proposed changes, especially enrollment, permissions, helper identity, the CLI digest and lockfile. Preserve the known-good checkout and local state. Confirm zero pending jobs and no outstanding approvals, then run `icarus-text stop`. From the reviewed checkout, verify compatible dependencies with the bootstrap instructions and rerun the tests. Do not run enrollment again. Run `install.py` as in step 4, start the service and check pairing, subscription count and a real harmless question. If a helper or client pin conflicts, stop and resolve the version mismatch using the release instructions. Never discard a Keychain item, override a signature check or delete a private directory to force an upgrade.

Report the exact steps exercised on **this** Mac. Separate dependency installation, synthetic tests, a real model answer, a provider receipt, observation on the phone and each optional permission. A restart test requires logging back in and proving a new reply. A service restart alone is not a reboot test. If the owner has not done a step, mark it unverified and give the next local command. Report no phone numbers, email addresses, tokens, code phrases, approval IDs, message bodies or screenshots.
