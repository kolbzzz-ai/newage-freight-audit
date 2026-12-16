"""NewAge Freight Audit Assistant: the web page.

UI only (tabs, charts, tables, buttons). Every number comes from audit.py;
charts are drawn by charts.py.
Run with:  uv run streamlit run app.py
"""

import base64
import os
from pathlib import Path

import anthropic
import pandas as pd
import streamlit as st

import ai
import audit
import charts
import rules

PROBLEM_COLOR = "background-color: rgba(208, 59, 59, 0.18)"
WATCH_COLOR = "background-color: rgba(250, 178, 25, 0.20)"  # amber: worth watching (elevated damage)
UNDER_COLOR = "background-color: rgba(12, 163, 12, 0.16)"   # green: billed under contract, not overpaying
MONEY = "${:,.2f}"


# Format a dollar amount that can be negative as -$13.20 rather than $-13.20.
def signed_money(value):
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"

CHART_CONFIG = {"displayModeBar": False}
LOGO = Path(__file__).parent / "assets" / "newage-logo-white.svg"
BRAND_BLACK = "#0a0a0a"  # NewAge's navigation bar color

# Issue filter labels -> flag columns in the audit table.
ISSUES = {
    "Duplicate": "DUPLICATE",
    "Accessorial not allowed": "ACCESSORIAL_NOT_ALLOWED",
    "Accessorial fee mismatch": "ACCESSORIAL_AMOUNT_MISMATCH",
    "Over contract": "OVERBILLED",
    "Peer mismatch": "PEER_MISMATCH",
    "Under contract (info)": "UNDERBILLED",
}
BADGE_COLOR = {flag: "red" for flag in audit.PROBLEM_FLAGS} | {"UNDERBILLED": "green"}


# --- Helpers -----------------------------------------------------------------

# Load the data and run the audit once; cached so the page stays fast.
@st.cache_data
def load_results():
    data = audit.load_data()
    return data, audit.run_audit(data)


# Color whole rows: red where `problem` is true, and `info_color` where `info` is true.
def highlight_rows(table, problem, info=None, info_color=WATCH_COLOR):
    def colors(_):
        styles = pd.DataFrame("", index=table.index, columns=table.columns)
        if info is not None:
            styles.loc[info[info].index, :] = info_color
        styles.loc[problem[problem].index, :] = PROBLEM_COLOR
        return styles
    return table.style.apply(colors, axis=None)


# Draw a Plotly chart full width, optionally calling `on_click` when a bar or point is clicked.
def show_chart(fig, key=None, on_click=None):
    if on_click:
        st.plotly_chart(fig, key=key, on_select=on_click, selection_mode="points", config=CHART_CONFIG)
    else:
        st.plotly_chart(fig, key=key, config=CHART_CONFIG)


# The first clicked point's label on a chart (the bar's name on a horizontal bar chart).
def clicked_label(chart_key):
    points = st.session_state[chart_key].selection.points
    return points[0]["y"] if points else None


# --- Header ------------------------------------------------------------------

