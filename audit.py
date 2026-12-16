"""Freight audit calculations.

All the math lives here as small, plain functions. No Streamlit code.
The audit never reads the invoice Notes column: Notes are NewAge's answer key.
"""

from pathlib import Path

import pandas as pd

import rules

DATA_DIR = Path(__file__).parent / "data"

FLAG_COLUMNS = [
    "DUPLICATE",
    "ACCESSORIAL_NOT_ALLOWED",
    "ACCESSORIAL_AMOUNT_MISMATCH",
    "OVERBILLED",
    "UNDERBILLED",
    "PEER_MISMATCH",
]

# Flags that mean NewAge may be paying too much. UNDERBILLED is information only
# (back-billing risk), so it doesn't make an invoice "flagged".
PROBLEM_FLAGS = [flag for flag in FLAG_COLUMNS if flag != "UNDERBILLED"]

# Which rate table column holds the contract fee for each accessorial type.
FEE_COLUMN = {
    "Oversize": "Oversize_Fee",
    "Residential": "Residential_Fee",
    "Liftgate": "Liftgate_Fee",
}


# --- Loading -----------------------------------------------------------------

# Read the four CSV files NewAge sent into tables.
def load_data(folder=DATA_DIR):
    folder = Path(folder)
    return {
        "rates": pd.read_csv(folder / "carrier_rate_table.csv"),
        "invoices": pd.read_csv(folder / "invoices.csv"),
        "shipments": pd.read_csv(folder / "shipments.csv"),
        "skus": pd.read_csv(folder / "sku_master_returns.csv"),
    }


# --- Expected charge (one invoice) -------------------------------------------

# The contract base charge for a shipment, before fuel and accessorials.
def base_charge(weight_lbs, rate):
    if rate["Rate_Type"] == "Per_CWT":
        charge = weight_lbs / 100 * rate["Base_Rate_Per_CWT"]
    elif rate["Rate_Type"] == "Per_Pallet":
        charge = rules.PALLETS_PER_SHIPMENT * rate["Base_Rate_Per_Pallet"]
    else:  # Dimensional parcel: no box dimensions, so the minimum charge applies.
        charge = rate["Min_Charge"]
    return round(max(charge, rate["Min_Charge"]), 2)


# The fuel surcharge the contract allows on top of the base charge.
def fuel_surcharge(base, accessorial, rate):
    subject_to_fuel = base + accessorial if rules.FUEL_APPLIES_TO_ACCESSORIALS else base
    return round(subject_to_fuel * rate["Fuel_Surcharge_Pct"] / 100, 2)


# The contract fee for an accessorial type, from the carrier's rate table row.
def contract_fee(accessorial_type, rate):
    column = FEE_COLUMN.get(accessorial_type)
    return float(rate[column]) if column else 0.0


# Whether a billed accessorial is allowed under the contract rules, and why not.
def accessorial_allowed(accessorial_type, weight_lbs, delivery_type):
    if accessorial_type == "Residential":
        limit = rules.RESIDENTIAL_WAIVED_CURBSIDE_UNDER_LBS
        if delivery_type == "Curbside" and weight_lbs < limit:
            return False, f"Residential fee is waived on curbside orders under {limit} lbs"
    elif accessorial_type == "Oversize":
        if weight_lbs < rules.OVERSIZE_MIN_LBS:
            return False, f"Oversize fee billed on a {weight_lbs:g} lb item (oversize starts at {rules.OVERSIZE_MIN_LBS} lbs)"
    elif accessorial_type == "Liftgate":
        if delivery_type not in rules.LIFTGATE_ALLOWED_ON:
            return False, f"Liftgate is only allowed on {', '.join(rules.LIFTGATE_ALLOWED_ON)} orders"
    else:
        return False, f"{accessorial_type} is not a fee in the carrier's contract"
    return True, ""


# Every piece of the expected charge for one invoice, as named values.
def expected_charge(invoice, rate):
    accessorial_type = invoice["Accessorial_Type"]
    allowed, rule_broken = True, ""
    accessorial = 0.0
    if accessorial_type:
        allowed, rule_broken = accessorial_allowed(
            accessorial_type, invoice["Weight_lbs"], invoice["Delivery_Type"]
        )
        accessorial = contract_fee(accessorial_type, rate) if allowed else 0.0
    base = base_charge(invoice["Weight_lbs"], rate)
    fuel = fuel_surcharge(base, accessorial, rate)
    return {
        "Base": base,
        "Fuel": fuel,
        "Allowed_Accessorial": accessorial,
        "Expected_Total": round(base + fuel + accessorial, 2),
        "Accessorial_Allowed": allowed,
        "Accessorial_Rule": rule_broken,
    }


