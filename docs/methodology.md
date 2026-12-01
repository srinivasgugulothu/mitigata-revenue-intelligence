# Methodology, validation and open questions

## Periods
- FY27 runs from 1 Apr 2026 to 31 Mar 2027.
- The cutoff is 31 Oct 2026.
- Actuals cover Apr–Oct 2026; projections cover Nov 2026–Mar 2027. All of these are configured in `config/business_rules.yaml`.

## Basis and units
- Bookings come from the source set in `basis.bookings_source` (finance or CRM).
- GST is included or excluded per the `basis` flags.
- Foreign currency is converted with the FX table. A row in an unknown currency is quarantined.
- `basis.value_type` (TCV/ACV/first-year) is a label only. It is **not configured** until you set it, and is never assumed.
- Arithmetic uses exact integer paise. Amounts are displayed in ₹ crore.

## Validation pipeline
- Bad rows are quarantined, never silently repaired. The rules: required field missing, invalid date or number, negative amount, unknown stage or opp type, close date before created date, due date before invoice date, unknown currency, conflicting duplicate key, opportunity on an unknown account.
- Exact duplicate finance rows are kept and flagged so the bridge can quantify them.
- Every issue stores entity, row number, field, rule and action — never the value.

## Reconciliation
1. **Primary match:** finance `crm_opp_id` = CRM `opp_id`.
2. **Fallback match:** an exact composite key (account, normalised amount in paise, month) for finance rows with no ID.
3. **Cardinality:** every key group is checked before a match is accepted. Only 1:1 groups are accepted; 1:n, n:1 and n:m groups are isolated as ambiguous. Split bookings are aggregated only if `allow_split_bookings: true`.
4. **No fuzzy matching:** same-account pairs are listed for manual review only.
5. **Bridge steps:**
   1. CRM won in the period (as reported)
   2. CRM basis adjustment
   3. less CRM-only
   4. less CRM timing
   5. less CRM ambiguous
   6. amount variance
   7. plus finance timing
   8. plus finance booked against non-won deals
   9. plus finance ambiguous
   10. plus finance-only
   11. plus duplicates
   12. plus GST

   The total must equal finance as reported. It is asserted with zero tolerance.

## KPIs
Each rate reports its numerator, denominator and n. If n is below `kpi.min_sample` it is flagged as `insufficient data`.
- **Win rate:** won ÷ (won + lost) for deals closed in the period, by count and by value.
- **Cycle:** median and P75 of days from created to won.
- **Collection rate:** cash received by the cutoff ÷ amount invoiced, for invoices due in the period.
- **DSO:** AR at the cutoff ÷ amount invoiced in the last 90 days × 90.
- **Ageing:** outstanding balance by days past due.

## Forecast (no double counting, no leakage)
- **(a) Open pipeline at the as-of date**
  - Expected value = learned win probability for the opportunity type and stage × the share of the empirical remaining-time distribution that falls in each month.
  - Win probability is learned from stage history of deals **closed by the as-of date**. A stage with too few deals falls back to the configured probability and is flagged.
  - The remaining-time distribution comes from won cycle times conditional on the deal's current age.
  - Deals older than nearly all historical wins are excluded as *stale* and reported.
  - Open deals already referenced by a finance booking are excluded, because they are already counted in actuals.
- **(b) Pipeline not yet created.** This is the average value won within *l* months from deals created after each historical reference cutoff. Only reference cutoffs whose outcomes are fully observable by the as-of date are used. It covers only deals created after the as-of date, so it cannot overlap with (a).
- **(c) Pending bookings:** CRM won in the last 30 days before the cutoff with no finance booking yet. Used only when finance defines bookings.
- **(d) Automation uplift.** Included in the **High** scenario only, and subject to the capacity cap.
- **Capacity cap.** (a)+(b)+(d) are capped per pod at ramped quota × historical attainment. The cap uses commit capacity, or stretch where the scenario says so. The amount removed is reported.
- **Scenarios:** low, base and high are explicit assumption sets (conversion, new-pipeline rate, slippage, hiring delay, cap). They are **not** P10/P90.
- **Backtest.** The forecast is rerun as of 31 May 2026, with the pipeline reconstructed from stage history, and compared with actual CRM won for Jun–Oct.

## Account scoring and historical validation
- **Score:** a weighted sum of percentile ranks. Weights live in YAML and were set *a priori*, not tuned on the backtest.
- **Expansion features:** SKU co-ownership lift, invoice health, 90-day engagement, ARR, tenure, and a penalty for an existing open expansion deal.
- **New-logo features:** smoothed industry×segment and band win rates, channel engagement and recency. Each prospect gets one primary motion.
- **Backtest:**
  - Features are computed at T0 (1 Apr 2026) from rows dated on or before T0.
  - The outcome is a deal created after T0 and won by the cutoff.
  - Reported: precision@10/20/50, lift versus the base rate, and a naive baseline (ARR for expansion, ICP fit for new logo).
  - A test asserts that deleting every post-T0 row leaves the features unchanged.
- **CRQ:** recommended as a primary SKU only if its historical expansion win rate is at least the median of the other SKUs, with n ≥ `min_sample`.

## Findings
Candidate findings are generated by rules from computed metrics. Each one carries ₹ impact, n, a denominator and an owner. Those without evidence are dropped. The forecast-vs-target finding is always shown, plus up to 4 others ranked by impact.

## Known limitations and open questions about the real data
- **Booking basis:** confirm TCV vs ACV vs first-year value, and whether the ₹398 Cr target includes GST.
- **Finance export:** does it carry the CRM opportunity ID? If not, only the exact composite key can match, and more records will be ambiguous.
- **Stage history:** without it, stage probabilities fall back to configured values and the forecast backtest is skipped.
- **Pods:** confirm the pod of record for finance bookings. The tool uses the matched CRM deal first, then the account's pod.
- **Inputs to replace with real values:** quotas, ramp, attainment fallback, planned hires and automation funnel rates are placeholders.
- **Synthetic results:** lift, win rates and gaps on synthetic data reflect how the generator was designed. They are not evidence about the real business.
