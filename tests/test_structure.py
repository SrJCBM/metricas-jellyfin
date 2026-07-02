def test_monitor_package_exposes_focused_modules():
    from monitor.collector import MetricsCollector
    from monitor.config import SETTINGS
    from monitor.formatting import format_bytes, pct_color
    from monitor.server import MonitorHandler

    assert SETTINGS.refresh_ms >= 1000
    assert format_bytes(1024) == "1.0 KB"
    assert pct_color(90) == "danger"
    assert MetricsCollector.__name__ == "MetricsCollector"
    assert MonitorHandler.__name__ == "MonitorHandler"


def test_legacy_entrypoint_keeps_public_imports():
    import jellyfin_monitor

    assert jellyfin_monitor.MetricsCollector.__name__ == "MetricsCollector"
    assert jellyfin_monitor.MonitorHandler.__name__ == "MonitorHandler"
    assert jellyfin_monitor.format_seconds(90) == "1:30"


def test_monitor_collector_submodule_is_not_shadowed():
    import types
    import monitor.collector as collector_module

    assert isinstance(collector_module, types.ModuleType)
    assert collector_module.MetricsCollector.__name__ == "MetricsCollector"