# --- Audit table (all invoices) ----------------------------------------------

# Build the audit table: one row per invoice with expected charge, variance, flags and leakage.
def audit_invoices(invoices, rates, shipments):
    df = invoices.drop(columns=["Notes"], errors="ignore").copy()
    df["Accessorial_Type"] = df["Accessorial_Type"].fillna("")
    df = df.merge(shipments[["Order_ID", "Delivery_Type"]], on="Order_ID", how="left")

    rate_by_carrier = rates.set_index("Carrier")
    pieces = df.apply(
        lambda row: pd.Series(expected_charge(row, rate_by_carrier.loc[row["Carrier"]])),
        axis=1,
    )
    df = pd.concat([df, pieces], axis=1)
    df["Variance_USD"] = (df["Billed_Amount"] - df["Expected_Total"]).round(2)
    df["Variance_Pct"] = (df["Variance_USD"] / df["Expected_Total"] * 100).round(1)

    df["Reason"] = [[] for _ in range(len(df))]
    flag_duplicates(df)
    flag_accessorials(df, rate_by_carrier)
    flag_billing_variance(df)
    flag_peer_mismatch(df)
    add_not_in_contract_note(df, rates, shipments)

    df["Flagged"] = df[PROBLEM_FLAGS].any(axis=1)
    df["Leakage_USD"] = df.apply(leakage, axis=1)
    df["Leakage_Type"] = df.apply(leakage_type, axis=1)
    df["Reason"] = df["Reason"].apply(" | ".join)
    return df.drop(columns=["Accessorial_Allowed", "Accessorial_Rule"])


# Mark later invoices that repeat an earlier invoice's order, weight and amount.
def flag_duplicates(df):
    key = ["Order_ID", "Weight_lbs", "Billed_Amount"]
    df["DUPLICATE"] = df.duplicated(subset=key, keep="first")
    first_invoice = df.groupby(key)["Invoice_ID"].transform("first")
    for i in df.index[df["DUPLICATE"]]:
        df.at[i, "Reason"].append(f"Duplicate of {first_invoice[i]}")


# Mark accessorials that break a contract rule, or are billed at the wrong fee.
def flag_accessorials(df, rate_by_carrier):
    df["ACCESSORIAL_NOT_ALLOWED"] = ~df["Accessorial_Allowed"]
    df["ACCESSORIAL_AMOUNT_MISMATCH"] = False
    for i, row in df.iterrows():
        if not row["Accessorial_Type"]:
            continue
        if not row["Accessorial_Allowed"]:
            df.at[i, "Reason"].append(f"{row['Accessorial_Type']} not allowed: {row['Accessorial_Rule']}")
            continue
        fee = contract_fee(row["Accessorial_Type"], rate_by_carrier.loc[row["Carrier"]])
        if abs(row["Accessorial_Amount"] - fee) > 0.005:
            df.at[i, "ACCESSORIAL_AMOUNT_MISMATCH"] = True
            df.at[i, "Reason"].append(
                f"{row['Accessorial_Type']} billed ${row['Accessorial_Amount']:,.2f}; contract fee is ${fee:,.2f}"
            )


# Mark invoices billed well above (overbilled) or below (back-billing risk) the contract.
def flag_billing_variance(df):
    over = (
        (df["Variance_USD"] > rules.OVERBILL_TOLERANCE_USD)
        & (df["Variance_Pct"] > rules.OVERBILL_TOLERANCE_PCT)
    )
    under = df["Variance_Pct"] < -rules.UNDERBILL_TOLERANCE_PCT
    df["OVERBILLED"] = over & ~df["DUPLICATE"]
    df["UNDERBILLED"] = under & ~df["DUPLICATE"]
    for i, row in df.iterrows():
        if row["OVERBILLED"]:
            df.at[i, "Reason"].append(
                f"Billed ${row['Variance_USD']:,.2f} ({row['Variance_Pct']:g}%) over the contract rate"
            )
        if row["UNDERBILLED"]:
            df.at[i, "Reason"].append(
                f"Billed ${-row['Variance_USD']:,.2f} ({-row['Variance_Pct']:g}%) under the contract rate: back-billing risk"
            )


