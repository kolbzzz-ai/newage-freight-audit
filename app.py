"""NewAge Freight Audit Assistant: the web page.

UI only (tabs, tables, buttons). Every number comes from audit.py.
Run with:  uv run streamlit run app.py
"""

import pandas as pd
import streamlit as st

import audit
import rules

PROBLEM_COLOR = "background-color: rgba(255, 75, 75, 0.20)"
INFO_COLOR = "background-color: rgba(255, 190, 50, 0.20)"
MONEY = "${:,.2f}"


# --- Helpers -----------------------------------------------------------------

# Load the data and run the audit once; cached so the page stays fast.
@st.cache_data
def load_results():
    data = audit.load_data()
    return data, audit.run_audit(data)


# Color whole rows: red where `problem` is true, amber where `info` is true.
def highlight_rows(table, problem, info=None):
    def colors(_):
        styles = pd.DataFrame("", index=table.index, columns=table.columns)
        if info is not None:
            styles.loc[info[info].index, :] = INFO_COLOR
        styles.loc[problem[problem].index, :] = PROBLEM_COLOR
        return styles
    return table.style.apply(colors, axis=None)


# Show a table full width with no index column.
def show_table(table):
    st.dataframe(table, hide_index=True, width="stretch")


# Show a list of plain-text findings as bullets.
def show_bullets(lines, empty_text="Nothing found."):
    if not lines:
        st.write(empty_text)
    for line in lines:
        st.markdown(f"- {line}")


# --- Tabs --------------------------------------------------------------------

# Summary tab (filled in at step 5).
def summary_tab(results):
    st.info("The summary, time saved and answer key check are coming in the next build step.")


