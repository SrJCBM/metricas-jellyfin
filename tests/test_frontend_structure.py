from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_sessions_view_declares_pro_filter_controls():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    assert 'src="/session_filters.js"' in html
    assert html.index('src="/session_filters.js"') < html.index('src="/app.js"')
    assert 'id="session-method-filter"' in html
    assert 'id="session-user-filter"' in html
    assert 'id="session-device-filter"' in html
    assert 'id="session-search"' in html
    assert 'id="session-reset-filters"' in html


def test_history_view_declares_range_controls_and_panels():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    assert 'data-view="history"' in html
    assert 'id="history-view"' in html
    assert 'data-history-range="15"' in html
    assert 'data-history-range="120"' in html
    assert 'id="history-summary"' in html
    assert 'id="history-panels"' in html
    assert 'id="history-export-link"' in html


def test_app_fetches_history_endpoint_for_history_view():
    js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert "/api/history?minutes=" in js
    assert "state.historyRange" in js
    assert "renderHistory" in js


def test_status_view_declares_setup_form_for_jellyfin_credentials():
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    assert 'id="setup-form"' in html
    assert 'id="setup-url"' in html
    assert 'id="setup-api-key"' in html
    assert 'id="setup-submit"' in html
    assert 'id="setup-message"' in html


def test_app_posts_setup_form_to_setup_endpoint():
    js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    assert 'fetch("/api/setup"' in js
    assert "setup-form" in js
    assert "apiKey" in js
