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

    df["Flagged"] = df[FLAG_COLUMNS].any(axis=1)
    df["Leakage_USD"] = df.apply(leakage, axis=1)
    df["Reason"] = df["Reason"].apply("; ".join)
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