# Mark invoices where the same carrier billed the same shipment profile at a different amount.
def flag_peer_mismatch(df):
    df["PEER_MISMATCH"] = False
    candidates = df[~df["DUPLICATE"]]
    for _, group in candidates.groupby(["Carrier", "Weight_lbs", "Accessorial_Type"]):
        for i, row in group.iterrows():
            others = group[group["Billed_Amount"] != row["Billed_Amount"]]
            if others.empty:
                continue
            peer = others.iloc[0]
            df.at[i, "PEER_MISMATCH"] = True
            df.at[i, "Reason"].append(
                f"Billed ${row['Billed_Amount']:,.2f}; same shipment profile billed "
                f"${peer['Billed_Amount']:,.2f} on {peer['Invoice_ID']}"
            )


# Add a note on overbilled white-glove carriers' rows when the contract has no white-glove fee.
def add_not_in_contract_note(df, rates, shipments):
    has_white_glove_fee = any("white" in column.lower() for column in rates.columns)
    if has_white_glove_fee:
        return
    white_glove_carriers = set(shipments.loc[shipments["Delivery_Type"] == "White-Glove", "Carrier"])
    note_rows = df["OVERBILLED"] & df["Carrier"].isin(white_glove_carriers)
    for i in df.index[note_rows]:
        df.at[i, "Reason"].append(
            "Note: gap may be a white-glove charge that isn't in the contract. Confirm with carrier."
        )


# Dollars at risk on one invoice, counted once: the whole invoice for a duplicate,
# the fee for a disallowed accessorial, otherwise the amount overbilled.
def leakage(row):
    if row["DUPLICATE"]:
        return row["Billed_Amount"]
    if row["ACCESSORIAL_NOT_ALLOWED"]:
        return row["Accessorial_Amount"]
    if row["OVERBILLED"]:
        return row["Variance_USD"]
    return 0.0


# Name the kind of leakage on one invoice, in the same order leakage() counts it.
def leakage_type(row):
    if row["DUPLICATE"]:
        return "Duplicate invoice"
    if row["ACCESSORIAL_NOT_ALLOWED"]:
        return "Accessorial not allowed"
    if row["OVERBILLED"]:
        return "Over contract rate"
    return ""


# --- Delivery performance ----------------------------------------------------

# Add plain yes/no columns to each shipment: delivered, late, days late, damaged, in transit.
def shipment_outcomes(shipments):
    df = shipments.copy()
    promised = pd.to_datetime(df["Promised_Delivery"])
    actual = pd.to_datetime(df["Actual_Delivery"])
    df["Delivered"] = actual.notna()
    df["Late"] = df["Delivered"] & (actual > promised)
    df["Days_Late"] = (actual - promised).dt.days.where(df["Late"])
    df["Damaged"] = df["Exception_Type"] == "Damage on Arrival"
    df["In_Transit"] = ~df["Delivered"]
    return df


# On-time, late and damage counts for shipments, grouped by carrier (and optionally delivery type).
def delivery_performance(shipments, by=("Carrier",)):
    df = shipment_outcomes(shipments)
    perf = df.groupby(list(by)).agg(
        Orders=("Order_ID", "count"),
        Delivered=("Delivered", "sum"),
        Late=("Late", "sum"),
        Avg_Days_Late=("Days_Late", "mean"),
        Damaged=("Damaged", "sum"),
        In_Transit=("In_Transit", "sum"),
    ).reset_index()
    on_time = perf["Delivered"] - perf["Late"]
    perf["On_Time_Pct"] = (on_time / perf["Delivered"] * 100).round(1)
    perf["Late_Rate_Pct"] = (perf["Late"] / perf["Delivered"] * 100).round(1)
    perf["Avg_Days_Late"] = perf["Avg_Days_Late"].round(1)
    return perf


# --- Carrier scorecard -------------------------------------------------------

