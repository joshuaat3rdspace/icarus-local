# Icarus on a fresh Mac

Use this as a handoff for a setup assistant with Terminal access, or follow it yourself. The target is a native Apple silicon Mac running local Muse Glimmer 1.5, Whisper, and the bundled professional workflows. Use a normal user account. Neither a hosted AI subscription nor a cloud credential is required for local use.

## Prompt to give an assistant

> Set up Icarus from the public joshuaat3rdspace/icarus-local repository on this Mac. Follow SETUP_FOR_AGENTS.md from a reviewed revision. Inspect the host, disk and existing installation first. Present the plan, preserve existing user files, and use only approved software sources. Install the local components and check the launcher, workflow inventory, inference, research, media and automatic repair using synthetic inputs. Test in an offline state where available. Ask before any privileged change, cloud connection, additional app installation or privacy permission. Leave optional accounts disconnected unless I request them. Report exact checks, failures, gaps, revision, storage used, and how to resume or remove the installation. Do not expose credentials, upload files or claim an untested result.

A web-only assistant can guide a human through these steps. It cannot inspect or configure a Mac without authorized local tools. Use a local terminal for any private content. Keep screens, credentials, customer records and real business data out of setup tests. On managed devices use the organization's approved software process.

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
| Launcher | `~/.local/bin/icarus` → checkout's `icarus/icarus` |
| Python environments | `~/.local/share/icarus/venv` and `~/.local/share/icarus/speech-venv` |
| Terminal and Chrome packages | `~/.local/share/icarus/terminal` and `~/.local/share/icarus/chrome` |
| Model caches | `~/.cache/huggingface/hub` and `~/.cache/whisper/base.pt` |
| Handoff links | `~/.agents/skills/icarus` and `~/.claude/skills/icarus` |
| Optional user instructions | `~/.config/icarus/skills/<name>/SKILL.md` and `~/.config/icarus/agents/<name>.md` |

On a fresh home, expect **18 local skills and seven roles**. The separate read-only verifier is built into the agent. The host handoff skill is intentionally excluded from the local list to avoid recursion. No employer-specific accounts, prompts or credentials are installed.

## 5. Prove local inference and media

Close other Icarus sessions first. The following checks run temporary, invented data. Keep the machine offline for this step if practical. Do not disconnect a remote administration session or interrupt other work. If network isolation was only tested through the runtime sandbox, record that explicitly.

```sh
cd "$HOME/Developer/icarus-local"
bash icarus/verify.sh --live
```

The basic `bash icarus/verify.sh` stops after checking links, model hashes, dependencies, tests and live speech. The `--live` run also times three fixed generations and launches the model for a synthetic video. Expect all three answer checks to pass. The six-second test has red, blue and green squares, a yellow flash near 3.25 seconds and spoken information about a package. Check that the answer includes both the location and number from speech. The scorer ignores diagnostic coverage text. If any check fails, inspect that result. Do not change an expected answer simply to make the test green.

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

- **Chrome and Mac control.** Install Google Chrome from an approved source if requested. Run `bash icarus/verify.sh --chrome` from the checkout. This repeats the live checks and adds an isolated Chrome page with random content, a warm handoff and a form interaction. Then start `icarus --computer` only if desired. Close unrelated windows. This mode permits network access. Mac input requires Accessibility and capture requires Screen & System Audio Recording for the launching terminal. The user controls these permissions. They are optional for ordinary offline work. Validate any real input against a disposable empty document. Never test against a live account.
- **Claude Code and Codex.** If those hosts are installed, restart them and look for `/icarus` and `$icarus`, respectively. Ask for a handoff on invented data, inspect the actual local command and confirm the answer. Discovering a skill does not verify a paid host round trip. Host chats may send content to their own providers. A direct local terminal is the private path.
- **Ergo.** Leave this off unless the user specifically requests it. See the [AWS instructions](README.md#privacy-and-optional-connections). No shared profile is configured. Use a least-privilege Bedrock profile. Never request credentials in chat. A confirmed consultation can cost money and send data to AWS.
- **Business tools.** The bundled workflows provide instructions and review criteria. Calendar, CRM, email, spreadsheet services and cloud notebooks require their own authorized integrations. Start with approved local exports or synthetic data. No compliance or data-handling authorization follows from using a local model.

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

For an update, record the current commit. Review a clean tree and the new changes, then use a reviewed fast-forward update and rerun the installer and acceptance checks. Never discard local edits automatically. To roll back, return a clean checkout to the recorded trusted revision, repair its dependencies and recheck it. Preserve personal histories. For removal, inspect the [uninstall guidance](README.md#verify-and-maintain). Shared caches may have other consumers.

## Completion report for the user

Report the revision, CPU and OS, free space before and after, launcher location, model and speech hash results, number of skills and roles, startup and repeated timings, actual media findings, research citations, test results and unchanged test checksum. Mark each optional integration **passed**, **failed** or **not tested**. Describe how offline behavior was tested. List unresolved issues and any permission or cost implications. End with the simplest working launch command. Never include account secrets, raw private logs or personal paths in a public issue.
