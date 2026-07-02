"""Servidor HTTP local y endpoints del dashboard."""

from __future__ import annotations

import csv
import io
import json
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests

from . import config, history_db
from .collector import MetricsCollector
from .config import CSV_COLUMNS, WEB_DIR
from .setup import setup_jellyfin


collector = MetricsCollector()

class MonitorHandler(BaseHTTPRequestHandler):
    server_version = "JellyfinMonitor/2.0"

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/metrics":
            self._send_json(collector.collect())
            return
        if parsed.path == "/api/history":
            self._send_json(collector.history_payload(self._minutes_param(parsed.query, cap=10080)))
            return
        if parsed.path.startswith("/api/image/"):
            item_id = parsed.path.rsplit("/", 1)[-1].strip()
            self._send_jellyfin_image(item_id)
            return
        if parsed.path == "/api/export/csv":
            self._send_csv(self._minutes_param(parsed.query, cap=1440))
            return
        if parsed.path == "/api/export/json":
            self._send_export_json(self._minutes_param(parsed.query, cap=1440))
            return

        relative = "index.html" if parsed.path in {"/", ""} else parsed.path.lstrip("/")
        target = WEB_DIR / relative
        try:
            resolved = target.resolve()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not resolved.is_relative_to(WEB_DIR.resolve()):
            self.send_error(HTTPStatus.BAD_REQUEST)
            return

        if resolved.is_file():
            self._send_file(resolved)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/config":
            try:
                length = max(0, int(self.headers.get("Content-Length", 0)))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if "refreshMs" in body:
                    collector.refresh_ms = max(1000, min(int(body["refreshMs"]), 30000))
                self._send_json({"ok": True, "refreshMs": collector.refresh_ms})
            except Exception:
                self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if parsed.path == "/api/setup":
            try:
                length = max(0, int(self.headers.get("Content-Length", 0)))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                result = setup_jellyfin(
                    body.get("jellyfinUrl", ""),
                    body.get("apiKey", ""),
                    http=requests,
                )
                collector.http.headers.update({"X-Emby-Token": config.API_KEY})
                collector.server_info = {
                    "ServerName": result.get("serverName"),
                    "Version": result.get("version"),
                }
                self._send_json(result)
            except requests.RequestException as exc:
                self.send_error(HTTPStatus.BAD_GATEWAY, explain=str(exc))
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self.send_error(HTTPStatus.BAD_REQUEST, explain=str(exc))
            return
        self.send_error(HTTPStatus.NOT_FOUND)

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send_json(self, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_jellyfin_image(self, item_id: str) -> None:
        if not config.API_KEY or not item_id or any(char in item_id for char in "/\\?&"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        image_url = f"{config.JF_URL}/Items/{item_id}/Images/Primary"
        try:
            response = collector.http.get(
                image_url,
                params={"maxWidth": 220, "quality": 82},
                timeout=4,
            )
            if response.status_code == 404:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            response.raise_for_status()
        except requests.RequestException:
            self.send_error(HTTPStatus.BAD_GATEWAY)
            return

        content_type = response.headers.get("Content-Type", "image/jpeg")
        if not content_type.startswith("image/"):
            self.send_error(HTTPStatus.BAD_GATEWAY)
            return

        body = response.content
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "private, max-age=300")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _minutes_param(self, query: str, cap: int, default: int = 60) -> int:
        qs = parse_qs(query)
        try:
            return max(1, min(int(qs.get("minutes", [str(default)])[0]), cap))
        except (ValueError, IndexError):
            return default

    def _export_rows(self, minutes: int) -> list[dict[str, Any]]:
        if minutes > 60 and collector.db_ok:
            try:
                return history_db.query_raw(minutes)
            except Exception:
                pass
        with collector.lock:
            rows = list(collector.export_log)
        cutoff = time.time() - minutes * 60
        return [r for r in rows if r["ts"] >= cutoff]

    def _send_export_json(self, minutes: int) -> None:
        rows = self._export_rows(minutes)
        if not rows:
            self.send_error(HTTPStatus.NO_CONTENT)
            return
        body = json.dumps({"minutes": minutes, "count": len(rows), "rows": rows}, ensure_ascii=False).encode("utf-8")
        filename = f"jellyfin-{datetime.now().strftime('%Y-%m-%d-%H-%M')}.json"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, minutes: int) -> None:
        rows = self._export_rows(minutes)
        if not rows:
            self.send_error(HTTPStatus.NO_CONTENT)
            return
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        # utf-8-sig agrega BOM para que Excel reconozca el encoding sin configuracion.
        body = out.getvalue().encode("utf-8-sig")
        filename = f"jellyfin-{datetime.now().strftime('%Y-%m-%d-%H-%M')}.csv"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8",
            ".svg": "image/svg+xml",
            ".json": "application/json; charset=utf-8",
            ".webmanifest": "application/manifest+json; charset=utf-8",
        }
        body = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_types.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self._send_security_headers()
        self.end_headers()
        self.wfile.write(body)