# Billing totals and flagged-invoice counts per carrier, from the audit table.
def billing_by_carrier(audited):
    df = audited.copy()
    # A duplicate shouldn't be paid at all, so its expected charge is $0.
    df["Expected_If_Valid"] = df["Expected_Total"].where(~df["DUPLICATE"], 0.0)
    df["Under_USD"] = (-df["Variance_USD"]).where(df["UNDERBILLED"], 0.0)
    billing = df.groupby("Carrier").agg(
        Invoices=("Invoice_ID", "count"),
        Total_Billed=("Billed_Amount", "sum"),
        Total_Expected=("Expected_If_Valid", "sum"),
        Over_USD=("Leakage_USD", "sum"),
        Under_USD=("Under_USD", "sum"),
        Flagged_Invoices=("Flagged", "sum"),
    ).reset_index()
    billing["Repeat_Issue"] = billing["Flagged_Invoices"] >= rules.REPEAT_ISSUE_MIN_FLAGS
    money = ["Total_Billed", "Total_Expected", "Over_USD", "Under_USD"]
    billing[money] = billing[money].round(2)
    return billing


# One row per carrier: billing problems and delivery performance side by side, worst $ over first.
def carrier_scorecard(audited, shipments):
    scorecard = billing_by_carrier(audited).merge(
        delivery_performance(shipments), on="Carrier", how="outer"
    )
    return scorecard.sort_values("Over_USD", ascending=False).reset_index(drop=True)


# --- Damage & returns --------------------------------------------------------

# Per SKU: return rate, damage rate and whether damage is elevated or severe vs. the industry benchmark.
def sku_damage_returns(skus):
    df = skus.copy()
    df["Return_Rate_Pct"] = (df["Total_Returned_90d"] / df["Total_Shipped_90d"] * 100).round(1)
    elevated_above = rules.LTL_DAMAGE_BENCHMARK_PCT * rules.ELEVATED_DAMAGE_MULTIPLE
    severe_above = rules.LTL_DAMAGE_BENCHMARK_PCT * rules.SEVERE_DAMAGE_MULTIPLE
    df["Elevated_Damage"] = df["Damage_Rate_Pct"] > elevated_above
    df["Severe_Damage"] = df["Damage_Rate_Pct"] > severe_above
    return df.sort_values("Damage_Rate_Pct", ascending=False).reset_index(drop=True)


# Plain-text lines naming each carrier and delivery type with a high late rate.
def late_patterns(perf_by_type):
    lines = []
    late = perf_by_type[perf_by_type["Late_Rate_Pct"] >= rules.LATE_PATTERN_RATE_PCT]
    for _, row in late.iterrows():
        lines.append(
            f"{row['Carrier']}, {row['Delivery_Type']}: {row['Late']:g} of {row['Delivered']:g} "
            f"delivered orders late ({row['Late_Rate_Pct']:g}%), average {row['Avg_Days_Late']:g} days late."
        )
    return lines


# Plain-text lines naming the SKUs with elevated damage, severe ones first.
def damage_patterns(sku_table):
    lines = []
    benchmark = rules.LTL_DAMAGE_BENCHMARK_PCT
    for _, row in sku_table[sku_table["Elevated_Damage"]].iterrows():
        level = "Severe" if row["Severe_Damage"] else "Elevated"
        multiple = row["Damage_Rate_Pct"] / benchmark
        lines.append(
            f"{level}: {row['Product_Name']} ({row['SKU']}) damage rate {row['Damage_Rate_Pct']:g}%, "
            f"{multiple:.1f}x the {benchmark:g}% industry benchmark."
        )
    return lines


# Plain-text warnings where one carrier handles every order of a delivery type,
# so carrier performance and service type can't be told apart.
def confound_notes(shipments):
    lines = []
    for delivery_type, group in shipments.groupby("Delivery_Type"):
        carriers = group["Carrier"].unique()
        if len(carriers) == 1:
            lines.append(
                f"{carriers[0]} carries every {delivery_type} order in this data, so we can't tell "
                f"whether problems come from the carrier or from {delivery_type} service itself."
            )
    return lines


# Rule-based actions for late carriers and severe-damage SKUs, each with an owner and a measure.
def recommended_actions(perf_by_type, sku_table):
    actions = []
    late = perf_by_type[perf_by_type["Late_Rate_Pct"] >= rules.LATE_PATTERN_RATE_PCT]
    for _, row in late.iterrows():
        fields = {"carrier": row["Carrier"], "delivery_type": row["Delivery_Type"]}
        actions.append({
            "action": rules.LATE_CARRIER_ACTION.format(**fields),
            "owner": rules.LATE_CARRIER_OWNER,
            "measure": rules.LATE_CARRIER_MEASURE.format(**fields),
        })
    severe = sku_table[sku_table["Severe_Damage"]]
    if not severe.empty:
        actions.append({
            "action": rules.DAMAGE_SKU_ACTION.format(skus=", ".join(severe["Product_Name"])),
            "owner": rules.DAMAGE_SKU_OWNER,
            "measure": rules.DAMAGE_SKU_MEASURE,
        })
    return actions


