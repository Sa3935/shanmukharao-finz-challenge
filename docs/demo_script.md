# Screen-recording walkthrough (~4-5 min)

1. **Intro (20s)** — "Pipeline for BrightFix: bank data → classification → P&L → QBO → reconciliation. FastAPI + MongoDB + Gemini + QBO API."
2. **Upload (60s)** — Upload `operating_checking_2026_04.csv`; show the column-mapping step (change one mapping back and forth to show it's configurable); ingest. Then upload `operating_checking_2026_04_15_to_2026_05_15.csv` → show 1 duplicate held. Upload the rest quickly (mapping is remembered). Point at stats: 195 classified / 5 duplicates / 0 flagged.
3. **Review (60s)** — Filter to duplicates (show they're retained, not dropped). Back to classified: point out confidence + rationale per row; show the PRECISION INSTALL SVCS row classified as subcontractor (sign-aware, not install revenue). Correct one transaction (e.g. change one Staples row), then hit "Re-run classifier" to show the learned correction applying. Correct it back.
4. **P&L (40s)** — Monthly + total statement; click 4010 Installation Revenue to drill down to source transactions. Note exclusions line (transfers, owner, fixed asset).
5. **Sync (60s)** — Connect to QBO (or already connected). Run sync → posted counts. Run sync AGAIN → 0 posted, all skipped: idempotency on camera. If you want, delete one Purchase in the QBO UI and re-run to show recovery.
6. **Reconcile (40s)** — Open Reconcile: green RECONCILED, every account matched to the cent, net profit 68,180 both sides. Done.
