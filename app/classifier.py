"""Three-stage classifier.

1. Learned corrections (exact counterparty-key match from prior human review) — confidence 1.0
2. Deterministic sign-aware rules — confidence 0.90-0.99
3. Gemini fallback for anything unmatched — confidence as reported by the model

Every classification stores: txn_type, account, counterparty, confidence,
rationale, and source (learned | rule | gemini | manual).
"""

import json
from . import config, coa
from .db import corrections
from .rules import apply_rules, counterparty_key

_gemini_client = None


def _gemini():
    global _gemini_client
    if _gemini_client is None and config.GEMINI_API_KEY:
        from google import genai
        _gemini_client = genai.Client(api_key=config.GEMINI_API_KEY)
    return _gemini_client


GEMINI_PROMPT = """You are an accountant classifying a bank transaction for BrightFix Home
Services LLC, a US residential/commercial repair, maintenance, and installation company
(cash basis). Positive amount = money received, negative = money paid.

Chart of accounts (number: name):
{coa}

Rules:
- Customer receipts for repair/maintenance jobs -> 4000; installation projects -> 4010;
  recurring maintenance/service-plan receipts -> 4020.
- Customer refunds (money out) -> 4100 (contra-revenue).
- Materials from supply vendors -> 5000; subcontractor labor -> 5010.
- Payroll 6000, rent 6010, fuel/vehicle 6020, software 6030, marketing 6040,
  insurance 6050, utilities 6060, professional fees 6070, bank fees 6080,
  office/general 6090, repairs to business vehicles/equipment 6100.
- Owner contributions/distributions -> 3000 (type owner_contribution / owner_distribution).
- Commercial tool/equipment purchases -> 1500 (type fixed_asset).
- Transfers between company bank accounts -> type transfer, account null.

Transaction: date={date} amount={amount} bank_account={bank} description="{desc}"

Respond with ONLY a JSON object, no markdown fences:
{{"txn_type": "revenue|cogs|expense|refund|transfer|owner_contribution|owner_distribution|fixed_asset",
"account": "<4-digit account number or null>", "counterparty": "<name>",
"confidence": <0.0-1.0>, "rationale": "<one sentence>"}}"""


def classify_with_gemini(txn):
    client = _gemini()
    if client is None:
        return None
    coa_str = "\n".join(f"{n}: {a['name']}" for n, a in coa.ACCOUNTS.items())
    prompt = GEMINI_PROMPT.format(
        coa=coa_str, date=txn["txn_date"], amount=txn["amount"],
        bank=txn["bank_account_name"], desc=txn["description_norm"],
    )
    try:
        resp = client.models.generate_content(model=config.GEMINI_MODEL, contents=prompt)
        text = resp.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        out = json.loads(text)
        acct = out.get("account")
        if acct is not None and str(acct) not in coa.ACCOUNTS:
            return None  # model hallucinated an account; leave for human review
        return {
            "txn_type": out.get("txn_type", "unknown"),
            "account": str(acct) if acct else None,
            "counterparty": out.get("counterparty", ""),
            "confidence": float(out.get("confidence", 0.5)),
            "rationale": out.get("rationale", ""),
            "source": "gemini",
        }
    except Exception as e:  # noqa: BLE001 - any API/parse failure -> needs review
        return {"txn_type": "unknown", "account": None, "counterparty": "",
                "confidence": 0.0, "rationale": f"Gemini classification failed: {e}",
                "source": "gemini_error"}


def classify(txn):
    """Return classification dict for a normalized transaction."""
    key = counterparty_key(txn["description_norm"])

    # 1. learned corrections
    learned = corrections.find_one({"pattern": key, "sign": 1 if txn["amount"] > 0 else -1})
    if learned:
        return {
            "txn_type": learned["txn_type"], "account": learned["account"],
            "counterparty": key.title(), "confidence": 1.0,
            "rationale": "Matches a pattern previously approved by the reviewer.",
            "source": "learned",
        }

    # 2. deterministic rules
    hit = apply_rules(txn["description_norm"], txn["amount"])
    if hit:
        txn_type, account, conf, why = hit
        return {"txn_type": txn_type, "account": account, "counterparty": key.title(),
                "confidence": conf, "rationale": why, "source": "rule"}

    # 3. Gemini fallback
    g = classify_with_gemini(txn)
    if g:
        g.setdefault("counterparty", key.title())
        return g

    return {"txn_type": "unknown", "account": None, "counterparty": key.title(),
            "confidence": 0.0, "rationale": "No rule matched and Gemini is not configured.",
            "source": "none"}


def record_correction(txn, txn_type, account):
    """Persist a human correction so the pattern classifies consistently next time."""
    key = counterparty_key(txn["description_norm"])
    corrections.update_one(
        {"pattern": key, "sign": 1 if txn["amount"] > 0 else -1},
        {"$set": {"txn_type": txn_type, "account": account}},
        upsert=True,
    )
