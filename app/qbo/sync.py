"""Idempotent sync of approved transactions to QuickBooks Online.

Posting model (documented accounting decisions):
- Money in (revenue, owner contribution): Deposit into the bank account, with a
  line posting to the income/equity account. Cash-basis P&L picks up income on
  the deposit date, matching bank reality.
- Money out (expenses, COGS, refunds, owner distributions, fixed assets):
  Purchase (PaymentType=Check) from the bank account, line posting to the target
  account. A Purchase line pointed at the 4100 income account debits revenue,
  which is exactly how a cash-basis customer refund should present (contra-revenue).
- Transfers: a single QBO Transfer entity per pair of legs (posted from the
  outflow leg; the matching inflow leg is marked covered_by_transfer and never
  posted separately, which would double-count).

Duplicate-posting prevention (two layers):
1. Application ledger: every txn stores sync.status and sync.qbo_id; only
   not_synced/failed txns are ever posted.
2. QBO side: DocNumber is set to the bank transaction ID (or fingerprint), and
   before posting we query QBO for an existing txn with that DocNumber; if found,
   we adopt its Id instead of creating a duplicate. This makes re-runs and
   crash-recovery safe.
"""

from datetime import datetime

from .. import coa
from ..db import transactions
from .client import QBOError, create, load_account_map, query


def _doc_number(txn):
    return (txn.get("bank_txn_id") or txn["fingerprint"])[:21]


def _existing_qbo_id(entity, doc_number):
    try:
        data = query(f"select Id from {entity} where DocNumber = '{doc_number}'")
        rows = data.get("QueryResponse", {}).get(entity, [])
        return rows[0]["Id"] if rows else None
    except QBOError:
        return None


def _mark(txn, status, qbo_id=None, qbo_type=None, error=None):
    transactions.update_one({"_id": txn["_id"]}, {"$set": {"sync": {
        "status": status, "qbo_id": qbo_id, "qbo_type": qbo_type,
        "error": error, "at": datetime.utcnow().isoformat()}}})


def _pair_transfers(pending):
    """Match transfer legs by (date, |amount|) across the two bank accounts."""
    outs = [t for t in pending if t["amount"] < 0]
    ins = {(t["txn_date"], round(t["amount"], 2)): t for t in pending if t["amount"] > 0}
    pairs, unmatched = [], []
    for o in outs:
        key = (o["txn_date"], round(-o["amount"], 2))
        if key in ins:
            pairs.append((o, ins.pop(key)))
        else:
            unmatched.append(o)
    unmatched.extend(ins.values())
    return pairs, unmatched


def sync_approved():
    """Post all approved, unsynced transactions. Returns a summary."""
    acct_map = load_account_map()
    summary = {"posted": 0, "skipped_already_synced": 0, "failed": 0, "details": []}

    eligible = list(transactions.find({
        "status": "classified",
        "review.approved": True,
        "sync.status": {"$in": ["not_synced", "failed"]},
    }).sort("txn_date", 1))

    transfers = [t for t in eligible if t["classification"]["txn_type"] == "transfer"]
    others = [t for t in eligible if t["classification"]["txn_type"] != "transfer"]

    # --- non-transfer transactions ---
    for txn in others:
        cls = txn["classification"]
        bank_id = acct_map[txn["bank_account"]]
        target_id = acct_map[cls["account"]]
        doc_no = _doc_number(txn)
        note = f"Finz sync {txn.get('bank_txn_id') or txn['fingerprint']} | {txn['description_norm'][:120]}"
        try:
            if txn["amount"] > 0:
                entity, payload = "Deposit", {
                    "TxnDate": txn["txn_date"], "DocNumber": doc_no, "PrivateNote": note,
                    "DepositToAccountRef": {"value": bank_id},
                    "Line": [{"Amount": round(txn["amount"], 2),
                              "DetailType": "DepositLineDetail",
                              "DepositLineDetail": {"AccountRef": {"value": target_id}}}],
                }
            else:
                entity, payload = "Purchase", {
                    "TxnDate": txn["txn_date"], "DocNumber": doc_no, "PrivateNote": note,
                    "PaymentType": "Check",
                    "AccountRef": {"value": bank_id},
                    "Line": [{"Amount": round(-txn["amount"], 2),
                              "DetailType": "AccountBasedExpenseLineDetail",
                              "AccountBasedExpenseLineDetail": {"AccountRef": {"value": target_id}}}],
                }
            existing = _existing_qbo_id(entity, doc_no)
            if existing:
                _mark(txn, "synced", existing, entity)
                summary["skipped_already_synced"] += 1
                continue
            resp = create(entity, payload)
            qbo_id = resp[entity]["Id"]
            _mark(txn, "synced", qbo_id, entity)
            summary["posted"] += 1
        except QBOError as e:
            _mark(txn, "failed", error=str(e))
            summary["failed"] += 1
            summary["details"].append({"txn": txn.get("bank_txn_id"), "error": str(e)})

    # --- transfers, one QBO Transfer per pair ---
    pairs, unmatched = _pair_transfers(transfers)
    for out_leg, in_leg in pairs:
        doc_no = _doc_number(out_leg)
        try:
            # Transfer has no DocNumber field; existence check by date + amount.
            data = query(f"select Id, Amount from Transfer where TxnDate = '{out_leg['txn_date']}'")
            existing = None
            for row in data.get("QueryResponse", {}).get("Transfer", []):
                if abs(float(row.get("Amount", 0)) - (-out_leg["amount"])) < 0.005:
                    existing = row["Id"]
                    break
            if existing:
                qbo_id = existing
                summary["skipped_already_synced"] += 1
            else:
                resp = create("Transfer", {
                    "TxnDate": out_leg["txn_date"],
                    "Amount": round(-out_leg["amount"], 2),
                    "FromAccountRef": {"value": acct_map[out_leg["bank_account"]]},
                    "ToAccountRef": {"value": acct_map[in_leg["bank_account"]]},
                    "PrivateNote": f"Finz sync {doc_no}",
                })
                qbo_id = resp["Transfer"]["Id"]
                summary["posted"] += 1
            _mark(out_leg, "synced", qbo_id, "Transfer")
            _mark(in_leg, "synced", qbo_id, "Transfer (paired leg)")
        except QBOError as e:
            _mark(out_leg, "failed", error=str(e))
            summary["failed"] += 1
            summary["details"].append({"txn": out_leg.get("bank_txn_id"), "error": str(e)})
    for t in unmatched:
        _mark(t, "failed", error="Transfer leg has no matching counter-leg; review before posting.")
        summary["failed"] += 1
        summary["details"].append({"txn": t.get("bank_txn_id"),
                                   "error": "unmatched transfer leg"})
    return summary