# Each damaged-on-arrival order with its SKU's damage rate, and whether damage points to the product or one carrier.
def damage_on_arrival_links(outcomes, sku_table):
    damaged = outcomes[outcomes["Damaged"]].merge(sku_table, on="SKU")
    lines = []
    for _, row in damaged.iterrows():
        level = "severe" if row["Severe_Damage"] else "elevated" if row["Elevated_Damage"] else "normal"
        lines.append(
            f"Order {row['Order_ID']} ({row['Carrier']}) arrived damaged: {row['Product_Name']}, "
            f"a SKU with {level} damage ({row['Damage_Rate_Pct']:g}% overall)."
        )
    carriers = damaged["Carrier"].nunique()
    if carriers > 1 and damaged["Elevated_Damage"].all():
        which = "Both" if len(damaged) == 2 else f"All {len(damaged)}"
        lines.append(
            f"{which} damaged deliveries were high-damage products on {carriers} different carriers, which "
            f"points to packaging rather than one carrier. {len(damaged)} orders is too few to be sure."
        )
    return lines


# Share of returned units on SKUs whose main return reason is damage.
def damage_driven_returns(sku_table):
    is_damage = sku_table["Return_Reason_Primary"] == "Damage"
    damage_units = int(sku_table.loc[is_damage, "Total_Returned_90d"].sum())
    all_units = int(sku_table["Total_Returned_90d"].sum())
    return {"damage_units": damage_units, "all_units": all_units,
            "pct": round(damage_units / all_units * 100, 1)}


# --- Cost recommendations ----------------------------------------------------

# Cost action: the carrier with the most $ over contract, with a yearly estimate.
def top_overbiller(audited, scorecard, shipments, sku_table):
    carrier = scorecard.iloc[0]["Carrier"]
    invoices = audited[audited["Carrier"] == carrier]
    over = invoices.loc[invoices["OVERBILLED"], "Variance_USD"]
    average = over.sum() / len(invoices)
    carrier_skus = shipments.loc[shipments["Carrier"] == carrier, "SKU"].unique()
    yearly_units = sku_table.loc[sku_table["SKU"].isin(carrier_skus), "Total_Shipped_90d"].sum() * rules.PERIODS_PER_YEAR
    fields = {"carrier": carrier, "count": int(invoices["Flagged"].sum())}
    return {
        "title": f"Fix {carrier} billing",
        "finding": f"{len(over)} of {len(invoices)} {carrier} invoices are over contract: "
                   f"${over.sum():,.2f} in the sample, ${average:,.2f} per invoice on average.",
        "sample_usd": round(over.sum(), 2),
        "annual_usd": round(average * yearly_units, 0),
        "annual_basis": f"${average:,.2f} average over contract × {yearly_units:,.0f} units a year of the SKUs "
                        f"{carrier} carries (90-day units × {rules.PERIODS_PER_YEAR}), assuming one invoice "
                        "per unit billed like the sample.",
        "action": rules.TOP_OVERBILLER_ACTION.format(**fields),
        "owner": rules.TOP_OVERBILLER_OWNER,
        "measure": rules.TOP_OVERBILLER_MEASURE.format(**fields),
    }


# What one light curbside shipment costs under each LTL carrier's contract (minimum charge + fuel).
def light_shipment_cost(rates):
    ltl = rates[rates["Mode"] == "LTL"].set_index("Carrier")
    cost = (ltl["Min_Charge"] * (1 + ltl["Fuel_Surcharge_Pct"] / 100)).round(2)
    return cost.sort_values().rename("Light_Shipment_Cost").reset_index()


