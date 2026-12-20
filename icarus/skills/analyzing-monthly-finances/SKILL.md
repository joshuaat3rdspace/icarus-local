---
name: analyzing-monthly-finances
description: Reconcile monthly statements and compare income, spending and cash movement using supplied records.
---

# Monthly reconciliation

Start with a period, currency and account scope. Work from supplied statements or exports offline. Ask before opening additional records. Keep account identifiers, payment details and full transaction descriptions out of the report.

1. Record the coverage dates, opening balance, closing balance and available transaction count for each source. Flag missing intervals and mixed currencies. Keep different currencies separate unless the conversion basis was supplied.
2. Normalize signs from each statement's perspective. Use posted dates for the statement reconciliation. Keep pending items in a separate list. Preserve source row or page references for corrections.
3. Match overlapping exports using stable transaction identifiers first. Equal amounts and dates alone can describe legitimate repeat purchases. Leave uncertain matches visible.
4. Pair transfers using amount, account and nearby dates. Reconcile both sides in their own accounts. Exclude internal movements from combined income and spending. Keep interest and fees distinct.
5. Recompute closing balances from opening balances plus signed activity. Show each difference explicitly. Compare categories against a comparable prior period only when both periods have support.

For example, if an account receives 600 and transfers 200 to a second included account, total receipts from outside the account group remain 600. The transfer explains why the first balance rose by only 400.

Return a compact reconciliation table, the largest supported changes and an exceptions list. Mark totals provisional when records are missing. Keep work local. Never connect to a bank, change a ledger, send a report or initiate a transaction.
