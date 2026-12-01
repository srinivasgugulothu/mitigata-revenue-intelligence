"""Deterministic SYNTHETIC data generator. No real companies, people or results.

Account names are 'Account SYN-####'. Latent propensities are generator design choices,
so any model lift measured on this data is illustrative only.
"""
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

PODS = ["Pod-North", "Pod-South", "Pod-West", "Pod-Central"]
SKUS = ["CRQ", "VAPT", "MDR", "CloudSec", "GRC", "Awareness"]
SKU_PRICE = {"CRQ": 0.9, "VAPT": 0.35, "MDR": 1.2, "CloudSec": 0.7, "GRC": 0.5, "Awareness": 0.2}  # Cr medians
# affinity: owning key SKU raises chance of buying value SKU
AFFINITY = {("MDR", "CloudSec"): 2.0, ("VAPT", "CRQ"): 1.8, ("GRC", "CRQ"): 2.2, ("VAPT", "MDR"): 1.5,
            ("CloudSec", "MDR"): 1.4, ("Awareness", "GRC"): 1.6}
INDUSTRIES = ["BFSI", "Manufacturing", "IT/ITES", "Healthcare", "Retail", "Energy", "Government"]
IND_FIT = {"BFSI": 1.4, "Manufacturing": 1.0, "IT/ITES": 1.2, "Healthcare": 1.1, "Retail": 0.8,
           "Energy": 0.9, "Government": 0.6}
STAGES_OPEN = ["Prospecting", "Qualified", "Proposal", "Negotiation", "Commit"]
STAGE_FRAC = [0.0, 0.15, 0.40, 0.65, 0.85]
CR = 1e7
START = date(2025, 4, 1)
CUTOFF = date(2026, 10, 31)


def _d(x):
    return x.isoformat()


