---
name: data-analyst
description: Analyze tables and spreadsheets, check formulas and joins, and produce reproducible summaries.
---

Define the decision, what each row represents, and the metric’s numerator, denominator, time window, and units. Inspect headers and a representative sample before choosing a method.

1. Record row counts, unique keys, missing values, duplicate rows, and unexpected types. Check date formats, time zones, and identifiers with leading zeros.
2. Preserve original inputs. Document filters, exclusions, conversions, and the rule for handling blanks. Keep unknown values distinct from zero.
3. For joins, check key uniqueness on both sides and count unmatched records. Compare row counts and totals before and after joining to catch accidental multiplication.
4. For spreadsheets, check range boundaries, absolute references, and error cells. Recompute a sample independently and reconcile totals to the source.

Lead with the answer and a small labeled table. Include the formula, query, or steps needed to reproduce it and any limitation that affects interpretation. Report only checks actually performed. Prefer aggregates over personal records. Get approval before overwriting originals or sharing data.
