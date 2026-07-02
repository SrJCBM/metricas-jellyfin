"""Recoleccion y normalizacion de metricas."""

from __future__ import annotations

import json
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import psutil
import requests

from . import config, history_db
from .config import EXPORT_MAXLEN, HISTORY_FILE, HISTORY_POINTS, REFRESH_MS
from .formatting import clamp, format_bytes, format_rate, format_seconds, now_label, pct_color, reason_label, safe_number, ticks_to_str
from .gpu import GPU_HANDLE, GPU_NAME, GPU_OK, pynvml
from .process import find_jellyfin_process


def _legacy_attr(name: str, default: Any) -> Any:
    legacy_module = sys.modules.get("jellyfin_monitor")
    if legacy_module is None:
        return default
    return getattr(legacy_module, name, default)


def current_api_key() -> str:
    return str(_legacy_attr("API_KEY", config.API_KEY) or "")


def current_jellyfin_process() -> psutil.Process | None:
    finder = _legacy_attr("find_jellyfin_process", find_jellyfin_process)
    return finder()


class MetricsCollector:
    def __init__(self) -> None:
        self.http = requests.Session()
        api_key = current_api_key()
        if api_key:
            self.http.headers.update({"X-Emby-Token": api_key})

        self.lock = threading.Lock()
        self.events: deque[dict[str, str]] = deque(maxlen=50)
        self.export_log: deque[dict[str, Any]] = deque(maxlen=EXPORT_MAXLEN)
        self.last_error: dict[str, float] = {}
        self.last_success: str | None = None
        self._prev_session_keys: dict[str, str] = {}
        self.server_info: dict[str, Any] = {}
        self.refresh_ms: int = REFRESH_MS
        self._poll_count: int = 0
        self.jf_proc = current_jellyfin_process()
        self.stats_started = time.time()
        self.play_stats: dict[str, Any] = {
            "users": {},
            "devices": {},
            "directSeconds": 0.0,
            "transcodingSeconds": 0.0,
            "maxConcurrent": 0,
        }
        try:
            history_db.init()
            self.db_ok = True
        except Exception:
            self.db_ok = False
        self._load_history()
        self.prev_time = time.perf_counter()
        self.prev_disk = psutil.disk_io_counters()
        self.prev_net = psutil.net_io_counters()
        self.prev_proc_io: Any = None
        self.prev_proc_pid: int | None = None
        self.sample_elapsed = REFRESH_MS / 1000
        self.history: dict[str, deque[float]] = {
            "cpu": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "ram": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "diskRead": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "diskWrite": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "netDown": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "netUp": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "gpu": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "jfCpu": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "jfRamMb": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "jfDiskRead": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "jfDiskWrite": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
            "streamMbps": deque([0.0] * HISTORY_POINTS, maxlen=HISTORY_POINTS),
        }

    def collect(self) -> dict[str, Any]:
        with self.lock:
            started = time.perf_counter()
            system = self._system_metrics()
            process = self._process_metrics()
            gpu = self._gpu_metrics()
            jellyfin = self._jellyfin_metrics()
            latency_ms = (time.perf_counter() - started) * 1000

            alerts = self._alerts(system, process, gpu, jellyfin)
            cards = self._summary_cards(system, process, gpu, jellyfin, latency_ms)

            export_row = {
                "ts": time.time(),
                "hora": now_label(),
                "cpu_pct": round(system["cpu"]["percent"], 1),
                "ram_pct": round(system["ram"]["percent"], 1),
                "disco_pct": round(system["disk"]["percent"], 1),
                "disco_lectura_mbs": round(system["diskRead"]["bytes"] / 1024 ** 2, 3),
                "disco_escritura_mbs": round(system["diskWrite"]["bytes"] / 1024 ** 2, 3),
                "red_bajada_mbs": round(system["netDown"]["bytes"] / 1024 ** 2, 3),
                "red_subida_mbs": round(system["netUp"]["bytes"] / 1024 ** 2, 3),
                "gpu_pct": round(gpu["util"]["percent"], 1) if gpu.get("available") else "",
                "gpu_temp_c": gpu["temp"]["value"] if gpu.get("available") else "",
                "jf_cpu_pct": round(process["cpu"]["percent"], 1) if process.get("running") else "",
                "jf_ram_mb": round(process["ram"]["privateBytes"] / 1024 ** 2, 1) if process.get("running") else "",
                "jf_disco_lectura_mbs": round(process["diskRead"]["bytes"] / 1024 ** 2, 3) if process.get("running") else "",
                "stream_mbps": round(jellyfin["traffic"]["mbps"], 2),
                "sesiones": jellyfin["counts"]["active"],
                "transcoding": jellyfin["counts"]["transcoding"],
            }
            self.export_log.append(export_row)
            if self.db_ok:
                try:
                    history_db.insert(export_row)
                except Exception:
                    self.db_ok = False
                    self._log("Historial", "SQLite no disponible; solo historial en memoria.", throttle_seconds=300)

            self._poll_count += 1
            poll_count = self._poll_count
            result = {
                "config": {
                    "url": config.JF_URL,
                    "apiKeyConfigured": bool(current_api_key()),
                    "refreshMs": self.refresh_ms,
                    "mediaPath": str(config.MEDIA_PATH),
                    "monitorPort": config.SERVER_PORT,
                },
                "time": now_label(),
                "cards": cards,
                "jellyfin": jellyfin,
                "system": system,
                "process": process,
                "gpu": gpu,
                "history": {key: list(values) for key, values in self.history.items()},
                "alerts": alerts,
                "events": list(self.events),
                "lastSuccess": self.last_success,
                "server": self.server_info,
            }

        if poll_count % 30 == 0:
            threading.Thread(target=self._save_history, daemon=True).start()

        return result

    def history_payload(self, minutes: int = 60) -> dict[str, Any]:
        minutes = max(1, min(int(minutes), 10080))
        if minutes > 120 and self.db_ok:
            # Rangos largos: SQLite sobrevive reinicios y se reduce a ~360 puntos.
            try:
                rows = history_db.query_downsampled(minutes)
            except Exception:
                rows = []
            with self.lock:
                stats = self._stats_payload()
        else:
            minutes = min(minutes, 120)
            cutoff = time.time() - minutes * 60
            with self.lock:
                rows = [row for row in self.export_log if row.get("ts", 0) >= cutoff]
                stats = self._stats_payload()

        def values(key: str) -> list[float]:
            return [safe_number(row.get(key)) for row in rows]

        series = {
            "cpu": values("cpu_pct"),
            "ram": values("ram_pct"),
            "diskRead": values("disco_lectura_mbs"),
            "diskWrite": values("disco_escritura_mbs"),
            "netDown": values("red_bajada_mbs"),
            "netUp": values("red_subida_mbs"),
            "gpu": values("gpu_pct"),
            "gpuTemp": values("gpu_temp_c"),
            "jfCpu": values("jf_cpu_pct"),
            "jfRamMb": values("jf_ram_mb"),
            "jfDiskRead": values("jf_disco_lectura_mbs"),
            "streamMbps": values("stream_mbps"),
            "sessions": values("sesiones"),
            "transcoding": values("transcoding"),
        }

        def peak(key: str) -> float:
            return max(series[key], default=0.0)

        return {
            "minutes": minutes,
            "count": len(rows),
            "labels": [str(row.get("hora", "")) for row in rows],
            "series": series,
            "summary": {
                "peakCpu": peak("cpu"),
                "peakJfCpu": peak("jfCpu"),
                "peakStreamMbps": peak("streamMbps"),
                "peakGpu": peak("gpu"),
                "peakGpuTemp": peak("gpuTemp"),
                "peakSessions": peak("sessions"),
                "peakTranscoding": peak("transcoding"),
            },
            "stats": stats,
        }

    def _stats_payload(self) -> dict[str, Any]:
        def top(entries: dict[str, float], limit: int = 5) -> list[dict[str, Any]]:
            ranked = sorted(entries.items(), key=lambda pair: pair[1], reverse=True)
            return [
                {"name": name, "seconds": round(seconds), "label": format_seconds(seconds)}
                for name, seconds in ranked[:limit]
            ]

        direct = self.play_stats["directSeconds"]
        transcoding = self.play_stats["transcodingSeconds"]
        total = direct + transcoding
        return {
            "sinceSeconds": round(time.time() - self.stats_started),
            "totalSeconds": round(total),
            "totalLabel": format_seconds(total),
            "directSeconds": round(direct),
            "transcodingSeconds": round(transcoding),
            "directPct": round(direct / total * 100) if total else 0,
            "maxConcurrent": self.play_stats["maxConcurrent"],
            "topUsers": top(self.play_stats["users"]),
            "topDevices": top(self.play_stats["devices"]),
        }

    def _system_metrics(self) -> dict[str, Any]:
        current_time = time.perf_counter()
        elapsed = max(current_time - self.prev_time, 0.001)
        self.prev_time = current_time
        self.sample_elapsed = elapsed

        cpu = psutil.cpu_percent()
        ram = psutil.virtual_memory()
        swap = psutil.swap_memory()
        disk_root = self._disk_root()
        disk_usage = psutil.disk_usage(str(disk_root))
        disk_now = psutil.disk_io_counters()
        net_now = psutil.net_io_counters()

        disk_read = max(0.0, (disk_now.read_bytes - self.prev_disk.read_bytes) / elapsed)
        disk_write = max(0.0, (disk_now.write_bytes - self.prev_disk.write_bytes) / elapsed)
        net_down = max(0.0, (net_now.bytes_recv - self.prev_net.bytes_recv) / elapsed)
        net_up = max(0.0, (net_now.bytes_sent - self.prev_net.bytes_sent) / elapsed)

        self.prev_disk = disk_now
        self.prev_net = net_now

        self.history["cpu"].append(cpu)
        self.history["ram"].append(ram.percent)
        self.history["diskRead"].append(disk_read / 1024**2)
        self.history["diskWrite"].append(disk_write / 1024**2)
        self.history["netDown"].append(net_down / 1024**2)
        self.history["netUp"].append(net_up / 1024**2)

        return {
            "cpu": {"percent": cpu, "label": f"{cpu:.1f}%", "tone": pct_color(cpu)},
            "ram": {
                "percent": ram.percent,
                "label": f"{format_bytes(ram.used)} / {format_bytes(ram.total)}",
                "tone": pct_color(ram.percent),
            },
            "swap": {
                "percent": swap.percent,
                "label": f"{format_bytes(swap.used)} / {format_bytes(swap.total)}",
                "tone": pct_color(swap.percent),
            },
            "disk": {
                "percent": disk_usage.percent,
                "label": f"{format_bytes(disk_usage.used)} / {format_bytes(disk_usage.total)}",
                "free": format_bytes(disk_usage.free),
                "root": str(disk_root),
                "tone": pct_color(disk_usage.percent, warn=80, danger=92),
            },
            "diskRead": {"bytes": disk_read, "label": format_rate(disk_read)},
            "diskWrite": {"bytes": disk_write, "label": format_rate(disk_write)},
            "netDown": {"bytes": net_down, "label": format_rate(net_down)},
            "netUp": {"bytes": net_up, "label": format_rate(net_up)},
        }

    def _disk_root(self) -> Path:
        if config.MEDIA_PATH.exists():
            return Path(config.MEDIA_PATH.anchor or config.MEDIA_PATH)
        return Path.cwd().anchor and Path(Path.cwd().anchor) or Path.cwd()

    def _process_metrics(self) -> dict[str, Any]:
        if not self.jf_proc:
            self.jf_proc = current_jellyfin_process()
        if not self.jf_proc:
            self.prev_proc_io = None
            self.prev_proc_pid = None
            self.history["jfCpu"].append(0.0)
            self.history["jfRamMb"].append(0.0)
            self.history["jfDiskRead"].append(0.0)
            self.history["jfDiskWrite"].append(0.0)
            return {"running": False, "label": "No corre"}

        try:
            cpu = self.jf_proc.cpu_percent()
            memory = self.jf_proc.memory_info()
            rss = memory.rss
            private = getattr(memory, "private", rss)
            total_ram = psutil.virtual_memory().total
            ram_pct = private / total_ram * 100 if total_ram else 0.0
            handles_fn = getattr(self.jf_proc, "num_handles", None)
            handles = handles_fn() if handles_fn else None
            disk_read = 0.0
            disk_write = 0.0
            try:
                proc_io = self.jf_proc.io_counters()
                if self.prev_proc_io and self.prev_proc_pid == self.jf_proc.pid:
                    disk_read = max(0.0, (proc_io.read_bytes - self.prev_proc_io.read_bytes) / self.sample_elapsed)
                    disk_write = max(0.0, (proc_io.write_bytes - self.prev_proc_io.write_bytes) / self.sample_elapsed)
                self.prev_proc_io = proc_io
                self.prev_proc_pid = self.jf_proc.pid
            except (AttributeError, psutil.AccessDenied):
                self.prev_proc_io = None
                self.prev_proc_pid = self.jf_proc.pid

            self.history["jfCpu"].append(cpu)
            self.history["jfRamMb"].append(private / 1024**2)
            self.history["jfDiskRead"].append(disk_read / 1024**2)
            self.history["jfDiskWrite"].append(disk_write / 1024**2)

            return {
                "running": True,
                "pid": self.jf_proc.pid,
                "cpu": {"percent": cpu, "label": f"{cpu:.1f}%", "tone": pct_color(cpu)},
                "ram": {
                    "percent": ram_pct,
                    "label": f"{format_bytes(private)} priv / {format_bytes(rss)} rss",
                    "privateBytes": private,
                    "rssBytes": rss,
                },
                "diskRead": {"bytes": disk_read, "label": format_rate(disk_read)},
                "diskWrite": {"bytes": disk_write, "label": format_rate(disk_write)},
                "uptime": format_seconds(time.time() - self.jf_proc.create_time()),
                "threads": self.jf_proc.num_threads(),
                "handles": handles,
            }
        except (psutil.AccessDenied, psutil.NoSuchProcess) as exc:
            self.jf_proc = None
            self.prev_proc_io = None
            self.prev_proc_pid = None
            self.history["jfCpu"].append(0.0)
            self.history["jfRamMb"].append(0.0)
            self.history["jfDiskRead"].append(0.0)
            self.history["jfDiskWrite"].append(0.0)
            self._log("Proceso", str(exc))
            return {"running": False, "label": "Sin acceso"}

    def _gpu_metrics(self) -> dict[str, Any]:
        if not GPU_OK or pynvml is None or GPU_HANDLE is None:
            self.history["gpu"].append(0.0)
            return {"available": False, "name": GPU_NAME, "label": "N/A"}

        try:
            util = self._nvml_call("nvmlDeviceGetUtilizationRates")
            mem = self._nvml_call("nvmlDeviceGetMemoryInfo")
            temp = self._nvml_call("nvmlDeviceGetTemperature", pynvml.NVML_TEMPERATURE_GPU)

            gpu_pct = float(getattr(util, "gpu", 0.0) or 0.0)
            mem_used = float(getattr(mem, "used", 0.0) or 0.0)
            mem_total = float(getattr(mem, "total", 0.0) or 0.0)
            vram_pct = mem_used / mem_total * 100 if mem_total else 0.0
            encoder = self._nvml_pair("nvmlDeviceGetEncoderUtilization")
            decoder = self._nvml_pair("nvmlDeviceGetDecoderUtilization")
            power = self._nvml_value("nvmlDeviceGetPowerUsage")
            fan = self._nvml_value("nvmlDeviceGetFanSpeed")
            self.history["gpu"].append(gpu_pct)
            return {
                "available": True,
                "name": str(GPU_NAME),
                "partial": util is None or mem is None or temp is None,
                "util": {"percent": gpu_pct, "label": f"{gpu_pct:.0f}%" if util is not None else "N/A", "tone": pct_color(gpu_pct)},
                "vram": {
                    "percent": vram_pct,
                    "label": f"{format_bytes(mem_used)} / {format_bytes(mem_total)}" if mem is not None else "N/A",
                    "tone": pct_color(vram_pct),
                },
                "temp": {
                    "value": temp if temp is not None else 0,
                    "label": f"{temp} C" if temp is not None else "N/A",
                    "tone": pct_color(float(temp or 0), warn=72, danger=84),
                },
                "encoder": {"percent": encoder, "label": f"{encoder:.0f}%" if encoder is not None else "N/A"},
                "decoder": {"percent": decoder, "label": f"{decoder:.0f}%" if decoder is not None else "N/A"},
                "power": f"{power / 1000:.1f} W" if power is not None else "N/A",
                "fan": f"{fan:.0f}%" if fan is not None else "N/A",
            }
        except Exception as exc:
            self.history["gpu"].append(0.0)
            self._log("GPU", str(exc), throttle_seconds=30)
            return {"available": False, "name": str(GPU_NAME), "label": "Error GPU"}

    def _nvml_call(self, method_name: str, *args: Any) -> Any:
        method = getattr(pynvml, method_name, None)
        if not method:
            return None
        try:
            return method(GPU_HANDLE, *args)
        except Exception:
            return None

    def _nvml_pair(self, method_name: str) -> float | None:
        method = getattr(pynvml, method_name, None)
        if not method:
            return None
        try:
            value = method(GPU_HANDLE)
            return float(value[0] if isinstance(value, tuple) else value)
        except Exception:
            return None

    def _nvml_value(self, method_name: str) -> float | None:
        method = getattr(pynvml, method_name, None)
        if not method:
            return None
        try:
            return float(method(GPU_HANDLE))
        except Exception:
            return None

    def _jellyfin_metrics(self) -> dict[str, Any]:
        if not current_api_key():
            self.history["streamMbps"].append(0.0)
            return {
                "online": False,
                "status": "Sin API key",
                "sessions": [],
                "counts": {"active": 0, "paused": 0, "direct": 0, "transcoding": 0},
                "traffic": {"kbps": 0, "mbps": 0.0, "label": "0.0 Mbps"},
            }

        errors: list[str] = []
        info: dict[str, Any] = {}
        raw_sessions: list[dict[str, Any]] = []

        try:
            info = self._get_json("/System/Info")
            self.server_info = info if isinstance(info, dict) else {}
        except Exception as exc:
            errors.append(f"/System/Info: {exc}")

        try:
            sessions = self._get_json("/Sessions")
            raw_sessions = sessions if isinstance(sessions, list) else []
        except Exception as exc:
            errors.append(f"/Sessions: {exc}")

        for error in errors:
            self._log("API", error, throttle_seconds=15)

        active = [session for session in raw_sessions if session.get("NowPlayingItem")]
        parsed = [self._session_payload(session) for session in active]

        current_keys: dict[str, str] = {}
        for s in parsed:
            key = f"{s['user']}|{s['itemId']}|{s['device']}"
            label = s["title"] + (f" · {s['subtitle']}" if s.get("subtitle") else "")
            current_keys[key] = label
        for key, label in current_keys.items():
            if key not in self._prev_session_keys:
                self._log_event("Sesión", f"{key.split('|')[0]} inició: {label}")
        for key, label in self._prev_session_keys.items():
            if key not in current_keys:
                self._log_event("Sesión", f"{key.split('|')[0]} detuvo: {label}")
        self._prev_session_keys = current_keys

        # Estadísticas acumuladas: cada tick suma el tiempo transcurrido a las
        # sesiones en reproducción (los huecos largos entre polls se descartan).
        elapsed = min(self.sample_elapsed, 60.0)
        for s in parsed:
            if s["paused"]:
                continue
            self.play_stats["users"][s["user"]] = self.play_stats["users"].get(s["user"], 0.0) + elapsed
            self.play_stats["devices"][s["device"]] = self.play_stats["devices"].get(s["device"], 0.0) + elapsed
            if s["isTranscoding"]:
                self.play_stats["transcodingSeconds"] += elapsed
            else:
                self.play_stats["directSeconds"] += elapsed
        self.play_stats["maxConcurrent"] = max(self.play_stats["maxConcurrent"], len(parsed))

        paused = sum(1 for session in parsed if session["paused"])
        transcoding = sum(1 for session in parsed if session["isTranscoding"])
        direct = len(parsed) - transcoding
        total_kbps = sum(session.get("bitrateKbps", 0) for session in parsed)
        total_mbps = total_kbps / 1000
        self.history["streamMbps"].append(total_mbps)

        if not errors:
            self.last_success = now_label()

        return {
            "online": bool(info or parsed) and not errors,
            "status": "Online" if not errors else "Degradado",
            "version": self.server_info.get("Version") or "N/A",
            "serverName": self.server_info.get("ServerName") or self.server_info.get("LocalAddress") or "N/A",
            "sessions": parsed,
            "counts": {
                "active": len(parsed),
                "paused": paused,
                "direct": direct,
                "transcoding": transcoding,
            },
            "traffic": {
                "kbps": total_kbps,
                "mbps": total_mbps,
                "label": f"{total_mbps:.1f} Mbps",
            },
        }

    def _get_json(self, endpoint: str) -> Any:
        response = self.http.get(f"{config.JF_URL}{endpoint}", timeout=3)
        response.raise_for_status()
        return response.json()

    def _session_payload(self, session: dict[str, Any]) -> dict[str, Any]:
        item = session.get("NowPlayingItem") or {}
        state = session.get("PlayState") or {}
        trans = session.get("TranscodingInfo")
        pos = state.get("PositionTicks") or 0
        dur = item.get("RunTimeTicks") or 0
        progress = pos / dur if dur else 0.0
        title, subtitle = self._title(item)
        method, detail, bitrate_kbps = self._stream_detail(item, trans)
        item_id = item.get("Id")
        return {
            "itemId": item_id,
            "itemType": item.get("Type") or "",
            "imageUrl": f"/api/image/{item_id}" if item_id else "",
            "user": session.get("UserName") or "?",
            "client": session.get("Client") or "?",
            "device": session.get("DeviceName") or "?",
            "title": title,
            "subtitle": subtitle,
            "paused": bool(state.get("IsPaused")),
            "isTranscoding": bool(trans),
            "method": method,
            "detail": detail,
            "bitrateKbps": bitrate_kbps,
            "progress": clamp(progress * 100),
            "position": ticks_to_str(pos),
            "duration": ticks_to_str(dur),
        }

    def _title(self, item: dict[str, Any]) -> tuple[str, str]:
        name = item.get("Name") or "Sin titulo"
        series = item.get("SeriesName")
        season = item.get("ParentIndexNumber")
        episode = item.get("IndexNumber")
        if series and season is not None and episode is not None:
            return name, f"{series} - S{season:02d}E{episode:02d}"
        if series:
            return name, str(series)
        return name, item.get("Type") or ""

    def _stream_detail(self, item: dict[str, Any], trans: dict[str, Any] | None) -> tuple[str, str, int]:
        if trans:
            video = str(trans.get("VideoCodec") or "?").upper()
            audio = str(trans.get("AudioCodec") or "?").upper()
            hw = trans.get("VideoDecodingAcceleration") or trans.get("HardwareAccelerationType") or "CPU"
            bitrate = int(safe_number(trans.get("Bitrate"))) // 1000
            fps = safe_number(trans.get("Framerate"))
            reasons = trans.get("TranscodeReasons") or trans.get("TranscodingReasons") or []
            if isinstance(reasons, list):
                reason_text = ", ".join(reason_label(reason) for reason in reasons[:3])
            else:
                reason_text = reason_label(reasons)
            parts = [f"{video} ({hw})", audio, f"{bitrate} kbps"]
            if fps > 0:
                parts.append(f"{fps:.0f} fps")
            detail = " - ".join(parts)
            return "Transcoding", f"{detail} - {reason_text}" if reason_text else detail, bitrate

        streams = item.get("MediaStreams") or []
        video_stream = next((stream for stream in streams if stream.get("Type") == "Video"), {})
        audio_stream = next((stream for stream in streams if stream.get("Type") == "Audio"), {})
        video = str(video_stream.get("Codec") or "?").upper()
        audio = str(audio_stream.get("Codec") or "?").upper()
        width = video_stream.get("Width") or 0
        height = video_stream.get("Height") or 0
        resolution = f"{width}x{height}" if width and height else "?"
        channels = audio_stream.get("Channels") or "?"
        language = str(audio_stream.get("Language") or "").upper()
        bitrate = int(safe_number(video_stream.get("BitRate") or item.get("Bitrate"))) // 1000
        br_text = f" - {bitrate} kbps" if bitrate else ""
        return "Direct Play", f"{video} - {resolution}{br_text} | {audio} {language} {channels}ch", bitrate

    def _summary_cards(
        self,
        system: dict[str, Any],
        process: dict[str, Any],
        gpu: dict[str, Any],
        jellyfin: dict[str, Any],
        latency_ms: float,
    ) -> list[dict[str, str]]:
        counts = jellyfin["counts"]
        process_read = process.get("diskRead", {}).get("label", "--")
        process_write = process.get("diskWrite", {}).get("label", "--")
        traffic = jellyfin.get("traffic", {"label": "0.0 Mbps"})
        gpu_label = gpu.get("util", {}).get("label") if gpu.get("available") else gpu.get("label", "N/A")
        gpu_sub = (
            f"{'Datos parciales - ' if gpu.get('partial') else ''}{gpu.get('temp', {}).get('label', '--')} - VRAM {gpu.get('vram', {}).get('label', '--')}"
            if gpu.get("available")
            else gpu.get("name", "GPU no disponible")
        )
        return [
            {
                "title": "Servidor",
                "value": jellyfin["status"],
                "subtitle": f"{jellyfin.get('serverName', 'N/A')} - v{jellyfin.get('version', 'N/A')}",
                "tone": "ok" if jellyfin["online"] else "warn",
            },
            {"title": "Latencia", "value": f"{latency_ms:.0f} ms", "subtitle": "API + proceso", "tone": pct_color(latency_ms, 700, 1500)},
            {"title": "Sesiones", "value": str(counts["active"]), "subtitle": f"{counts['paused']} pausadas - {counts['direct']} direct", "tone": "info"},
            {"title": "Transcoding", "value": str(counts["transcoding"]), "subtitle": f"{counts['direct']} direct play", "tone": "warn" if counts["transcoding"] else "ok"},
            {
                "title": "Jellyfin CPU",
                "value": process.get("cpu", {}).get("label", "No corre"),
                "subtitle": process.get("ram", {}).get("label", "Proceso no encontrado"),
                "tone": process.get("cpu", {}).get("tone", "muted"),
            },
            {"title": "GPU", "value": gpu_label, "subtitle": gpu_sub, "tone": gpu.get("util", {}).get("tone", "muted")},
            {"title": "I/O Jellyfin", "value": process_read, "subtitle": f"write {process_write}", "tone": "warn"},
            {"title": "Bitrate", "value": traffic["label"], "subtitle": "estimado por sesiones", "tone": "info"},
        ]

    def _alerts(
        self,
        system: dict[str, Any],
        process: dict[str, Any],
        gpu: dict[str, Any],
        jellyfin: dict[str, Any],
    ) -> list[str]:
        alerts: list[str] = []
        if not current_api_key():
            alerts.append("Falta JELLYFIN_API_KEY en .env.")
        if not jellyfin["online"]:
            alerts.append("Jellyfin no respondio completamente.")
        if not process.get("running"):
            alerts.append("Proceso jellyfin.exe no encontrado.")
        if not config.MEDIA_PATH.exists():
            alerts.append(f"Unidad multimedia no detectada: {config.MEDIA_PATH}.")
        if system["cpu"]["percent"] >= 90:
            alerts.append(f"CPU alta: {system['cpu']['label']}.")
        if system["ram"]["percent"] >= 90:
            alerts.append(f"RAM alta: {system['ram']['label']}.")
        if system["disk"]["percent"] >= 92:
            alerts.append(f"Disco casi lleno: {system['disk']['label']}.")
        if gpu.get("available") and gpu.get("temp", {}).get("value", 0) >= 84:
            alerts.append(f"GPU caliente: {gpu['temp']['label']}.")
        return alerts

    def _load_history(self) -> None:
        try:
            if not HISTORY_FILE.exists():
                return
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            cutoff = time.time() - 7200  # descartar datos de mas de 2 horas
            for row in data.get("export_log") or []:
                if isinstance(row, dict) and row.get("ts", 0) >= cutoff:
                    self.export_log.append(row)
        except Exception:
            pass

    def _save_history(self) -> None:
        try:
            with self.lock:
                rows = list(self.export_log)
            HISTORY_FILE.write_text(
                json.dumps({"export_log": rows}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _log(self, source: str, message: str, throttle_seconds: int = 5) -> None:
        key = f"{source}:{message}"
        now = time.time()
        if now - self.last_error.get(key, 0) < throttle_seconds:
            return
        self.last_error[key] = now
        self.events.appendleft({"time": now_label(), "source": source, "message": message})

    def _log_event(self, source: str, message: str) -> None:
        self.events.appendleft({"time": now_label(), "source": source, "message": message})


