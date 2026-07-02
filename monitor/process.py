"""Descubrimiento del proceso Jellyfin."""

from __future__ import annotations

import psutil


def find_jellyfin_process() -> psutil.Process | None:
    for proc in psutil.process_iter(["name", "pid"]):
        try:
            name = (proc.info.get("name") or "").lower()
        except (psutil.AccessDenied, psutil.NoSuchProcess):
            continue
        if name in {"jellyfin.exe", "jellyfin"}:
            return proc
    return None
