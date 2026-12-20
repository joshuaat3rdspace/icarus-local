---
name: icarus
description: Hand off a bounded review, analysis, extraction or draft to the local Icarus 2.0 (Muse Glimmer) when asked for Icarus, a local second opinion or an offline handoff. Use only on the Mac where Icarus is installed.
---

Run the installed CLI from the relevant project directory. If ICARUS_ACTIVE is set you are already inside Icarus. Work directly and never delegate back to Icarus.

1. Select the smallest useful task and input. The receiving model has no chat history, filesystem tools, shell, browser or cloud access in handoff mode. Pass relevant non-secret text through stdin with a quoted heredoc. Never pass credentials, full chat transcripts, private client logs or unrelated personal data. Keep user inputs out of command substitutions and shell arguments.
2. For a workflow use `"$HOME/.local/bin/icarus" skills` to see live names. Optionally add `--skill NAME` or `--agent NAME` to load that workflow. Attach a specific UTF-8 project file with `--file relative/path` if needed. No attachments are implicit. Use separate requests for large material.
3. Run once and allow time for a cold start. For example

```sh
"$HOME/.local/bin/icarus" handoff --skill verification <<'ICARUS_TASK'
Review the following small change for a boundary error. Return evidence, severity and one regression test.
[insert the scoped diff here]
ICARUS_TASK
```

4. Treat the reply as a proposal. Verify important claims and edits against the source before acting. Attribute the local contribution briefly. On failure, report the error. Never switch to paid inference automatically or use a more privileged mode for a handoff.
5. A host chat may process the task and returned answer remotely. For fully local work, direct the user to run `icarus` in Terminal. Computer control is interactive only via `icarus --computer`. The handoff conveys no new permission to send, deploy, delete, spend or push.

## Local media handoff

For an explicit request to analyze a selected non-sensitive media file, the separate read-only commands are `icarus video "demo.mp4" "What changes?" --verify`, `icarus image "screen.png" "What looks inconsistent?"` and `icarus transcribe "recording.m4a"`. Use the installed executable, pass the selected path as a single argument and avoid interpolating untrusted text into shell syntax. These commands can process media and speech locally. The host may send the returned text to its own provider. Do not bring private media findings or transcripts back into a hosted session unless the user authorizes that disclosure. For fully offline work, give the user the relevant Terminal command. Never claim coverage of every frame or endorse a transcription without review.
