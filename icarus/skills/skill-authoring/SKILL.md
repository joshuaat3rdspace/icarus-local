---
name: skill-authoring
description: Write or revise a reusable instruction skill and test its trigger, scope, output and failure behavior.
---

# Design a reusable skill

Identify the recurring task and collect representative requests, including a nearby request that should select another workflow. Define the smallest useful output and any action that requires human approval.

1. Choose a distinct, short lowercase identifier with hyphens between words. Match the skill directory to the identifier. Put the identifier in the YAML name field and the trigger plus outcome in the description field.
2. Start the instructions with the inputs that change the answer. Describe the decision points, evidence to preserve, common mistakes and an observable completion check.
3. Describe how to proceed when a required tool or source is unavailable. Give one compact example that exposes an important ambiguity. Use synthetic content.
4. Validate the front matter, heading structure and any relative file references locally. Keep the main document self-contained unless optional material clearly reduces routine reading.
5. Test a normal request, an ambiguous request and a missing-input case. Check what the skill actually produced. Label tests based solely on reading the instructions as unexecuted.

For example, a skill for reconciling two inventories should handle duplicate identifiers and one-sided records. A request to generate a new catalog should take a different route.

If files cannot be written locally, return the proposed Markdown and validation checklist. Obtain approval for any local replacement. Do not install globally, publish or send the skill.
