# Icarus on a fresh Mac

Use this as a handoff for a setup assistant with Terminal access, or follow it yourself. The target is a native Apple silicon Mac running local Muse Glimmer 1.5, Whisper, and the bundled professional workflows. Use a normal user account. Neither a hosted AI subscription nor a cloud credential is required for local use.

## Prompt to give an assistant

> Set up Icarus from the public joshuaat3rdspace/icarus-local repository on this Mac. Follow SETUP_FOR_AGENTS.md from a reviewed revision. Inspect the host, disk and existing installation first. Present the plan, preserve existing user files, and use only approved software sources. Install the local components and check the launcher, workflow inventory, inference, research, media and automatic repair using synthetic inputs. Test in an offline state where available. Ask before any privileged change, cloud connection, additional app installation or privacy permission. Leave optional accounts disconnected unless I request them. Report exact checks, failures, gaps, revision, storage used, and how to resume or remove the installation. Do not expose credentials, upload files or claim an untested result.

A web-only assistant can guide a human through these steps. It cannot inspect or configure a Mac without authorized local tools. Use a local terminal for any private content. Keep screens, credentials, customer records and real business data out of setup tests. On managed devices use the organization's approved software process.

## Optional iMessage handoff

After pairing, follow the [phone agent setup and acceptance test](icarus/linq/TERMINAL.md). Check the installed adapter with the synthetic provider before testing a real phone. Report the two outcomes separately.

Finish the base installation and verify local inference first. If the owner requests texting, use the [standalone iMessage walkthrough](icarus/linq/SETUP.md) from the current reviewed checkout. This separately installed add-on requires Node 22 or newer, an iPhone and Linq. The older v2.1.0 tag predates this add-on. The guide covers enrollment, a real phone check, approval replay tests, troubleshooting and revocation. Never copy another user's Keychain, agent configuration, project paths or pairing state.

