# Founder's Office Revenue Intelligence & GTM Automation

A local, offline Django + pandas project. It covers:
- **Part A – revenue intelligence:** CRM↔finance bridge, KPIs, FY27 forecast and board deck.
- **Part B – GTM strategy:** capacity model, ranked accounts and playbooks.
- **Part C – GTM automation:** expansion-motion scoring, backtest and assets.

It ships with a deterministic **synthetic** dataset. Real data is mapped and processed only on your machine.

> **Results on synthetic data are illustrative only.** Every output carries a `DATA MODE: SYNTHETIC` or `DATA MODE: REAL` label. That includes the deck footer, Excel README, docs, CSV column and dashboard banner.

## Safety guarantees
- No external APIs, CDNs or LLM calls. The dashboard uses plain HTML/CSS with server-rendered SVG charts.
- Nothing is ever sent to any account. Outreach assets are draft files only, and no email content is generated.
- `tools/inspect_schema.py` prints only file and column structure, never row values. Validation issues record row numbers and rules, never values.
- `.gitignore` excludes the following from Git:
  - `data/real/`, `*.local.yaml`, `*.sqlite3`, `outputs/` and `.env*`;
  - the generated synthetic CSV/XLSX files.

## Windows setup (uses the existing `mitigata` Conda env)
```powershell
cd D:\MITIGATA_DEV
conda activate mitigata
python --version                      # 3.12.x
pip install -r requirements.txt
```

## Run the synthetic demo (end to end)
```powershell
python manage.py generate_synthetic                                   # writes data\synthetic\ (seed 42)
python tools\inspect_schema.py inspect data\synthetic                 # structure only
python tools\inspect_schema.py validate config\schema_mapping.yaml --data data\synthetic
python manage.py run_pipeline --data data\synthetic --mode synthetic  # map -> validate -> SQLite
python manage.py build_outputs                                        # deck, Excel, docs, rankings, assets
python -m pytest                                                      # 65 tests
python manage.py runserver                                            # open http://127.0.0.1:8000
```
No `migrate` step is needed because the app has no Django models. Analytics tables are written by the pipeline.

## Outputs (`outputs\`, gitignored)
| File | Deliverable |
|---|---|
| `board_deck_<mode>.pdf` / `.pptx` | Board presentation (≤12 main slides + appendix); PDF final, PPTX editable |
| `gtm_capacity_model_<mode>.xlsx` | Formula-driven capacity / quota / ramp / hiring / targets model (yellow = editable) |
| `gtm_strategy_<mode>.md` / `.pdf` | Standalone GTM strategy: motions, ranked accounts, playbooks, governance, 30/60/90 |
| `automation_<mode>.md` | Architecture (Mermaid), deterministic vs LLM, backtest, costs, weekly stop/scale |
| `assets\ranked_accounts_{expansion,outbound_calling,linkedin}.csv` | Ranked named accounts per motion |
| `assets\top20_expansion_assets.md/.csv` | Personalised call scripts + 3-touch LinkedIn sequences (top 20) |
| `results.json`, `charts\` | All computed metrics (dashboard source) |

## Real data in a folder OUTSIDE the repository (recommended)
Copy your exports yourself into a new working folder outside the repo (example: `D:\REVINTEL_REAL\input`). Then run:
```powershell
cd D:\MITIGATA_DEV
conda activate mitigata
$R = "D:\REVINTEL_REAL"
New-Item -ItemType Directory -Force "$R\input","$R\out" | Out-Null
Copy-Item config\business_rules.yaml "$R\business_rules.local.yaml"      # local business-rule overrides: edit this copy
python tools\inspect_schema.py inspect "$R\input" --out "$R\mapping.local.yaml"   # structure only, no values
# edit $R\mapping.local.yaml (map required fields; value_maps for stage names) and $R\business_rules.local.yaml
python tools\inspect_schema.py validate "$R\mapping.local.yaml" --data "$R\input"  # exit 1 = unmapped required fields
$env:REVINTEL_DB = "$R\revintel.sqlite3"
$env:REVINTEL_OUTPUT_DIR = "$R\out"
python manage.py run_pipeline --data "$R\input" --mapping "$R\mapping.local.yaml" --rules "$R\business_rules.local.yaml" --mode real
python manage.py build_outputs --rules "$R\business_rules.local.yaml"
python manage.py runserver
```
### Alternative input schemas + one-file submission PDF (real data)
Use this when finance is aggregated by month × pod × motion with no deal IDs, there is no accounts or reps file, quotas are monthly targets, or invoices carry only a payment status. Start from the template:
```powershell
cd D:\MITIGATA_DEV
conda activate mitigata
$R = "D:\REVINTEL_REAL"
Copy-Item config\schema_mapping_alt.example.yaml "$R\mapping.local.yaml"   # replace every <...> with your exact headers
Copy-Item config\business_rules.yaml "$R\business_rules.local.yaml"       # set cutoff, fiscal_year, target, basis/GST flags,
                                                                           # pods, stages, opp_types, currency.fx_to_inr, invoices.status_as_of
