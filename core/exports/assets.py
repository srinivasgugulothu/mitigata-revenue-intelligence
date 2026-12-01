"""Deterministic, template-based outreach ASSETS (files only - nothing is ever sent).

No email content is generated. Contacts are referenced by persona/title only, never by name.
"""
import csv

import pandas as pd

BANNER = {"synthetic": "SYNTHETIC DEMO - fictitious accounts; do not use for outreach",
          "real": "INTERNAL DRAFT - review before any use; never auto-send"}

SKU_VALUE = {
    "CRQ": "quantify cyber risk in rupee terms for board and insurance decisions",
    "VAPT": "find exploitable gaps before attackers or auditors do",
    "MDR": "24x7 detection and response without building a full SOC",
    "CloudSec": "continuous cloud posture and misconfiguration control",
    "GRC": "evidence-ready compliance with less manual effort",
    "Awareness": "measurably reduce phishing and human-error risk",
}


def _why(r, crq):
    bits = []
    if r.get("sku_affinity", 0) >= 1.1:
        bits.append(f"customers owning {r['owned_skus'].replace(',', '/')} adopt {r['recommended_sku']} "
                    f"{r['sku_affinity']:.1f}x more often than average")
    if pd.notna(r.get("health")) and r.get("health_invoices_n", 0) >= 2:
        bits.append(f"{r['health']:.0%} of {r['health_invoices_n']} invoices paid on time")
    if r.get("engagement", 0):
        bits.append(f"{r['engagement']} logged touchpoints in the last 90 days")
    if r.get("open_pipe_penalty"):
        bits.append("NOTE: an expansion deal is already open - coordinate with the account owner first")
    if r["recommended_sku"] == crq["sku"]:
        bits.append(f"{crq['sku']} evidence verdict: {crq['verdict']}")
    return bits or ["limited evidence - qualify before investing time"]


def call_script(r, persona, crq):
    why = _why(r, crq)
    return f"""### Call script - {r['account_name']} ({r['account_id']})  | Rank {r['rank']} | Score {r['score']}
Persona: {persona} | Pod: {r['pod']} | Industry: {r['industry']}
Currently uses: {r['owned_skus']} | Recommend: **{r['recommended_sku']}** (alt: {r.get('secondary_sku') or '-'})

Why this account (internal, do not read out): {'; '.join(why)}

1. Opener (15s): "Hi, this is <rep> from <company>, your {r['owned_skus'].split(',')[0]} partner. I'm calling {persona}s at
   {r['industry']} customers about {r['recommended_sku']} - is now a bad time for 2 minutes?"
2. Relevance: "Teams already running {r['owned_skus'].replace(',', ' and ')} usually ask us next how to
   {SKU_VALUE.get(r['recommended_sku'], 'extend coverage')}."
3. Discovery (pick 2): What changed in your risk/compliance priorities this year? | Who owns the decision and budget
   for {r['recommended_sku']}-type work? | What would make this a priority before 31 March?
4. Ask: 30-minute working session with you and <technical owner> - offer two slots this week.
5. Objection handling: see playbook section "Objections" (budget timing, existing vendor, no bandwidth).
6. Log in CRM within 1 hour: outcome, next step date, persona reached, MEDDPICC fields captured.
"""


def linkedin_sequence(r, persona):
    sku = r["recommended_sku"]
    return f"""### LinkedIn sequence - {r['account_name']} -> {persona}
Touch 1 (Day 0, connection note <= 300 chars): "Hi <first name> - we support {r['account_name']}'s
{r['owned_skus'].split(',')[0]} programme. I share short notes on how {r['industry']} teams {SKU_VALUE.get(sku, 'improve security outcomes')}.
Happy to connect."
Touch 2 (Day 3 after accept): share one relevant, non-gated insight on {sku} for {r['industry']}; ask one question:
"How are you approaching this today?"
Touch 3 (Day 8): "Would a 20-minute comparison against what you run today with us be useful? I can bring
<technical specialist>." -> if no reply, stop and hand to calling sequence. No more than 3 touches.
"""


def write_assets(ranked, rules, crq, mode, out_dir, top_n=20):
    out_dir.mkdir(parents=True, exist_ok=True)
    personas = rules["scoring"]["personas"]
    exp = ranked["expansion"].head(top_n)
    parts = [f"# Top-{top_n} expansion accounts - call & LinkedIn assets\n\n> {BANNER[mode]}\n> Generated "
             "deterministically from templates + computed features. No email. Nothing is sent automatically.\n"]
    rows = []
    for r in exp.to_dict("records"):
        persona = personas.get(r["recommended_sku"], ["CISO"])[0]
        parts += [call_script(r, persona, crq), linkedin_sequence(r, persona), "---"]
        rows.append({"rank": r["rank"], "account_id": r["account_id"], "account_name": r["account_name"],
                     "pod": r["pod"], "persona": persona, "recommended_sku": r["recommended_sku"],
                     "secondary_sku": r.get("secondary_sku", ""), "score": r["score"],
                     "why": " | ".join(_why(r, crq)), "data_mode": mode})
    (out_dir / "top20_expansion_assets.md").write_text("\n".join(parts), encoding="utf-8")
    with open(out_dir / "top20_expansion_assets.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["rank"])
        w.writeheader()
        w.writerows(rows)
    for motion, df in ranked.items():
        d = df.copy()
        d.insert(0, "data_mode", mode)
        d.to_csv(out_dir / f"ranked_accounts_{motion}.csv", index=False)
    return len(rows)
