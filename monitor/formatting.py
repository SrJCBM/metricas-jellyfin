"""Utilidades puras de formato y normalizacion."""

from __future__ import annotations

from datetime import datetime
from typing import Any


def clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def pct_color(value: float, warn: float = 70.0, danger: float = 90.0) -> str:
    if value >= danger:
        return "danger"
    if value >= warn:
        return "warn"
    return "ok"


def format_bytes(value: float) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    size = float(value)
    for unit in units:
        if abs(size) < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}" if unit != "B" else f"{size:.0f} B"
        size /= 1024
    return f"{size:.1f} TB"


def format_rate(bytes_per_second: float) -> str:
    return f"{format_bytes(bytes_per_second)}/s"


def format_seconds(seconds: float | int | None) -> str:
    if seconds is None or seconds < 0:
        return "--"
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, sec = divmod(rem, 60)
    if days:
        return f"{days}d {hours:02d}h"
    if hours:
        return f"{hours}:{minutes:02d}:{sec:02d}"
    return f"{minutes}:{sec:02d}"


def ticks_to_str(ticks: int | None) -> str:
    if not ticks:
        return "0:00"
    return format_seconds(ticks // 10_000_000)


def now_label() -> str:
    return datetime.now().strftime("%H:%M:%S")


def safe_number(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


TRANSCODE_REASON_LABELS = {
    "ContainerNotSupported": "contenedor no soportado",
    "VideoCodecNotSupported": "video no soportado",
    "AudioCodecNotSupported": "audio no soportado",
    "SubtitleCodecNotSupported": "subtitulos no soportados",
    "DirectPlayError": "direct play fallo",
    "ContainerBitrateExceedsLimit": "bitrate del contenedor excede el limite",
    "VideoBitrateNotSupported": "bitrate de video no soportado",
    "AudioBitrateNotSupported": "bitrate de audio no soportado",
    "VideoResolutionNotSupported": "resolucion no soportada",
    "AudioChannelsNotSupported": "canales de audio no soportados",
}


def reason_label(reason: Any) -> str:
    text = str(reason)
    return TRANSCODE_REASON_LABELS.get(text, text)
