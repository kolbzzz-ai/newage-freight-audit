"""Smoke test: the app renders every tab without errors."""

from streamlit.testing.v1 import AppTest


def test_app_renders_all_tabs_without_errors():
    app = AppTest.from_file("../app.py", default_timeout=30).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == [
        "Summary", "Invoice Audit", "Carrier Scorecard", "Damage & Returns",
        "Recommendations", "Ask Claude", "Approach & Assumptions",
    ]
    app.toggle(key="flagged_only").set_value(True).run()
    assert not app.exception