# A dark NewAge-style bar with the white logo and the tool's name.
def brand_bar():
    logo = base64.b64encode(LOGO.read_bytes()).decode()
    st.markdown(
        f"""
        <div style="background:{BRAND_BLACK}; border-radius:12px; padding:20px 28px; margin-bottom:8px;
                    display:flex; align-items:center; gap:24px; flex-wrap:wrap;">
          <img src="data:image/svg+xml;base64,{logo}" alt="NewAge Products" style="height:44px;">
          <div style="border-left:1px solid #3a3a38; padding-left:24px; color:#ffffff;">
            <div style="font-size:1.45rem; font-weight:700; line-height:1.2;">Freight Audit Assistant</div>
            <div style="font-size:0.85rem; color:#c3c2b7; margin-top:2px;">
              Invoice and rate audit · carrier performance · damage analysis
            </div>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# Four headline numbers across the top of every tab.
def headline(results):
    audited, scorecard, skus = results["audited"], results["scorecard"], results["skus"]
    worst = scorecard.sort_values("On_Time_Pct").iloc[0]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Leakage found", MONEY.format(audited["Leakage_USD"].sum()), border=True,
              help="Duplicates + disallowed accessorials + amounts over contract, counted once per invoice.")
    c2.metric("Flagged invoices", f"{int(audited['Flagged'].sum())} of {len(audited)}", border=True)
    c3.metric(f"On time · {worst['Carrier']} (worst)", f"{worst['On_Time_Pct']:.0f}%", border=True)
    severe_above = rules.LTL_DAMAGE_BENCHMARK_PCT * rules.SEVERE_DAMAGE_MULTIPLE
    c4.metric(f"SKUs with severe damage (> {severe_above:.1f}%)", int(skus["Severe_Damage"].sum()), border=True)


# --- Summary -----------------------------------------------------------------

# One bordered box for a NewAge priority: title, a big number, and supporting points.
def priority_box(title, value, caption, points):
    with st.container(border=True, height="stretch"):
        st.markdown(f"#### {title}")
        st.metric(caption, value)
        for point in points:
            st.markdown(f"- {point}")


# The one-line story that ties the three priorities together.
def headline_story(results):
    p = results["priorities"]
    top = p["top_carrier"]
    on_time = results["scorecard"].set_index("Carrier").loc[top, "On_Time_Pct"]
    story = (f"**{top}** is the most overbilled carrier ({MONEY.format(p['top_carrier_usd'])} over contract) "
             f"and delivered {on_time:.0f}% of its orders on time.")
    if any(note.startswith(top) for note in results["confound_notes"]):
        story += " It also carries every white-glove order."
    touched = p["top_carrier_priorities"]
    if len(touched) > 1:
        count = {2: "two", 3: "all three"}[len(touched)]
        story += (f" Fixing this one carrier addresses {count} of NewAge's three priorities: "
                  f"{' and '.join(touched)}.")
    return story


# Summary tab: the three priorities, time saved, the answer key check, what changes at full scale,
# and Claude's written summary for the team.
def summary_tab(results, client, facts_json):
    p = results["priorities"]
    with st.container(border=True):
        st.markdown(f"#### :material/priority_high: {headline_story(results)}")

    c1, c2, c3 = st.columns(3)
    with c1:
        priority_box(":material/payments: Outbound freight cost", MONEY.format(p["over_contract_usd"]),
                     f"over contract on {p['over_contract_invoices']} invoices", [
                         f"{p['top_carrier']}: {MONEY.format(p['top_carrier_usd'])} of it",
                         "Light shipments always pay the carrier's minimum charge, so the minimum is the "
                         "number to negotiate (see Recommendations)",
                     ])
    with c2:
        priority_box(":material/receipt_long: Incidentals", MONEY.format(p["incidentals_usd"]),
                     "duplicates + accessorials that shouldn't apply", [
                         f"{p['duplicates']} duplicate invoice, {p['bad_accessorials']} accessorials billed "
                         "against the contract rules",
                         "Rules catch these before payment instead of after",
                     ])
    with c3:
        returns = results["damage_returns"]
        points = [f"{returns['pct']:g}% of returned units are on SKUs whose main return reason is damage"]
        if results["damage_links"] and "points to packaging" in results["damage_links"][-1]:
            points.insert(0, f"{p['damaged_orders']} orders damaged on arrival, both high-damage SKUs on different "
                             "carriers: points to packaging, though 2 orders is too few to be sure")
        if p["late_carriers"]:
            late = p["late_carriers"][0]
            points.insert(0, f"{late['Carrier']}, {late['Delivery_Type']}: average {late['Avg_Days_Late']:g} days late")
            value, caption = f"{late['Late']:g} of {late['Delivered']:g} late", f"{late['Delivery_Type']} orders"
        else:
            value, caption = "None", "late-delivery patterns"
        priority_box(":material/local_shipping: Carrier non-performance", value, caption, points)

    left, right = st.columns([1, 2], gap="large")
    with left:
        time_saved_box(len(results["audited"]))
    with right:
        answer_key_box(results["answer_key"])

    with st.container(border=True):
        st.markdown("#### :material/trending_up: What changes at full scale")
        for point in [
            "Carrier invoices and tracking come in automatically (EDI or API) instead of CSV files.",
            "The audit runs every day, before invoices are paid, across all ~25 carriers.",
            "A coordinator approves every dispute before it's sent; nothing goes to a carrier automatically.",
            "The team maintains the contract rules in one place as contracts change.",
        ]:
            st.markdown(f"- {point}")

    summary_section(client, facts_json)


# How long a person would take to audit these invoices by hand, with an editable assumption.
def time_saved_box(invoice_count):
    with st.container(border=True, height="stretch"):
        st.markdown("#### :material/timer: Time saved")
        minutes = st.number_input("Minutes to audit one invoice by hand (assumption)", min_value=1,
                                  max_value=60, value=rules.MANUAL_MINUTES_PER_INVOICE)
        saved = audit.time_saved(invoice_count, minutes)
        st.metric(f"{invoice_count} invoices by hand", f"{saved['manual_minutes']} min")
        st.markdown(f"The tool takes seconds. At full scale that's **{saved['hours_per_1000']:g} hours saved "
                    "per 1,000 invoices**.")


# NewAge's own notes vs. what the tool found without reading them.
def answer_key_box(key):
    with st.container(border=True, height="stretch"):
        st.markdown("#### :material/fact_check: Answer key check")
        st.markdown(f"NewAge's notes flagged **{key['newage_count']} issues**. The tool found "
                    f"**{key['tool_found']} of {key['newage_count']}** without reading the notes, plus "
                    f"**{len(key['extra_invoices'])} more**: {', '.join(key['extra_invoices'])}.")
        table = key["table"].assign(Found=key["table"]["Flagged"].map({True: "✓", False: "✗"}))
        table = table[["Invoice_ID", "Notes", "Found", "Leakage_USD"]].rename(
            columns={"Invoice_ID": "Invoice", "Notes": "NewAge's note", "Found": "Tool found it",
                     "Leakage_USD": "Tool's leakage"})
        st.dataframe(table.style.format({"Tool's leakage": MONEY}), hide_index=True, width="stretch")
        for _, row in key["table"].iterrows():
            if row["Comment"] != "Match.":
                st.info(f"**{row['Invoice_ID']}:** {row['Comment']}", icon=":material/help:")


# --- Invoice Audit -----------------------------------------------------------

# When a leakage bar is clicked, inspect that invoice.
def pick_invoice_from_chart():
    invoice = clicked_label("leak_chart")
    if invoice:
        st.session_state["invoice"] = invoice


# When a table row is clicked, inspect that invoice.
def pick_invoice_from_table():
    rows = st.session_state["invoice_table"].selection.rows
    if rows:
        st.session_state["invoice"] = st.session_state["shown_invoices"][rows[0]]


# The red/green badges and reasons for one invoice.
def show_invoice_issues(row):
    flags = [flag for flag in audit.FLAG_COLUMNS if row[flag]]
    if not flags:
        st.success("No issues: billed within tolerance of the contract rate.", icon=":material/check_circle:")
        return
    st.markdown(" ".join(f":{BADGE_COLOR[f]}-badge[{f.replace('_', ' ').title()}]" for f in flags))
    if row["Leakage_USD"] > 0:
        st.markdown(f"**{MONEY.format(row['Leakage_USD'])} at risk** ({row['Leakage_Type'].lower()})")
    for reason in row["Reason"].split(" | "):
        st.markdown(f"- {reason}")


# Invoice Audit tab: where money leaks, a step-by-step check of any invoice, and the full table.
def invoice_audit_tab(results):
    audited = results["audited"]
    st.session_state.setdefault("invoice", audited.loc[audited["Leakage_USD"].idxmax(), "Invoice_ID"])

    left, right = st.columns([3, 2], gap="large")
    with left:
        show_chart(charts.leakage_by_invoice(audited), key="leak_chart", on_click=pick_invoice_from_chart)
    with right:
        st.selectbox("Inspect an invoice", audited["Invoice_ID"], key="invoice")
        row = audited[audited["Invoice_ID"] == st.session_state["invoice"]].iloc[0]
        show_chart(charts.invoice_breakdown(row))
        if row["DUPLICATE"]:
            st.caption("This invoice is a duplicate, so NewAge should pay $0 on it. "
                       "The bars show what the original shipment should cost.")
        show_invoice_issues(row)

    st.divider()
    st.subheader("All invoices")
    f1, f2, f3 = st.columns([2, 3, 1], vertical_alignment="bottom")
    carriers = f1.multiselect("Carrier", sorted(audited["Carrier"].unique()), placeholder="All carriers")
    issues = f2.multiselect("Issue", list(ISSUES), placeholder="Any issue or none")
    flagged_only = f3.toggle("Flagged only", key="flagged_only")

    shown = audited
    if carriers:
        shown = shown[shown["Carrier"].isin(carriers)]
    if issues:
        shown = shown[shown[[ISSUES[i] for i in issues]].any(axis=1)]
    if flagged_only:
        shown = shown[shown["Flagged"]]
    st.session_state["shown_invoices"] = list(shown["Invoice_ID"])
    st.caption(f"{len(shown)} invoices · red = NewAge may be paying too much · green = billed under contract, "
               "so no overpayment (the carrier could still send a correction bill) "
               "· click a row to inspect it above · the audit never reads the Notes column")
    show_invoice_table(shown)


# The audit table with every piece of the math as its own column.
def show_invoice_table(shown):
    columns = {
        "Invoice_ID": "Invoice", "Carrier": "Carrier", "Delivery_Type": "Delivery",
        "Weight_lbs": "Weight (lb)", "Accessorial_Type": "Accessorial",
        "Base": "Base", "Fuel": "Fuel", "Allowed_Accessorial": "Allowed accessorial",
        "Expected_Total": "Expected", "Billed_Amount": "Billed",
        "Variance_USD": "Variance $", "Variance_Pct": "Variance %",
        "Leakage_USD": "Leakage", "Reason": "Reason",
    }
    table = shown[list(columns)].rename(columns=columns).reset_index(drop=True)
    flagged = shown["Flagged"].reset_index(drop=True)
    underbilled = shown["UNDERBILLED"].reset_index(drop=True)
    money = ["Base", "Fuel", "Allowed accessorial", "Expected", "Billed", "Variance $", "Leakage"]
    styled = highlight_rows(table, flagged, underbilled, UNDER_COLOR).format(
        {**{c: MONEY for c in money}, "Variance $": signed_money, "Variance %": "{:+.1f}%", "Weight (lb)": "{:g}"}
    )
    st.dataframe(styled, hide_index=True, width="stretch", key="invoice_table",
                 on_select=pick_invoice_from_table, selection_mode="single-row")


# --- Carrier Scorecard -------------------------------------------------------

# When a carrier bar is clicked, focus the scorecard on that carrier.
def pick_carrier_from_chart():
    carrier = clicked_label("carrier_chart")
    if carrier:
        st.session_state["carrier"] = carrier


# One bordered card per carrier with its key numbers and warning badges.
def carrier_card(card):
    with st.container(border=True):
        st.markdown(f"**{card['Carrier']}**")
        st.metric("$ over contract", MONEY.format(card["Over_USD"]))
        st.metric("On time", f"{card['On_Time_Pct']:.0f}%")
        badges = []
        if card["Repeat_Issue"]:
            badges.append(":red-badge[Repeat billing issue]")
        if card["Late_Rate_Pct"] >= rules.LATE_PATTERN_RATE_PCT:
            badges.append(f":red-badge[{card['Late']:g} of {card['Delivered']:g} late]")
        if card["Damaged"]:
            badges.append(f":orange-badge[{card['Damaged']:g} damaged]")
        if card["In_Transit"]:
            badges.append(f":gray-badge[{card['In_Transit']:g} in transit]")
        st.markdown(" ".join(badges) or ":green-badge[No issues]")


# Carrier Scorecard tab: cards, billing and on-time charts, days late per order, and a drill-down
# with a dispute email for the selected carrier.
def scorecard_tab(results, client, facts_json):
    scorecard = results["scorecard"]
    for column, (_, card) in zip(st.columns(len(scorecard)), scorecard.iterrows()):
        with column:
            carrier_card(card)

    left, right = st.columns(2, gap="large")
    with left:
        show_chart(charts.over_by_carrier(scorecard), key="carrier_chart", on_click=pick_carrier_from_chart)
    with right:
        show_chart(charts.on_time_by_carrier(results["perf_by_type"]))

    show_chart(charts.days_late_by_order(results["shipments"]))
    for note in results["confound_notes"]:
        st.caption(f"Note: {note}")

    st.session_state.setdefault("carrier", scorecard.iloc[0]["Carrier"])
    carrier = st.segmented_control("Drill into a carrier", list(scorecard["Carrier"]), key="carrier")
    if carrier:
        show_carrier_detail(results, carrier)
        dispute_section(client, facts_json, results["audited"], carrier)

    with st.expander("Full scorecard table"):
        st.dataframe(scorecard.style.format(
            {"Total_Billed": MONEY, "Total_Expected": MONEY, "Over_USD": MONEY, "Under_USD": MONEY,
             "On_Time_Pct": "{:.0f}%", "Late_Rate_Pct": "{:.0f}%", "Avg_Days_Late": "{:.1f}"}, na_rep="—"),
            hide_index=True, width="stretch")
        st.caption(f"Repeat issue = {rules.REPEAT_ISSUE_MIN_FLAGS} or more flagged invoices. "
                   "Under contract amounts are back-billing risk, not leakage.")


# One carrier's invoices and shipments side by side.
def show_carrier_detail(results, carrier):
    invoices = results["audited"][results["audited"]["Carrier"] == carrier]
    shipments = results["shipments"][results["shipments"]["Carrier"] == carrier]
    left, right = st.columns(2, gap="large")
    with left:
        st.markdown(f"**Invoices** · {len(invoices)}")
        table = invoices[["Invoice_ID", "Expected_Total", "Billed_Amount", "Leakage_USD", "Reason"]].rename(
            columns={"Invoice_ID": "Invoice", "Expected_Total": "Expected", "Billed_Amount": "Billed",
                     "Leakage_USD": "Leakage"})
        st.dataframe(highlight_rows(table, invoices["Flagged"], invoices["UNDERBILLED"], UNDER_COLOR).format(
            {"Expected": MONEY, "Billed": MONEY, "Leakage": MONEY}),
            hide_index=True, width="stretch")
    with right:
        st.markdown(f"**Shipments** · {len(shipments)}")
        table = shipments[["Order_ID", "SKU", "Delivery_Type", "Promised_Delivery", "Actual_Delivery",
                           "Days_Late", "Status"]].rename(
            columns={"Order_ID": "Order", "Delivery_Type": "Delivery", "Promised_Delivery": "Promised",
                     "Actual_Delivery": "Delivered", "Days_Late": "Days late"})
        problem = shipments["Late"] | shipments["Damaged"]
        st.dataframe(highlight_rows(table, problem).format({"Days late": "{:.0f}"}, na_rep="—"),
                     hide_index=True, width="stretch")


# --- Damage & Returns --------------------------------------------------------

# Damage & Returns tab: the one conclusion the charts can't show alone, SKU damage vs. benchmark, the SKU table.
def damage_tab(results):
    links = results["damage_links"]
    if links and "points to packaging" in links[-1]:
        st.info(links[-1], icon=":material/link:")

    show_chart(charts.sku_damage(results["skus"]))

    with st.expander("SKU table"):
        skus = results["skus"]
        columns = ["SKU", "Product_Name", "Category", "Big_Bulky", "Total_Shipped_90d", "Total_Returned_90d",
                   "Return_Rate_Pct", "Damage_Rate_Pct", "Return_Reason_Primary"]
        st.dataframe(highlight_rows(skus[columns], skus["Severe_Damage"], skus["Elevated_Damage"]).format(
            {"Return_Rate_Pct": "{:.1f}%", "Damage_Rate_Pct": "{:.1f}%"}), hide_index=True, width="stretch")


# --- Recommendations ---------------------------------------------------------

# One cost recommendation: finding, dollars, action, owner and measure.
def recommendation_card(number, rec):
    with st.container(border=True):
        st.markdown(f"### {number}. {rec['title']}")
        left, right = st.columns([3, 2], gap="large")
        with left:
            st.markdown(rec["finding"])
            st.markdown(f"**Action:** {rec['action']}")
            st.markdown(f"**Owner:** {rec['owner']}")
            st.markdown(f"**Measure:** {rec['measure']}")
        with right:
            m1, m2 = st.columns(2)
            m1.metric("In the sample", MONEY.format(rec["sample_usd"]))
            m2.metric("Yearly estimate", f"${rec['annual_usd']:,.0f}")
            st.caption(f"**How the estimate is made:** {rec['annual_basis']}")
            if "table" in rec:
                show_chart(charts.light_shipment_cost(rec["table"]))


# Recommendations tab: cost actions with dollar figures, then one action plan with owners.
def recommendations_tab(data, results):
    spend = st.number_input("Annual outbound freight spend ($), used only for the yearly estimates",
                            min_value=0, value=rules.ANNUAL_FREIGHT_SPEND_ESTIMATE, step=500_000,
                            key="annual_spend")
    st.caption("This is a placeholder: replace it with NewAge's real spend. Yearly figures are rough estimates "
               "scaled up from a 13-invoice sample, not forecasts.")
    recs = audit.cost_recommendations(data, results, spend)
    for number, rec in enumerate(recs, start=1):
        recommendation_card(number, rec)

    st.subheader("Action plan")
    st.caption("Every action from the audit, with who owns it and how we'll know it worked.")
    plan = [{"Action": r["action"], "Owner": r["owner"], "Measure": r["measure"]} for r in recs]
    plan += [{"Action": a["action"], "Owner": a["owner"], "Measure": a["measure"]} for a in results["actions"]]
    st.table(pd.DataFrame(plan, index=range(1, len(plan) + 1)))


# --- Claude: summary, dispute email, and the chat bubble ---------------------


# The Anthropic API key from Streamlit secrets (when deployed) or the environment (when run locally).
def api_key():
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")
    except Exception:  # no secrets file at all
        key = None
    return key or os.environ.get("ANTHROPIC_API_KEY")


# Stream one Claude reply onto the page. Returns the text, or None if it couldn't run.
def run_claude(make_reply):
    used = st.session_state.get("ai_calls", 0)
    if used >= rules.AI_CALLS_PER_SESSION:
        st.warning(f"This session has used its {rules.AI_CALLS_PER_SESSION} Claude requests. "
                   "Reload the page to start a new session.")
        return None
    st.session_state["ai_calls"] = used + 1
    try:
        return st.write_stream(make_reply())
    except anthropic.AuthenticationError:
        st.error("The API key was rejected. Check the key in the app's secrets.")
    except anthropic.RateLimitError:
        st.error("Claude is rate-limited right now. Wait a minute and try again.")
    except anthropic.APIConnectionError:
        st.error("Couldn't reach Claude. Check the internet connection and try again.")
    except anthropic.APIStatusError as error:
        st.error(f"Claude returned an error ({error.status_code}). Try again in a moment.")
    return None


# Team summary: Claude writes this week's summary from the computed results.
def summary_section(client, facts_json):
    st.markdown("#### :material/summarize: This week's summary for the team")
    st.caption("Claude writes a short summary from the results above, one section per priority.")
    if st.button("Write this week's summary with Claude", disabled=client is None):
        with st.container(border=True):
            text = run_claude(lambda: ai.team_summary(client, facts_json))
        if text:
            st.session_state["team_summary"] = text
    elif "team_summary" in st.session_state:
        with st.container(border=True):
            st.markdown(st.session_state["team_summary"])


# Dispute email: Claude drafts one per carrier for a person to review, edit and send themselves.
def dispute_section(client, facts_json, audited, carrier):
    flagged = audited[(audited["Carrier"] == carrier) & audited["Flagged"]]
    if flagged.empty:
        st.caption(f"{carrier} has no flagged invoices, so there's nothing to dispute.")
        return
    st.markdown(f"#### :material/mail: Dispute email to {carrier}")
    st.caption(f"Claude drafts an email covering the {len(flagged)} flagged invoice(s) above, for a person to "
               "review and edit. **Nothing is ever sent automatically.**")
    key = f"dispute_{carrier}"
    if st.button(f"Draft dispute email to {carrier}", disabled=client is None):
        with st.container(border=True):
            text = run_claude(lambda: ai.dispute_email(client, carrier, facts_json))
        if text:
            st.session_state[key] = text
            st.rerun()
    if key in st.session_state:
        st.text_area("Review and edit, then copy into your email", st.session_state[key], height=420,
                     key=f"edit_{carrier}")


# Ask: questions about the results, answered only from the computed data.
def ask_section(client, facts_json):
    history = st.session_state.setdefault("chat", [])
    conversation = st.container()  # earlier and new messages go here, above the question box
    with conversation:
        for message in history:
            with st.chat_message(message["role"]):
                st.markdown(message["content"])
    suggestion = st.pills("Try a question", [
        "Which invoices should we dispute first, and why?",
        "Why is Northbridge flagged?",
        "What's driving damage, the carriers or the products?",
        "What would you tell the COO in two sentences?",
    ], key="suggestion", disabled=client is None)
    typed = st.chat_input("Ask a question about the audit results", disabled=client is None)
    question = typed or suggestion
    if question and question != st.session_state.get("last_question"):
        st.session_state["last_question"] = question
        with conversation:
            with st.chat_message("user"):
                st.markdown(question)
            with st.chat_message("assistant"):
                answer = run_claude(lambda: ai.ask(client, question, facts_json, history))
        if answer:
            history += [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


# The Claude client (None without an API key) and the computed results Claude is allowed to see.
def claude_setup(data, results):
    key = api_key()
    client = ai.make_client(key) if key else None
    spend = st.session_state.get("annual_spend", rules.ANNUAL_FREIGHT_SPEND_ESTIMATE)
    return client, ai.facts(results, audit.cost_recommendations(data, results, spend))


# A floating "Ask Claude" bubble in the bottom-right corner, available on every tab.
def claude_bubble(client, facts_json):
    with st.container(key="claude_bubble"):
        with st.popover("Ask Claude", icon=":material/forum:"):
            st.markdown("**Ask about the audit results**")
            st.caption("Claude answers only from the audit's computed numbers and doesn't calculate anything.")
            if client is None:
                st.info("Add an API key to enable. Locally: set ANTHROPIC_API_KEY or add it to "
                        ".streamlit/secrets.toml. Deployed: add it in the app's Secrets settings.",
                        icon=":material/key:")
            ask_section(client, facts_json)
            with st.expander("What Claude sees (the exact data sent with each request)"):
                st.code(facts_json, language="json")


# --- Assumptions -------------------------------------------------------------

# What I prioritized, what I left out, and why: the judgment calls behind the tool.
def approach_section():
    with st.container(border=True):
        st.markdown("#### :material/route: Approach: what I prioritized, what I left out, and why")
        left, right = st.columns(2, gap="large")
        with left:
            st.markdown("**Prioritized**")
            for point in [
                "**Invoice and rate audit first.** It's where money is provably recoverable today, and every "
                "expected charge can be checked by hand.",
                "**Code does the math, Claude writes the words.** Numbers have to be exact and auditable, so the "
                "rules are plain code. AI is used where it adds value: summaries, dispute emails, answering questions.",
                "**An owner and a measure on every action**, so the team can run it, not just read it.",
                "**Checked against NewAge's answer key** without reading it during the audit.",
            ]:
                st.markdown(f"- {point}")
        with right:
            st.markdown("**Left out**")
            for point in [
                "**Lane analysis:** the data has no origin or destination.",
                "**Predictive models:** 12 orders is too few to predict anything.",
                "**Live system integrations:** the brief says they're not needed.",
                "**Extra synthetic data:** the sample is enough to prove the logic; invented data would add noise, "
                "not evidence.",
                "**Box dimensions and pallet counts:** not in the data, so the assumptions below are stated instead.",
            ]:
                st.markdown(f"- {point}")


# Approach & Assumptions tab: the judgment calls, then every rule and assumption from rules.py in plain English.
def assumptions_tab():
    approach_section()
    sections = {
        ":material/calculate: How the expected charge is calculated": [
            "Per-CWT carriers: weight ÷ 100 × rate per CWT, but never less than the carrier's minimum charge.",
            f"Per-pallet carriers: {rules.PALLETS_PER_SHIPMENT} pallet per shipment × rate per pallet, at least "
            "the minimum charge. **Assumption:** the data has no pallet count; the one Summit invoice says \"1 pallet\".",
            "Parcel (dimensional) carriers: the minimum charge. **Assumption:** the data has no box dimensions.",
            "Fuel surcharge = base × the carrier's fuel %. "
            + ("Also applied to accessorials." if rules.FUEL_APPLIES_TO_ACCESSORIALS else "Not applied to accessorials."),
            "Expected total = base + fuel + the contract fee for any allowed accessorial.",
        ],
        ":material/rule: Accessorial rules": [
            f"Residential fee is waived on curbside orders under {rules.RESIDENTIAL_WAIVED_CURBSIDE_UNDER_LBS} lbs "
            "(NewAge's contract note on INV-88004).",
            f"**Assumption:** items under {rules.OVERSIZE_MIN_LBS} lbs are not oversize (the data has no box dimensions).",
            f"Liftgate is allowed only on {', '.join(rules.LIFTGATE_ALLOWED_ON)} orders.",
            "Any accessorial type not in the carrier's rate table is not allowed.",
        ],
        ":material/flag: Flags": [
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
        ],
        ":material/local_shipping: Carriers, damage and estimates": [
            f"A carrier has a **repeat issue** at {rules.REPEAT_ISSUE_MIN_FLAGS} or more flagged invoices.",
            f"A carrier is a **late-delivery pattern** when {rules.LATE_PATTERN_RATE_PCT}% or more of its "
            "delivered orders on a delivery type were late.",
            f"Industry LTL damage benchmark: {rules.LTL_DAMAGE_BENCHMARK_PCT}% (2025 shipper study). "
            f"Elevated = above {rules.ELEVATED_DAMAGE_MULTIPLE}x; severe (fix first) = above "
            f"{rules.SEVERE_DAMAGE_MULTIPLE}x, our choice to rank the elevated SKUs.",
            "**Damage-driven returns** use each SKU's main return reason; the data has no reason per return.",
            f"**Yearly estimates** scale the sample up using a placeholder annual spend "
            f"(${rules.ANNUAL_FREIGHT_SPEND_ESTIMATE:,.0f}, editable on Recommendations), the brief's "
            f"{rules.CURBSIDE_SHARE:.0%} curbside share, and 90-day SKU volume × {rules.PERIODS_PER_YEAR}.",
            f"**Time saved** assumes {rules.MANUAL_MINUTES_PER_INVOICE} minutes to audit one invoice by hand "
            "(editable on Summary).",
        ],
    }
    left, right = st.columns(2, gap="large")
    for i, (title, lines) in enumerate(sections.items()):
        with (left if i % 2 == 0 else right).container(border=True):
            st.markdown(f"#### {title}")
            for line in lines:
                st.markdown(f"- {line}")


# --- Page --------------------------------------------------------------------

# Lay out the page: title, headline numbers, the six tabs in order, and the Ask Claude bubble.
def main():
    st.set_page_config(page_title="NewAge Freight Audit", page_icon="🚚", layout="wide")
    # Normal arrow cursor on charts; the Ask Claude bubble floats bottom-right with a scrollable panel.
    st.html("<style>"
            ".js-plotly-plot, .js-plotly-plot * { cursor: default !important; }"
            ".st-key-claude_bubble { position: fixed; bottom: 24px; right: 24px; z-index: 1000; width: auto; }"
            # The bubble button: NewAge blue pill, white bold text, shadow, so it's easy to spot.
            ".st-key-claude_bubble button { background: #0072bc !important; color: #ffffff !important;"
            " border: none !important; border-radius: 999px !important; padding: 12px 22px !important;"
            " font-weight: 700 !important; font-size: 1rem !important;"
            " box-shadow: 0 6px 20px rgba(0, 114, 188, 0.45) !important; }"
            ".st-key-claude_bubble button:hover { background: #005a94 !important; }"
            ".st-key-claude_bubble button * { color: #ffffff !important; }"
            "[data-testid='stPopoverBody'] { width: min(480px, 92vw); max-height: 75vh; overflow-y: auto; }"
            "</style>")
    brand_bar()
    st.caption("Code does all the math; Claude only writes the words.")
    data, results = load_results()
    client, facts_json = claude_setup(data, results)
    headline(results)

    tabs = st.tabs(["Summary", "Invoice Audit", "Carrier Scorecard", "Damage & Returns",
                    "Recommendations", "Approach & Assumptions"])
    with tabs[0]:
        summary_tab(results, client, facts_json)
    with tabs[1]:
        invoice_audit_tab(results)
    with tabs[2]:
        scorecard_tab(results, client, facts_json)
    with tabs[3]:
        damage_tab(results)
    with tabs[4]:
        recommendations_tab(data, results)
    with tabs[5]:
        assumptions_tab()
    claude_bubble(client, facts_json)


main()
