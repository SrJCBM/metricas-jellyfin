"""Configuracion y rutas de Jellyfin Monitor."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "web"
ENV_FILE = BASE_DIR / ".env"
HISTORY_FILE = BASE_DIR / "jellyfin_monitor_history.json"
HISTORY_POINTS = 90
EXPORT_MAXLEN = 1800  # ~60 min a 2 s por poll

CSV_COLUMNS = [
    "hora",
    "cpu_pct",
    "ram_pct",
    "disco_pct",
    "disco_lectura_mbs",
    "disco_escritura_mbs",
    "red_bajada_mbs",
    "red_subida_mbs",
    "gpu_pct",
    "gpu_temp_c",
    "jf_cpu_pct",
    "jf_ram_mb",
    "jf_disco_lectura_mbs",
    "stream_mbps",
    "sesiones",
    "transcoding",
]


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def env_int(name: str, default: int, minimum: int | None = None) -> int:
    value = os.getenv(name, "").strip()
    try:
        parsed = int(value) if value else default
    except ValueError:
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


@dataclass(frozen=True)
class Settings:
    jellyfin_url: str
    api_key: str
    refresh_ms: int
    media_path: Path
    server_host: str
    server_port: int
    open_browser: bool


def load_settings() -> Settings:
    load_env_file(ENV_FILE)
    return Settings(
        jellyfin_url=os.getenv("JELLYFIN_URL", "http://localhost:8096").rstrip("/"),
        api_key=os.getenv("JELLYFIN_API_KEY", "").strip(),
        refresh_ms=env_int("JELLYFIN_REFRESH_MS", 2000, minimum=1000),
        media_path=Path(os.getenv("JELLYFIN_MEDIA_PATH", r"E:\Multimedia")),
        server_host=os.getenv("JELLYFIN_MONITOR_HOST", "127.0.0.1"),
        server_port=env_int("JELLYFIN_MONITOR_PORT", 8765, minimum=1024),
        open_browser=os.getenv("JELLYFIN_MONITOR_OPEN_BROWSER", "1") != "0",
    )


SETTINGS = load_settings()

# Constantes historicas para imports existentes.
JF_URL = SETTINGS.jellyfin_url
API_KEY = SETTINGS.api_key
REFRESH_MS = SETTINGS.refresh_ms
MEDIA_PATH = SETTINGS.media_path
SERVER_HOST = SETTINGS.server_host
SERVER_PORT = SETTINGS.server_port


def update_env_values(path: Path, updates: dict[str, str]) -> None:
    existing_lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in existing_lines:
        stripped = line.strip()
        key_part = stripped[7:].strip() if stripped.startswith("export ") else stripped
        if "=" not in key_part or key_part.startswith("#"):
            new_lines.append(line)
            continue
        key = key_part.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    path.write_text("\n".join(new_lines).rstrip() + "\n", encoding="utf-8")


def apply_runtime_settings(*, jellyfin_url: str, api_key: str) -> None:
    global SETTINGS, JF_URL, API_KEY
    JF_URL = jellyfin_url.rstrip("/")
    API_KEY = api_key.strip()
    os.environ["JELLYFIN_URL"] = JF_URL
    os.environ["JELLYFIN_API_KEY"] = API_KEY
    SETTINGS = Settings(
        jellyfin_url=JF_URL,
        api_key=API_KEY,
        refresh_ms=SETTINGS.refresh_ms,
        media_path=SETTINGS.media_path,
        server_host=SETTINGS.server_host,
        server_port=SETTINGS.server_port,
        open_browser=SETTINGS.open_browser,
    )
    legacy_module = sys.modules.get("jellyfin_monitor")
    if legacy_module is not None:
        setattr(legacy_module, "JF_URL", JF_URL)
        setattr(legacy_module, "API_KEY", API_KEY)
