"""Create the 21 BrightFix chart-of-accounts entries in the QBO sandbox via the API.

Idempotent: accounts that already exist (by name) are skipped. If Intuit rejects an
AccountSubType, the account is retried without one (QBO then applies its default).

Prerequisite: the app must be connected to QBO once (Connect button in the UI),
so OAuth tokens exist in Mongo.

Usage:  python scripts/create_qbo_accounts.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import coa                              # noqa: E402
from app.qbo.client import QBOError, create, query  # noqa: E402

# Our detail labels -> QBO AccountSubType enum values
SUBTYPE = {
    "Checking": "Checking",
    "Savings": "Savings",
    "MachineryAndEquipment": "MachineryAndEquipment",
    "OwnersEquity": "OwnersEquity",
    "ServiceFeeIncome": "ServiceFeeIncome",
    "DiscountsRefundsGiven": "DiscountsRefundsGiven",
    "SuppliesMaterialsCogs": "SuppliesMaterialsCogs",
    "CostOfLabor": "CostOfLaborCos",
    "PayrollExpenses": "PayrollExpenses",
    "RentOrLeaseOfBuildings": "RentOrLeaseOfBuildings",
    "Auto": "Auto",
    "DuesSubscriptions": "DuesSubscriptions",
    "AdvertisingPromotional": "AdvertisingPromotional",
    "Insurance": "Insurance",
    "Utilities": "Utilities",
    "LegalProfessionalFees": "LegalProfessionalFees",
    "BankCharges": "BankCharges",
    "OfficeGeneralAdministrativeExpenses": "OfficeGeneralAdministrativeExpenses",
    "RepairMaintenance": "RepairMaintenance",
}


def existing_names():
    data = query("select Name from Account maxresults 1000")
    return {a["Name"].strip().lower()
            for a in data.get("QueryResponse", {}).get("Account", [])}


def main():
    have = existing_names()
    made = skipped = failed = 0
    for num, meta in coa.ACCOUNTS.items():
        name = meta["name"]
        if name.strip().lower() in have:
            print(f"  = {num} {name} (exists)")
            skipped += 1
            continue
        payload = {"Name": name, "AccountType": meta["type"]}
        sub = SUBTYPE.get(meta["detail"])
        if sub:
            payload["AccountSubType"] = sub
        try:
            create("Account", payload)
            print(f"  + {num} {name}")
            made += 1
        except QBOError as e:
            if "AccountSubType" in payload:
                try:  # retry letting QBO pick the default subtype
                    del payload["AccountSubType"]
                    create("Account", payload)
                    print(f"  + {num} {name} (default subtype)")
                    made += 1
                    continue
                except QBOError as e2:
                    e = e2
            print(f"  ! {num} {name} FAILED: {e}")
            failed += 1
    print(f"\nCreated {made}, skipped {skipped} existing, failed {failed}.")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