# Cost action: per-weight LTL invoices all hit the minimum charge, so the minimum is the number to negotiate.
def minimum_charge_exposure(audited, rates, sku_table, annual_spend):
    rate = rates.set_index("Carrier")
    valid = audited[~audited["DUPLICATE"]]
    per_weight = valid[valid["Carrier"].map(rate["Rate_Type"]) == "Per_CWT"]
    at_minimum = int((per_weight["Base"] == per_weight["Carrier"].map(rate["Min_Charge"])).sum())
    weight_rated = rate[rate["Rate_Type"] == "Per_CWT"]
    break_even_lbs = (weight_rated["Min_Charge"] / weight_rated["Base_Rate_Per_CWT"] * 100).min()

    costs = light_shipment_cost(rates)
    best_carrier, best_cost = costs.iloc[0]["Carrier"], costs.iloc[0]["Light_Shipment_Cost"]
    curbside = valid[(valid["Delivery_Type"] == "Curbside") & valid["Carrier"].isin(costs["Carrier"])]
    current = curbside["Base"] + curbside["Fuel"]
    saving = (current - best_cost).clip(lower=0).sum()
    saving_pct = saving / current.sum()
    fields = {"best_carrier": best_carrier, "best_cost": best_cost}
    return {
        "title": "Negotiate the minimum charge, not the rate",
        "finding": f"{at_minimum} of {len(per_weight)} per-weight LTL invoices were billed at the carrier's minimum "
                   f"charge. A shipment must weigh about {break_even_lbs:,.0f} lb before the per-weight rate "
                   f"matters, and NewAge's heaviest SKU is {sku_table['Weight_lbs'].max():g} lb. The cost of a light "
                   f"curbside shipment ranges from ${costs['Light_Shipment_Cost'].min():,.2f} to "
                   f"${costs['Light_Shipment_Cost'].max():,.2f} depending on the carrier.",
        "sample_usd": round(saving, 2),
        "annual_usd": round(saving_pct * annual_spend * rules.CURBSIDE_SHARE, 0),
        "annual_basis": f"Bringing every curbside LTL shipment in the sample to ${best_cost:,.2f} saves "
                        f"{saving_pct:.1%}; × ${annual_spend:,.0f} annual spend (placeholder) × "
                        f"{rules.CURBSIDE_SHARE:.0%} curbside share. A rough upper bound.",
        "action": rules.MINIMUM_CHARGE_ACTION.format(**fields),
        "owner": rules.MINIMUM_CHARGE_OWNER,
        "measure": rules.MINIMUM_CHARGE_MEASURE,
        "table": costs,
    }


# Cost action (incidentals): duplicates and disallowed accessorials as a share of billed spend.
def incidental_leakage(audited, annual_spend):
    duplicates = audited.loc[audited["DUPLICATE"], "Leakage_USD"].sum()
    accessorials = audited.loc[audited["ACCESSORIAL_NOT_ALLOWED"] & ~audited["DUPLICATE"], "Leakage_USD"].sum()
    share = (duplicates + accessorials) / audited["Billed_Amount"].sum()
    return {
        "title": "Stop incidental leakage before payment",
        "finding": f"Duplicates (${duplicates:,.2f}) and disallowed accessorials (${accessorials:,.2f}) are "
                   f"{share:.1%} of billed spend in the sample.",
        "sample_usd": round(duplicates + accessorials, 2),
        "annual_usd": round(share * annual_spend, 0),
        "annual_basis": f"{share:.1%} × ${annual_spend:,.0f} annual spend (placeholder). NewAge built the sample "
                        "to contain errors, so the real rate is likely lower.",
        "action": rules.LEAKAGE_ACTION,
        "owner": rules.LEAKAGE_OWNER,
        "measure": rules.LEAKAGE_MEASURE,
    }


# The cost recommendations, in order, for a given annual spend.
def cost_recommendations(data, results, annual_spend=rules.ANNUAL_FREIGHT_SPEND_ESTIMATE):
    return [
        top_overbiller(results["audited"], results["scorecard"], data["shipments"], results["skus"]),
        minimum_charge_exposure(results["audited"], data["rates"], results["skus"], annual_spend),
        incidental_leakage(results["audited"], annual_spend),
    ]


# --- Summary -----------------------------------------------------------------

# The headline numbers for each of NewAge's three priorities.
def priority_summary(audited, scorecard, perf_by_type):
    over_contract = audited[audited["Leakage_Type"] == "Over contract rate"]
    incidentals = audited[audited["Leakage_Type"].isin(["Duplicate invoice", "Accessorial not allowed"])]
    late = perf_by_type[perf_by_type["Late_Rate_Pct"] >= rules.LATE_PATTERN_RATE_PCT]
    top = scorecard.iloc[0]
    return {
        "top_carrier_priorities": carrier_priorities(audited, late, top["Carrier"]),
        "over_contract_usd": round(over_contract["Leakage_USD"].sum(), 2),
        "over_contract_invoices": len(over_contract),
        "top_carrier": top["Carrier"],
        "top_carrier_usd": top["Over_USD"],
        "duplicates": int(audited["DUPLICATE"].sum()),
        "bad_accessorials": int(audited["ACCESSORIAL_NOT_ALLOWED"].sum()),
        "incidentals_usd": round(incidentals["Leakage_USD"].sum(), 2),
        "late_carriers": late[["Carrier", "Delivery_Type", "Late", "Delivered", "Avg_Days_Late"]].to_dict("records"),
        "damaged_orders": int(perf_by_type["Damaged"].sum()),
        "repeat_issue_carriers": list(scorecard.loc[scorecard["Repeat_Issue"], "Carrier"]),
    }


