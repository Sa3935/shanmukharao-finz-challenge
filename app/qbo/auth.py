"""QuickBooks Online OAuth2 (authorization code flow) with token persistence."""

import base64
import time
import urllib.parse

import requests

from .. import config
from ..db import qbo_tokens

SCOPE = "com.intuit.quickbooks.accounting"


def authorize_url(state="finz"):
    params = {
        "client_id": config.QBO_CLIENT_ID,
        "response_type": "code",
        "scope": SCOPE,
        "redirect_uri": config.QBO_REDIRECT_URI,
        "state": state,
    }
    return f"{config.QBO_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _basic_auth():
    creds = f"{config.QBO_CLIENT_ID}:{config.QBO_CLIENT_SECRET}"
    return "Basic " + base64.b64encode(creds.encode()).decode()


def exchange_code(code, realm_id):
    resp = requests.post(
        config.QBO_TOKEN_URL,
        headers={"Authorization": _basic_auth(), "Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "authorization_code", "code": code,
              "redirect_uri": config.QBO_REDIRECT_URI},
        timeout=30,
    )
    resp.raise_for_status()
    _save(resp.json(), realm_id)


def _save(token, realm_id=None):
    doc = {
        "access_token": token["access_token"],
        "refresh_token": token["refresh_token"],
        "expires_at": time.time() + token.get("expires_in", 3600) - 60,
    }
    if realm_id:
        doc["realm_id"] = realm_id
    qbo_tokens.update_one({"_id": "qbo"}, {"$set": doc}, upsert=True)


def get_token():
    """Return (access_token, realm_id), refreshing if expired. None if not connected."""
    doc = qbo_tokens.find_one({"_id": "qbo"})
    if not doc:
        return None, None
    if time.time() >= doc["expires_at"]:
        resp = requests.post(
            config.QBO_TOKEN_URL,
            headers={"Authorization": _basic_auth(), "Accept": "application/json",
                     "Content-Type": "application/x-www-form-urlencoded"},
            data={"grant_type": "refresh_token", "refresh_token": doc["refresh_token"]},
            timeout=30,
        )
        resp.raise_for_status()
        _save(resp.json())
        doc = qbo_tokens.find_one({"_id": "qbo"})
    return doc["access_token"], doc.get("realm_id")


def is_connected():
    token, realm = get_token() if qbo_tokens.find_one({"_id": "qbo"}) else (None, None)
    return bool(token and realm)
