"""Persistencia del historial de métricas en SQLite.

Complementa el buffer en memoria (export_log, ~60 min): cada tick se guarda
también aquí, lo que permite consultar rangos largos (horas/días) que
sobreviven a reinicios del monitor.
"""

from __future__ import annotations

import sqlite3
import threading
import time
from typing import Any

from .config import BASE_DIR

DB_FILE = BASE_DIR / "jellyfin_monitor_history.db"
RETENTION_SECONDS = 7 * 86400  # una semana de datos crudos
PRUNE_EVERY = 500  # inserts entre limpiezas de filas viejas

NUMERIC_COLUMNS = [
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

_lock = threading.Lock()
_insert_count = 0


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=5)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init() -> None:
    columns = ", ".join(f"{name} REAL" for name in NUMERIC_COLUMNS)
    with _lock, _connect() as conn:
        conn.execute(
            f"CREATE TABLE IF NOT EXISTS metrics (ts REAL PRIMARY KEY, hora TEXT, {columns})"
        )
        conn.execute(
            "DELETE FROM metrics WHERE ts < ?", (time.time() - RETENTION_SECONDS,)
        )


def insert(row: dict[str, Any]) -> None:
    global _insert_count
    values = [row.get("ts"), row.get("hora")]
    for name in NUMERIC_COLUMNS:
        value = row.get(name)
        values.append(None if value in ("", None) else float(value))
    placeholders = ", ".join("?" for _ in values)
    with _lock, _connect() as conn:
        conn.execute(
            f"INSERT OR REPLACE INTO metrics VALUES ({placeholders})", values
        )
        _insert_count += 1
        if _insert_count % PRUNE_EVERY == 0:
            conn.execute(
                "DELETE FROM metrics WHERE ts < ?", (time.time() - RETENTION_SECONDS,)
            )


def query_raw(minutes: int) -> list[dict[str, Any]]:
    """Filas crudas del rango pedido, con el mismo formato que export_log."""
    cutoff = time.time() - minutes * 60
    with _lock, _connect() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM metrics WHERE ts >= ? ORDER BY ts", (cutoff,)
        ).fetchall()
    result = []
    for raw in rows:
        row = dict(raw)
        for name in NUMERIC_COLUMNS:
            if row.get(name) is None:
                row[name] = ""
        result.append(row)
    return result


def query_downsampled(minutes: int, max_points: int = 360) -> list[dict[str, Any]]:
    """Filas del rango pedido reducidas a max_points por promedio de buckets."""
    rows = query_raw(minutes)
    if len(rows) <= max_points:
        return rows
    bucket_size = len(rows) / max_points
    result = []
    for i in range(max_points):
        bucket = rows[int(i * bucket_size): int((i + 1) * bucket_size)] or [rows[-1]]
        merged: dict[str, Any] = {"ts": bucket[0]["ts"], "hora": bucket[0]["hora"]}
        for name in NUMERIC_COLUMNS:
            values = [float(r[name]) for r in bucket if r.get(name) not in ("", None)]
            if not values:
                merged[name] = ""
            elif name in ("sesiones", "transcoding"):
                merged[name] = max(values)
            else:
                merged[name] = sum(values) / len(values)
        result.append(merged)
    return result
