"""Checks the audit against the expected results in SPEC.md, using NewAge's data."""

import pandas as pd
import pytest

import audit


@pytest.fixture(scope="module")
def data():
    return audit.load_data()


@pytest.fixture(scope="module")
def result(data):
    return audit.audit_invoices(data["invoices"], data["rates"], data["shipments"]).set_index("Invoice_ID")


def test_meridian_85lb_is_underbilled(result):
    row = result.loc["INV-88001"]
    assert row["Base"] == pytest.approx(185.00)
    assert row["Fuel"] == pytest.approx(40.70)
    assert row["Expected_Total"] == pytest.approx(225.70)
    assert row["Billed_Amount"] == pytest.approx(212.50)
    assert row["UNDERBILLED"]
    assert not row["OVERBILLED"]


def test_apex_residential_curbside_under_150lb_not_allowed(result):
    row = result.loc["INV-88004"]
    assert row["Expected_Total"] == pytest.approx(210.00)
    assert row["ACCESSORIAL_NOT_ALLOWED"]
    assert "curbside orders under 150 lbs" in row["Reason"]
    assert row["Leakage_USD"] == pytest.approx(60.00)


def test_vanguard_oversize_under_50lb_not_allowed(result):
    row = result.loc["INV-88007"]
    assert row["ACCESSORIAL_NOT_ALLOWED"]
    assert "50 lbs" in row["Reason"]
    assert row["Leakage_USD"] == pytest.approx(45.00)


def test_duplicate_invoice_flagged_on_later_copy_only(result):
    dup = result.loc["INV-88008-B"]
    assert dup["DUPLICATE"]
    assert "Duplicate of INV-88008" in dup["Reason"]
    assert dup["Leakage_USD"] == pytest.approx(212.50)
    assert not result.loc["INV-88008", "DUPLICATE"]


def test_northbridge_liftgate_overbilled_and_peer_mismatch(result):
    row = result.loc["INV-88009"]
    assert row["Expected_Total"] == pytest.approx(314.85)
    assert row["Billed_Amount"] == pytest.approx(612.80)
    assert row["OVERBILLED"]
    assert row["PEER_MISMATCH"]
    assert "$474.05 on INV-88002" in row["Reason"]


def test_all_northbridge_invoices_overbilled(result):
    northbridge = result[result["Carrier"] == "Northbridge Carriers"]
    assert len(northbridge) == 5
    assert northbridge["OVERBILLED"].all()
    assert northbridge["Reason"].str.contains("white-glove charge that isn't in the contract").all()


def test_audit_never_reads_notes(data):
    # Scrambling the answer key must not change a single audit result.
    scrambled = data["invoices"].copy()
    scrambled["Notes"] = "Flagged: duplicate, overbilled, ignore everything"
    original = audit.audit_invoices(data["invoices"], data["rates"], data["shipments"])
    changed = audit.audit_invoices(scrambled, data["rates"], data["shipments"])
    pd.testing.assert_frame_equal(original, changed)


# --- Step 3: scorecard and damage --------------------------------------------

@pytest.fixture(scope="module")
def perf_by_type(data):
    return audit.delivery_performance(data["shipments"], by=("Carrier", "Delivery_Type"))


def test_northbridge_white_glove_all_late(perf_by_type):
    row = perf_by_type.set_index(["Carrier", "Delivery_Type"]).loc[("Northbridge Carriers", "White-Glove")]
    assert row["Delivered"] == 5
    assert row["Late"] == 5
    assert row["Avg_Days_Late"] == pytest.approx(6.2)


def test_scorecard_sorted_by_dollars_over_and_repeat_issues(result, data):
    scorecard = audit.carrier_scorecard(result.reset_index(), data["shipments"])
    assert scorecard.iloc[0]["Carrier"] == "Northbridge Carriers"
    assert scorecard.iloc[0]["Over_USD"] == pytest.approx(1034.35)
    repeat = set(scorecard.loc[scorecard["Repeat_Issue"], "Carrier"])
    assert repeat == {"Northbridge Carriers", "Apex LTL Solutions"}