# Invoice Audit tab: expected vs. billed for every invoice, with flags.
def invoice_audit_tab(results):
    audited = results["audited"]
    flagged = audited["Flagged"]
    underbilled = audited["UNDERBILLED"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Invoices audited", len(audited))
    c2.metric("Flagged invoices", int(flagged.sum()))
    c3.metric("Leakage found", MONEY.format(audited["Leakage_USD"].sum()))
    c4.metric("Back-billing risks", int(underbilled.sum()))

    st.caption(
        "Red rows: NewAge may be paying too much. Amber rows: billed below contract, so the "
        "carrier may send a correction later (information only). The audit never reads the Notes column."
    )
    flagged_only = st.toggle("Show flagged only")

    columns = {
        "Invoice_ID": "Invoice", "Carrier": "Carrier", "Delivery_Type": "Delivery",
        "Weight_lbs": "Weight (lb)", "Accessorial_Type": "Accessorial",
        "Base": "Base", "Fuel": "Fuel", "Allowed_Accessorial": "Allowed accessorial",
        "Expected_Total": "Expected", "Billed_Amount": "Billed",
        "Variance_USD": "Variance $", "Variance_Pct": "Variance %",
        **{flag: flag for flag in audit.FLAG_COLUMNS},
        "Leakage_USD": "Leakage", "Reason": "Reason",
    }
    table = audited[list(columns)].rename(columns=columns)
    for flag in audit.FLAG_COLUMNS:
        table[flag] = table[flag].map({True: "✓", False: ""})

    if flagged_only:
        table, flagged, underbilled = table[flagged], flagged[flagged], underbilled[flagged]

    money = ["Base", "Fuel", "Allowed accessorial", "Expected", "Billed", "Variance $", "Leakage"]
    styled = highlight_rows(table, flagged, underbilled).format(
        {**{c: MONEY for c in money}, "Variance %": "{:+.1f}%", "Weight (lb)": "{:g}"}
    )
    show_table(styled)


# Carrier Scorecard tab: billing problems and delivery performance per carrier.
def scorecard_tab(results):
    st.subheader("Carrier scorecard")
    st.caption("Sorted by $ over contract, highest first. Repeat issue = "
               f"{rules.REPEAT_ISSUE_MIN_FLAGS} or more flagged invoices.")
    scorecard = results["scorecard"].copy()
    scorecard["Repeat_Issue"] = scorecard["Repeat_Issue"].map({True: "Yes", False: ""})
    money = ["Total_Billed", "Total_Expected", "Over_USD", "Under_USD"]
    styled = highlight_rows(scorecard, scorecard["Repeat_Issue"] == "Yes").format(
        {**{c: MONEY for c in money}, "On_Time_Pct": "{:.0f}%", "Late_Rate_Pct": "{:.0f}%",
         "Avg_Days_Late": "{:.1f}"},
        na_rep="—",
    )
    show_table(styled)

    st.subheader("By delivery type")
    show_table(results["perf_by_type"].style.format(
        {"On_Time_Pct": "{:.0f}%", "Late_Rate_Pct": "{:.0f}%", "Avg_Days_Late": "{:.1f}"}, na_rep="—"
    ))


# Damage & Returns tab: SKU damage vs. benchmark, carrier late rates, patterns and actions.
def damage_tab(results):
    skus = results["skus"]
    benchmark = rules.LTL_DAMAGE_BENCHMARK_PCT
    st.subheader("SKU damage and returns")
    st.caption(
        f"Industry LTL damage benchmark: {benchmark}%. Elevated = above "
        f"{rules.ELEVATED_DAMAGE_MULTIPLE}x ({benchmark * rules.ELEVATED_DAMAGE_MULTIPLE:.2f}%), shown amber. "
        f"Severe = above {rules.SEVERE_DAMAGE_MULTIPLE}x ({benchmark * rules.SEVERE_DAMAGE_MULTIPLE:.1f}%), shown red."
    )
    columns = ["SKU", "Product_Name", "Category", "Big_Bulky", "Total_Shipped_90d", "Total_Returned_90d",
               "Return_Rate_Pct", "Damage_Rate_Pct", "Return_Reason_Primary"]
    styled = highlight_rows(skus[columns], skus["Severe_Damage"], skus["Elevated_Damage"]).format(
        {"Return_Rate_Pct": "{:.1f}%", "Damage_Rate_Pct": "{:.1f}%"}
    )
    show_table(styled)

    st.subheader("Late and damaged deliveries by carrier and delivery type")
    perf = results["perf_by_type"]
    late = perf["Late_Rate_Pct"] >= rules.LATE_PATTERN_RATE_PCT
    show_table(highlight_rows(perf, late).format(
        {"On_Time_Pct": "{:.0f}%", "Late_Rate_Pct": "{:.0f}%", "Avg_Days_Late": "{:.1f}"}, na_rep="—"
    ))

    st.subheader("Patterns found")
    show_bullets(results["late_patterns"] + results["damage_patterns"])
    for note in results["confound_notes"]:
        st.warning(note)

    st.subheader("Recommended actions")
    show_bullets(results["actions"])


# Recommendations tab (filled in at step 5).
def recommendations_tab(results):
    st.info("Cost recommendations with dollar figures are coming in the next build step.")


# Ask Claude tab (filled in at step 6).
def ask_claude_tab(results):
    st.info("The Claude assistant (team summary, dispute emails, questions) is coming in build step 6.")


# Assumptions tab: every rule and assumption from rules.py in plain English.
def assumptions_tab():
    st.subheader("How the expected charge is calculated")
    show_bullets([
        "Per-CWT carriers: weight ÷ 100 × rate per CWT, but never less than the carrier's minimum charge.",
        f"Per-pallet carriers: {rules.PALLETS_PER_SHIPMENT} pallet per shipment × rate per pallet, at least the "
        "minimum charge. **Assumption:** the data has no pallet count; the one Summit invoice says \"1 pallet\".",
        "Parcel (dimensional) carriers: the minimum charge. **Assumption:** the data has no box dimensions.",
        "Fuel surcharge = base × the carrier's fuel %. "
        + ("Also applied to accessorials." if rules.FUEL_APPLIES_TO_ACCESSORIALS else "Not applied to accessorials."),
        "Expected total = base + fuel + the contract fee for any allowed accessorial.",
    ])
    st.subheader("Accessorial rules")
    show_bullets([
        f"Residential fee is waived on curbside orders under {rules.RESIDENTIAL_WAIVED_CURBSIDE_UNDER_LBS} lbs "
        "(NewAge's contract note on INV-88004).",
        f"**Assumption:** items under {rules.OVERSIZE_MIN_LBS} lbs are not oversize (the data has no box dimensions).",
        f"Liftgate is allowed only on {', '.join(rules.LIFTGATE_ALLOWED_ON)} orders.",
        "Any accessorial type not in the carrier's rate table is not allowed.",
    ])
    st.subheader("Flags")
    show_bullets([
        f"**Overbilled:** billed is more than {rules.OVERBILL_TOLERANCE_PCT}% AND more than "
        f"${rules.OVERBILL_TOLERANCE_USD} above expected.",
        f"**Underbilled (back-billing risk):** billed is more than {rules.UNDERBILL_TOLERANCE_PCT}% below "
        "expected. Information only, not counted as a problem.",
        "**Duplicate:** same order, weight and amount as an earlier invoice. The first one is kept.",
        "**Peer mismatch:** same carrier, weight and accessorial billed at different amounts.",
        "**White-glove note:** the rate table has no white-glove fee, so gaps on white-glove carriers may be "
        "an uncontracted service charge. Confirm with the carrier.",
        "**Leakage** is counted once per invoice: the whole invoice for a duplicate, the fee for a disallowed "
        "accessorial, otherwise the amount overbilled.",
    ])
    st.subheader("Carriers and damage")
    show_bullets([
        f"A carrier has a **repeat issue** at {rules.REPEAT_ISSUE_MIN_FLAGS} or more flagged invoices.",
        f"A carrier is a **late-delivery pattern** when {rules.LATE_PATTERN_RATE_PCT}% or more of its delivered "
        "orders on a delivery type were late.",
        f"Industry LTL damage benchmark: {rules.LTL_DAMAGE_BENCHMARK_PCT}% (2025 shipper study). "
        f"Elevated = above {rules.ELEVATED_DAMAGE_MULTIPLE}x; severe (fix first) = above "
        f"{rules.SEVERE_DAMAGE_MULTIPLE}x, our choice to rank the elevated SKUs.",
    ])


# --- Page --------------------------------------------------------------------

# Lay out the page: title and the seven tabs in order.
def main():
    st.set_page_config(page_title="NewAge Freight Audit", page_icon="🚚", layout="wide")
    st.title("NewAge Freight Audit Assistant")
    st.caption("Invoice and rate audit, carrier performance, and damage analysis. "
               "Code does all the math; Claude only writes the words.")
    data, results = load_results()

    tabs = st.tabs(["Summary", "Invoice Audit", "Carrier Scorecard", "Damage & Returns",
                    "Recommendations", "Ask Claude", "Assumptions"])
    with tabs[0]:
        summary_tab(results)
    with tabs[1]:
        invoice_audit_tab(results)
    with tabs[2]:
        scorecard_tab(results)
    with tabs[3]:
        damage_tab(results)
    with tabs[4]:
        recommendations_tab(results)
    with tabs[5]:
        ask_claude_tab(results)
    with tabs[6]:
        assumptions_tab()


main()
