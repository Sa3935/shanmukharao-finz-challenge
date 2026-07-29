# Finz Internship Challenge — BrightFix Accounting Data Pipeline

A bank-data → classification → P&L → QuickBooks Online → reconciliation pipeline for
BrightFix Home Services LLC (cash basis, Apr–Jun 2026).

Stack: **Python · FastAPI · MongoDB · Gemini · QuickBooks Online API · Jinja2**

## Quick start

```bash
bash setup.sh               # venv + deps + .env template + demo CSVs
# edit .env: GEMINI_API_KEY, QBO_CLIENT_ID, QBO_CLIENT_SECRET
./run.sh                    # http://localhost:8000
```

Workflow in the UI: **1 Upload → 2 Review → 3 P&L → 4 Sync → 5 Reconcile**.
Connect the QBO sandbox from the header button before step 4.

### QBO sandbox setup

1. Create an Intuit developer account and app (Accounting scope) at developer.intuit.com;
   copy the sandbox Client ID/Secret into `.env`; add `http://localhost:8000/qbo/callback`
   as a redirect URI.
2. Chart of accounts: after connecting once from the app header, run
   `python scripts/create_qbo_accounts.py` to create all 21 accounts in the sandbox
   automatically (idempotent). Account **names** are the join key at sync time.
   Detail-type notes: where a suggested label doesn't exist verbatim in QBO the closest
   option was used — e.g. *Service/Fee Income* for the income accounts, *Supplies &
   Materials – COGS* for 5000, *Cost of labor – COS* for 5010. These choices don't affect
   the P&L structure, only the detail-type metadata.
3. Opening balances $0 (per company setup tab).

## Architecture

```
Upload (CSV/XLSX) ─► column mapping (configurable, saved per header-set)
      │
      ▼
raw_transactions (verbatim, immutable)          MongoDB
      │ normalize: dates, amounts, currency, bank account, description
      ▼
transactions ── status: classified | duplicate | flagged
      │ classify: learned corrections → sign-aware rules → Gemini fallback
      ▼
Review UI (correct / approve; corrections stored & reapplied)
      │
      ├─► Internal P&L (cash basis, monthly + 3-month, drill-down per line)
      │
      ▼
QBO sync (Deposits / Purchases / Transfers, idempotent, DocNumber = bank txn ID)
      │
      ▼
Reconciliation (QBO Reports API ProfitAndLoss, Cash, by month) — per-account,
per-month, and net-profit comparison with status and mismatch explanations
```

## Data model (MongoDB)

- `raw_transactions` — the source row exactly as uploaded, never mutated (audit trail).
- `transactions` — normalized record: parsed date (ISO), signed float amount, uppercase
  whitespace-collapsed description, resolved bank account, plus `classification`
  (type, account, counterparty, confidence, rationale, source), `review`
  (approved / reviewed_by_user), and `sync` (status, qbo_id, qbo_type, error).
- `corrections` — learned patterns: counterparty key + sign → account. Applied with
  confidence 1.0 before rules on every subsequent classification run.
- `mappings` — saved column mappings keyed by the file's header set, so re-uploading
  a file with the same layout skips manual mapping.
- `qbo_tokens`, `qbo_accounts` — OAuth tokens and the account-name → QBO-Id cache.

## Ingestion & normalization

- **Configurable column mapping**: uploads are not hard-coded to one column order. The
  app suggests a mapping from common header names; the user confirms/overrides it, and
  it is persisted per header-set for reuse.
- **Normalization**: multi-format date parsing; amount parsing incl. `$`, thousands
  separators, and accounting-style `(123.45)` negatives; currency check (non-USD →
  flagged); bank-account resolution against the chart of accounts.
- **Flagging, never dropping**: rows with unparseable dates/amounts, unknown bank
  accounts, missing descriptions, or unsupported currencies are stored with
  `status=flagged` and explicit error reasons, visible in Review, excluded from
  P&L/sync until resolved.

## Duplicate detection

Two independent layers, applied across all uploads (so overlapping source files are
caught regardless of upload order):

1. **Bank transaction ID** — `(bank_account, bank_txn_id)` unique key when the source
   provides an ID. Catches the dataset's 5 overlap duplicates.
2. **Content fingerprint** — SHA-256 of `account|date|amount|normalized description`,
   always computed, for banks whose exports carry no stable ID.

Duplicates are retained with `status=duplicate` and a pointer to the surviving record —
visible in Review, excluded from classification, P&L, and sync.

## Classification approach

Three stages, every result carrying a confidence and one-line rationale:

1. **Learned corrections** (confidence 1.0) — a reviewer correction stores the
   counterparty pattern (description stripped of ACH/ZELLE/deposit prefixes and
   trailing job/ref numbers) + amount sign → account, and is applied first thereafter.
2. **Deterministic sign-aware rules** (0.90–0.99) — ordered so non-P&L categories and
   money-out categories are matched before revenue keywords. This matters in this
   dataset: *PRECISION INSTALL SVCS* (money out) is a subcontractor, not installation
   revenue; customer *BEACON OFFICE SUITES* must not hit an "office" expense rule;
   *ABC PLUMBING SUPPLY* is a materials vendor, not a plumber; the *MILWAUKEE
   COMMERCIAL TOOL PACKAGE* is a fixed asset while "EQUIPMENT INSTALL" receipts are
   installation revenue.
