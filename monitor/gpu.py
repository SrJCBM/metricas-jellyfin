"""Inicializacion opcional de NVML para metricas NVIDIA."""

from __future__ import annotations

try:
    import pynvml

    pynvml.nvmlInit()
    GPU_HANDLE = pynvml.nvmlDeviceGetHandleByIndex(0)
    GPU_NAME = pynvml.nvmlDeviceGetName(GPU_HANDLE)
    if isinstance(GPU_NAME, bytes):
        GPU_NAME = GPU_NAME.decode("utf-8", errors="replace")
    GPU_OK = True
except Exception:
    pynvml = None
    GPU_HANDLE = None
    GPU_NAME = "No disponible"
    GPU_OK = False
