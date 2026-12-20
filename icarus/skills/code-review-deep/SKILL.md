---
name: code-review-deep
description: Review a code change for behavioral regressions, edge cases and missing tests, with source evidence.
---

# Review the change

Establish the intended behavior and the comparison point. If only a patch is available, state which callers, dependencies and prior behavior cannot be checked. Work from local source and fixtures. Obtain approval before executing unfamiliar code.

1. Trace a changed value from its first caller through validation, transformation and persistence to the visible result. Check consumers that still use the previous contract.
2. Choose a boundary where the change could alter the answer. Consider empty inputs, precision, ordering, retries, cancellation and concurrent updates where relevant.
3. Try to disprove each suspected defect. Check upstream guards and downstream recovery. Distinguish a newly introduced failure from an unrelated existing one.
4. Identify the smallest test that distinguishes the two behaviors. When authorized, run a focused local check in isolation. Record the relevant input, expected result and actual result.
5. Revisit the diff for unnecessary exposure of private data, broad exception handling and changes that tests might accidentally mask.

For example, when a cache key gains a locale, inspect invalidation as well as lookup. A test that reads twice in one locale cannot show whether an update leaves another locale stale.

Lead with consequential findings ordered by impact. Give a location, triggering condition, user-visible consequence and verification method for each. If no issue survives scrutiny, describe the remaining coverage gaps. Keep this review read-only and do not post comments or change remote state.