3. **Gemini fallback** — unmatched descriptions go to Gemini with the chart of
   accounts and the company's accounting rules; responses are validated (hallucinated
   account numbers rejected → routed to human review). The app functions fully with
   rules alone if no API key is configured.

Auto-approval applies only to rule/learned classifications ≥0.95 confidence; everything
else waits for the reviewer. All classifications can be corrected before sync.

## QuickBooks integration (accounting decisions)

| Situation | QBO entity | Posting |
|---|---|---|
| Customer receipt (4000/4010/4020) | Deposit | into bank account, line to income account |
| Customer refund | Purchase (Check) | line to 4100 Customer Refunds (income acct) → debits revenue = contra-revenue on cash P&L |
| COGS / operating expense | Purchase (Check) | line to 5xxx/6xxx account |
| Fixed asset (tool package) | Purchase (Check) | line to 1500 Tools & Equipment (off P&L) |
| Owner contribution | Deposit | line to 3000 Owner's Equity |
| Owner distribution | Purchase (Check) | line to 3000 Owner's Equity |
| Operating ↔ Tax Reserve | Transfer | one Transfer per matched pair of legs |

Rationale: Deposits/Purchases mirror actual bank activity, so the QBO cash-basis P&L is
driven by the same cash events as the internal P&L — which is what makes account-level
reconciliation meaningful. Transfer legs are matched by date+amount; only the outflow leg
posts a QBO Transfer, and the inflow leg is linked to it (posting both would
double-count). An unmatched transfer leg is marked failed for human review rather than
posted one-sided.

## Duplicate-posting prevention (sync idempotency)

1. **Application ledger** — each transaction stores `sync.status` and the QBO ID;
   only `not_synced`/`failed` rows are ever posted. Re-running sync is safe.
2. **QBO-side check** — DocNumber is set to the bank transaction ID; before creating,
   the app queries QBO for an existing Deposit/Purchase with that DocNumber and adopts
   its ID instead of re-posting (crash-recovery safe). Transfers (no DocNumber field
   in QBO) are checked by date + amount.

Failures store the API error, are listed on the Sync page, and only those rows are
retried on the next run.

## Reconciliation

`GET /reports/ProfitAndLoss?accounting_method=Cash&summarize_column_by=Month` for
2026-04-01 → 2026-06-30. The report row tree is flattened, QBO account names are mapped
back to account numbers, and every P&L account is compared per month and in total, plus
net profit. Each line shows app amount, QBO amount, difference, matched/mismatch status,
and an explanation heuristic for mismatches (failed syncs, pending approvals, or manual
sandbox edits). Success criterion: **RECONCILED** = every account and net profit match
to the cent.

### Expected results (this dataset)

195 unique transactions (200 raw − 5 overlap duplicates); 12 transfer legs → 6 QBO
Transfers; 1 owner contribution, 1 distribution, 1 fixed asset, 3 refunds excluded from
P&L. Full-period P&L: net revenue **300,275.00**, COGS **93,850.00**, gross profit
**206,425.00**, operating expenses **138,245.00**, net profit **68,180.00**
(Apr 21,990 · May 28,285 · Jun 17,905). See `docs/expected_pnl.md` for the
account-level, monthly breakdown.

## Assumptions

- The bank transaction date (not posted date) drives cash-basis recognition, per the
  company setup tab.
- "SERVICE PLAN" auto-pay receipts are recurring maintenance-plan revenue (4020),
  consistent with the "monthly maintenance-plan receipts" rule.
- ABC Plumbing Supply is a materials vendor (5000): its transactions carry the same
  `REF ###` pattern as the other supply-house purchases.
- Customer refunds post as Purchases against 4100 rather than RefundReceipts, because
  the source data has no linked sales transactions; the P&L effect (contra-revenue) is
  identical on cash basis.
- Zero-amount rows are flagged rather than ingested.

## Known limitations

- Single-user review flow; no auth on the app itself (challenge scope).
- Multi-currency is detected and flagged, not converted.
- The corrections store matches on exact counterparty key + sign; fuzzy matching would
  generalize better across banks.
- QBO Transfer existence check (date+amount) could theoretically collide if two
  identical transfers occurred the same day; the app-side ledger still prevents
  re-posting in normal operation.
- Deleted/voided transactions in QBO are not detected until a reconciliation mismatch
  surfaces them.

## AI usage note

Initial scaffold (FastAPI routes, Mongo data model, QBO client, templates) generated
with Claude; classification rules were developed and validated against the full dataset
(195/195 coverage verified programmatically, including the sign-dependent edge cases
listed above); expected P&L totals computed independently with pandas and used as the
acceptance target for both the app's P&L and the QBO reconciliation. Gemini is used at
runtime for classifying unseen transaction patterns. All accounting mappings, the
sync idempotency design, and the reconciliation math were reviewed and validated by me.
