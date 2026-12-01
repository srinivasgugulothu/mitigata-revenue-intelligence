"""GTM strategy document (Markdown + PDF) and automation design document.

Numbers are injected from computed results; playbook text is proposed policy for leadership review.
"""
import contextlib
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402

from core.analytics.common import cr  # noqa: E402
from core.exports.assets import SKU_VALUE  # noqa: E402


def _p(x):
    return "n/a" if x is None else f"{x:.1%}"


def _table(cols, rows):
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join("" if v is None else str(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


def _ranked_table(df, cols, n=15):
    cols = [c for c in cols if c in df.columns]
    rows = []
    for r in df.head(n)[cols].itertuples(index=False):
        rows.append([round(v, 2) if isinstance(v, float) else v for v in r])
    return _table(cols, rows)


def strategy_markdown(R, ranked, rules):
    fc, k = R["forecast"], R["kpis"]
    b = fc["scenarios"]["base"]
    banner = ("> **DATA MODE: SYNTHETIC** - all accounts, numbers and results are fictitious and illustrative.\n"
              if R["data_mode"] == "synthetic" else "> **DATA MODE: REAL - CONFIDENTIAL.**\n")
    wr_src = k["win_rate_by_source"]
    personas = rules["scoring"]["personas"]
    crq = R["crq"]
    stages = [s["name"] for s in rules["stages"]]
    own = rules["owners"]
    a = R["automation"]
    md = f"""# FY27 Go-To-Market Strategy (Part B)

{banner}
Cutoff {rules['cutoff']} | Target ₹{rules['target']['amount_cr']} Cr | Base forecast ₹{cr(b['fy_total_paise'])} Cr
(gap ₹{cr(b['gap_to_target_paise'])} Cr) | Low ₹{cr(fc['scenarios']['low']['fy_total_paise'])} Cr | High ₹{cr(fc['scenarios']['high']['fy_total_paise'])} Cr

## 1. Where the number comes from
{_table(['Component (base)', '₹ Cr', 'Confidence', 'Owner'],
        [[c, cr(v), fc['confidence'].get(c, ''), fc['owners'].get(c, '')] for c, v in b['by_component'].items()])}

Remaining gap after YTD and pending bookings: ₹{cr(fc['coverage']['remaining_target_paise'])} Cr. Open pipeline covers
{fc['coverage']['coverage_ratio']}x of it; at the historical value win rate ({_p(fc['coverage']['historical_value_win_rate'])})
₹{cr(fc['coverage']['required_pipeline_at_hist_win_rate_paise'])} Cr of pipeline is needed. Monthly bookings and pipeline-creation
targets by motion and pod are in the Excel model (`Targets` sheet, editable mix and win rates).

## 2. Motions and evidence
{_table(['Motion', 'Historical win rate (new logo, by source)', 'Eligible ranked accounts', 'Role'],
        [['Existing-client expansion / cross-sell', f"expansion {_p(k['win_rate_by_type'].get('expansion', {}).get('value'))} (n={k['win_rate_by_type'].get('expansion', {}).get('n', 0)})", R['ranked_counts']['expansion'], 'Primary automation pilot (Part C)'],
         ['Outbound calling', f"{_p(wr_src.get('Outbound Calling', {}).get('value'))} (n={wr_src.get('Outbound Calling', {}).get('n', 0)})", R['ranked_counts']['outbound_calling'], 'New logo - ICP prospects'],
         ['LinkedIn', f"{_p(wr_src.get('LinkedIn', {}).get('value'))} (n={wr_src.get('LinkedIn', {}).get('n', 0)})", R['ranked_counts']['linkedin'], 'New logo - socially engaged prospects']])}

Each prospect is assigned to exactly one primary new-logo motion (higher motion score) to avoid double-touching.
**No email campaigns** are part of this plan.

**CRQ (candidate SKU):** verdict **{crq['verdict']}** - CRQ expansion win rate {_p(crq['win_rate'])} (n={crq['n']}) vs other SKUs
{', '.join(f"{s} {_p(v['win_rate'])}" for s, v in crq['other_sku_win_rates'].items())}. CRQ is recommended as a *primary* SKU only
when the verdict is "supported"; otherwise it appears only as a secondary option backed by account-level co-ownership lift.

## 3. Ranked target accounts
### 3a. Expansion (top 15 of {R['ranked_counts']['expansion']})
{_ranked_table(ranked['expansion'], ['rank', 'account_name', 'pod', 'industry', 'owned_skus', 'recommended_sku', 'secondary_sku', 'score'])}

### 3b. Outbound calling (top 15 of {R['ranked_counts']['outbound_calling']})
{_ranked_table(ranked['outbound_calling'], ['rank', 'account_name', 'pod', 'industry', 'segment', 'recommended_sku', 'icp_fit', 'channel_engagement', 'score'])}

### 3c. LinkedIn (top 15 of {R['ranked_counts']['linkedin']})
{_ranked_table(ranked['linkedin'], ['rank', 'account_name', 'pod', 'industry', 'segment', 'recommended_sku', 'icp_fit', 'channel_engagement', 'score'])}

Full lists: `ranked_accounts_<motion>.csv` and the `Ranked_*` sheets of the Excel model. {R['ranked_notes']}

## 4. Personas and SKU rationale
{_table(['SKU', 'Value narrative', 'Primary personas'], [[s, SKU_VALUE.get(s, ''), ', '.join(personas.get(s, []))] for s in rules['skus']])}

SKU choice per account: expansion = whitespace SKU with the highest (co-ownership lift x median ARR) among SKUs the account
does not own; new logo = SKU most often won in that industry. Rationale strings are written into every ranked row.

## 5. Playbooks
### 5a. Existing-client expansion (owner: {own['expansion']})
1. Weekly: pull the next {a['funnel_per_week']['accounts']} accounts from the ranked list (skip any with an open expansion deal unless the owner agrees).
2. Account manager reviews the "why" line, confirms the persona, books a 30-min value review with the existing sponsor.
3. Call script + LinkedIn touches from `assets/top20_expansion_assets.md`; log every touch in CRM the same day.
4. Qualify (section 6) -> create opportunity at **Qualified**; solution specialist joins at Proposal.

### 5b. Outbound calling (owner: {own['outbound']})
- Cadence: 6 call attempts over 12 business days at varied times; voicemail on attempts 2 and 5; LinkedIn view between calls.
- Opener: role-relevant trigger (regulation, audit cycle, incident in sector) -> one question -> ask for 20 minutes.
- Daily targets per SDR: 60 dials, 8 connects, 2 meetings (replace with pilot actuals after 4 weeks).
- Stop rule: account exhausted after 6 attempts with no connect; recycle after 90 days.

### 5c. LinkedIn (owner: {own['linkedin']})
- Profile hygiene for every AE/SDR; follow target persona + company page before touch 1.
- 3 touches max: connection note (<=300 chars, no pitch) -> value insight -> soft ask; then hand to calling.
- Weekly: 25 connection requests per rep; target >=30% acceptance, >=10% reply; no automation tools that violate LinkedIn terms.

## 6. Qualification (MEDDPICC-lite)
Opportunity may enter **Qualified** only when: Metrics (quantified pain), Economic buyer identified, Decision process & date
known, Identified pain tied to a SKU, Champion named, Competition known. Paper process captured by Proposal.

## 7. Objection handling
| Objection | Response |
|---|---|
| "No budget this year" | Map to FY27 budget release / insurance renewal; offer phased start; confirm who owns next year's budget. |
| "We already have a vendor" | Ask what they would improve; propose a gap assessment against current coverage. |
| "No bandwidth" | Managed delivery; first 30 days require <4 hours of their team's time. |
| "Send me something" | Agree to send one page AFTER a 15-min call to tailor it; no generic collateral. |
| "Too expensive" | Return to quantified metric; offer scope options, not discounts first (section 8). |

## 8. Discount governance (proposed policy)
| Discount off list | Approver | Conditions |
|---|---|---|
| 0-10% | AE | Give-get documented (term, case study, or payment terms) |
| 10-20% | Pod lead | Multi-year or multi-SKU; recorded in CRM |
| 20-30% | CRO + Finance | Strategic logo; margin check |
| >30% | CEO | Exceptional only; reported to board quarterly |
Quarter-end discounting above 10% requires CRO sign-off. Discount % is a mandatory CRM field at Proposal.

## 9. Stage exit criteria
| Stage | Exit criteria (all required) |
|---|---|
{chr(10).join(f'| {s} | ' + {'Prospecting': 'Persona reached; pain hypothesis confirmed; meeting held', 'Qualified': 'MEDDPICC-lite complete; budget range; decision date', 'Proposal': 'Proposal sent & walked through; technical win; discount approved', 'Negotiation': 'Commercials agreed in principle; legal/procurement engaged', 'Commit': 'Signature date confirmed by economic buyer; PO/paper in process', 'Closed Won': 'Signed order; CRM opp ID passed to finance booking', 'Closed Lost': 'Loss reason & competitor recorded'}.get(s, 'Defined by RevOps') + ' |' for s in stages)}

## 10. Handoffs
- **SDR -> AE**: at meeting held; notes, persona, pain, next step in CRM within 24h.
- **AE -> AM (new logo won)**: kickoff within 10 days; success criteria + expansion whitespace recorded.
- **Sales -> Finance**: booking must carry the CRM opportunity ID (fixes {R['reconciliation']['match_stats']['by_method'].get('composite', 0)} composite-only and the ambiguous matches in the bridge).
- **AM -> Solution specialist**: at Proposal for cross-sell SKUs.

## 11. CRM governance
Mandatory fields: opp type, SKU, amount, close date, stage, source, owner, discount %, MEDDPICC fields at Qualified+.
Weekly hygiene report: past-due close dates, deals aged beyond the historical cycle (₹{cr(b['stale_paise'])} Cr today), missing IDs.
Data quality today: {sum(i['n'] for i in R['issues'])} validation issues - see dashboard *Data Quality*.

## 12. Dashboards & cadence
Weekly: funnel by motion (accounts worked, connects, meetings, opps, pipeline created), forecast by component, stop/scale gates.
Monthly: CRM-finance bridge signed by {own['reconciliation']}; pod attainment vs capacity; collections ageing.

## 13. 30/60/90-day roadmap
| Window | Actions | Owner | Exit metric |
|---|---|---|---|
| Days 1-30 | Map real data (inspector), sign first bridge, launch expansion pilot on top 25 accounts/week, start calling & LinkedIn cadences | {own['reconciliation']}, {own['expansion']}, {own['outbound']} | Bridge signed; pilot live; weekly funnel reported |
| Days 31-60 | First stop/scale gate (week 4+); enforce stage exits & discount policy; hire plan on track | {own['expansion']}, {own['capacity']} | Meeting rate vs {a['stop_scale']['stop_if_meeting_rate_below']:.0%}/{a['stop_scale']['scale_if_meeting_rate_above']:.0%} thresholds |
| Days 61-90 | Scale winning motion; re-run forecast with pilot actuals; board update | {own['forecast']} | Base forecast vs target re-issued with pilot data |
"""
    return md


@contextlib.contextmanager
def pdf_target(path_or_pdf):
    """Open a new PDF at a path, or append to an already-open PdfPages (combined submission)."""
    if isinstance(path_or_pdf, PdfPages):
        yield path_or_pdf
    else:
        with PdfPages(path_or_pdf) as pdf:
            yield pdf


def _md_to_pdf(md, path, title):
    lines = []
    for raw in md.splitlines():
        s = raw.rstrip()
        if s.startswith("|---"):
            continue
        style = "h" if s.startswith("#") else "t"
        s = s.lstrip("#").strip().replace("**", "")
        for w in (textwrap.wrap(s, 120) or [""]):
            lines.append((style, w))
    per = 46
    with pdf_target(path) as pdf:
        for i in range(0, len(lines), per):
            fig = plt.figure(figsize=(8.27, 11.69))
            y = 0.96
            for style, ln in lines[i:i + per]:
                fig.text(0.06, y, ln, fontsize=10 if style == "h" else 7.4, weight="bold" if style == "h" else "normal",
                         family="DejaVu Sans Mono" if ln.startswith("|") else "DejaVu Sans", va="top")
                y -= 0.02
            fig.text(0.06, 0.02, f"{title} - page {i // per + 1}", fontsize=7, color="#6b7280")
            pdf.savefig(fig)
            plt.close(fig)


def write_strategy(R, ranked, rules, md_path, pdf_path):
    md = strategy_markdown(R, ranked, rules)
    md_path.write_text(md, encoding="utf-8")
    _md_to_pdf(md, pdf_path, f"GTM strategy - DATA MODE {R['data_mode'].upper()}")


def write_automation(R, rules, path):
    a, bt = R["automation"], R["backtests"]
    rows = []
    for m, b in bt.items():
        for x in b.get("at_k", []):
            rows.append([m, b["t0"], b["eligible_n"], b["positives_n"], _p(b["base_rate"]), x["k"], _p(x["precision"]),
                         x["lift_vs_random"], f"{_p(x['naive_precision'])} ({b['naive_baseline']})"])
    md = f"""# GTM automation - expansion motion (Part C)

> DATA MODE: {R['data_mode'].upper()}{' - illustrative; lift on synthetic data reflects generator design' if R['data_mode'] == 'synthetic' else ''}

## Architecture
```mermaid
flowchart LR
  A[CRM / finance / billing exports<br/>CSV or multi-sheet XLSX] --> B[inspect_schema.py<br/>structure only, no values]
  B --> C[mapping.local.yaml<br/>gitignored]
  A --> D[run_pipeline<br/>map - validate - quarantine]
  C --> D
  D --> E[(SQLite clean tables<br/>+ issues + manifest)]
  E --> F[Scoring engine<br/>as-of features, YAML weights]
  F --> G[Ranked accounts<br/>per motion]
  G --> H[Template assets<br/>call scripts, LinkedIn]
  G --> I[Weekly funnel tracker<br/>stop / scale gates]
  I --> J[Forecast component d<br/>High scenario only]
  E --> K[Backtest T0 to cutoff<br/>no leakage]
  K --> F
```
Everything runs locally; no data leaves the machine; nothing is sent to any account.

## Deterministic vs LLM
| | Deterministic (default, ON) | Optional LLM drafting (OFF) |
|---|---|---|
| Ranking | Weighted percentile features, YAML weights, reproducible | Not used for ranking |
| Copy | Templates filled with computed facts; auditable | Could rephrase templates for tone |
| Risk | No hallucination; same input -> same output | Fabricated facts; data-privacy review needed; must run locally or under DPA |
| Cost | ₹{a['cost']['deterministic_inr']:,} analyst time for the FY pilot | +₹{a['cost']['optional_llm_inr']:,} at ₹{rules['automation']['cost']['llm_cost_per_account_inr']}/account (assumption) |
Decision: ship deterministic; consider an LLM only for rewording, with facts locked, after the pilot proves the motion.

## Historical validation (no leakage)
Features at T0 use only rows dated on/before T0; outcome = deal created after T0 and won by cutoff.
{_table(['Motion', 'T0', 'Eligible', 'Positives', 'Base rate', 'k', 'Precision@k', 'Lift', 'Naive baseline'], rows)}

## Funnel, cost and forecast contribution
Assumptions (replace with pilot data): {a['assumptions']}.
Historical expansion: win rate {_p(a['historical']['expansion_win_rate'])} (n={a['historical']['closed_n']}), median deal
₹{cr(a['historical']['median_deal_paise'])} Cr, median cycle {a['historical']['median_cycle_days']} days,
{a['historical']['avg_expansion_opps_created_per_month']} expansion opps created/month (baseline).
Per week: {a['funnel_per_week']}. FY: {a['accounts_worked_in_fy']} accounts worked of {a['pool_size']} eligible,
{a['expected_opps_in_fy']} opps, ₹{cr(a['contribution_paise'])} Cr bookings in FY27 (uncapped; enters the HIGH scenario only and
is subject to the capacity cap). Cost per opp ₹{a['cost']['cost_per_opp_inr']:,}.

## Weekly metrics and stop/scale rules
Track weekly: {'; '.join(a['weekly_metrics'])}.
| Gate (after {a['stop_scale']['min_weeks_before_decision']} weeks) | Rule |
|---|---|
| STOP | meeting rate < {a['stop_scale']['stop_if_meeting_rate_below']:.0%} of accounts worked, or opp rate < {a['stop_scale']['stop_if_opp_rate_below']:.0%}, or cost/opp > ₹{a['stop_scale']['max_cost_per_opp_inr']:,} |
| SCALE | meeting rate > {a['stop_scale']['scale_if_meeting_rate_above']:.0%} and opp rate above plan ({a['assumptions']['connect_rate'] * a['assumptions']['meeting_rate_of_connects'] * a['assumptions']['opp_rate_of_meetings']:.1%}) |
| HOLD | otherwise - adjust persona/SKU and re-test for 2 weeks |
Compare every week with the historical baseline of {a['historical']['avg_expansion_opps_created_per_month']} expansion opps/month.
"""
    path.write_text(md, encoding="utf-8")
    return md
