"""Pull the QBO cash-basis P&L report and reconcile it against the internal P&L.

The QBO report JSON is a nested row tree; account rows carry a ColData entry
with the account id/name and one value column per month plus a total. We flatten
that tree, map QBO account names back to our account numbers, and compare every
P&L account and net profit for each month and the full period.

Sign normalization: QBO reports income and expense sections as positive numbers.
Internally, expenses are negative cash amounts. We compare in "report space":
income as earned (+), refunds negative within income, COGS/expenses positive.
"""

from .. import coa
from ..db import transactions
from ..pnl import build_pnl
from .client import report_pnl

_NAME_TO_NUM = {meta["name"].strip().lower(): num for num, meta in coa.ACCOUNTS.items()}


def _flatten(rows, out):
    for row in rows.get("Row", []):
        if row.get("type") == "Data" and "ColData" in row:
            col = row["ColData"]
            name = col[0].get("value", "").strip()
            num = _NAME_TO_NUM.get(name.lower())
            if num:
                vals = []
                for c in col[1:]:
                    try:
                        vals.append(float(c.get("value") or 0))
                    except ValueError:
                        vals.append(0.0)
                out[num] = vals
        if "Rows" in row:
            _flatten(row["Rows"], out)
        if "Summary" in row and "Header" in row:
            pass  # section summaries recomputed from account rows
    return out


def _month_columns(report):
    cols = []
    for c in report.get("Columns", {}).get("Column", []):
        title = c.get("ColTitle", "")
        meta = {m.get("Name"): m.get("Value") for m in c.get("MetaData", [])}
        if meta.get("StartDate"):
            cols.append(meta["StartDate"][:7])
        elif title.lower() == "total":
            cols.append("TOTAL")
    return cols


def reconcile(start="2026-04-01", end="2026-06-30"):
    report = report_pnl(start, end, summarize_by="Month")
    qbo_by_acct = _flatten(report.get("Rows", {}), {})
    months = [c for c in _month_columns(report) if c != "TOTAL"]

    internal = build_pnl()
    app_months = internal["months"]

    # internal amounts in report space
    app_vals = {}
    for sec, flip in (("revenue", False), ("cogs", True), ("opex", True)):
        for row in internal[sec]["rows"]:
            app_vals[row["account"]] = {
                "months": {m: row["months"][m] for m in app_months},
                "total": row["total"],
            }

    lines = []
    all_accts = sorted(set(app_vals) | set(qbo_by_acct))
    for num in all_accts:
        app = app_vals.get(num, {"months": {m: 0.0 for m in app_months}, "total": 0.0})
        qbo_raw = qbo_by_acct.get(num, [0.0] * (len(months) + 1))
        qbo_months = {m: qbo_raw[i] if i < len(qbo_raw) else 0.0 for i, m in enumerate(months)}
        qbo_total = qbo_raw[-1] if qbo_raw else 0.0
        # QBO reports refunds (income section) as negative already; expenses positive.
        month_rows = []
        for m in app_months:
            a = app["months"].get(m, 0.0)
            q = qbo_months.get(m, 0.0)
            month_rows.append({"month": m, "app": a, "qbo": q, "diff": round(a - q, 2)})
        diff_total = round(app["total"] - qbo_total, 2)
        status = "matched" if all(abs(r["diff"]) < 0.01 for r in month_rows) and abs(diff_total) < 0.01 else "mismatch"
        lines.append({
            "account": num, "name": coa.account_name(num), "months": month_rows,
            "app_total": app["total"], "qbo_total": qbo_total,
            "diff": diff_total, "status": status,
            "explanation": "" if status == "matched" else _explain(num),
        })

    app_np = internal["net_profit"]
    qbo_np_months = {m: sum(
        (qbo_by_acct.get(n, [0.0] * (len(months) + 1))[i] if i < len(qbo_by_acct.get(n, [])) else 0.0)
        * (1 if n.startswith("4") else -1)
        for n in coa.PL_ACCOUNTS) for i, m in enumerate(months)}
    qbo_np_total = round(sum(qbo_np_months.values()), 2)
    net = {
        "months": [{"month": m, "app": app_np["months"].get(m, 0.0),
                    "qbo": round(qbo_np_months.get(m, 0.0), 2),
                    "diff": round(app_np["months"].get(m, 0.0) - qbo_np_months.get(m, 0.0), 2)}
                   for m in app_months],
        "app_total": app_np["total"], "qbo_total": qbo_np_total,
        "diff": round(app_np["total"] - qbo_np_total, 2),
    }
    net["status"] = "matched" if abs(net["diff"]) < 0.01 and all(abs(r["diff"]) < 0.01 for r in net["months"]) else "mismatch"

    overall = "RECONCILED" if all(l["status"] == "matched" for l in lines) and net["status"] == "matched" else "MISMATCH"
    return {"lines": lines, "net_profit": net, "overall": overall, "months": app_months}


def _explain(account):
    """Heuristic explanation for a mismatched account."""
    unsynced = transactions.count_documents({
        "status": "classified", "classification.account": account,
        "sync.status": {"$ne": "synced"}})
    failed = transactions.count_documents({
        "status": "classified", "classification.account": account,
        "sync.status": "failed"})
    if failed:
        return f"{failed} transaction(s) failed to sync — retry from the Sync page."
    if unsynced:
        return f"{unsynced} transaction(s) not yet synced (pending approval or sync run)."
    return ("Amounts differ despite full sync — check for a transaction posted to a "
            "different account in QBO or edited directly in the sandbox.")
