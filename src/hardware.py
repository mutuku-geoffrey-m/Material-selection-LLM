"""Hardware profile and the language-model size that suits it.

The project's reference computer has 8 GB of system memory. Below ``LARGE_MODEL_MIN_RAM_GB`` the one-billion-parameter
model is used; from that size upwards the three-billion-parameter model is used. ``LOCAL_MODEL`` in the environment
always overrides the choice.
"""
import os
import platform
import subprocess
import sys
from typing import Dict, Optional

REFERENCE_RAM_GB = 8
LARGE_MODEL_MIN_RAM_GB = 12
SMALL_MODEL = "llama3.2:1b"
LARGE_MODEL = "llama3.2:3b"


def ram_gb() -> Dict[str, Optional[float]]:
    """Total and available physical memory in gigabytes (None where the platform does not report it)."""
    total = available = None
    try:
        if sys.platform.startswith("win"):
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            total, available = status.ullTotalPhys / 1e9, status.ullAvailPhys / 1e9
        elif sys.platform == "darwin":
            total = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"]).decode().strip()) / 1e9
        else:
            values = {}
            with open("/proc/meminfo", encoding="utf-8") as handle:
                for line in handle:
                    key, rest = line.split(":", 1)
                    values[key] = int(rest.split()[0]) * 1024
            total, available = values["MemTotal"] / 1e9, values["MemAvailable"] / 1e9
    except Exception:
        pass
    return {"total": total, "available": available}


def cpu_name() -> str:
    return os.environ.get("PROCESSOR_IDENTIFIER") or platform.processor() or platform.machine() or "unknown"


def detect_hardware() -> Dict[str, object]:
    memory = ram_gb()
    return {"os": f"{platform.system()} {platform.release()}", "python": platform.python_version(), "cpu": cpu_name(),
            "logical_processors": os.cpu_count(), "ram_total_gb": None if memory["total"] is None else round(memory["total"], 1),
            "ram_available_gb": None if memory["available"] is None else round(memory["available"], 1)}


def recommended_model(total_ram_gb: Optional[float] = None) -> str:
    """The model size suited to the installed memory; the small model when memory cannot be read."""
    if total_ram_gb is None:
        total_ram_gb = ram_gb()["total"]
    return LARGE_MODEL if total_ram_gb is not None and total_ram_gb >= LARGE_MODEL_MIN_RAM_GB else SMALL_MODEL


def default_model() -> str:
    """The configured model (LOCAL_MODEL) or, when none is configured, the one recommended for this computer."""
    return os.getenv("LOCAL_MODEL") or recommended_model()
