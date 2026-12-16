# NewAge Freight Audit Assistant

**Live app:** https://newage-freight-audit.streamlit.app/ (no login needed)

A small web app for NewAge Products' transportation team. It reads carrier invoices, the carrier rate table, shipment tracking and SKU returns, then shows:

- **Invoice & rate audit:** what each invoice *should* have cost under the contract vs. what was billed, with every discrepancy flagged and explained.
- **Carrier scorecard:** which carriers repeat billing problems and miss delivery dates.
- **Damage & returns:** which SKUs and carriers show elevated damage or late delivery, with a recommended action.
- **Cost recommendations:** specific actions with dollar figures, an owner and a measure.
- **Summary:** results tied to NewAge's three priorities: outbound freight cost, incidentals and carrier non-performance.
- **Claude, where you need it:** an **Ask Claude** bubble on every tab answers questions about the results while you look at the data; the Summary tab has Claude write the weekly team summary; and the Carrier Scorecard drafts a dispute email for the selected carrier.

Built by Kolby Mailloux for Part 2 of the NewAge Director of Transportation project, using Claude Code.

---

## The one design rule

**Code does all the math; Claude does the language.**

Every expected charge, flag, total and estimate is calculated by plain Python in `audit.py`, using the contract rules in `rules.py`. Claude never calculates anything. It receives only the finished results, as JSON, with instructions to use only those numbers and to say so when the data can't answer a question.

Why: audit numbers have to be exact, repeatable and explainable line by line. A rules engine gives that; a language model doesn't. A language model *is* good at the parts that take people time: writing the weekly summary, drafting a firm but professional dispute email, and answering "why?" questions in plain English. So each does the job it's best at.

When tested against the live API, every dollar figure and percentage in Claude's replies (49 of 49) matched the computed results.

---

## What it found in NewAge's sample data

| Finding | Detail |
|---|---|
| **$1,390.25 leakage** across 9 of 13 invoices | Counted once per invoice |
| **Northbridge overbilled on 5 of 5 invoices** | $1,034.35 over contract, $206.87 per invoice on average |
| **Duplicate invoice** | INV-88008-B repeats INV-88008: $212.50 |
| **Accessorials that shouldn't apply** | INV-88004 residential fee on a 120 lb curbside order ($60); INV-88007 oversize fee on a 45 lb item ($45) |
| **Peer mismatch** | INV-88002 and INV-88009: same carrier, weight and liftgate, billed $474.05 vs. $612.80 |
| **Northbridge late on 5 of 5 white-glove orders** | Average 6.2 days late; Northbridge carries every white-glove order |
| **Damage points to the product** | Both damaged-on-arrival orders were high-damage SKUs (Fire Pit 14.9%, Grill 9.0%) on two different carriers, which points to packaging rather than one carrier. Only 2 orders, so a lead, not proof. |
| **84% of returned units** | Are on SKUs whose main return reason is damage (173 of 206) |
| **Every per-weight LTL invoice hit the minimum charge** | 9 of 9; a shipment needs ~1,000 lb before the per-weight rate matters, and the heaviest SKU is 310 lb |

**Answer key check:** NewAge's invoice notes flagged 4 issues. The tool found all 4 **without reading the notes**, plus 5 more. The audit drops the `Notes` column before any calculation, and a test proves that scrambling the notes changes nothing.

**One open question for NewAge:** the note on INV-88009 says it's over by "~$95". The rate table gives $297.95 over. The ~$203 difference matches a white-glove service charge that isn't in the rate table. The tool flags this on every Northbridge invoice as "may be a white-glove charge that isn't in the contract; confirm with carrier".

---

## How the expected charge is calculated

For each invoice, look up the carrier's row in the rate table:

1. **Base charge**
   - Per-CWT carriers: weight ÷ 100 × rate per CWT, never less than the minimum charge.
   - Per-pallet carriers: 1 pallet × rate per pallet, at least the minimum charge.
   - Parcel (dimensional) carriers: the minimum charge.
