# NewAge Freight Audit Assistant — Build Spec

Owner: Kolby Mailloux. Built with Claude Code for the NewAge Director of Transportation project (Part 2).

## Goal

A small web app the NewAge transportation team can open in a browser. It reads carrier invoices, shipments, rates and SKU returns, and shows:

1. **Invoice & Rate Audit**: what each invoice *should* cost vs. what was billed, with clear flags.
2. **Carrier Scorecard**: which carriers repeat billing problems and miss delivery dates.
3. **Damage & Returns**: which SKUs and carriers have elevated damage, late or return rates, with a recommended action.
4. **Cost Recommendations**: 1–2 specific actions with dollar figures.
5. **Summary**: results tied to NewAge's three priorities: outbound freight cost, incidentals, carrier non-performance.
6. **AI assistant (Claude)**: writes the team summary, drafts carrier dispute emails, and answers questions about the results.

**Core design rule: code does all the math, Claude does the language.** Claude never calculates expected charges or flags. It only reads the results the code produced.

## Tech stack (keep it simple)

- Python 3.12, managed with `uv`
- `streamlit` (web UI), `pandas` (data), `anthropic` (Claude API)
- Claude model: `claude-sonnet-5-5`
- Hosting: GitHub repo + Streamlit Community Cloud (free)
- API key: read from Streamlit secrets or the `ANTHROPIC_API_KEY` environment variable. **Never commit the key.** Add `.streamlit/secrets.toml` and `.env` to `.gitignore`.

## File layout

```
newage-freight-audit/
  app.py            # Streamlit UI only (tabs, tables, buttons). No business logic.
  audit.py          # All calculations as small, plain functions. No Streamlit code.
  ai.py             # The 3 Claude calls (summary, dispute email, Q&A).
  rules.py          # Contract rules and assumptions as named constants, each with a comment.
  data/             # The 4 CSVs exactly as NewAge sent them.
  tests/test_audit.py
  README.md         # How it works, assumptions, how to run, what I'd do at full scale.
```

Code style: short functions, plain names, a one-line comment above each function saying what it does in business terms. No clever tricks. I must be able to explain every function in one sentence.

## Data (in `data/`)

- `carrier_rate_table.csv`: Carrier, Mode, Rate_Type (Per_CWT / Per_Pallet / Dimensional), Base_Rate_Per_CWT, Base_Rate_Per_Pallet, Fuel_Surcharge_Pct, Min_Charge, Oversize_Fee, Residential_Fee, Liftgate_Fee
- `invoices.csv`: Invoice_ID, Order_ID, Carrier, Ship_Date, Weight_lbs, Billed_Amount, Accessorial_Type, Accessorial_Amount, Notes
- `shipments.csv`: Order_ID, SKU, Carrier, Delivery_Type, Ship_Date, Promised_Delivery, Actual_Delivery, Status, Exception_Type
- `sku_master_returns.csv`: SKU, Product_Name, Category, Big_Bulky, Weight_lbs, Total_Shipped_90d, Total_Returned_90d, Return_Reason_Primary, Damage_Rate_Pct

Keys: Order_ID links invoices ↔ shipments. SKU links shipments ↔ SKU master.

**The audit must NOT read the `Notes` column.** Notes are NewAge's answer key. They're used only on the "Answer key check" view to compare against what the tool found on its own.

## Expected charge formula (`audit.py`)

For each invoice, look up the carrier in the rate table:

1. **Base charge**
   - `Per_CWT`: `max(Weight_lbs / 100 * Base_Rate_Per_CWT, Min_Charge)`
   - `Per_Pallet`: `pallets * Base_Rate_Per_Pallet`, at least `Min_Charge`. Assume 1 pallet (no pallet count in the data; the one Summit invoice note says "1 pallet").
   - `Dimensional` (parcel): no box dimensions in the data, so use `Min_Charge`. **Documented assumption.**
2. **Fuel surcharge** = base × `Fuel_Surcharge_Pct` / 100. Applied to base only, not to accessorials (setting in `rules.py`: `FUEL_APPLIES_TO_ACCESSORIALS = False`).
3. **Allowed accessorial** = the contract fee from the rate table for that accessorial type, if the rules allow it (below). Otherwise 0.
4. **Expected total** = base + fuel + allowed accessorial.
5. **Variance** = Billed_Amount − Expected total, in $ and %.

Show every piece (base, fuel, accessorial, expected, billed, variance) as its own column, so anyone can follow the math.

## Contract rules (`rules.py`)

Each rule is a named constant with a comment saying where it came from.

