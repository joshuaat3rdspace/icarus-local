---
name: security-audit
description: Review supplied code and configuration for defensive controls, privacy risks and remediation priorities.
---

# Review defensive controls

Limit the assessment to authorized local materials. Establish the assets, expected users, sensitive data categories and intended trust boundaries. Ask before opening additional restricted files. Do not retrieve secret values.

1. Trace where sensitive information enters, who can access it, where it is stored and when it should be removed. Include diagnostic output, exports and temporary files.
2. Compare the documented permissions with the checks visible in the supplied code or configuration. Look for missing ownership checks, excessive default access and unsafe handling of failed validation.
3. Examine whether error paths preserve the same protections as normal operations. Check that diagnostic messages can identify an incident without exposing private content.
4. For each finding, cite the control and its location, describe the consequence in plain language and record any compensating safeguards. Separate a confirmed configuration issue from a question that requires additional evidence.
5. Recommend the smallest corrective change and a defensive regression test using synthetic records and mocked dependencies.

For example, if a log entry includes an entire submitted document, propose recording an operation identifier and result code. Verify that a synthetic private marker is absent from the resulting logs.

Report reviewed scope and limits. Work offline without active probing, external scans, credential testing or live configuration changes. Do not upload findings or claim certification.