2. **Fuel surcharge** = base × the carrier's fuel %. Applied to the base only.
3. **Allowed accessorial** = the contract fee for that accessorial, if the rules allow it; otherwise $0.
4. **Expected total** = base + fuel + allowed accessorial.
5. **Variance** = billed − expected, in $ and %.

**Worked example: INV-88009** (Northbridge, 240 lb, white-glove, liftgate, billed $612.80)

| Step | Calculation | Amount |
|---|---|---|
| Base | 240 ÷ 100 × $19.75 = $47.40, below the $195 minimum | $195.00 |
| Fuel | $195.00 × 23% | $44.85 |
| Liftgate | Allowed on home deliveries; contract fee | $75.00 |
| **Expected** | | **$314.85** |
| Billed | | $612.80 |
| **Over contract** | 94.6%, well past both tolerances | **$297.95** |

### Flags

| Flag | Rule |
|---|---|
| `DUPLICATE` | Same order, weight and billed amount as an earlier invoice. The first is kept. |
| `ACCESSORIAL_NOT_ALLOWED` | The accessorial breaks a contract rule (see below). |
| `ACCESSORIAL_AMOUNT_MISMATCH` | Allowed accessorial, but billed at a different amount than the contract fee. |
| `OVERBILLED` | Billed is over expected by more than 5% **and** more than $10. |
| `UNDERBILLED` | Billed is more than 5% under expected: a back-billing risk. Information only. |
| `PEER_MISMATCH` | Same carrier, weight and accessorial billed at different amounts. |

**Leakage** is counted once per invoice: the whole invoice for a duplicate, the fee for a disallowed accessorial, otherwise the amount overbilled.

---

## Assumptions

All of these live in `rules.py` as named constants, each with a comment saying where it came from. They're also listed in plain English on the app's **Approach & Assumptions** tab.

| Assumption | Why |
|---|---|
| Residential fee waived on curbside orders under 150 lb | NewAge's contract note on INV-88004 |
| Items under 50 lb are not oversize | The data has no box dimensions |
| Liftgate allowed on curbside and white-glove orders | Homes have no loading dock; NewAge's note on INV-88002 confirms it for white-glove |
| 1 pallet per per-pallet shipment | No pallet count in the data; the Summit invoice says "1 pallet" |
| Parcel shipments at the minimum charge | No box dimensions for dimensional pricing |
| Fuel surcharge on base only | Common contract structure; one switch in `rules.py` to change it |
| Overbilled = more than 5% **and** $10 over | Ignore rounding and trivial differences |
| SKU damage "elevated" above 3× the 1.24% LTL benchmark; "severe" above 10× | Benchmark from a 2025 shipper study; 10× ranks which SKUs to fix first |
| Repeat issue = 2+ flagged invoices; late pattern = 50%+ late | Simple, explainable thresholds |
| 5 minutes to audit one invoice by hand | Assumption for the time-saved estimate. Editable in the app. |

**Two judgment calls worth knowing:**
- **INV-88004 counts $60 of leakage, but is only $38.40 over its expected total.** The $60 residential fee shouldn't be there at all, so $60 is the amount to dispute. The rest of that invoice was billed slightly under contract.
- **Small underbills are still flagged.** INV-88011 is flagged as underbilled by $2.25 (15% of a $14.75 parcel). The underbilled flag uses a percentage only; adding a dollar minimum, like the overbilled rule has, is a one-line change.

---

## What I prioritized, what I left out, and why

The brief asks for depth on two or three things over shallow coverage of everything, in roughly 3–5 hours.

**Prioritized**
- **The invoice and rate audit.** It's where money is provably recoverable today, and every number can be checked by hand.
- **Explainability.** Every piece of the math is its own column, and every flag has a plain-English reason.
- **Owners and measures.** Every recommendation names an owner from the team in the brief (Exceptions Team Lead, Senior Transportation Manager, Returns Team Lead) and a measure to check at 30 days.
- **Checking against NewAge's own answer key**, without letting the audit read it.

**Left out**
- **Lane analysis:** the data has no origin or destination.
- **Predictive models:** 12 orders is too few to predict anything.
- **Live system integrations:** the brief says they aren't needed.
- **Extra synthetic data:** the sample proves the logic; invented data would add noise, not evidence.

