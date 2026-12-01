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
        "paid_date": ("date", False), "currency": ("str", False), "payment_status": ("str", False),
    },
    "reps": {
        "rep_id": ("str", True), "pod": ("str", True), "role": ("str", True),
        "start_date": ("date", True), "end_date": ("date", False), "annual_quota": ("num", True),
    },
    "installed_base": {
        "account_id": ("str", True), "sku": ("str", True), "start_date": ("date", True),
        "arr": ("num", False), "currency": ("str", False),
    },
    "activities": {
        "account_id": ("str", True), "activity_date": ("date", True), "channel": ("str", True),
        "outcome": ("str", False), "opp_id": ("str", False),
    },
    # ---- alternative-schema entities (all optional; see core/pipeline/derive.py) ----
    "finance_aggregate": {   # finance bookings summarised by month x pod x motion (no deal IDs)
        "month": ("date", True), "pod": ("str", True), "motion": ("str", True),
        "amount": ("num", True), "currency": ("str", False),
    },
    "rep_targets": {         # monthly quota/target per rep (already ramped by the business)
        "rep_id": ("str", True), "month": ("date", True), "target": ("num", True),
        "pod": ("str", False), "role": ("str", False), "currency": ("str", False),
    },
    "hiring_plan": {         # replaces capacity.planned_hires in business_rules when provided
        "pod": ("str", True), "role": ("str", True), "start_date": ("date", True),
        "count": ("int", True), "annual_quota": ("num", True), "currency": ("str", False),
    },
    "ramp": {                # replaces capacity.ramp_curve when provided (month 1..n productivity)
        "month_index": ("int", True), "productivity": ("float", True),
    },
    "deal_line_items": {     # deal products; used to derive the installed base from won deals
        "opp_id": ("str", True), "sku": ("str", True), "amount": ("num", False), "currency": ("str", False),
    },
}

REQUIRED_ENTITIES = ["accounts", "opportunities", "finance_bookings", "invoices", "reps"]
OPTIONAL_ENTITIES = ["stage_history", "installed_base", "activities", "finance_aggregate", "rep_targets",
                     "hiring_plan", "ramp", "deal_line_items"]

# A required entity may be absent when an alternative is mapped (or a derivation is switched on).
ALTERNATIVES = {
    "finance_bookings": "finance_aggregate",   # aggregate reconciliation instead of deal-level
    "accounts": "derive.accounts_from_deals",
    "reps": "derive.reps_from_targets",
}
# Required fields that may be left unmapped because they are derived (entity, field) -> how.
DERIVABLE_FIELDS = {
    ("activities", "account_id"): "joined from opportunities via activities.opp_id",
    ("reps", "annual_quota"): "sum of rep_targets within the fiscal year",
}

PRIMARY_KEYS = {
    "accounts": ["account_id"], "opportunities": ["opp_id"], "finance_bookings": ["booking_id"],
    "invoices": ["invoice_id"], "reps": ["rep_id"], "finance_aggregate": ["month", "pod", "motion"],
    "rep_targets": ["rep_id", "month"], "ramp": ["month_index"],
}


def required_fields(entity):
    return [f for f, (_, req) in SCHEMA[entity].items() if req]


def norm(name):
    """Normalise a column name for exact (not fuzzy) suggestion matching."""
    return "".join(ch for ch in str(name).lower() if ch.isalnum())