python tools\inspect_schema.py inspect "$R\input"                          # headers only, no values
python tools\inspect_schema.py validate "$R\mapping.local.yaml" --data "$R\input"   # must print "Mapping OK"
$env:REVINTEL_DB = "$R\revintel.sqlite3"
$env:REVINTEL_OUTPUT_DIR = "$R\out"
python manage.py run_pipeline --data "$R\input" --mapping "$R\mapping.local.yaml" --rules "$R\business_rules.local.yaml" --mode real
python manage.py build_submission --rules "$R\business_rules.local.yaml" --github "<GITHUB_REPO_URL>" --drive "<GOOGLE_DRIVE_URL>"
```
`build_submission` writes every deliverable to `$R\out`: the deck (PDF and PPTX), the GTM strategy, the capacity Excel, the automation write-up and the assets. It also writes a single `submission_real.pdf` containing a cover page with your links, the board deck, the GTM strategy, a capacity model summary and the automation section. It refuses to run if the database was built in synthetic mode.

| Input you have | Canonical result | Rule (nothing fabricated) |
|---|---|---|
| `finance_aggregate` (month, pod, motion, amount) | aggregate reconciliation | CRM won vs finance per cell; bridge balances to 0 paise; a partial cutoff month is excluded on **both** sides; no deal-level matches claimed; no "pending booking" component |
| `derive.accounts_from_deals` | `accounts` | one row per deal account; pod = pod on latest deal; name = account_id; industry/segment/size/region empty |
| `rep_targets` (+ optional reps file with `derived: [annual_quota]`) | `reps` + capacity | annual quota = FY sum of targets; capacity uses each month's target as-is (no extra ramp); months without a target = 0 |
| `hiring_plan`, `ramp` files | `capacity.planned_hires`, `capacity.ramp_curve` | replace the rules-file placeholders |
| `derive.installed_base_from_won` (+ `deal_line_items`) | `installed_base` | won deals / won line items; start = close date (leakage-free scoring) |
| `activities.opp_id` + `derived: [account_id]` | `activities.account_id` | joined via deal; unresolved rows quarantined |
| `invoices.payment_status` (paid/unpaid/partial) | `paid_amount`, `paid_date` | paid = full amount, unpaid = 0, partial = **unknown** (flagged); paid date = `invoices.status_as_of` (excluded by cutoff if after it); without it, paid-but-undated invoices count as unpaid |
| other currencies | INR paise | `currency.fx_to_inr` (unknown currency rows quarantined) |
| headers that differ | | `columns: {field: [alias1, alias2]}`; `unavailable: [field]` for optional fields you lack |

Nothing under `$R` is inside the Git working tree. Clear the env vars (`Remove-Item Env:REVINTEL_DB, Env:REVINTEL_OUTPUT_DIR`) to return to the synthetic demo. The booking basis, GST flags, pods, stages, SKUs, quotas, hires and automation rates in the rules copy must be set from real business decisions; they are not inferred.

## Real data inside the repo's gitignored folder (alternative)
1. Copy your exports (CSV or multi-sheet XLSX) into `D:\MITIGATA_DEV\data\real\`, which is gitignored. Do this yourself. The tool never reads other folders unless you pass them.
2. Profile the structure and write a mapping template:
   ```powershell
   python tools\inspect_schema.py inspect data\real --out data\real\mapping.local.yaml
   ```
3. Edit `data\real\mapping.local.yaml`. Map every required field (listed at the top of the file). Use `value_maps` to translate stage names and `constants` to set a fixed value (e.g. `currency: INR`).
4. Validate. The command exits with code 1 and lists any unmapped required fields:
   ```powershell
   python tools\inspect_schema.py validate data\real\mapping.local.yaml --data data\real
   ```
5. Review `config\business_rules.yaml`. Set the booking basis, GST flags, currency/FX, pods, stages and SKUs, and replace the planning assumptions and planned hires. Values marked *placeholder* are synthetic.
6. Run in real mode, optionally keeping the DB and outputs outside the repo:
   ```powershell
   $env:REVINTEL_DB = "D:\MITIGATA_DEV\data\real\revintel.sqlite3"
   $env:REVINTEL_OUTPUT_DIR = "D:\MITIGATA_DEV\data\real\outputs"
   python manage.py run_pipeline --data data\real --mapping data\real\mapping.local.yaml --mode real
   python manage.py build_outputs
   python manage.py runserver
   ```

**Required entities:** accounts, opportunities, finance_bookings, invoices, reps.

**Optional entities:** stage_history, installed_base, activities. When one is missing, the dependent feature degrades and the gap is reported:
- Without stage history, the configured stage probabilities are used and the forecast backtest is skipped.
- Without the installed base, expansion scoring is not possible.

## Project layout
```
config/            business_rules.yaml (all assumptions), schema_mapping.yaml (synthetic mapping)
tools/             inspect_schema.py (standalone, no Django)
core/pipeline/     schema, mapping, validate, run (SQLite), synthetic generator
core/analytics/    reconcile, kpis, forecast, capacity, scoring, automation, findings, engine
core/exports/      charts, deck (PPTX+PDF), excel, docs, assets
core/              Django views/templates (dashboard), management commands
tests/             pytest suite (synthetic fixtures only)
docs/methodology.md calculation definitions, validation and known limitations
```

See `docs/methodology.md` for definitions, the leakage controls and the open questions about real data.
