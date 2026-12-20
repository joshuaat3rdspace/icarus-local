# Icarus 2.0

**Setting up a new Mac?** Follow the [complete setup and LLM handoff guide](SETUP_FOR_AGENTS.md). It includes a copyable agent brief, first-run checks, a disposable coding task and troubleshooting.

Icarus runs [Meta Muse Glimmer 1.5 30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B) on an Apple silicon Mac. Start a conversation, ask a question about a local file, compare papers with page citations, review video and audio, or work on a project in the terminal. After setup, local inference works offline without a model API key.

**Start with `icarus quick` for conversation or `icarus` for project work.** The project agent can read files and request permission to run commands or make changes. Desktop control and a paid AWS consultation are separate, opt-in modes.

## Install on a Mac

- Use native arm64 macOS 26.2 or later. [Meta's runtime](https://dev.meta.ai/docs/muse-glimmer/muse-inference) requires Apple silicon. Plan for at least 32 GB of unified memory and leave room for other apps.
- The Glimmer files total about 18 GB. Whisper base adds about 145 MB. Allow extra disk space for dependencies, caches and temporary downloads.
- The installer uses [uv](https://docs.astral.sh/uv/getting-started/installation/) to prepare Python 3.12. It also expects npm, Node 20 or newer at `/opt/homebrew/bin/node`, FFmpeg with libx264 and FFprobe in the same Homebrew bin directory, and macOS `sandbox-exec`. With [Homebrew](https://brew.sh/) installed, run `brew install uv node ffmpeg`. Git is used for ignore checks inside worktrees. Google Chrome is needed for browser control.

Keep the checkout in a stable location. Review [the installer](icarus/install.sh) and run these commands from the repository root with internet access.

```sh
bash icarus/install.sh
export PATH="$HOME/.local/bin:$PATH"
icarus doctor --verify
icarus handoff 'Return the word READY in uppercase.'
```

Add the PATH line to your shell startup file if needed. The installer prepares isolated Python environments for the model and speech and npm packages in `~/.local/share/icarus`, downloads the pinned Metal INT4 text and vision export into `~/.cache/huggingface/hub`, and checks both model files and the Whisper checkpoint against their SHA-256 hashes. It creates links to the launcher and handoff skill. Existing conflicting paths are preserved.

`doctor --verify` checks the installation and hashes. The final command exercises inference. First startup can take several minutes. Icarus starts a local server on demand and stops it when the owning session exits. Leave the owner open while a second command reuses it.

## Choose a command

| Command | What it does |
| --- | --- |
| `icarus quick` | Stream a conversation with no tools or saved Icarus transcript. Use `/clear` to reset and `/exit` to quit. |
| `icarus` or `icarus chat` | Open the project agent in the current directory. |
| `icarus -C ./project` | Start in a specific workspace. |
| `icarus resume` | Continue the previous OpenCode session in the same profile. |
| `icarus handoff 'Summarize this paragraph…'` | One answer using only the supplied text, optional files and selected instructions. Also accepts stdin. |
| `icarus video clip.mp4 'What changed?' --verify` | Review video with speech and a separate check of selected stills. |
| `icarus transcribe meeting.m4a` | Generate an offline timestamped speech transcript. |
| `icarus image screen.png 'Read the error'` | Analyze a local still image. |
| `icarus research --file report.pdf 'What supports the conclusion?'` | Search local excerpts and ask for citations. |
| `icarus exec 'Identify the entry point and cite the source.'` | Run a bounded workspace inspection with shell, edits and subagents disabled. |
| `icarus ultra 'Investigate the failing tests and verify the fix.'` | Start an interactive session with extra review instructions. |
| `icarus benchmark` | Time an initial prompt, a variation and a repeat. Fail if any answer is wrong. |
| `icarus skills` | List available skills and roles. |
| `icarus --help` | Show options. Each subcommand also takes `--help`. |

Put global options before the command, for example `icarus --effort medium handoff 'Compare the two approaches…'`. When started from your home directory or filesystem root without `-C`, the project agent works in `~/.local/share/icarus/workspace`.

Effort levels are `low`, `medium`, `high` and `xhigh`. More reasoning can delay an answer and consume the output budget. The local server uses a 32,768-token context, one generation at a time and a 4,096-token response limit on low and medium effort. High and xhigh allow 8,192 tokens, including reasoning. Quick and handoff use low effort. Agents and research use medium by default. Ultra uses high. Split long tasks when you reach a limit.

## Video and speech

Choose an explicit relative path inside your current directory. Use short clips for detailed questions. The default video path creates a local, silent 12 fps MP4 proxy and scans the source for visual changes. Glimmer samples the proxy more sparsely. Each section also includes an opening still and up to five change candidates from the source. The coverage line reports which timestamps were chosen. Use `--verify` for a second pass over just those stills, and `--no-speech` to omit audio.

```sh
icarus video walkthrough.mov 'Where does the workflow break?' --start 60 --end 90 --verify
icarus video clip.mp4 'Describe the cuts.' --no-speech
icarus transcribe meeting.m4a --start 30 --end 210
icarus image screenshot.png 'Read the dialog and identify uncertainties.'
```

Video and speech accept common MP4, MOV, M4A, WebM, MKV, WAV and MP3 files up to 4 GiB and selections up to 15 minutes, subject to decoder support. Longer video selections are reviewed in roughly one-minute sections followed by a synthesis from excerpts. Still images are limited to 32 MiB and 40 megapixels. Large or long inputs can be slow. Split them into smaller intervals when necessary.

The local Whisper base model transcribes the first audio track. Transcript-only times start at zero for the selected interval. The video command requests original-timeline times. Verify names, numbers and timing in the original. No speech detected does not prove silence. This pipeline cannot certify every frame, assign speaker identity, judge a music mix or guarantee transcription accuracy. If speech fails, the video result labels the gap. Stop and resolve it before relying on dialogue.

## Research and handoffs

Use relative paths inside the workspace. The attachment filter rejects symlinks, parent traversal, hidden and sensitive-looking paths and files ignored by Git inside a worktree. Text and research attachments have a 32 MiB file limit. Review the actual contents before attaching them. Filename checks cannot identify every secret.

```sh
icarus handoff --file README.md 'Suggest a clearer first paragraph.'
icarus research --file README.md --file THIRD_PARTY.md \
  'Which components require a network connection, and when? Cite both sources.'
```

Handoffs take UTF-8 text with a combined task and attachment limit of 45,000 characters. Research ranks excerpts from up to 16 local sources. It reads up to 2 MiB per UTF-8 file, including Markdown, code and saved HTML. PDFs must fit within 24 MiB. It reads up to 160 physical pages and about two million extracted characters per PDF. Image-only scans need OCR elsewhere. The default excerpt budget is 30,000 characters.

Use the printed filename key to check references such as `[S1 p. 2]` and `[S2 L3-L8]`. The CLI flags missing or unknown citation labels. A matching label cannot prove the claim. Review omitted material and original pages, especially tables and footnotes.

The installer links the handoff skill into `~/.claude/skills/icarus` and `~/.agents/skills/icarus`. Start a new host session and try **/icarus** in Claude Code or **$icarus** in Codex. The host may send its conversation and the returned answer to its own provider. For a local-only interaction, use Icarus directly in Terminal.

## Skills and review

A fresh installation discovers **18 local skills and seven roles**. Use `icarus skills` for the installed list or inspect [the workflow files](icarus/skills) and [roles](icarus/agents). These are reusable instructions. They do not include accounts, documents, cloud integrations or proprietary tools. The separate host handoff skill is excluded from the local catalog.

| Work | Bundled skills |
| --- | --- |
| Research and quality | deep-research, media-review, verification, investigate |
| Engineering | code-review-deep, eng-plan-review, security-audit, ship-gate, skill-authoring |
| Web | web-design-review, web-qa, web-screenshot |
| Business | analyzing-monthly-finances, consulting-invoicing, managing-notebooklm, tailoring-resumes |
| Presentations | deck-render-pptx, verify-deck |

Use a specialist directly with `icarus handoff --agent data-analyst --file audit.txt 'Check the totals.'` or select a workflow with `--skill code-review-deep`. Seven roles cover coordination, careers, finance, data, correspondence, operations and source review. Rendering, cloud notebooks and other external services still require the corresponding local software or approved connected tools. The read-only `verifier` subagent uses the same local model. A second pass can catch mistakes but cannot replace tests or independent review. Install only trusted Markdown workflows in your own configuration directory.

| Kind | Location |
| --- | --- |
| Skill | `~/.config/icarus/skills/brief/SKILL.md` |
| Agent | `~/.config/icarus/agents/brief.md` |

For example, put the following in the skill file and run `icarus handoff --skill brief --file README.md 'Write the brief.'`. Use `--agent NAME` for an installed role.

```markdown
---
name: brief
description: Summarize a document for a decision meeting.
---
List the decision, the supporting evidence and the largest remaining uncertainty.
```

Names must match their directory or filename. Use lowercase letters, digits and single hyphens, beginning with a letter. A workflow supplies instructions. External services still require their own tools, permissions and connectivity.

### Repeat a trusted check

Use the repair loop on a clean branch or disposable copy. This example assumes the project contains the named Python files and uses unittest.

```sh
icarus ultra 'Fix rounding for negative inputs without changing the API.' \
  --edit amounts.py --file test_amounts.py \
  --check 'python3 -m unittest test_amounts' --attempts 3
```

This authorizes automatic edits to the listed source files and repeated execution of your checks. Use direct executable arguments without shell operators. Check commands run project code with a read-only workspace. Send build artifacts to the temporary directory in TMPDIR. Test and fixture files are reserved for --file. Only use commands and repositories you trust.

The loop takes up to 12 editable files, eight checks and 44,000 input file bytes. It defaults to five passes, with a maximum of 20. It checks the baseline, proposes changes, requests a fresh Glimmer review, and reruns the checks. On failure it tries to restore its own edits while preserving concurrent changes. Check side effects and interrupted processes may require manual cleanup. Inspect the diff and rerun your normal test suite.

## Privacy and optional connections

**Local mode.** The model listens on a loopback address. The default project client runs under a macOS network policy that permits loopback and blocks direct remote IP connections. Local services, shell permissions and other apps remain trust boundaries. Use a trusted Mac and workspace. Keep sensitive prompts out of command-line arguments, which can appear in shell history or process listings.

**Computer mode.** `icarus --computer` enables a separate Chrome session and Mac tools. It allows network access. Chrome starts without your normal browser profile. Desktop actions can still affect any visible app or signed-in session. Close sensitive windows and supervise each action. Check `icarus doctor` from the terminal app you will actually use. Grant that app [Accessibility](https://support.apple.com/guide/mac-help/mh43185/mac) for input and [Screen & System Audio Recording](https://support.apple.com/guide/mac-help/control-access-screen-system-audio-recording-mchld6aa7d23/mac) for screen capture only when needed.

**AWS mode.** `ICARUS_BEDROCK_PROFILE=my-profile icarus --ergo` enables an optional second opinion. Replace `my-profile` with an existing named AWS CLI profile authorized for Bedrock. The integration expects `/opt/homebrew/bin/aws`. It uses [Amazon Ergo](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-ergo-1-0.html) through `global.amazon.ergo-1.0` from `us-west-2`. Global routing may process the question in other regions. [AWS charges may apply](https://aws.amazon.com/bedrock/pricing/).

The consultation tool displays the exact question and profile for confirmation. It sends one approved question of up to 1,500 characters with an 8,192-token output cap. It does not attach files, screen captures or chat history. The question itself can contain private information, so review it carefully. The tool uses a private temporary request file and removes it on normal completion or handled failure. Cancel or let the dialog expire to continue locally. A timeout after approval can still incur charges.

Computer and AWS modes run separately. Both allow outbound connections. AWS mode disables the agent shell. Review any shell commands in computer mode. Use the same flag with `resume` to return to the corresponding session.

## Verify and maintain

Run `bash icarus/verify.sh --live` from the checkout to verify installation links, model digests, local speech, regression tests, startup timings and a video with a brief flash and spoken information. Use `--chrome` instead to include the loopback browser and handoff checks. The synthetic voice tests require the macOS Samantha voice.

- Close active Icarus sessions before a new project-agent launch or reinstall. Re-run `bash icarus/install.sh` from the checkout to restore missing components.
- For an optional end-to-end check, run `~/.local/share/icarus/venv/bin/python -B icarus/test_live.py` from the checkout with Chrome installed and no running session. It exercises a local browser fixture and a second CLI handoff.
- If a hash check fails, stop and inspect the [model revision and expected hashes](icarus/runtime.py). A cached damaged file may need replacement. Avoid clearing shared model caches.
- OpenCode history and tool outputs may contain sensitive material. Review the profile directories under `~/.local/share/icarus` and any saved captures before sharing logs or removing data.
- To uninstall, close sessions and verify the targets of `~/.local/bin/icarus` and both handoff links before unlinking them. Preserve any needed history, workspace files and custom workflows. Remove only the dedicated installation data and unused model revision after checking for other consumers.

## Performance and safety

The launcher uses one active generation, a single cached prefix, four-bit KV storage and Metal speculative decoding. These settings favor interactive work on a shared Mac. [Meta describes the runtime](https://dev.meta.ai/docs/muse-glimmer/muse-inference), [decoding](https://dev.meta.ai/docs/muse-glimmer/spec-decode) and [effort levels](https://dev.meta.ai/docs/muse-glimmer/settings). The context is deliberately capped at 32K. A long agent prompt can take much longer than a short chat.

With no active session, run `icarus benchmark` to measure the installed setup. It uses fixed prompts, low effort and temperature zero. It reports startup separately from the three request times. Engine timings, when available, include internal reasoning. The first generated token can precede visible text. The benchmark checks simple formatting and arithmetic, and does not establish broader reasoning quality.

For regression checks, run `~/.local/share/icarus/venv/bin/python -B -m unittest discover -s icarus` from this checkout. Git, Node and the macOS sandbox are required for the full suite. The opt-in `test_live.py` additionally exercises Glimmer and Chrome against a disposable local page.

Read the [security guidance](SECURITY.md) before enabling tools. Original Icarus code is available under the [MIT license](LICENSE). See [third-party components and upstream documentation](THIRD_PARTY.md) for model provenance, runtime dependencies and optional services.