For an existing pairing, [update the CLI and verify compatibility before reinstalling the adapter](icarus/linq/SETUP.md#8-upgrade-and-hand-back). Check a [live Mac measurement](icarus/linq/CONVERSATION.md#switch-from-a-profile-question-to-live-mac-status) in both authenticated `icarus thread` and the paired iMessage thread. Use `icarus status` for a local baseline without pairing or model inference. `icarus quick` is text only.

## 1. Check the host before making changes

Run in Terminal using native zsh or bash.

```sh
uname -m
sw_vers -productVersion
sysctl -n hw.memsize
df -h "$HOME"
xcode-select -p
command -v brew uv node npm ffmpeg ffprobe icarus
for item in "$HOME/.local/bin/icarus" "$HOME/.agents/skills/icarus" "$HOME/.claude/skills/icarus"; do
  if [ -L "$item" ]; then readlink "$item"
  elif [ -e "$item" ]; then printf 'Existing item %s\n' "$item"
  fi
done
```

- Expect `arm64` and macOS 26.2 or newer per [Meta's platform requirements](https://dev.meta.ai/docs/muse-glimmer/muse-inference). An Apple silicon Mac reporting x86_64 may be running a translated shell. Reopen Terminal natively and check again. This installation targets Apple silicon only.
- Plan for **32 GB or more unified memory**. The tested configuration has 64 GiB. Plan roughly 35–40 GB of free storage for a clean installation, including temporary files, package caches and working room. The main model alone is about 18 GB. Leave additional headroom for swap and other work.
- Missing commands are expected on a new host. Existing installations deserve inspection. Preserve unrelated launchers, skills, model caches, personal checkouts and active sessions. If this Mac already has Icarus, use the maintenance section. Do not put a second installation over it.
- Record the before state. Do not change security settings, delete backups, remove other models, disable screen lock or print environment variables.

## 2. Bootstrap the tools

If the Apple command line tools are missing, run `xcode-select --install`. Let the user finish the system dialog. Check `xcode-select -p` and `git --version` before continuing. An existing working Xcode installation also suffices.

If Homebrew is missing, use the official [Homebrew installation page](https://brew.sh/) or the approved Apple silicon package described in [Homebrew's documentation](https://docs.brew.sh/Installation). Let the user review the installer and enter any required password in the system prompt. Do not collect credentials in chat.

```sh
eval "$(/opt/homebrew/bin/brew shellenv)"
brew install uv node ffmpeg
git --version
uv --version
node --version
npm --version
/opt/homebrew/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -w libx264
/opt/homebrew/bin/ffprobe -version | head -1
/usr/bin/say -v '?' | grep -i Samantha
```

Install only missing prerequisites. Node 20 or later, npm, FFmpeg with libx264 and FFprobe must be available. The scripts use the standard Homebrew paths under `/opt/homebrew/bin`. The synthetic speech tests use the Samantha voice. If it is missing, install that English voice through macOS speech settings with the user's approval. [uv can provision Python 3.12](https://docs.astral.sh/uv/concepts/python-versions/). No changes to system Python are required.

## 3. Get a clean, reviewable copy

Use a permanent directory owned by this user. The launcher and handoff links point back to this checkout. If the target already exists, inspect it and avoid overwriting it.

```sh
mkdir -p "$HOME/Developer"
git clone https://github.com/joshuaat3rdspace/icarus-local.git "$HOME/Developer/icarus-local"
cd "$HOME/Developer/icarus-local"
git remote get-url origin
git status --short --branch
git rev-parse HEAD
git ls-files --stage icarus/icarus icarus/install.sh icarus/install-speech.sh icarus/verify.sh
```

Verify the repository owner, record the commit and inspect [install.sh](icarus/install.sh), [install-speech.sh](icarus/install-speech.sh), [runtime.py](icarus/runtime.py), [the dependency notes](THIRD_PARTY.md) and [the security model](SECURITY.md). Check the pinned model revision and hashes against the upstream artifact before trusting an unfamiliar checkout. Review unexpected changes before running any code. The scripts should have executable mode 100755. The clone contains no model weights.

## 4. Install once while online

```sh
cd "$HOME/Developer/icarus-local"
bash icarus/install.sh
export PATH="$HOME/.local/bin:$PATH"
command -v icarus
icarus --version
icarus --help
icarus doctor --verify
icarus skills
```

The installer creates dedicated Python environments, checks hashed dependencies, installs locked npm packages with lifecycle scripts disabled, and verifies the local Glimmer export and multilingual Whisper base checkpoint. Downloads can take time. Keep the Mac powered. Do not run multiple installers or load two model processes. Keep package managers, verification and sandboxing enabled. A failed hash check is a hard failure.

To make the launcher available to new zsh sessions, first inspect the existing PATH configuration. If needed and approved, add this line once to the user's existing `~/.zprofile` without replacing any other lines.

```sh
export PATH="$HOME/.local/bin:$PATH"
```

Check a new login shell with `/bin/zsh -lic 'command -v icarus && icarus doctor'`. A direct fallback is `"$HOME/.local/bin/icarus"`. The launcher starts the local worker on demand. A successful installation does not keep it running.

| Component | Expected location |
| --- | --- |
| Initial launcher | `~/.local/bin/icarus` → checkout's `icarus/icarus` |
| Python environments | `~/.local/share/icarus/venv` and `~/.local/share/icarus/speech-venv` |
| Terminal and Chrome packages | `~/.local/share/icarus/terminal` and `~/.local/share/icarus/chrome` |
| Model caches | `~/.cache/huggingface/hub` and `~/.cache/whisper/base.pt` |
| Handoff links | `~/.agents/skills/icarus` and `~/.claude/skills/icarus` |
| Optional preferences | `~/.local/share/icarus/memory/` |
| Compatible staged code updates | `~/.local/share/icarus/releases/` |
| Optional user instructions | `~/.config/icarus/skills/<name>/SKILL.md` and `~/.config/icarus/agents/<name>.md` |

On a fresh home, expect **19 local skills and seven roles**. The separate read-only verifier is built into the agent. The host handoff skill is intentionally excluded from the local list to avoid recursion. No employer-specific accounts, prompts or credentials are installed.

## 5. Prove local inference and media

Close other Icarus sessions first. The following checks run temporary, invented data. Keep the machine offline for this step if practical. Do not disconnect a remote administration session or interrupt other work. If network isolation was only tested through the runtime sandbox, record that explicitly.

```sh
cd "$HOME/Developer/icarus-local"
bash icarus/verify.sh --live
```

The basic `bash icarus/verify.sh` stops after checking links, model hashes, dependencies, tests and live speech. The `--live` run also times three fixed generations, reviews a synthetic video and checks preference recall, replacement, folder isolation and removal using a temporary home. Expect all three answer checks to pass. The six-second test has red, blue and green squares, a yellow flash near 3.25 seconds and spoken information about a package. Check that the answer includes both the location and number from speech. The scorer ignores diagnostic coverage text. If any check fails, inspect that result. Do not change an expected answer simply to make the test green.

Allow for a slow cold start. Agent prompts can take substantially longer than a short chat. These tests establish basic operation with synthetic examples and cannot certify general accuracy or uninterrupted autonomy.

## 6. Prove the work modes

Create a disposable folder. Use it only for the following examples and remove only your own generated files when done.

```sh
demo="$(mktemp -d -t icarus-check)"
cd "$demo"
printf '%s\n' 'Forecast was 80 orders.' > plan.txt
printf '%s\n' 'Final audit found 60 orders and 7 returns.' > audit.txt
icarus handoff --skill verification --file audit.txt 'How many orders were returned?'
icarus handoff --agent data-analyst --file audit.txt 'Show the retained order calculation.'
icarus research --file plan.txt --file audit.txt 'Compare forecast with retained orders. Cite both sources.'
```

Check for seven returns, 53 retained orders and citations that actually match the two files. A host assistant should verify that the output used the supplied evidence. Use `icarus quick` for local streaming conversation and `/exit` to close it. Then run `icarus` in the temporary directory. Confirm the model shown is local Glimmer. Ask for a read of audit.txt. Inspect the file tool result before accepting the answer. Close the session before the next test.

### Optional conversational preferences

In the disposable folder, run `icarus learn` or `icarus quick`. Type “I prefer concise summaries.” Check the proposed wording. Decline with Return and verify `/memories` shows no new entry. Repeat the sentence, type `y`, then record the ID from `/memories`. Change it with `/replace ID Prefers two bullets.` and close with `/exit`.

Inspect `icarus memory show ID` from a fresh process. Remove your test note with `icarus memory forget ID` and check `icarus memory list`. Replace `ID` with the exact test ID. Never clear a user's existing preferences during verification. See [memory controls](MEMORY.md) for explicit global notes and `ICARUS_NO_MEMORY=1`. Approved notes are stored locally as plaintext. Avoid entering secrets.

### Prove the automatic repair loop

Run only in the disposable folder you just created. This deliberately supplies a defective function and a read-only test. No real repository is modified.

```sh
cd "$demo"
cat > counter.py <<'PY'
def count_closed(start, end):
    return end - start
PY
cat > test_counter.py <<'PY'
import unittest
from counter import count_closed

class Interval(unittest.TestCase):
    def test_range(self):
        self.assertEqual(count_closed(4, 7), 4)
    def test_single(self):
        self.assertEqual(count_closed(-2, -2), 1)
    def test_reversed(self):
        self.assertEqual(count_closed(4, 1), 0)
PY
shasum -a 256 test_counter.py > test.checksum
python3 -B -m unittest discover
```

Expect three failures before the fix. If the test runner itself fails to start, fix that first.

```sh
icarus ultra --edit counter.py --file test_counter.py --check 'python3 -m unittest discover' \
  'Count integers in a closed interval, including both endpoints. Return zero for reversed intervals.'
shasum -a 256 -c test.checksum
python3 -B -m unittest discover
cat counter.py
```

Expect a baseline failure, an edit, a fresh Glimmer review, a final rerun, an unchanged test file and three passing tests. Review the function for hardcoded cases. On exhaustion, inspect the result and any rollback warning. Interactive Ultra relies on the agent following its review instructions. The explicit repair command enforces the check loop.

## 7. Optional integrations

Choose only the access needed. Read [Security](SECURITY.md) first. Use separate sessions for web, desktop, one MCP connector and AWS. The first three keep the conversation in memory and have no resume. `/clear` resets conversation context. `/exit` closes the session. Neither undoes an action or removes other apps' records.

### Disposable web browser

Install Google Chrome from an approved source if requested. From the original checkout, run `bash icarus/verify.sh --chrome`. This repeats the live checks and adds an isolated browser fixture, a second CLI handoff, a disposable form and the native host protocol with local inference on invented page content and a synthetic screenshot. It does not activate the extension in a real profile.

Start `icarus --web` and ask the agent to read the heading at [Example Domain](https://example.com/). Approve navigation only after checking its destination. Compare the result with the loaded page and exit. Use only public HTTPS sites. The disposable browser has no signed-in profile. Browser snapshots, screenshots, searches within a page and tab listings can run without another approval. The proxy filters traffic sent through it. Do not treat browser automation or a proxy as a system-wide network boundary. See [Playwright MCP security](https://github.com/microsoft/playwright-mcp#security).

### Supervised Mac control

Run `icarus doctor` from the terminal app that will launch Icarus. If needed, let the user grant that app [Accessibility](https://support.apple.com/guide/mac-help/mh43185/mac) and [Screen & System Audio Recording](https://support.apple.com/guide/mac-help/control-access-screen-system-audio-recording-mchld6aa7d23/mac). Core offline use needs neither. With permission, the following opt-in check compiles a temporary app, uses its test button and verifies a window capture. Keep the desktop free of unrelated work while it runs.

```sh
cd "$HOME/Developer/icarus-local"
"$HOME/.local/share/icarus/venv/bin/python" -IB icarus/test_ax_live.py
```

Next, open a disposable document. Run `icarus --computer` and ask for a window inspection, a short piece of invented text and a screenshot of that window alone. Status and window lists are available without a separate prompt. Review each requested interaction or capture. Check the document independently. Decline one action to test cancellation. Real windows and signed-in Chrome tabs can be affected, so check the foreground app, account and destination. Never test with credentials or a production form.

### Chrome side panel

The extension is optional and separate from `--web` and `--computer`. Check that Chrome 116 or later and your organization’s policy support [side panels](https://developer.chrome.com/docs/extensions/reference/api/sidePanel) and unpacked extensions. Keep the reviewed checkout in place.

1. Inspect [the manifest](icarus/extension/manifest.json), [host registration](icarus/chrome_install.py) and [native host](icarus/chrome_host.py). Run `icarus chrome install` directly in Terminal. Save the exact directory it prints. Run `icarus chrome status` to verify the per-user [Native Messaging registration](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging).
2. Open `chrome://extensions`. With approval enable **Developer mode**, select **Load unpacked** and choose the printed folder. For the checkout above this is `~/Developer/icarus-local/icarus/extension`. Pin **Icarus Local** from Chrome’s Extensions menu. See [Chrome’s instructions](https://developer.chrome.com/docs/extensions/get-started/tutorial/hello-world).
3. On [Example Domain](https://example.com/), click the toolbar icon to grant [temporary access to this tab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab). Confirm the displayed origin after asking for the heading. Compare the answer with the page. Repeat with **Include a visible-tab screenshot once** on this public fixture. The checkbox should reset. Never include confidential pages or sign-in prompts.
4. Ask for a click on the page’s visible information link. Inspect the proposed target and choose **Cancel**. Verify the URL is unchanged. One approved click, text fill or scroll can affect a live page. Verify actual results after approval. Use **Clear and disconnect** before closing the panel.
5. For removal, remove Icarus Local on `chrome://extensions`, run `icarus chrome remove`, then check `icarus chrome status`. The CLI manages the native host only. Do not remove unrelated registrations or change managed browser policies.

For an optional automated panel test, use `node icarus/test_extension_live.js` from the checkout. This needs a matching [Playwright browser installation](https://playwright.dev/docs/browsers) and uses [isolated test profiles](https://playwright.dev/docs/chrome-extensions). It verifies the original service worker and permission set, then exercises a disposable copy with access to a routed example.com fixture and simulated native replies. Report that check separately from toolbar activation and live screenshot capture.

### Connectors

Run `icarus mcp` to inspect available local definitions without connecting. It checks supported Codex, Claude and Icarus settings, including eligible plugin metadata. A source-qualified name avoids ambiguity. A blank inventory is valid on a fresh Mac. The program does not install missing servers, copy host sign-ins or recreate proprietary host tools.

- Inspect the [connector rules](icarus/connectors.py) and original configuration. Only selected installed Node server definitions and eligible public HTTPS [Streamable HTTP endpoints](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) are supported. Browser, shell, computer and other host-only services remain with their original client.
- For a dedicated Icarus endpoint use a private `~/.config/icarus/mcp.json` file with mode `0600`. The top-level `mcpServers` object maps each name to a public HTTPS `url`. A dedicated `bearer_token_env_var` must name an `ICARUS_MCP_` environment variable. Keep credential values out of files, command lines, handoffs and logs. A local server starts with its configured access. Review its code and dependencies first.
- Run `icarus mcp NAME` using an exact entry. Compare the requested fingerprint with the inventory and verify the actual service independently. Press Return to cancel. If the intended connection is approved, enter the matching fingerprint. This opens one session. Review the tool name, destination and arguments before each call, including reads. Use only a harmless test resource. Verify the returned result independently.
- If the fingerprint changes, authentication fails or a tool catalog is unsupported, stop and review the configuration. Use the original client when necessary. Keep the tool list minimal and follow [MCP security practices](https://modelcontextprotocol.io/docs/tutorials/security/security_best_practices).

### Other hosts and AWS

- **Claude Code and Codex.** Restart the host and look for `/icarus` and `$icarus` respectively. Use invented data for a handoff, inspect the actual local command and confirm the answer. A discoverable skill alone does not verify a host round trip. Host providers may receive the task and result.
- **Ergo.** Leave this off unless requested. Follow the [AWS instructions](README.md#optional-aws-consultation). Use an existing least-privilege Bedrock profile and inspect the exact proposed question. Cancel first to confirm the refusal path. A confirmed consultation can cost money and send data to AWS. Do not request credentials in chat.

## 8. Diagnose and recover

| Symptom | Action |
| --- | --- |
| Missing command or wrong checkout | Check `command -v icarus`, PATH, and the three link targets. Resolve any collision with the owner before changing a link. |
| Wrong architecture or unsupported OS | Use a native arm64 terminal on a supported Mac. Do not force an incompatible package. |
| Missing libx264 or ffprobe | Check the standard Homebrew FFmpeg build under /opt/homebrew/bin. Confirm the encoder name again before reinstalling. |
| Download interrupted or hash mismatch | Check disk, connectivity, exact upstream revision and the named asset. Preserve shared caches. Repair only the affected asset after review and rerun `doctor --verify`. |
| No speech or wrong words | Verify Samantha for the test fixture, FFmpeg, and the speech environment. Run `icarus transcribe` on a short, known spoken file. Music and sound effects are outside speech transcription. |
| Agent slow, unavailable or busy | Close an unused owning session. Check memory pressure and free disk. Test `icarus benchmark` and `icarus quick`. Reduce input length or use low effort. Never kill unrelated jobs. |
| File declined or no evidence | Use an explicit relative path under the current workspace. Check Git ignore and sensitivity rules. Use a shorter video range or a text-bearing PDF. Do not bypass privacy checks. |
| Checks cannot write build artifacts | Direct outputs to TMPDIR for the trusted command. Automatic checks get a read-only workspace. |
| Malformed skill or duplicate name | Review the named custom workflow and preserve a backup before any edit. Do not overwrite a bundled workflow. |
| Missing optional approvals or cloud access | Report that component as unavailable. Core local use can continue without it. |

### Updates and recovery

Close Icarus sessions and disconnect the Chrome panel first. Run the installed launcher directly in Terminal. Keep the original checkout and its workflows in place.

1. Record `icarus --version`, `command -v icarus` and `readlink "$HOME/.local/bin/icarus"`. Verify the checkout, pinned remote and public signing key independently before trusting an update.
2. Run `icarus update` with internet access. It fetches stable Git tags and verifies the current and latest release against the pinned signer. An unpublished current version, invalid signature, changed local code or incompatible layout can stop an update. Preserve existing files and investigate failures. Avoid bypassing signature checks.
3. Review the published changes. Run `icarus update --apply` only for an approved compatible release. The [updater](icarus/updater.py) stages code in `~/.local/share/icarus/releases` and runs the candidate tests and `doctor` locally. The media, verification command and client bridge suites apply their own sandbox profiles because macOS rejects nested sandboxes. All other suites and `doctor` use the loopback-only policy before switching the launcher. Recheck `icarus --version`, `icarus doctor --verify` and a local handoff afterward.
4. For a regression after a successful update, run `icarus rollback`. This requires an intact preceding installation and its saved metadata. Icarus checks the prior code and tests it before switching back. Recheck the version and handoff. Rollback cannot undo data changes, account actions or earlier external calls.

Automatic installation is limited to changes to existing top-level Python files and `VERSION` with unchanged file layout and modes. Dependency changes, new files, workflows, extension assets and other incompatible releases need a separately reviewed installation. Preserve notes, histories, models and custom workflows. The original checkout installer and `verify.sh` expect a launcher linked directly to that checkout, so avoid running them over a staged release. See [removal guidance](README.md#verify-and-maintain) for shared caches and links.

## Completion report for the user

Report the revision, CPU and OS, free space before and after, launcher location, model and speech hash results, number of skills and roles, startup and repeated timings, actual media findings, research citations, test results and unchanged test checksum. Mark each optional integration **passed**, **failed** or **not tested**. Describe how offline behavior was tested. List unresolved issues and any permission or cost implications. End with the simplest working launch command. Never include account secrets, raw private logs or personal paths in a public issue.