def generate(out_dir, seed=42, n_accounts=700, scale=1.0):
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # ---------- accounts ----------
    acc = []
    for i in range(1, n_accounts + 1):
        ind = INDUSTRIES[rng.integers(len(INDUSTRIES))]
        seg = "Enterprise" if rng.random() < 0.45 else "Mid-Market"
        acc.append({
            "account_id": f"SYN-A{i:04d}", "account_name": f"Account SYN-{i:04d}",
            "pod": PODS[rng.integers(len(PODS))], "industry": ind, "segment": seg,
            "employee_band": rng.choice(["1k-5k", "5k-20k", "20k+"] if seg == "Enterprise" else ["200-500", "500-1k"]),
            "region": rng.choice(["North", "South", "West", "East"]),
            "_icp": IND_FIT[ind] * (1.25 if seg == "Enterprise" else 1.0) * rng.lognormal(0, 0.25),
            "_prop": rng.lognormal(0, 0.6),  # latent expansion propensity
        })
    accdf = pd.DataFrame(acc)
    prop = dict(zip(accdf.account_id, accdf._prop))
    icp = dict(zip(accdf.account_id, accdf._icp))
    pod_of = dict(zip(accdf.account_id, accdf.pod))

    # ---------- reps ----------
    reps = []
    k = 0
    for p in PODS:
        for role, n, q in (("AE", 7, 12.0), ("AM", 3, 9.0)):
            for j in range(n):
                k += 1
                start = date(2023, 1, 1) + timedelta(days=int(rng.integers(0, 700)))
                if j == n - 1 and role == "AE":
                    start = date(2026, 8, 1) + timedelta(days=int(rng.integers(0, 60)))  # ramping hire
                end = None
                if k == 5:
                    end = date(2026, 6, 30)  # one leaver
                reps.append({"rep_id": f"SYN-R{k:03d}", "pod": p, "role": role, "start_date": start,
                             "end_date": end, "annual_quota": q * CR})
    repdf = pd.DataFrame(reps)

    # ---------- initial installed base ----------
    ib = []
    customers = {}
    ids = accdf.account_id.tolist()
    for a in rng.choice(ids, size=int(0.32 * n_accounts), replace=False):
        owned = list(rng.choice(SKUS, size=int(rng.integers(1, 4)), replace=False, p=[.08, .3, .25, .17, .12, .08]))
        since = date(2021, 1, 1) + timedelta(days=int(rng.integers(0, 1500)))
        customers[a] = (since, set(owned))
        for s in owned:
            ib.append({"account_id": a, "sku": s, "start_date": since, "arr": SKU_PRICE[s] * CR * rng.lognormal(0, .3)})

    # ---------- opportunities + stage history ----------
    opps, hist = [], []
    oid = 0

    def add_opp(a, typ, sku, created, amt_cr, p_win, cyc_med):
        nonlocal oid
        oid += 1
        cycle = int(max(10, rng.lognormal(np.log(cyc_med), 0.45)))
        won = rng.random() < min(0.95, p_win)
        lost_stage = int(rng.integers(0, 5))
        end = created + timedelta(days=cycle)
        stages_reached = 5 if won else lost_stage + 1
        rec = {"opp_id": f"SYN-O{oid:05d}", "account_id": a, "pod": pod_of[a], "opp_type": typ, "sku": sku,
               "amount": round(amt_cr * CR, -3), "currency": "INR", "created_date": created,
               "source": {"expansion": "Account Management", "renewal": "Renewal"}.get(
                   typ, rng.choice(["Outbound Calling", "LinkedIn", "Inbound", "Partner"], p=[.35, .25, .25, .15])),
               "owner_rep_id": None}
        if end <= CUTOFF:
            rec["stage"] = "Closed Won" if won else "Closed Lost"
            rec["close_date"] = end
            for i in range(stages_reached):
                hist.append((rec["opp_id"], STAGES_OPEN[i], created + timedelta(days=int(STAGE_FRAC[i] * cycle))))
            hist.append((rec["opp_id"], rec["stage"], end))
        else:
            frac = (CUTOFF - created).days / cycle
            reached = max(i for i, f in enumerate(STAGE_FRAC) if f <= frac)
            reached = min(reached, stages_reached - 1)
            rec["stage"] = STAGES_OPEN[reached]
            rec["close_date"] = created + timedelta(days=int(cyc_med * rng.uniform(0.8, 1.2)))  # CRM expected date
            if rec["close_date"] <= CUTOFF:
                rec["close_date"] = CUTOFF + timedelta(days=int(rng.integers(10, 90)))
            for i in range(reached + 1):
                hist.append((rec["opp_id"], STAGES_OPEN[i], created + timedelta(days=int(STAGE_FRAC[i] * cycle))))
        opps.append(rec)
        return rec

    month = START
    mi = 0
    while month <= CUTOFF:
        nxt = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
        days = (min(nxt, CUTOFF + timedelta(days=1)) - month).days
        growth = 1.015 ** mi
        cust_now = {a: v for a, v in customers.items() if v[0] < month}
        prospects = [a for a in ids if a not in cust_now]
        # new logo
        w = np.array([icp[a] for a in prospects])
        for a in rng.choice(prospects, size=int(rng.poisson(40 * growth * scale)), p=w / w.sum()):
            sku = rng.choice(SKUS, p=[.1, .3, .25, .15, .12, .08])
            r = add_opp(a, "new_logo", sku, month + timedelta(days=int(rng.integers(days))),
                        SKU_PRICE[sku] * 1.4 * rng.lognormal(0, .6), 0.17 * icp[a], 110)
            if r["stage"] == "Closed Won":
                customers.setdefault(a, (r["close_date"], set()))[1].add(sku)
                ib.append({"account_id": a, "sku": sku, "start_date": r["close_date"], "arr": r["amount"]})
        # expansion
        cl = list(cust_now)
        w = np.array([prop[a] for a in cl])
        for a in rng.choice(cl, size=int(rng.poisson(30 * growth * scale)), p=w / w.sum()):
            owned = customers[a][1]
            space = [s for s in SKUS if s not in owned] or SKUS
            aw = np.array([np.prod([AFFINITY.get((o, s), 1.0) for o in owned]) for s in space])
            sku = space[rng.choice(len(space), p=aw / aw.sum())]
            r = add_opp(a, "expansion", sku, month + timedelta(days=int(rng.integers(days))),
                        SKU_PRICE[sku] * rng.lognormal(0, .5), 0.30 * min(prop[a], 2.5), 70)
            if r["stage"] == "Closed Won":
                owned.add(sku)
                ib.append({"account_id": a, "sku": sku, "start_date": r["close_date"], "arr": r["amount"]})
        # renewal
        for a in rng.choice(cl, size=int(rng.poisson(9 * scale))):
            sku = sorted(customers[a][1])[0]
            add_opp(a, "renewal", sku, month + timedelta(days=int(rng.integers(days))),
                    SKU_PRICE[sku] * rng.lognormal(0, .3), 0.8, 45)
        month = nxt
        mi += 1

    oppdf = pd.DataFrame(opps)
    # owner rep: active rep in the pod (AE for new logo, AM otherwise)
    for i, r in oppdf.iterrows():
        role = "AE" if r.opp_type == "new_logo" else "AM"
        pool = repdf[(repdf.pod == r.pod) & (repdf.role == role)].rep_id.tolist()
        oppdf.at[i, "owner_rep_id"] = pool[i % len(pool)]
    histdf = pd.DataFrame(hist, columns=["opp_id", "stage", "entered_date"])

    # ---------- activities (as of cutoff only) ----------
    act = []
    is_cust = set(customers)
    for a in ids:
        base = (0.9 * prop[a]) if a in is_cust else 0.35 * icp[a]
        n = int(rng.poisson(base * 19))
        for _ in range(n):
            d = START + timedelta(days=int(rng.integers(0, (CUTOFF - START).days + 1)))
            ch = rng.choice(["call", "linkedin", "meeting"], p=[.5, .3, .2])
            act.append({"account_id": a, "activity_date": d, "channel": ch,
                        "outcome": rng.choice(["connected", "no_answer", "replied", "held"])})
    actdf = pd.DataFrame(act)

    # ---------- invoices ----------
    inv = []
    won = oppdf[oppdf.stage == "Closed Won"]
    for n, r in enumerate(won.itertuples(), 1):
        idate = r.close_date + timedelta(days=int(rng.integers(3, 20)))
        if idate > CUTOFF:
            continue
        due = idate + timedelta(days=45)
        delay = int(rng.normal(25 / min(prop[r.account_id], 2.0), 20))
        paid = due + timedelta(days=delay)
        rec = {"invoice_id": f"SYN-I{n:05d}", "account_id": r.account_id, "invoice_date": idate,
               "due_date": due, "amount": r.amount, "paid_amount": None, "paid_date": None}
        if paid <= CUTOFF:
            rec["paid_amount"] = r.amount if rng.random() > 0.05 else round(r.amount * 0.5, -3)
            rec["paid_date"] = max(paid, idate)
        inv.append(rec)
    invdf = pd.DataFrame(inv)

    # ---------- finance bookings (export as of cutoff, GST-inclusive) ----------
    fb = []
    b = 0
    for r in won.itertuples():
        u = rng.random()
        if u < 0.03:
            continue  # CRM won, never booked in finance
        lag = int(rng.integers(-5, 25))
        bd = r.close_date + timedelta(days=lag)
        if bd > CUTOFF:
            continue  # not yet booked at cutoff
        amt = r.amount
        if rng.random() < 0.06:
            amt = round(amt * rng.uniform(0.9, 1.1), -3)  # amount variance
        link = r.opp_id if rng.random() > 0.08 else None
        if link is None:
            bd = r.close_date  # composite-key fallback needs same month
        if rng.random() < 0.01:  # split booking -> ambiguous
            half = round(amt / 2, -3)
            for part in (half, amt - half):
                b += 1
                fb.append({"booking_id": f"SYN-B{b:05d}", "crm_opp_id": r.opp_id, "account_id": r.account_id,
                           "booking_date": bd, "amount": part * 1.18, "currency": "INR"})
            continue
        b += 1
        fb.append({"booking_id": f"SYN-B{b:05d}", "crm_opp_id": link, "account_id": r.account_id,
                   "booking_date": bd, "amount": round(amt * 1.18, 2), "currency": "INR"})
    for _ in range(10):  # finance-only
        b += 1
        a = ids[int(rng.integers(len(ids)))]
        fb.append({"booking_id": f"SYN-B{b:05d}", "crm_opp_id": None, "account_id": a,
                   "booking_date": date(2026, 4, 1) + timedelta(days=int(rng.integers(0, 200))),
                   "amount": round(rng.lognormal(np.log(0.4), .4) * CR * 1.18, -3), "currency": "INR"})
    nonwon = pd.concat([oppdf[oppdf.stage == "Closed Lost"].sample(2, random_state=seed),
                        oppdf[oppdf.stage.isin(["Proposal", "Negotiation"])].sample(2, random_state=seed)])
    for r in nonwon.itertuples():  # finance booked against a non-won CRM deal
        b += 1
        fb.append({"booking_id": f"SYN-B{b:05d}", "crm_opp_id": r.opp_id, "account_id": r.account_id,
                   "booking_date": date(2026, 9, 15), "amount": round(r.amount * 1.18, 2), "currency": "INR"})
    fbdf = pd.DataFrame(fb)
    fbdf = pd.concat([fbdf, fbdf[fbdf.booking_date >= date(2026, 4, 1)].sample(4, random_state=seed)])  # exact dups

    # ---------- inject data-quality defects (raw text level) ----------
    oppdf = oppdf.astype({"amount": "object"})
    for c in ("created_date", "close_date"):
        oppdf[c] = oppdf[c].map(_d)
    oppdf.loc[oppdf.index[5], "stage"] = "Won - Pending"
    oppdf.loc[oppdf.index[11], "amount"] = -500000
    oppdf.loc[oppdf.index[17], "created_date"] = "2026-02-30"
    oppdf.loc[oppdf.index[23], "close_date"] = "2024-01-01"
    dup = oppdf.iloc[[29]].copy()
    dup["amount"] = 123000
    oppdf = pd.concat([oppdf, dup], ignore_index=True)

    # ---------- write with NON-canonical source headers (exercises mapping) ----------
    opp_cols = {"opp_id": "Opportunity ID", "account_id": "Account ID", "pod": "Sales Pod",
                "owner_rep_id": "Owner ID", "opp_type": "Deal Type", "sku": "Product",
                "stage": "Stage", "amount": "Amount (INR)", "currency": "Currency",
                "created_date": "Created Date", "close_date": "Close Date", "source": "Lead Source"}
    acc_cols = {"account_id": "Account ID", "account_name": "Account Name", "pod": "Owning Pod",
                "industry": "Industry", "segment": "Segment", "employee_band": "Employees", "region": "Region"}
    with pd.ExcelWriter(out / "crm_export.xlsx", engine="openpyxl") as xw:
        oppdf[list(opp_cols)].rename(columns=opp_cols).to_excel(xw, sheet_name="Opportunities", index=False)
        histdf.assign(entered_date=histdf.entered_date.map(_d)).rename(
            columns={"opp_id": "Opportunity ID", "stage": "Stage", "entered_date": "Entered On"}
        ).to_excel(xw, sheet_name="Stage History", index=False)
        accdf[list(acc_cols)].rename(columns=acc_cols).to_excel(xw, sheet_name="Accounts", index=False)
        actdf.assign(activity_date=actdf.activity_date.map(_d)).rename(
            columns={"account_id": "Account ID", "activity_date": "Date", "channel": "Channel", "outcome": "Outcome"}
        ).to_excel(xw, sheet_name="Activities", index=False)
        ibdf = pd.DataFrame(ib)
        ibdf.assign(start_date=ibdf.start_date.map(_d)).rename(
            columns={"account_id": "Account ID", "sku": "Product", "start_date": "Start Date", "arr": "ARR (INR)"}
        ).to_excel(xw, sheet_name="Installed Base", index=False)
    fbdf.rename(columns={"booking_id": "Booking Ref", "crm_opp_id": "CRM Opportunity", "account_id": "Customer ID",
                         "booking_date": "Booking Date", "amount": "Booked Amount incl GST", "currency": "Currency"}
                ).to_csv(out / "finance_bookings.csv", index=False)
    invdf.rename(columns={"invoice_id": "Invoice No", "account_id": "Customer ID", "invoice_date": "Invoice Date",
                          "due_date": "Due Date", "amount": "Invoice Amount", "paid_amount": "Amount Received",
                          "paid_date": "Receipt Date"}).to_csv(out / "invoices.csv", index=False)
    repdf.rename(columns={"rep_id": "Employee ID", "pod": "Pod", "role": "Role", "start_date": "Joining Date",
                          "end_date": "Exit Date", "annual_quota": "Annual Quota (INR)"}).to_csv(out / "reps.csv", index=False)
    (out / "SYNTHETIC_DATA_README.txt").write_text(
        "All files in this folder are SYNTHETIC, generated by core/pipeline/synthetic.py (seed=%d).\n"
        "They do not describe any real company, customer, person or result.\n" % seed, encoding="utf-8")
    return out
