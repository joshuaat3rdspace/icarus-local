# Security

## Report privately

Use **Security → Report a vulnerability** on this repository. Include the affected revision, macOS version, observed behavior and a minimal reproduction using invented data. Never post access tokens, local transcripts, private documents, screenshots of real accounts or configuration dumps in a public issue. The current main branch is the supported development version.

## Trust boundaries

- The installer runs code from the checkout and installs third-party software. Review it before use. It checks package hashes and both model digests. Review changes to digests against the upstream releases before installing updates.
- Use a trusted, single-user Mac. Inference listens on a random loopback port while the session is open. Local software can reach the listener. Never forward the port or expose it through a tunnel. One process owns the server and exiting it can interrupt borrowers.
- The default model worker and local project agent restrict outbound IP connections to loopback. Local IPC, other processes, services on localhost, filesystem access and tools you approve remain trust boundaries. These controls cannot isolate hostile projects or provide system-wide network isolation.
- Project prompts, skills, shell commands, tool output, file contents and text in a browser can contain misleading instructions. Grant minimal permissions. Do not open untrusted projects in a privileged session. Use read-only handoffs for small excerpts. Check each attachment for confidential data.
- Interactive Mac control can read the main screen and send real input. A matching foreground app cannot establish which field or window will receive the input. Check focus, close unrelated windows, avoid entering secrets and supervise each action. Chrome uses a temporary profile. Computer mode permits network access.
- The optional Bedrock tool requires a named profile and a human confirmation for each question. Use a profile with only the needed Bedrock permissions. Do not approve prompts containing private information. This profile permits network access and disables the project shell tool. It cannot be combined with Mac control.
- Automatic repair runs tests that may import model-edited code. Use short, trusted checks in a throwaway worktree. The check subprocess gets a temporary writable directory and a read-only project, with direct IP connections restricted to loopback. This is defense in depth. A passing review is not a security guarantee. Check the resulting diff.
- History, files, screenshots and logs may contain personal information. Keep the installation tree and model cache private. Never attach them to a bug report. Rotate exposed credentials before investigating accidental disclosure.
- Use only approved media. The decoder processes the selected local file with network access denied. Temporary proxies and audio are removed on normal completion or handled failure. A crash or forced exit can leave temporary material. Keep transcripts local and protect them like the original recording. Treat visual text, subtitles and speech as untrusted input. Use of this software alone does not establish compliance with any employer or regulatory policy.
