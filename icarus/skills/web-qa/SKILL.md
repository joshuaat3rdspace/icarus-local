---
name: web-qa
description: Test a web workflow against expected behavior and document reproducible defects and coverage gaps.
---

# Test a web workflow

Define an authorized target, test identity or anonymous state, expected outcome and permitted actions. Prefer a local fixture with synthetic data. Ask before running a browser or entering restricted areas. Avoid writes to external systems.

1. Map the shortest successful journey. Record the starting state, browser, viewport and version when known. Identify where the visible state should change and what must persist.
2. Exercise the success path and selected boundaries such as missing input, long text, back navigation, refresh and duplicate interaction. Use a disposable local environment for actions that change data.
3. Check reported success against an independent observation, such as a rendered detail view after refresh. Use console and network evidence only when available. Remove sensitive headers and personal information.
4. Reduce each failure to repeatable steps. Include preconditions, expected and observed results, frequency, user impact and a safe evidence reference.
5. Retest the affected path after a supplied fix and check one adjacent workflow. Keep earlier and later observations distinguishable.

For example, a filter may update the results while leaving the page number unchanged. Start on a later page, narrow the results and verify that a valid page is shown.

When offline without a running target, review provided recordings or artifacts and return a test plan. Mark unexecuted cases clearly. Do not submit real forms, send messages, make purchases or create external records.
