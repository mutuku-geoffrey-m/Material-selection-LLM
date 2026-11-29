"""Shared Ollama request settings.

Every request to the same model must use the same context length and thread count, otherwise Ollama reloads the model
between requests. The values are defined once here and read by the interpreter, the commentary writer and the launcher.
"""
import os


def num_thread() -> int:
    """CPU threads for inference: EMS_NUM_THREAD, else about half of the logical processors (the physical cores)."""
    configured = os.getenv("EMS_NUM_THREAD")
    if configured and configured.isdigit():
        return max(1, int(configured))
    return max(2, (os.cpu_count() or 4) // 2)


def num_ctx() -> int:
    configured = os.getenv("EMS_NUM_CTX")
    return int(configured) if configured and configured.isdigit() else 2048


def base_options(**extra) -> dict:
    return {"num_ctx": num_ctx(), "num_thread": num_thread(), **extra}
