---
name: investigate
description: Diagnose an unexpected result by reproducing it, isolating the failing step and testing explanations.
---

# Investigate a discrepancy

Define the expected outcome, observed outcome, affected scope and most recent known success. Keep timestamps and versions where they help distinguish runs. Avoid copying raw logs that may contain private data.

1. Build a short sequence of events from the evidence. Mark observations separately from interpretations. Identify the earliest point where the actual and expected results diverge.
2. Reduce the case to the smallest representative input. Compare with a known good case under the same conditions.
3. Form competing explanations. For each, specify an observation that would rule it out. Choose the cheapest reversible check that distinguishes the leading candidates.
4. Use supplied artifacts offline. Obtain approval for local execution and use synthetic inputs where possible. Never replay a production request, trigger a charge or modify live data.
5. When a cause appears likely, predict an outcome on a second case and check it. Record which observations the explanation still fails to account for.

For example, a report short by one day could reflect either a missing import or a date boundary. Compare the latest raw record with the report's inclusive and exclusive bounds before considering a reimport.

Return the strongest supported explanation, confidence, evidence, impact and next test. If confirmation needs unavailable access, state precisely what observation is missing. Do not publish findings or apply a fix as part of the investigation.
