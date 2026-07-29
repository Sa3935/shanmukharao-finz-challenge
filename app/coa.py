"""Chart of accounts from the challenge dataset (QBO Chart of Accounts tab)."""

ACCOUNTS = {
    "1000": {"name": "Operating Checking", "type": "Bank", "detail": "Checking", "statement": "BS"},
    "1010": {"name": "Tax Reserve", "type": "Bank", "detail": "Savings", "statement": "BS"},
    "1500": {"name": "Tools & Equipment", "type": "Fixed Asset", "detail": "MachineryAndEquipment", "statement": "BS"},
    "3000": {"name": "Owner's Equity", "type": "Equity", "detail": "OwnersEquity", "statement": "BS"},
    "4000": {"name": "Repair Service Revenue", "type": "Income", "detail": "ServiceFeeIncome", "statement": "PL"},
    "4010": {"name": "Installation Revenue", "type": "Income", "detail": "ServiceFeeIncome", "statement": "PL"},
    "4020": {"name": "Maintenance Plan Revenue", "type": "Income", "detail": "ServiceFeeIncome", "statement": "PL"},
    "4100": {"name": "Customer Refunds", "type": "Income", "detail": "DiscountsRefundsGiven", "statement": "PL"},
    "5000": {"name": "Materials & Supplies", "type": "Cost of Goods Sold", "detail": "SuppliesMaterialsCogs", "statement": "PL"},
    "5010": {"name": "Subcontractor Costs", "type": "Cost of Goods Sold", "detail": "CostOfLabor", "statement": "PL"},
    "6000": {"name": "Payroll Expense", "type": "Expense", "detail": "PayrollExpenses", "statement": "PL"},
    "6010": {"name": "Rent Expense", "type": "Expense", "detail": "RentOrLeaseOfBuildings", "statement": "PL"},
    "6020": {"name": "Vehicle & Fuel", "type": "Expense", "detail": "Auto", "statement": "PL"},
    "6030": {"name": "Software & Subscriptions", "type": "Expense", "detail": "DuesSubscriptions", "statement": "PL"},
    "6040": {"name": "Marketing & Advertising", "type": "Expense", "detail": "AdvertisingPromotional", "statement": "PL"},
    "6050": {"name": "Insurance Expense", "type": "Expense", "detail": "Insurance", "statement": "PL"},
    "6060": {"name": "Utilities", "type": "Expense", "detail": "Utilities", "statement": "PL"},
    "6070": {"name": "Professional Fees", "type": "Expense", "detail": "LegalProfessionalFees", "statement": "PL"},
    "6080": {"name": "Bank Fees", "type": "Expense", "detail": "BankCharges", "statement": "PL"},
    "6090": {"name": "Office & General", "type": "Expense", "detail": "OfficeGeneralAdministrativeExpenses", "statement": "PL"},
    "6100": {"name": "Repairs & Maintenance", "type": "Expense", "detail": "RepairMaintenance", "statement": "PL"},
}

REVENUE_ACCOUNTS = ["4000", "4010", "4020"]
CONTRA_REVENUE_ACCOUNTS = ["4100"]
COGS_ACCOUNTS = ["5000", "5010"]
OPEX_ACCOUNTS = [a for a in ACCOUNTS if a.startswith("6")]
PL_ACCOUNTS = REVENUE_ACCOUNTS + CONTRA_REVENUE_ACCOUNTS + COGS_ACCOUNTS + OPEX_ACCOUNTS

BANK_ACCOUNT_MAP = {
    "operating checking": "1000",
    "tax reserve": "1010",
}


def account_name(num):
    return ACCOUNTS[num]["name"] if num in ACCOUNTS else num


def pl_account_options():
    """Options for the review dropdown: every postable target."""
    return [(n, f"{n} · {ACCOUNTS[n]['name']}") for n in ACCOUNTS if n not in ("1000", "1010")]
