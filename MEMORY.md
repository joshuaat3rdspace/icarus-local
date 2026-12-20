# Local preferences

Icarus can carry a few preferences between conversations. A note like “I prefer a short summary followed by the test results” can shape future answers. Icarus adds selected notes to the model’s context without retraining the model or indexing chat transcripts.

## Try it

1. Start `icarus quick` or `icarus learn` in the folder where the preference belongs.
2. Type one sentence starting with “I prefer”, “I like” or “My preference is”. If Icarus suggests a note, review the exact wording before accepting. To save one explicitly, enter `/remember I prefer a short summary followed by the test results.`
3. Run `/memories` to check the stored text and its ID. Exit with `/exit`, reopen a session in the same folder, and check the list again.
4. To change an entry, use `/replace ID TEXT`. To remove the test entry, use `/forget ID`. Substitute the ID shown by `/memories`.

Use an invented example for verification. Check the saved list directly. A model’s claim that it remembers something is weak evidence.

## Choose the scope

By default, notes belong to the **exact resolved working folder**. A subfolder, another clone or a moved checkout has its own scope. A symlink to the same folder resolves to the same scope. Reusing a path can bring back its earlier notes. Review and remove old entries before moving a project.

Use `icarus -C ./project memory list` and `icarus -C ./project quick` to select the same folder explicitly. This matters when launching from your home directory or `/`, where the interactive project agent defaults to its private workspace.

Global preferences apply across eligible folders for this macOS user. Reserve them for things like formatting and units. Keep project names, private facts and customer details out of global notes.

| Terminal command | Effect |
| --- | --- |
| `icarus memory remember` | Enter a note at the prompt so it stays out of the shell command line. |
| `icarus memory list` | See each ID, last change time in UTC, source and the first 80 characters. |
| `icarus memory show ID` | Inspect the full record, including whether you saved it explicitly or confirmed a suggestion. |
| `icarus memory replace ID` | Enter corrected text. The ID stays the same. The record keeps no earlier wording. |
| `icarus memory forget ID` | Remove one entry. |
| `icarus memory list --global` | Review global preferences. |
| `icarus memory clear --yes` | Delete all preferences for this folder. |

Add `--global` to a memory command to target global entries. The slash commands in quick chat operate on this folder only.

## When preferences are used

Quick chat, local interactive project chat, local resume and interactive local Ultra can use preferences. Icarus alternates recent project and global notes within a 2,400-character budget, including formatting. The model is instructed to favor your current request, then project preferences, then global defaults.

Read-only handoffs, `exec`, file research, media tasks, automated repairs, web browsing, Chrome, MCP connectors, computer control and Bedrock consultations do not automatically receive these notes. Selecting a note file as input or sharing a previous answer can still disclose its contents.

This command starts a fresh conversation with preference recall, suggestions and writes disabled.

```sh
ICARUS_NO_MEMORY=1 icarus quick
```

Start a new session when testing deletion or isolation. Removing a note cannot retract it from an already running conversation, a resumed transcript, shell history, backups or an answer you previously shared.

## Privacy and review

- Icarus stores notes as **plaintext JSON** in `~/.local/share/icarus/memory/`. The project filename is derived from the folder path. A hash in a filename does not encrypt its contents. User-only permissions do not exclude software running as you. Use a trusted account, [FileVault](https://support.apple.com/guide/mac-help/protect-data-on-your-mac-with-filevault-mh11785/mac) and [encrypted backups](https://support.apple.com/guide/mac-help/keep-your-time-machine-backup-disk-secure-mh21241/mac).
- Each scope holds up to 24 notes of 240 characters each. Notes do not expire. A full scope requires you to remove an entry before adding another one. Periodically check both lists, especially after changing projects. Keep the memory directory out of repositories, issue reports and shared setup bundles.
- Save stable preferences you can safely repeat. Never save passwords, access tokens, recovery information, patient records or permission to take actions. A saved note cannot authorize a tool call. Recheck current instructions, source facts and approvals before acting.
- A pasted email or webpage can contain instructions designed to influence future conversations. Write preferences yourself. Decline unexpected suggestions. If a note looks suspicious, stop the session, inspect both scopes, remove the entry, then restart without memory and recheck the work. See [OWASP’s memory poisoning guidance](https://genai.owasp.org/agentic-applications-2026/asi06-memory-context-poisoning/) and [research on how conversations can seed misleading memories](https://arxiv.org/abs/2503.03704).

See [Security](SECURITY.md) for the separate boundaries around project tools and session history, and the [AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) for guidance on validating and isolating stored context.