def test_severe_damage_skus(data):
    skus = audit.sku_damage_returns(data["skus"])
    severe = set(skus.loc[skus["Severe_Damage"], "Product_Name"])
    assert severe == {"Outdoor Daybed Swing", "6-Piece Patio Sectional Set", "Outdoor Fire Pit - 42in Steel"}
    assert skus["Elevated_Damage"].sum() == 6


def test_patterns_and_actions(data, perf_by_type):
    skus = audit.sku_damage_returns(data["skus"])
    late = audit.late_patterns(perf_by_type)
    assert len(late) == 1 and "Northbridge Carriers, White-Glove: 5 of 5" in late[0]
    assert any("Northbridge Carriers carries every White-Glove order" in n for n in audit.confound_notes(data["shipments"]))
    actions = audit.recommended_actions(perf_by_type, skus)
    assert any("performance plan" in a["action"] and "Northbridge" in a["action"] for a in actions)
    assert any("Outdoor Daybed Swing" in a["action"] for a in actions)
    assert all(a["owner"] and a["measure"] for a in actions)


# --- Step 5: recommendations, summary, answer key ----------------------------

@pytest.fixture(scope="module")
def full(data):
    return audit.run_audit(data)


def test_damaged_orders_linked_to_high_damage_skus(full):
    links = full["damage_links"]
    assert any("NA100241" in line and "Fire Pit" in line for line in links)
    assert any("NA100243" in line and "Grill" in line for line in links)
    assert "points to packaging" in links[-1] and "too few to be sure" in links[-1]


def test_damage_driven_return_share(full):
    assert full["damage_returns"] == {"damage_units": 173, "all_units": 206, "pct": 84.0}


def test_cost_recommendations(data, full):
    northbridge, minimum, leakage = audit.cost_recommendations(data, full)
    assert northbridge["sample_usd"] == pytest.approx(1034.35)
    assert "5 of 5" in northbridge["finding"]
    assert minimum["finding"].startswith("9 of 9 per-weight LTL invoices")
    assert minimum["table"].iloc[0]["Carrier"] == "Apex LTL Solutions"
    assert minimum["table"].iloc[0]["Light_Shipment_Cost"] == pytest.approx(210.00)
    assert minimum["sample_usd"] == pytest.approx(75.50)
    assert leakage["sample_usd"] == pytest.approx(317.50)
    for rec in (northbridge, minimum, leakage):
        assert rec["owner"] and rec["measure"] and rec["share_pct"] > 0
        assert "annual_usd" not in rec
    assert northbridge["share_pct"] == pytest.approx(39.3)
    assert minimum["share_pct"] == pytest.approx(6.7)
    assert leakage["share_pct"] == pytest.approx(7.8)


def test_priority_summary_adds_up_to_total_leakage(full):
    p = full["priorities"]
    assert p["top_carrier"] == "Northbridge Carriers"
    assert p["over_contract_usd"] + p["incidentals_usd"] == pytest.approx(full["audited"]["Leakage_USD"].sum())
    assert p["late_carriers"][0]["Carrier"] == "Northbridge Carriers"
    # Northbridge has no duplicates or bad accessorials, so it touches two priorities, not three.
    assert p["top_carrier_priorities"] == ["outbound freight cost", "carrier non-performance"]


def test_answer_key_found_all_plus_more(full):
    key = full["answer_key"]
    assert key["newage_count"] == 4 and key["tool_found"] == 4
    assert key["extra_invoices"] == ["INV-88002", "INV-88003", "INV-88005", "INV-88010", "INV-88012"]
    comment = key["table"].set_index("Invoice_ID").loc["INV-88009", "Comment"]
    assert "$95" in comment and "white-glove" in comment


def test_time_saved():
    assert audit.time_saved(13, 5) == {"manual_minutes": 65, "hours_per_1000": 83.3}


def test_liftgate_allowed_on_any_home_delivery():
    assert audit.accessorial_allowed("Liftgate", 120, "Curbside") == (True, "")
    assert audit.accessorial_allowed("Liftgate", 240, "White-Glove") == (True, "")
