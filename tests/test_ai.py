"""Checks what Claude is sent, and that the app works without an API key. No API calls."""

import json

from streamlit.testing.v1 import AppTest

import ai
import audit


def test_facts_contain_only_computed_results():
    data = audit.load_data()
    results = audit.run_audit(data)
    facts = json.loads(ai.facts(results, audit.cost_recommendations(data, results)))
    assert facts["total_leakage_usd"] == 1390.25
    assert {row["Invoice_ID"] for row in facts["flagged_invoices"]} >= {"INV-88009", "INV-88008-B"}
    assert facts["headline"]["top_carrier"] == "Northbridge Carriers"
    # Counts come from the code, so Claude never has to count rows itself.
    assert facts["invoices_with_problems"] == 9
    assert facts["underbilled_invoices"]["count"] == 4
    assert facts["underbilled_invoices"]["invoice_ids"] == ["INV-88001", "INV-88006", "INV-88008", "INV-88011"]
    # NewAge's raw Notes (the answer key) are never sent to Claude.
    assert "Notes" not in json.dumps(facts)
    for note in data["invoices"]["Notes"].dropna():
        assert note not in json.dumps(facts)


def test_app_without_api_key_shows_how_to_enable(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = AppTest.from_file("../app.py", default_timeout=30)
    app.secrets["ANTHROPIC_API_KEY"] = ""  # behave as if no key is configured
    app.run()
    assert not app.exception
    assert any("Add an API key to enable" in info.value for info in app.info)
