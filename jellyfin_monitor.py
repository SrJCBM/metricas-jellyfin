"""Entry point compatible para Jellyfin Monitor.

Ejecuta:
  python jellyfin_monitor.py
"""

from __future__ import annotations

from monitor.app import main, pick_port, startup_check
from monitor.collector import MetricsCollector
from monitor.config import (
    API_KEY,
    BASE_DIR,
    CSV_COLUMNS,
    EXPORT_MAXLEN,
    HISTORY_FILE,
    HISTORY_POINTS,
    JF_URL,
    MEDIA_PATH,
    REFRESH_MS,
    SERVER_HOST,
    SERVER_PORT,
    SETTINGS,
    WEB_DIR,
    env_int,
    load_env_file,
)
from monitor.formatting import (
    TRANSCODE_REASON_LABELS,
    clamp,
    format_bytes,
    format_rate,
    format_seconds,
    now_label,
    pct_color,
    reason_label,
    safe_number,
    ticks_to_str,
)
from monitor.gpu import GPU_HANDLE as _GPU_HANDLE
from monitor.gpu import GPU_NAME as _GPU_NAME
from monitor.gpu import GPU_OK, pynvml
from monitor.process import find_jellyfin_process
from monitor.server import MonitorHandler, collector

_startup_check = startup_check


if __name__ == "__main__":
    main()
