from pymongo import MongoClient, ASCENDING
from . import config

_client = MongoClient(config.MONGO_URI)
db = _client[config.MONGO_DB]

# Collections
raw_transactions = db.raw_transactions          # verbatim source rows, never mutated
transactions = db.transactions                  # normalized + classified records
corrections = db.corrections                    # learned classification patterns
mappings = db.mappings                          # saved column-mapping presets
qbo_tokens = db.qbo_tokens                      # OAuth tokens (single doc)
qbo_accounts = db.qbo_accounts                  # QBO account name -> Id cache
uploads = db.uploads                            # upload batch metadata


def ensure_indexes():
    transactions.create_index([("dedupe_key", ASCENDING)], unique=True, sparse=True)
    transactions.create_index([("fingerprint", ASCENDING)])
    transactions.create_index([("txn_date", ASCENDING)])
    transactions.create_index([("status", ASCENDING)])
    corrections.create_index([("pattern", ASCENDING)], unique=True)
    raw_transactions.create_index([("upload_id", ASCENDING)])