# Which of NewAge's three priorities a carrier actually shows up in.
def carrier_priorities(audited, late, carrier):
    leakage = audited.loc[audited["Carrier"] == carrier, "Leakage_Type"]
    touched = []
    if (leakage == "Over contract rate").any():
        touched.append("outbound freight cost")
    if leakage.isin(["Duplicate invoice", "Accessorial not allowed"]).any():
        touched.append("incidentals")
    if (late["Carrier"] == carrier).any():
        touched.append("carrier non-performance")
    return touched


# Minutes a person would spend auditing these invoices by hand, and hours per 1,000 invoices.
def time_saved(invoice_count, minutes_per_invoice=rules.MANUAL_MINUTES_PER_INVOICE):
    return {"manual_minutes": invoice_count * minutes_per_invoice,
            "hours_per_1000": round(1000 * minutes_per_invoice / 60, 1)}


# --- Answer key check --------------------------------------------------------

# Compare the tool's findings with NewAge's own notes. This is the ONLY place Notes are read,
# after the audit has run, so the tool's findings can be checked against the answer key.
def answer_key_check(invoices, audited):
    notes = invoices.loc[invoices["Notes"].fillna("").str.startswith("Flagged"), ["Invoice_ID", "Notes"]]
    table = notes.merge(audited[["Invoice_ID", "Flagged", "Leakage_USD", "Reason"]], on="Invoice_ID")
    table["Note_Amount"] = table["Notes"].str.extract(r"\$\s?([\d,]+(?:\.\d+)?)")[0].str.replace(",", "").astype(float)
    table["Comment"] = table.apply(answer_key_comment, axis=1)
    extra = audited.loc[audited["Flagged"] & ~audited["Invoice_ID"].isin(notes["Invoice_ID"]), "Invoice_ID"]
    return {
        "table": table,
        "newage_count": len(table),
        "tool_found": int(table["Flagged"].sum()),
        "extra_invoices": list(extra),
    }


# Explain where the tool's dollar figure differs from the one in NewAge's note.
def answer_key_comment(row):
    if pd.isna(row["Note_Amount"]):
        return "Match."
    gap = row["Leakage_USD"] - row["Note_Amount"]
    if abs(gap) <= 0.2 * row["Note_Amount"]:
        return "Match."
    comment = (f"NewAge's note says about ${row['Note_Amount']:,.0f}; the rate table gives "
               f"${row['Leakage_USD']:,.2f}, a ${abs(gap):,.0f} difference.")
    if "white-glove charge" in row["Reason"]:
        comment += (" That gap matches a white-glove charge that isn't in the rate table. "
                    "Question for NewAge: is there an off-contract white-glove fee?")
    return comment


# --- Everything at once ------------------------------------------------------

# Run the full audit on the four tables and return every result the app shows.
def run_audit(data):
    audited = audit_invoices(data["invoices"], data["rates"], data["shipments"])
    perf_by_type = delivery_performance(data["shipments"], by=("Carrier", "Delivery_Type"))
    skus = sku_damage_returns(data["skus"])
    outcomes = shipment_outcomes(data["shipments"])
    scorecard = carrier_scorecard(audited, data["shipments"])
    return {
        "audited": audited,
        "scorecard": scorecard,
        "perf_by_type": perf_by_type,
        "skus": skus,
        "late_patterns": late_patterns(perf_by_type),
        "damage_patterns": damage_patterns(skus),
        "confound_notes": confound_notes(data["shipments"]),
        "actions": recommended_actions(perf_by_type, skus),
        "shipments": outcomes,
        "damage_links": damage_on_arrival_links(outcomes, skus),
        "damage_returns": damage_driven_returns(skus),
        "priorities": priority_summary(audited, scorecard, perf_by_type),
        "answer_key": answer_key_check(data["invoices"], audited),
    }