- `RESIDENTIAL_WAIVED_CURBSIDE_UNDER_LBS = 150`: residential fee waived on curbside orders under 150 lbs (from NewAge's contract note on INV-88004).
- `OVERSIZE_MIN_LBS = 50`: no box dimensions in the data, so treat items under 50 lbs as not oversize. **Assumption, stated in the UI.**
- `LIFTGATE_ALLOWED_ON = ["White-Glove"]`: liftgate expected on white-glove orders.
- `OVERBILL_TOLERANCE_PCT = 5` and `OVERBILL_TOLERANCE_USD = 10`: flag only if billed is over expected by more than BOTH.
- `UNDERBILL_TOLERANCE_PCT = 5`: billed below expected by more than this is a "back-billing risk" (info, not an error).
- `LTL_DAMAGE_BENCHMARK_PCT = 1.24`: industry LTL damage rate (2025 shipper study). SKU damage is "elevated" above 3× the benchmark.

## Flags (one column each, plus a plain-English "Reason" column)

1. **DUPLICATE**: same Order_ID + Weight_lbs + Billed_Amount as an earlier invoice. Keep the first one; flag the later one. Reason: "Duplicate of INV-xxxx".
2. **ACCESSORIAL_NOT_ALLOWED**: the billed accessorial breaks a rule above. Reason names the rule.
3. **ACCESSORIAL_AMOUNT_MISMATCH**: allowed accessorial, but billed amount ≠ contract fee.
4. **OVERBILLED**: variance over both tolerances (skip duplicates; they're already flagged).
5. **UNDERBILLED**: back-billing risk (info).
6. **PEER_MISMATCH**: same carrier + same weight + same accessorial type billed at different amounts. Reason: "Billed $X; same shipment profile billed $Y on INV-xxxx".
7. **NOT_IN_CONTRACT** note: if the carrier delivers white-glove and the rate table has no white-glove service fee, add a note on overbilled rows: "Gap may be a white-glove charge that isn't in the contract. Confirm with carrier."

**Leakage $ per invoice** = full billed amount for duplicates; the accessorial amount for disallowed accessorials; the variance for overbilled rows. Don't double count.

## Carrier Scorecard

One row per carrier:
- Invoices, total billed, total expected, $ over, $ under, number of flagged invoices
- **Repeat issue** = 2 or more flagged invoices
- From shipments: orders, delivered, on-time %, late count, average days late, damage-on-arrival count, in transit
- Split by Delivery_Type where useful (Curbside vs White-Glove)

Sort by $ over, highest first.

## Damage & Returns

- Per SKU: return rate = returned / shipped, damage rate (from file), primary return reason, "Elevated" flag vs the benchmark rule
- Per carrier × delivery type: late rate and damage count from shipments
- **Patterns** (computed, then listed as plain text):
  - Carriers with late rate ≥ 50% on a delivery type (expect: Northbridge, White-Glove, 5 of 5 late, ~6 days)
  - SKUs with elevated damage (expect: Daybed Swing 20%, Sectional 18.9%, Fire Pit 14.9%)
  - Note when the data can't separate causes (e.g., Northbridge carries all white-glove orders, so carrier vs. service type can't be separated)
  - **Damaged-on-arrival orders linked to their SKU**: each damaged shipment with its SKU's damage rate. If damaged orders span more than one carrier and every damaged SKU is elevated, say it points to packaging rather than one carrier, and that 2 orders is too few to be sure (expect: Fire Pit 14.9% on Meridian, Grill 9.0% on Apex)
  - **Damage-driven returns**: returned units on SKUs whose primary return reason is Damage ÷ all returned units (expect: 173 of 206 = 84%). Labeled as based on each SKU's primary reason only.
- **Recommended actions** (rule-based text, editable in `rules.py`), each with an **owner** and a **measure**:
  - Late white-glove carrier → performance plan with a 30-day target, and qualify a second white-glove carrier
  - Elevated-damage SKUs → review packing and palletizing at the warehouse for those SKUs first; add photo-at-pickup to carrier terms

## Owners and measures (Director-level accountability)

Every recommendation names an owner from the team in NewAge's brief and a measure to check at 30 days. Text lives in `rules.py`.
- Exceptions Team Lead (Claims Coordinators): carrier disputes, catching leakage before payment
- Senior Transportation Manager (Transportation Coordinators): carrier performance plans, rate and minimum-charge negotiation
- Returns Team Lead (with the warehouse): packaging review on high-damage SKUs

## Cost Recommendations

Computed, each with: the finding, the $ in the sample, an annualized estimate (clearly labeled), the action, the owner and the measure.

1. **Northbridge billing**: sum of $ over on Northbridge invoices, average per invoice. Annualized estimate = average $ over × white-glove SKU units per year (90-day units × 4 for the white-glove SKUs in the shipments file). Action: dispute flagged invoices, get the white-glove charge written into the contract, rebid if not resolved.
2. **Rate-structure mismatch: negotiate the minimum charge** (the brief's own example of a cost action). Every per-weight LTL invoice is billed at the carrier's minimum (expect 9 of 9, duplicate excluded): a shipment needs ~1,000 lb to beat the minimum, and NewAge's heaviest SKU is 310 lb. So the per-CWT rate doesn't matter; the minimum + fuel does. Compare carriers on the contract cost of a light curbside shipment (min × (1 + fuel %): Apex $210.00, Meridian $225.70, Northbridge $239.85, Summit $254.10). Sample saving = bringing each curbside LTL shipment down to the best carrier's cost; annualized as that % × annual spend × curbside share (85%, from the brief). Action: use the best minimum as the benchmark to renegotiate the others (don't simply move volume to Apex: it has its own billing and damage issues).
3. **Stop incidental leakage before payment**: duplicates + disallowed accessorials as a % of billed spend. Annualized as that % × annual spend. Use a placeholder for annual spend, editable in the UI: `ANNUAL_FREIGHT_SPEND_ESTIMATE` in `rules.py`.

## Summary tab

Written for the COO. Lead with the one-line story that ties the priorities together (Northbridge: most overbilled, 0% on time, and the only white-glove carrier). Then three boxes, one per NewAge priority:
- **Outbound freight cost**: $ over contract found, top carrier
- **Incidentals**: duplicates + invalid accessorials found, $
- **Carrier non-performance**: late/damage pattern found, carrier named

Plus:
- **Time saved**: manual audit at an assumed 5 minutes per invoice (editable) vs. instant
- **Answer key check**: "NewAge's notes flagged N issues. The tool found all N without reading the notes, plus M more." Show the comparison table. Where a note gives a dollar amount that differs from the tool's, show both and explain: INV-88009's note says ~$95 over, the rate table gives $297.95; the ~$203 gap matches a white-glove charge that isn't in the rate table. Present it as a question for NewAge.
- **What changes at full scale**: carrier invoice/tracking feeds via EDI or API, runs daily, a person approves every dispute before it's sent, rules maintained by the team

## AI features (`ai.py`)

Three functions. Each sends Claude **only the computed result tables as text/JSON**, plus clear instructions:

1. `team_summary(results)`: a short weekly summary for the transportation team.
2. `dispute_email(carrier, flagged_rows)`: a professional dispute email listing each flagged invoice, the expected vs. billed amount, and the rule broken. Shown in the UI for a person to review and copy. **Never sent automatically.**
3. `ask(question, results)`: answers questions about the results.

System instructions for all three: use only the numbers provided; do not calculate new numbers; if the answer isn't in the data, say so; plain, professional tone.

If no API key is set, the app still works; the AI buttons show "Add an API key to enable."

## UI (`app.py`)

Tabs in this order: **Summary · Invoice Audit · Carrier Scorecard · Damage & Returns · Recommendations · Ask Claude · Approach & Assumptions**

- Flagged rows highlighted; filter "show flagged only"
- "Approach & Assumptions" tab starts with **what I prioritized, what I left out, and why** (the brief says this judgment is evaluated), then lists every rule and assumption from `rules.py` in plain English
- Optional: file uploader to swap in new CSVs with the same columns

## Build order (do one step at a time, check before moving on)

1. **Setup**: install `uv` and Python 3.12, create the project, `git init`, add `.gitignore`, first commit.
2. **`audit.py` + tests**: expected charge and flags. Run the tests. Must match these checks:
   - INV-88001 Meridian 85 lb: base 185.00, fuel 40.70, expected 225.70, billed 212.50 → UNDERBILLED
   - INV-88004 Apex 120 lb Residential: expected 210.00, ACCESSORIAL_NOT_ALLOWED (curbside under 150 lb), leakage $60
   - INV-88007 Vanguard 45 lb Oversize: ACCESSORIAL_NOT_ALLOWED (under 50 lb), leakage $45
   - INV-88008-B: DUPLICATE of INV-88008, leakage $212.50
   - INV-88009 Northbridge 240 lb Liftgate: expected 314.85, billed 612.80 → OVERBILLED; PEER_MISMATCH with INV-88002 ($474.05)
   - Northbridge: all 5 invoices OVERBILLED
   - Commit.
3. **Scorecard + damage functions**: check Northbridge = 5 of 5 white-glove late, average ~6.2 days. Commit.
4. **Streamlit UI**: run locally, click through every tab. Commit.
5. **Recommendations + summary + answer key check**, plus owners/measures, damage-on-arrival links, damage-driven return share, and the Approach section. Commit.
6. **AI features**: test each button. Commit.
7. **README**: how it works, assumptions, limits, full-scale plan. Commit.
8. **Deploy**: push to GitHub, deploy on Streamlit Community Cloud, add the API key in the app's secrets, test the public link. Commit.

Commit after each step with a clear message. The history shows how the tool was built.

## Out of scope (and why)

- Lane analysis: no origin/destination in the data
- Predictive models: 12 orders is too few
- Live system integrations: the brief says not needed
- Extra synthetic data: not needed to prove the logic