### Limits to be honest about
- **13 invoices and 12 orders is a small sample.** Patterns like "Northbridge is late on every white-glove order" are clear here but need confirming on full volume.
- **Carrier vs. service type can't be separated.** Northbridge carries every white-glove order, so its late deliveries could be a Northbridge problem, a white-glove problem, or both.
- **No yearly projections.** Cost recommendations show the dollars and the share of spend in the sample only. 13 invoices are too few to project, and NewAge built the sample to contain errors, so real rates are likely lower. The next step is to re-run on a full month of invoices.
- **Damage-driven returns use each SKU's main return reason.** The data has no reason per return.
- **Claude can still word things imperfectly.** That's why dispute emails are drafts in an editable box, and nothing is ever sent automatically.

---

## What changes at full scale

- **Data comes in automatically.** Carrier invoices and tracking arrive via EDI or carrier APIs instead of CSV files.
- **It runs every day, before payment,** across all ~25 carriers, holding duplicates and invalid accessorials automatically.
- **A person approves every dispute** before it's sent. Claims Coordinators review Claude's drafts, not write them from scratch.
- **The team owns the rules.** Contract terms live in one place (`rules.py` today, a maintained rules table later) and change when contracts change.
- **Lanes and box dimensions get added** to the data, unlocking lane-level cost analysis and proper dimensional pricing.
- **Trends over time:** weekly carrier scorecards and damage rates, so performance plans have a baseline and a target.

### How I'd iterate next
1. Get the real rate contracts, including any white-glove fees, and re-run the Northbridge numbers.
2. Run it on a full month of invoices to turn the sample percentages into real yearly figures.
3. Add origin/destination to unlock lane analysis and carrier consolidation.
4. Track whether disputed credits are actually recovered.

---

## How it's built

| File | What it does |
|---|---|
| `app.py` | The web page (Streamlit): tabs, tables, buttons. No business logic. |
| `audit.py` | All calculations, as small plain functions: expected charge, flags, leakage, scorecard, damage patterns, cost recommendations, answer key check. |
| `rules.py` | Every contract rule, assumption, owner and action text, as named constants with comments. |
| `charts.py` | The charts (Plotly). Drawing only; every number comes from `audit.py`. |
| `ai.py` | The three Claude calls (summary, dispute email, questions) and the JSON of results Claude is allowed to see. |
| `data/` | The four CSVs exactly as NewAge sent them. |
| `tests/` | 21 tests: the expected results for key invoices, scorecard and damage findings, cost recommendations, the answer key, that Notes are never used, and that the app runs with and without an API key. |

**Stack:** Python 3.12 (managed with `uv`), Streamlit, pandas, Plotly, and the Anthropic Python SDK. Claude model: `claude-sonnet-5-5`.

**AI safeguards:** Claude sees only computed results (the "What Claude sees" panel in the app shows the exact data). Each browser session is capped at 25 Claude requests. If Claude declines a request, the API retries it on a fallback model. Without an API key, the app still works and the AI buttons say how to enable them.

---

## Run it locally

You need [`uv`](https://docs.astral.sh/uv/) installed.

```bash
uv sync                          # install Python 3.12 and the dependencies
uv run streamlit run app.py      # open http://localhost:8501
uv run pytest                    # run the tests
```

**To enable the AI features**, put an Anthropic API key in `.streamlit/secrets.toml` (this file is git-ignored and never committed):

```toml
ANTHROPIC_API_KEY = "sk-ant-..."
```

or set the `ANTHROPIC_API_KEY` environment variable.

**When deployed on Streamlit Community Cloud**, add the same line under the app's **Settings → Secrets**. Cloud installs from `requirements.txt`, which is generated from the lock file with `uv export --no-dev --no-hashes --no-emit-project -o requirements.txt` (re-run it after adding a package).

**To change a rule**, edit `rules.py` and the audit, flags, charts and recommendations all follow. For example, raising `OVERSIZE_MIN_LBS` to 400 makes INV-88003's oversize fee (a 310 lb item) disallowed. (The tests check today's rules, so they'll flag a change like this; update them when a contract really changes.)
