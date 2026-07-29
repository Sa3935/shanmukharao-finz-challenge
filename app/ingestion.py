"""Upload, column-mapping, normalization, duplicate detection, and flagging.

Design:
- The raw source row is stored verbatim in `raw_transactions` before any processing.
- A normalized record is created in `transactions`, linked to the raw row.
- Column mapping is configurable: the caller maps arbitrary source headers onto
  canonical fields, so any bank CSV/Excel export can be ingested.
- Duplicates: primary dedupe on (bank_account, bank_txn_id) when the source
  provides an ID; a content fingerprint (account|date|amount|normalized desc)
  always computed as a fallback for banks without stable IDs.
- Rows that cannot be normalized safely are stored with status="flagged" and an
  error list; they are excluded from classification, P&L, and sync — never
  silently dropped.
"""

import hashlib
import io
import re
import uuid
from datetime import datetime

import pandas as pd

from . import coa
from .classifier import classify
from .db import raw_transactions, transactions, uploads

CANONICAL_FIELDS = [
    ("txn_date", "Transaction date", True),
    ("amount", "Amount", True),
    ("description", "Description", True),
    ("bank_account", "Bank account", True),
    ("bank_txn_id", "Bank transaction ID", False),
    ("posted_date", "Posted date", False),
    ("currency", "Currency", False),
]

DATE_FORMATS = ["%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%m-%d-%Y", "%Y/%m/%d", "%b %d, %Y", "%d %b %Y"]


def read_source(filename: str, content: bytes) -> pd.DataFrame:
    """Read a CSV or Excel upload into a DataFrame of strings (raw preservation)."""
    if filename.lower().endswith((".xlsx", ".xls")):
        df = pd.read_excel(io.BytesIO(content), dtype=str)
        # The challenge workbook has a 3-row banner before headers; detect and skip.
        if "Transaction Date" not in df.columns:
            for skip in range(1, 6):
                trial = pd.read_excel(io.BytesIO(content), dtype=str, skiprows=skip)
                if any("date" in str(c).lower() for c in trial.columns):
                    df = trial
                    break
    else:
        df = pd.read_csv(io.BytesIO(content), dtype=str)
    df = df.dropna(how="all")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def suggest_mapping(columns):
    """Best-effort automatic header mapping the user can override in the UI."""
    hints = {
        "txn_date": ["transaction date", "date", "txn date", "trans date"],
        "posted_date": ["posted date", "post date", "settlement date"],
        "amount": ["amount", "amount (usd)", "value", "debit/credit"],
        "description": ["description", "memo", "details", "narrative", "payee"],
        "bank_account": ["bank account", "account", "account name"],
        "bank_txn_id": ["bank transaction id", "transaction id", "id", "reference", "fitid"],
        "currency": ["currency", "ccy"],
    }
    mapping = {}
    lower = {c.lower(): c for c in columns}
    for field, candidates in hints.items():
        for cand in candidates:
            if cand in lower and lower[cand] not in mapping.values():
                mapping[field] = lower[cand]
                break
    return mapping


def _parse_date(value):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = str(value).strip().split(" ")[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    try:  # last resort: pandas parser
        return pd.to_datetime(value).date().isoformat()
    except Exception:  # noqa: BLE001
        return None


def _parse_amount(value):
    if value is None:
        return None
    s = str(value).strip().replace("$", "").replace(",", "")
    if s.startswith("(") and s.endswith(")"):  # accounting negatives
        s = "-" + s[1:-1]
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def _norm_desc(value):
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip().upper()


def fingerprint(bank_acct, date, amount, desc):
    base = f"{bank_acct}|{date}|{amount}|{desc}"
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def ingest(filename: str, content: bytes, mapping: dict) -> dict:
    """Ingest one file with a confirmed column mapping. Returns a summary dict."""
    upload_id = str(uuid.uuid4())[:8]
    df = read_source(filename, content)
    stats = {"upload_id": upload_id, "file": filename, "rows": len(df),
             "ingested": 0, "duplicates": 0, "flagged": 0}

    for idx, row in df.iterrows():
        raw = {str(k): (None if pd.isna(v) else str(v)) for k, v in row.items()}
        raw_doc = {"upload_id": upload_id, "source_file": filename, "row_index": int(idx), "raw": raw}
        raw_id = raw_transactions.insert_one(raw_doc).inserted_id

        def field(name):
            col = mapping.get(name)
            return raw.get(col) if col else None

        errors = []
        txn_date = _parse_date(field("txn_date"))
        if not txn_date:
            errors.append(f"unparseable transaction date: {field('txn_date')!r}")
        amount = _parse_amount(field("amount"))
        if amount is None:
            errors.append(f"unparseable amount: {field('amount')!r}")
        elif amount == 0:
            errors.append("zero amount")
        desc = _norm_desc(field("description"))
        if not desc:
            errors.append("missing description")
        bank_raw = (field("bank_account") or "").strip().lower()
        bank_num = coa.BANK_ACCOUNT_MAP.get(bank_raw)
        if not bank_num:
            errors.append(f"unknown bank account: {field('bank_account')!r}")
        currency = (field("currency") or "USD").strip().upper()
        if currency != "USD":
            errors.append(f"unsupported currency: {currency}")

        doc = {
            "raw_id": raw_id, "upload_id": upload_id, "source_file": filename,
            "bank_txn_id": (field("bank_txn_id") or "").strip() or None,
            "txn_date": txn_date, "posted_date": _parse_date(field("posted_date")),
            "description_raw": field("description"), "description_norm": desc,
            "amount": amount, "currency": currency,
            "bank_account": bank_num, "bank_account_name": coa.account_name(bank_num) if bank_num else bank_raw,
            "sync": {"status": "not_synced", "qbo_id": None, "qbo_type": None, "error": None},
        }

        if errors:
            doc.update({"status": "flagged", "errors": errors})
            transactions.insert_one(doc)
            stats["flagged"] += 1
            continue

        doc["fingerprint"] = fingerprint(bank_num, txn_date, amount, desc)
        doc["dedupe_key"] = (f"{bank_num}|{doc['bank_txn_id']}" if doc["bank_txn_id"]
                            else doc["fingerprint"])

        # duplicate detection: same bank txn id OR same content fingerprint
        existing = transactions.find_one({
            "status": {"$ne": "duplicate"},
            "$or": [{"dedupe_key": doc["dedupe_key"]}, {"fingerprint": doc["fingerprint"]}],
        })
        if existing:
            doc.pop("dedupe_key", None)  # omit field entirely so the sparse unique index skips it
            doc.update({"status": "duplicate", "duplicate_of": existing["_id"]})
            transactions.insert_one(doc)
            stats["duplicates"] += 1
            continue

        cls = classify(doc)
        doc.update({
            "status": "classified",
            "classification": cls,
            "review": {"approved": cls["confidence"] >= 0.95 and cls["source"] in ("rule", "learned"),
                       "reviewed_by_user": False},
        })
        transactions.insert_one(doc)
        stats["ingested"] += 1

    uploads.insert_one({**stats, "at": datetime.utcnow().isoformat()})
    return stats
