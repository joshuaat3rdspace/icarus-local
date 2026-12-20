---
name: eng-plan-review
description: Evaluate an implementation plan for missing requirements, dependencies, failure recovery and testability.
---

# Review an engineering plan

Work from the supplied brief, design, source and local constraints. Identify which decisions are fixed and which are still open. Keep the review separate from implementation and obtain approval before any new work.

1. Map each requested outcome to a proposed change, its dependencies and an observable acceptance check. Flag requirements with no implementation or no test.
2. Sketch the present and proposed data flows. Identify who owns each value, where it is validated and how existing clients behave during transition.
3. Walk through a partial failure at the riskiest boundary. Check timeouts, duplicate delivery, stale state and recovery. Verify that rollback remains possible after any data transformation.
4. Put the changes in dependency order. Identify the smallest useful slice that tests the least certain assumption before a broad rollout.
5. Compare viable alternatives on the same criteria, including operational cost, maintainability and the impact of a mistake. Identify evidence that would change your recommendation.

For example, a plan to rename a stored field should explain how an older reader behaves while both field names exist and what observation permits retiring the old one.

Return a recommendation, blocking decisions with their consequences, suggested plan revisions and acceptance tests. Offline, label unavailable capacity numbers and service behavior as assumptions. Do not update trackers, create infrastructure or deploy.
