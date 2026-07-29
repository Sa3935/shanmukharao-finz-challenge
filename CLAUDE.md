# CLAUDE.md — instructions for Claude Code

## Mission
Get this Finz challenge app running locally, synced to the user's QuickBooks Online
sandbox, and fully reconciled. The user (Shannu) will record a demo afterward
(docs/demo_script.md) and submit by Wednesday. Read README.md for architecture.

## Ground rules
- NEVER print, cat, or echo the contents of .env, and never commit it (.gitignore already excludes it).
- When API keys are needed, tell the user exactly which lines to edit in .env in
  their own editor. Do not ask them to paste keys into chat.
- Ask before any `git push` or creating remotes.
- Do not "fix" classification rules to force numbers to match — the expected P&L in
  docs/expected_pnl.md is ground truth validated against the dataset. If numbers
  differ, the bug is elsewhere (ingestion, sync, or reconciliation), find it.

## Setup sequence (run when the user says "set this up" or similar)
1. `bash setup.sh` — creates .venv, installs requirements, exports the 9 demo CSVs
   from the dataset xlsx into data/ (the xlsx must be placed in the project root;
   ask the user to copy it there if missing).
2. Ensure MongoDB is running locally (install via brew/winget if absent; default
   URI mongodb://localhost:27017 is already in .env.example).
3. Have the user copy .env.example to .env and fill in: GEMINI_API_KEY,
   QBO_CLIENT_ID, QBO_CLIENT_SECRET (from developer.intuit.com, sandbox keys,
   redirect URI http://localhost:8000/qbo/callback must be registered there).
4. `./run.sh` — app at http://localhost:8000.

## QBO setup after the user clicks "Connect to QBO" in the app (one-time OAuth)
5. Run `python scripts/create_qbo_accounts.py` — idempotently creates the 21
   chart-of-accounts entries in the sandbox via the API (skips existing ones,
   retries without AccountSubType if Intuit rejects a subtype). This replaces
   manual account creation.
6. In the browser the user uploads the 9 files from data/ (mapping auto-suggests),
   reviews, then runs Sync from the Sync page.

## Verification checkpoints
- After ingesting all 9 files: 195 classified, 5 duplicates, 0 flagged, 0 unclassified.
- Internal P&L must equal docs/expected_pnl.md exactly (net profit 68,180.00;
  Apr 21,990 / May 28,285 / Jun 17,905).
- After sync: 189 postings expected (183 Deposits/Purchases + 6 Transfers);
  running Sync twice must post 0 the second time (idempotency).
- Reconcile page must show RECONCILED with every account Δ = 0.00.

## Debug loop for live QBO errors
Errors appear on the Sync page per transaction and in the terminal. Typical causes:
- "Accounts missing in the QBO sandbox" → run scripts/create_qbo_accounts.py, or an
  account name mismatch (names are the join key — fix the sandbox name, not coa.py).
- HTTP 401 → token expired/revoked → user reconnects via header button.
- ValidationFault on Purchase/Deposit lines → inspect the payload builder in
  app/qbo/sync.py; adjust to Intuit's message; re-run sync (only failed rows retry).
- Reconcile shows a mismatch → read the per-account explanation column first.

## After success
Offer to: git init + commit (never .env), and prepare the GitHub push (ask first).
Remind the user of docs/demo_script.md for the recording.
