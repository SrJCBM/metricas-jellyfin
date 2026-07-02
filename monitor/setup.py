"""Asistente de configuracion inicial de Jellyfin."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests

from . import config


def normalize_jellyfin_url(value: str) -> str:
    url = str(value or "").strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        raise ValueError("La URL debe empezar con http:// o https://.")
    return url


def setup_jellyfin(
    jellyfin_url: str,
    api_key: str,
    *,
    env_file: Path | None = None,
    http: Any | None = None,
) -> dict[str, Any]:
    url = normalize_jellyfin_url(jellyfin_url)
    key = str(api_key or "").strip()
    if not key:
        raise ValueError("La API key no puede estar vacia.")

    client = http or requests
    response = client.get(
        f"{url}/System/Info",
        headers={"X-Emby-Token": key},
        timeout=5,
    )
    response.raise_for_status()
    info = response.json()
    if not isinstance(info, dict):
        raise ValueError("Jellyfin respondio con un payload inesperado.")

    target = env_file or config.ENV_FILE
    config.update_env_values(target, {
        "JELLYFIN_URL": url,
        "JELLYFIN_API_KEY": key,
    })
    config.apply_runtime_settings(jellyfin_url=url, api_key=key)

    return {
        "ok": True,
        "serverName": info.get("ServerName") or info.get("LocalAddress") or "Jellyfin",
        "version": info.get("Version") or "N/A",
    }
