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
    assert any("performance plan" in a and "Northbridge" in a for a in actions)
    assert any("Outdoor Daybed Swing" in a for a in actions)
