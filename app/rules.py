"""Deterministic, sign-aware classification rules.

Each rule: (regex, required_sign, txn_type, account, confidence, rationale)
required_sign: +1 = money in only, -1 = money out only, 0 = either.

Order matters. Non-P&L categories and money-out categories are evaluated before
revenue keywords, because customer names and job descriptions frequently contain
words like "INSTALL", "SERVICE", or "OFFICE" (e.g. "PRECISION INSTALL SVCS" is a
subcontractor payment, "BEACON OFFICE SUITES" is a customer).
"""

import re

RULES = [
    # ---- Non-P&L first ----
    (r"TRANSFER (TO|FROM)|TAX RESERVE TRANSFER", 0, "transfer", None, 0.99,
     "Internal transfer between Operating Checking and Tax Reserve; excluded from P&L."),
    (r"OWNER CAPITAL|OWNER CONTRIBUTION", 1, "owner_contribution", "3000", 0.99,
     "Owner capital contribution; equity, not revenue."),
    (r"OWNER DISTRIBUTION|OWNER DRAW", -1, "owner_distribution", "3000", 0.99,
     "Owner distribution; equity, not an expense."),
    (r"MILWAUKEE COMMERCIAL TOOL|TOOL PACKAGE", -1, "fixed_asset", "1500", 0.97,
     "Commercial tool package is a capitalized fixed asset per company policy; excluded from P&L."),

    # ---- Contra-revenue ----
    (r"REFUND TO", -1, "refund", "4100", 0.98,
     "Customer refund; posted to contra-revenue (reduces revenue)."),

    # ---- Money out: operating expenses ----
    (r"ADP PAYROLL|GUSTO|PAYCHEX", -1, "expense", "6000", 0.98, "Payroll processor payment."),
    (r"\bRENT\b", -1, "expense", "6010", 0.97, "Rent payment."),
    (r"SHELL OIL|BP#|SPEEDWAY|EXXON|SUNOCO|CHEVRON|\bFUEL\b", -1, "expense", "6020",
     0.95, "Fuel purchase at a gas station."),
    (r"INTUIT|QUICKBOOKS|GOOGLE WORKSPACE|SERVICETITAN|ADOBE|JOBBER|SUBSCRIPTION|SOFTWARE",
     -1, "expense", "6030", 0.95, "Software / SaaS subscription."),
    (r"GOOGLE ADS|META ADS|FACEBOOK ADS|YELP|THUMBTACK|ANGI|ADVERT", -1, "expense", "6040",
     0.95, "Paid advertising / lead generation."),
    (r"HISCOX|INSURANCE|HARTFORD", -1, "expense", "6050", 0.96, "Business insurance premium."),
    (r"CON EDISON|VERIZON|COMCAST|PECO|NATIONAL GRID|UTILIT|T-MOBILE", -1, "expense", "6060",
     0.95, "Utilities (electricity / internet / phone)."),
    (r"\bCPA\b|CLEARLEDGER|ACCOUNTING|LEGAL|LAW OFFICE|BOOKKEEP", -1, "expense", "6070",
     0.95, "Accounting / professional services."),
    (r"MONTHLY SERVICE FEE|BANK FEE|SERVICE CHARGE|WIRE FEE|ANALYSIS FEE|NSF FEE",
     -1, "expense", "6080", 0.97, "Bank service charge."),
    (r"STAPLES|OFFICE DEPOT|USPS|OFFICE SUPPLIES", -1, "expense", "6090",
     0.94, "Office supplies / general administrative."),
    (r"FLEET AUTO CARE|AUTO REPAIR|TIRE|JIFFY LUBE|MIDAS|VEHICLE (SERVICE|REPAIR)",
     -1, "expense", "6100", 0.94, "Repair of business vehicle / equipment."),

    # ---- Money out: COGS ----
    # Supply houses (materials) before subcontractor keywords: "ABC PLUMBING SUPPLY"
    # is a materials vendor, not a plumber.
    (r"HOME ?DEPOT|LOWE.?S|FERGUSON|GRAINGER|SUPPLYHOUSE|PLUMBING SUPPLY|CES #|CITY ELECTRIC|FASTENAL|HD SUPPLY|SHERWIN",
     -1, "cogs", "5000", 0.95, "Materials purchased from a building-supply vendor for customer jobs."),
    (r"ELEC(TRICAL|\b)|PLBG|PLUMBING|HVAC|HANDYMAN|INSTALL SVCS|MECHANICAL|SUBCONTRACT",
     -1, "cogs", "5010", 0.93, "Payment to a trade subcontractor for customer-job labor."),

    # ---- Money in: revenue ----
    (r"MAINT(ENANCE)? PLAN|SERVICE PLAN", 1, "revenue", "4020", 0.96,
     "Recurring maintenance-plan receipt."),
    (r"INSTALL", 1, "revenue", "4010", 0.95,
     "Customer payment for an installation project."),
    (r"JOB \d|SERVICE \d|REPAIR \d|INV \d|PROJECT \d|ZELLE FROM|CHECK DEP|MOBILE DEPOSIT|ACH CREDIT|WIRE ",
     1, "revenue", "4000", 0.90,
     "Customer payment for repair / maintenance work."),
]

# Prefixes stripped when deriving a counterparty key for the corrections store
_PREFIX = re.compile(
    r"^(ACH CREDIT|ACH REFUND TO|ACH|MOBILE DEPOSIT|CHECK DEP(OSIT)?|ZELLE FROM|WIRE FROM|WIRE|"
    r"AUTO PAY|ONLINE TRANSFER (TO|FROM)|DEBIT|POS|CARD)\s+"
)
_TRAILER = re.compile(r"\s+(REF|JOB|INV|SERVICE|PROJECT|REPAIR|MAINT PLAN|SERVICE PLAN|INSTALL)?\s*[\d#-]*$")


def counterparty_key(description: str) -> str:
    """Stable key for a description, used for learned corrections.
    'ACH CREDIT BLUEBIRD PROPERTY MANAGEMENT INV 4100' -> 'BLUEBIRD PROPERTY MANAGEMENT'
    """
    d = re.sub(r"\s+", " ", description.upper().strip())
    d = _PREFIX.sub("", d)
    prev = None
    while prev != d:
        prev = d
        d = _TRAILER.sub("", d).strip()
        d = re.sub(r"\s+(APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)([-\s]\d+)?$", "", d)
    return d.strip() or description.upper().strip()


def apply_rules(description: str, amount: float):
    """Return (txn_type, account, confidence, rationale) or None."""
    d = description.upper()
    sign = 1 if amount > 0 else -1
    for pattern, req_sign, txn_type, account, conf, why in RULES:
        if (req_sign == 0 or req_sign == sign) and re.search(pattern, d):
            return txn_type, account, conf, why
    return None
