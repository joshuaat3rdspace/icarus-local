---
name: ship-gate
description: Assess whether a specific release candidate meets its acceptance criteria and can be rolled back.
---

# Make a release recommendation

Identify the candidate, intended destination, release owner and required approvals. Keep checks tied to the exact build or revision under review. Treat missing evidence as an open question.

1. Start with the agreed acceptance criteria and the changes since the last accepted version. Identify affected surfaces, existing clients and any dependency that must be deployed first.
2. For each required check, record the candidate tested, environment, test outcome, date if available and evidence location. Separate skipped checks, unstable results and unrelated failures.
3. Inspect migration order, configuration readiness and rollback. For an irreversible data change, identify the recovery procedure and evidence that it has been exercised.
4. Define a smoke test, a signal that would indicate harm and the response if that signal appears. Identify who can act and what remains observable after release.
5. Classify the candidate as ready, blocked or missing evidence. Explain the smallest action that would change that decision.

For example, if the tested package predates a dependency update, retain the earlier result as background and request a check of the new package before relying on it.

Offline, review provided build records and local artifacts. Request approval for additional local checks. Keep build success, deployment, public availability and user acceptance separate. Do not push, merge, tag, deploy or approve a release.
