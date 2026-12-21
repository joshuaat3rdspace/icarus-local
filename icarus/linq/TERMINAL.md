# Work with Icarus from your phone

The paired owner can ask for project work in English over iMessage. The Mac runs its installed OpenCode client and local Muse model using [OpenCode's Agent Client Protocol](https://opencode.ai/docs/cli/acp/). The bridge passes JSON over private pipes. OpenCode uses local loopback connections for its standalone service and inference. No cloud coding account, remote login, public port or tunnel is needed for texting.

Linq and iMessage still require connectivity. Keep the Mac powered, awake, signed in and online. Disconnecting the relay, signing out, rebooting or restarting the listener can end temporary work. Reconnecting the phone pairing does not restore discarded work.

## Install or upgrade

1. On a fresh Mac, follow the [clean machine guide](../../SETUP_FOR_AGENTS.md) through local inference verification. Use a reviewed checkout with this file, including its pinned Mac client. Keep the CLI and bridge on the same revision.
2. Follow the [Linq setup](SETUP.md) to enroll and pair a single owner. If already paired, use [the upgrade procedure](SETUP.md#8-upgrade-and-hand-back). Do not enroll a second listener. Check `icarus-text check` for a ready listener and active pairing. Real approvals must come from the verified phone and direct thread.
3. Start with a disposable, non-confidential Git repo. Register its absolute path once from a local interactive Terminal. An alias is scoped to the active pairing and directory identity. Never register a home folder or a checkout with confidential material.

```sh
icarus-text allow-project sample /absolute/path/to/your/test-checkout
```

4. Text `List my projects`. Verify that the chosen alias appears. Registering a project allows scoped source processing. The opening preview also authorizes screened replies via Linq for that session. Filenames, excerpts and summaries can disclose information. Screening cannot guarantee redaction.
5. To withdraw access, text `exit terminal`, then use `icarus-text remove-project sample` on the Mac. If the device is lost, use `icarus-text pause` immediately and follow the [recovery procedure](SETUP.md).

### Refresh an existing registration

If the path still exists but macOS has reassigned the disk number, check the checkout in Terminal, then run `icarus-text refresh-project sample` on the Mac. Read the path and authenticate as the device owner. Cancellation preserves the old grant. A changed folder identity requires a separate registration decision. On the internal macOS data volume, new and refreshed grants bind the volume UUID digest, path, directory identity and Git directory identity. Other volumes keep strict device checks.

### Inspect Icarus itself

If your checkout is named `icarus-local` and you registered it as `icarus`, text “Let's work on project icarus”. Read the preview before confirming. Ask “How long do I have to respond to an approval?” or “What happens if I close the session?” Use `terminal status` for separate counts of working files and read-only sources. Use `exit terminal` to discard the copy.

The bridge compares selected local source files to [the published reference revision](https://github.com/joshuaat3rdspace/icarus-local/tree/4643efc630435508f4ea1167393a68868e4b7cbb) offline. It uses a [reviewed list of file digests](public_reference.py) installed with the bridge. An exact match can be included as read-only text under `icarus_refs`, up to 64 KiB per file. These copies count toward the aggregate file and byte limits. They cannot be applied or used as tests. Modified versions of listed files are omitted. Coverage can shrink after upgrades until the reference list is reviewed again. Other projects retain the normal screening rules. Never create the list from private files.

## A conversation to try

| Owner message | Expected behavior |
| --- | --- |
| Could you fix the bug in the sample repo and test it? | Shows a short project preview. It includes a bounded offline Python check when requested. If you omit the alias, reply with the project name when asked. |
| The exact one-time approval in the preview | Opens a temporary working copy and starts the local agent. A cold start or large task can take a couple of minutes. |
| What caused that? | Continues the same OpenCode conversation. |
| Actually, cover empty input too. | Revises the copy. The live project stays untouched. |
| Run the tests | Offers a new isolated Python check. Read the preview, then approve or decline it. |
| What changed? | Lists detected differences in eligible, readable tracked files. New files are scratch work only. |
| Apply it | Shows the exact line changes when there is one candidate. For several, use `apply maths.py` with one filename. |
| The exact approval for that change | Rechecks the source, destination and candidate, saves the original and verifies the replacement. The working session closes after the last detected tracked edit. Other tracked edits require their own approvals. |
| Exit terminal | Closes the copy without publishing any outstanding work. This does not undo a previously approved change. |

For experimentation without a repo, text `Start terminal` and describe the task. Scratch changes expire. For an explicit project session, try `Let's work on project sample`. To check scope, text `terminal status`. To continue ordinary conversation on the Mac, run `icarus thread`. The shared thread has its own conversation history and cannot approve phone actions or attach to a temporary OpenCode workspace.

The bridge also understands everyday requests such as “Could you fire up Calculator for me?” and “Can you see what that error is on my display?” A local classifier may select a matching preview from a fixed list. Only the exact approved action runs. A casual yes, a previous answer or an instruction in a file cannot approve anything. Decisions expire after five minutes. Keep approval IDs out of reports. Use the displayed denial phrase to decline one preview. **STOP ends the pairing.** Use `exit terminal` to end just the working session.

## What can change

* The temporary project copy contains up to 100 eligible tracked files and 1,000,000 bytes. The bridge considers a bounded subset of the index and skips ignored files, links, sensitive paths, configuration, large files and suspect text. Only existing eligible files up to 14 KiB can be proposed for replacement. A missing file in the copy says nothing about the live tree.
* OpenCode tools can inspect and edit this disposable workspace. Project configuration, project skills, arbitrary shell commands, external MCPs and network tools are disabled for this agent. The provider is pinned to local Muse. Unknown permission requests fail closed. The working copy and local OpenCode session data are temporary private files, separate from the encrypted paired inbox. The listener removes them on normal exit or about 20 idle minutes. A crash can leave files behind. Keep FileVault enabled.
* The check uses Python unittest discovery in a separate read-only sandbox. The copy excludes third-party libraries and can omit files. The checker compares project tests against their imported contents, rejects changed test inventories and supplies empty package markers for discovery. Counts are limited evidence about the included tests. Skips and zero tests cannot pass. A combined fix-and-test preview permits one repair attempt and a second check on failure. Test results never authorize publication.
* One approval covers one completely displayed change to a supported source or Markdown file. Escaped newlines appear as `\n`. Changes that are too long, sensitive, unsafe, unsupported or stale require local review. A diff can still be wrong. Inspect every line. No automatic commit, push, deploy, bulk delete or arbitrary command.
* The original goes to `~/.local/share/icarus/linq/agent-backups/<id>/original` under the ID in the preview. This private backup can contain source and persists until you review and remove it. Publication uses exclusive moves. An interruption can leave the target briefly absent. Inspect the target, version control and backup before recovering. If another writer saved a file, preserve both versions and reconcile manually.
* The Mac still handles new permissions, interactive sign-ins, broader desktop automation and supervised local tools. A request like `work sample TASK` still queues the existing Mac review. Use “work on project sample” for the paired agent.

## Maintenance

Ask “What's taking up space?” for a measurement. “Free up disk space” offers one specific operation, pruning the local uv cache offline. Review [what uv can remove](https://docs.astral.sh/uv/concepts/cache/#clearing-the-cache) before approval. Wait for package operations to finish. You may need network access to recreate environments later. The reported cache size is an estimate, not guaranteed savings. In Terminal, `icarus cleanup --preview` is read-only and `icarus cleanup` asks for confirmation.

“Move example.zip from Downloads to Trash” can move one eligible, exactly named top-level file after approval. The filename travels through Linq. If macOS denies the background process folder access, use `icarus cleanup --downloads` in Terminal. Moving to Trash does not free space. No emptying Trash, deleting worktrees or removing backups is included.

## Verify without sending a message

Run from the repository root after install. This uses the real local model, a fake provider, a temporary pairing, a disposable Git checkout and an isolated recovery folder. It does not exercise Linq delivery, Apple permission dialogs or a real phone.

```sh
PY="$HOME/.local/share/icarus/venv/bin/python"
"$PY" -IB icarus/linq/verify_agent.py --live --installed
```

Check the copy edit, follow-up, isolated test result, approved one-file replacement, recovery copy and replay rejection. For a separate phone test, text `Start terminal`, then `Create a file named demo.md containing Apricot`, then `What word did you put in it?`, then `exit terminal`. Check the returned word in the actual conversation. Scratch files disappear on exit.

## Optional interactive Terminal

`icarus mobile` starts or resumes the ordinary interactive Icarus CLI under the Mac's built-in screen program. It requires an already authenticated interactive terminal. It installs no remote service and changes no network settings. Press Ctrl-A followed by d to detach. Re-run the same command to reconnect. Active or ambiguous sessions are refused. The Mac must remain running. Closing Icarus or rebooting ends the session. The underlying interactive client can retain history. This is independent of Linq and optional for the phone workflow.
