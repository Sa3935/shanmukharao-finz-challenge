"""Thin QuickBooks Online v3 API wrapper with retry on transient failures."""

import time

import requests

from .. import config, coa
from ..db import qbo_accounts
from .auth import get_token


class QBOError(Exception):
    pass


def _request(method, path, retries=2, **kwargs):
    token, realm = get_token()
    if not token:
        raise QBOError("Not connected to QuickBooks. Use Connect to QBO first.")
    url = f"{config.QBO_BASE}/v3/company/{realm}{path}"
    params = kwargs.pop("params", {})
    params["minorversion"] = config.QBO_MINOR_VERSION
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json",
               "Content-Type": "application/json"}
    last = None
    for attempt in range(retries + 1):
        try:
            resp = requests.request(method, url, headers=headers, params=params,
                                    timeout=45, **kwargs)
        except requests.RequestException as e:
            last = QBOError(f"Network error: {e}")
            time.sleep(1.5 * (attempt + 1))
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            last = QBOError(f"HTTP {resp.status_code}: {resp.text[:300]}")
            time.sleep(2 * (attempt + 1))
            continue
        if resp.status_code >= 400:
            raise QBOError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        return resp.json()
    raise last or QBOError("Unknown QBO error")


def query(q):
    return _request("GET", "/query", params={"query": q})


def create(entity, payload):
    return _request("POST", f"/{entity.lower()}", json=payload)


def report_pnl(start_date, end_date, summarize_by="Month"):
    return _request("GET", "/reports/ProfitAndLoss", params={
        "start_date": start_date, "end_date": end_date,
        "accounting_method": "Cash", "summarize_column_by": summarize_by,
    })


def load_account_map(refresh=False):
    """Map our account numbers -> QBO account Ids, matching on account name."""
    if not refresh:
        cached = {d["num"]: d for d in qbo_accounts.find()}
        if len(cached) >= len(coa.ACCOUNTS) - 2:
            return {n: d["qbo_id"] for n, d in cached.items()}

    data = query("select Id, Name, AccountType from Account maxresults 1000")
    by_name = {a["Name"].strip().lower(): a for a in data.get("QueryResponse", {}).get("Account", [])}
    mapping = {}
    missing = []
    for num, meta in coa.ACCOUNTS.items():
        hit = by_name.get(meta["name"].strip().lower())
        if hit:
            mapping[num] = hit["Id"]
            qbo_accounts.update_one({"num": num}, {"$set": {
                "num": num, "name": meta["name"], "qbo_id": hit["Id"],
                "qbo_type": hit.get("AccountType")}}, upsert=True)
        else:
            missing.append(f"{num} {meta['name']}")
    if missing:
        raise QBOError("Accounts missing in the QBO sandbox (create them to match the "
                       "chart of accounts exactly): " + ", ".join(missing))
    return mapping
