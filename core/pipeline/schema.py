"""Canonical schema. Pure Python - no Django import, usable by the standalone inspector."""

# field -> (type, required). types: str, date, num, bool
SCHEMA = {
    "accounts": {
        "account_id": ("str", True), "account_name": ("str", True), "pod": ("str", True),
        "industry": ("str", False), "segment": ("str", False), "employee_band": ("str", False),
        "region": ("str", False),
    },
    "opportunities": {
        "opp_id": ("str", True), "account_id": ("str", True), "pod": ("str", True),
        "owner_rep_id": ("str", False), "opp_type": ("str", True), "sku": ("str", True),
        "stage": ("str", True), "amount": ("num", True), "currency": ("str", False),
        "created_date": ("date", True), "close_date": ("date", True), "source": ("str", False),
    },
    "stage_history": {
        "opp_id": ("str", True), "stage": ("str", True), "entered_date": ("date", True),
    },
    "finance_bookings": {
        "booking_id": ("str", True), "crm_opp_id": ("str", False), "account_id": ("str", True),
        "booking_date": ("date", True), "amount": ("num", True), "currency": ("str", False),
    },
    "invoices": {
        "invoice_id": ("str", True), "account_id": ("str", True), "invoice_date": ("date", True),
        "due_date": ("date", True), "amount": ("num", True), "paid_amount": ("num", False),
        "paid_date": ("date", False),
    },
    "reps": {
        "rep_id": ("str", True), "pod": ("str", True), "role": ("str", True),
        "start_date": ("date", True), "end_date": ("date", False), "annual_quota": ("num", True),
    },
    "installed_base": {
        "account_id": ("str", True), "sku": ("str", True), "start_date": ("date", True),
        "arr": ("num", False),
    },
    "activities": {
        "account_id": ("str", True), "activity_date": ("date", True), "channel": ("str", True),
        "outcome": ("str", False),
    },
}

REQUIRED_ENTITIES = ["accounts", "opportunities", "finance_bookings", "invoices", "reps"]
OPTIONAL_ENTITIES = ["stage_history", "installed_base", "activities"]

PRIMARY_KEYS = {
    "accounts": ["account_id"], "opportunities": ["opp_id"], "finance_bookings": ["booking_id"],
    "invoices": ["invoice_id"], "reps": ["rep_id"],
}


def required_fields(entity):
    return [f for f, (_, req) in SCHEMA[entity].items() if req]


def norm(name):
    """Normalise a column name for exact (not fuzzy) suggestion matching."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())
