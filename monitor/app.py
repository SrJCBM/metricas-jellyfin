"""Arranque de la aplicacion local."""

from __future__ import annotations

import socket
import threading
import webbrowser
from http.server import ThreadingHTTPServer

from .config import API_KEY, JF_URL, MEDIA_PATH, REFRESH_MS, SERVER_HOST, SERVER_PORT, WEB_DIR, SETTINGS
from .server import MonitorHandler, collector


def pick_port(host: str, preferred: int) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def startup_check() -> None:
    ok = "\033[32m[OK]  \033[0m"
    warn = "\033[33m[WARN]\033[0m"
    info = "\033[36m[INFO]\033[0m"
    print("=== Jellyfin Monitor ===")
    print(f"{ok}   URL del servidor:  {JF_URL}")
    if API_KEY:
        print(f"{ok}   API Key:           Configurada")
    else:
        print(f"{warn}  API Key:           No configurada - sesiones no disponibles")
        print("         Configura JELLYFIN_API_KEY en el archivo .env")
    media_ok = MEDIA_PATH.exists()
    if media_ok:
        print(f"{ok}   Ruta multimedia:   {MEDIA_PATH}")
    else:
        print(f"{warn}  Ruta multimedia:   {MEDIA_PATH} - no encontrada (metricas de disco limitadas)")
    print(f"{info}  Refresco:          {REFRESH_MS} ms")
    if SERVER_HOST not in ("127.0.0.1", "localhost", "::1"):
        print(f"{warn}  Host:              {SERVER_HOST} - el monitor esta expuesto en la red, sin autenticacion")
    print()


def main() -> None:
    if not WEB_DIR.exists():
        raise SystemExit(f"No existe la carpeta web: {WEB_DIR}")

    startup_check()
    port = pick_port(SERVER_HOST, SERVER_PORT)
    server = ThreadingHTTPServer((SERVER_HOST, port), MonitorHandler)
    url = f"http://{SERVER_HOST}:{port}"
    print(f"Servidor listo en {url}")
    print("Presiona Ctrl+C para cerrar.")

    if SETTINGS.open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nCerrando Jellyfin Monitor...")
    finally:
        server.server_close()
        collector._save_history()
        print("Historial guardado.")
