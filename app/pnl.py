"""Cash-basis P&L generation from classified transactions.

Included: transactions with status="classified" whose account is a P&L account.
Excluded by construction: duplicates, flagged rows, transfers, owner activity,
and fixed-asset purchases (their accounts/types are non-P&L).

Sign convention (internal): revenue amounts are stored as received (+),
refunds as paid (-), expenses/COGS as paid (-). For display, expense and COGS
sections are shown as positive costs.
"""

from collections import defaultdict

from . import coa
from .db import transactions

PERIODS = ["2026-04", "2026-05", "2026-06"]


def _pl_txns(month=None):
    q = {"status": "classified", "classification.account": {"$in": coa.PL_ACCOUNTS}}
    if month:
        q["txn_date"] = {"$gte": f"{month}-01", "$lte": f"{month}-31"}
    return list(transactions.find(q))


def build_pnl(months=None):
    """Return {months, sections, summary} for the requested months (default: all)."""
    months = months or PERIODS
    by_acct = defaultdict(lambda: defaultdict(float))
    for t in transactions.find({"status": "classified",
                                "classification.account": {"$in": coa.PL_ACCOUNTS}}):
        m = (t["txn_date"] or "")[:7]
        if m in months:
            by_acct[t["classification"]["account"]][m] += t["amount"]

    def section(accounts, flip_sign):
        rows = []
        for a in accounts:
            vals = {m: (-1 if flip_sign else 1) * round(by_acct[a].get(m, 0), 2) for m in months}
            total = round(sum(vals.values()), 2)
            if any(vals.values()):
                rows.append({"account": a, "name": coa.account_name(a),
                             "months": vals, "total": total})
        sec_months = {m: round(sum(r["months"][m] for r in rows), 2) for m in months}
        return rows, sec_months, round(sum(sec_months.values()), 2)

    rev_rows, rev_m, rev_t = section(coa.REVENUE_ACCOUNTS, flip_sign=False)
    ref_rows, ref_m, ref_t = section(coa.CONTRA_REVENUE_ACCOUNTS, flip_sign=False)
    cogs_rows, cogs_m, cogs_t = section(coa.COGS_ACCOUNTS, flip_sign=True)
    opex_rows, opex_m, opex_t = section(coa.OPEX_ACCOUNTS, flip_sign=True)

    net_rev_m = {m: round(rev_m[m] + ref_m[m], 2) for m in months}
    gp_m = {m: round(net_rev_m[m] - cogs_m[m], 2) for m in months}
    np_m = {m: round(gp_m[m] - opex_m[m], 2) for m in months}

    return {
        "months": months,
        "revenue": {"rows": rev_rows + ref_rows, "months": net_rev_m,
                    "total": round(rev_t + ref_t, 2)},
        "cogs": {"rows": cogs_rows, "months": cogs_m, "total": cogs_t},
        "gross_profit": {"months": gp_m, "total": round(rev_t + ref_t - cogs_t, 2)},
        "opex": {"rows": opex_rows, "months": opex_m, "total": opex_t},
        "net_profit": {"months": np_m, "total": round(rev_t + ref_t - cogs_t - opex_t, 2)},
    }


def account_detail(account, month=None):
    """Drill-down: the transactions behind one P&L line."""
    q = {"status": "classified", "classification.account": account}
    if month:
        q["txn_date"] = {"$gte": f"{month}-01", "$lte": f"{month}-31"}
    return list(transactions.find(q).sort("txn_date", 1))
