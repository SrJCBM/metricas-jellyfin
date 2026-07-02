from unittest.mock import patch

from monitor.collector import MetricsCollector


def make_collector():
    with patch("monitor.collector.current_jellyfin_process", return_value=None):
        collector = MetricsCollector()
    collector.export_log.clear()
    return collector


def test_history_payload_filters_rows_by_minutes_and_builds_series():
    collector = make_collector()
    now = 10_000.0
    collector.export_log.extend([
        {
            "ts": now - 4_000,
            "hora": "00:00:01",
            "cpu_pct": 10,
            "ram_pct": 20,
            "jf_cpu_pct": 1,
            "jf_ram_mb": 100,
            "jf_disco_lectura_mbs": 0.1,
            "stream_mbps": 5,
            "gpu_pct": "",
            "gpu_temp_c": "",
            "sesiones": 0,
            "transcoding": 0,
        },
        {
            "ts": now - 1_000,
            "hora": "00:10:00",
            "cpu_pct": 30,
            "ram_pct": 40,
            "jf_cpu_pct": 7,
            "jf_ram_mb": 256,
            "jf_disco_lectura_mbs": 1.5,
            "stream_mbps": 18,
            "gpu_pct": 55,
            "gpu_temp_c": 67,
            "sesiones": 2,
            "transcoding": 1,
        },
    ])

    with patch("monitor.collector.time.time", return_value=now):
        payload = collector.history_payload(minutes=30)

    assert payload["minutes"] == 30
    assert payload["count"] == 1
    assert payload["labels"] == ["00:10:00"]
    assert payload["series"]["cpu"] == [30]
    assert payload["series"]["jfCpu"] == [7]
    assert payload["series"]["gpu"] == [55]
    assert payload["series"]["transcoding"] == [1]


def test_history_payload_summary_uses_recent_peak_values():
    collector = make_collector()
    now = 10_000.0
    collector.export_log.extend([
        {"ts": now - 100, "hora": "a", "cpu_pct": 15, "jf_cpu_pct": 3, "stream_mbps": 12, "gpu_pct": 40, "gpu_temp_c": 60, "sesiones": 1, "transcoding": 0},
        {"ts": now - 50, "hora": "b", "cpu_pct": 25, "jf_cpu_pct": 9, "stream_mbps": 30, "gpu_pct": "", "gpu_temp_c": "", "sesiones": 3, "transcoding": 2},
    ])

    with patch("monitor.collector.time.time", return_value=now):
        payload = collector.history_payload(minutes=15)

    assert payload["summary"] == {
        "peakCpu": 25,
        "peakJfCpu": 9,
        "peakStreamMbps": 30,
        "peakGpu": 40,
        "peakGpuTemp": 60,
        "peakSessions": 3,
        "peakTranscoding": 2,
    }
