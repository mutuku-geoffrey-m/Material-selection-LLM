"""Check that this computer is ready to run EMS-OS and report any problem with the language model set-up.

Usage:
    python scripts/system_check.py            # environment, Ollama, model memory and a deterministic query
    python scripts/system_check.py --llm      # also time one language-model interpretation
"""
import argparse
import importlib
import os
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, ".env"))
except Exception:
    pass

SAMPLE_BRIEF = "Lightweight stiffness-critical cantilever arm for a quadcopter drone"


def ram_gb():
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
            return status.ullTotalPhys / 1e9, status.ullAvailPhys / 1e9
        values = {}
        for line in open("/proc/meminfo", encoding="utf-8"):
            key, rest = line.split(":", 1)
            values[key] = int(rest.split()[0]) * 1024
        return values["MemTotal"] / 1e9, values["MemAvailable"] / 1e9
    except Exception:
        return None, None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llm", action="store_true", help="time one language-model interpretation")
    args = parser.parse_args(argv)
    lines = []

    def report(level, text):
        lines.append(level)
        print(f"{level:<5} {text}")

    report("INFO", f"Python {sys.version.split()[0]}")
    for module in ("streamlit", "chromadb", "plotly", "pandas", "numpy", "dotenv"):
        try:
            importlib.import_module(module)
            report("PASS", f"package {module}")
        except Exception:
            report("FAIL", f"package {module} is missing (pip install -r requirements.txt)")

    total, available = ram_gb()
    if total:
        report("INFO", f"Memory: {total:.1f} GB total, {available:.1f} GB available")

    from src.llm_intent import extract_hints, model_status
    from src.ollama_settings import num_ctx, num_thread
    from src.hardware import detect_hardware, default_model, recommended_model, REFERENCE_RAM_GB
    model = default_model()
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    hw = detect_hardware()
    report("INFO", f"Hardware: {hw['os']}; {hw['cpu']}; {hw['logical_processors']} logical processors; {hw['ram_total_gb']} GB memory "
                   f"(reference computer: {REFERENCE_RAM_GB} GB)")
    report("INFO", f"Model recommended for this memory: {recommended_model()}")
    report("INFO", f"Configured model {model}; inference uses {num_thread()} threads and a {num_ctx()}-token context")
    status = model_status(base_url, model)
    if not status["daemon"]:
        report("FAIL", f"Ollama is not reachable at {base_url} (start it, or run Start_EMS-OS.bat)")
    elif not status["installed"]:
        report("FAIL", f"model {model} is not installed (run: ollama pull {model}); installed: {status['installed_models']}")
    else:
        report("PASS", f"Ollama is running and {model} is installed ({status['model_size_gb']} GB on disk)")
        report("PASS" if status["loaded"] else "INFO", "model is loaded in memory" if status["loaded"]
               else "model is not loaded yet (it loads on the first request)")
        need = status["estimated_ram_gb"]
        if need and available:
            level = "PASS" if available > need * 1.3 else "WARN"
            report(level, f"estimated {need} GB needed against {available:.1f} GB available"
                   + ("" if level == "PASS" else "; close other programs or choose a smaller model"))

    from src.materials_db import MATERIALS_DATABASE
    report("PASS", f"catalogue loaded: {len(MATERIALS_DATABASE):,} grades")

    from src.llm_intent import understand
    from src.llm_orchestrator import LLMOrchestrator
    started = time.time()
    spec = understand(SAMPLE_BRIEF, use_llm=False)
    result = LLMOrchestrator(mode=LLMOrchestrator.MODE_AUTONOMOUS_EXPERT).generate_recommendation(SAMPLE_BRIEF, spec, "", [], 500.0)
    elapsed = time.time() - started
    if result["ranked_materials"]:
        report("PASS", f"deterministic query completed in {elapsed:.2f} s; first choice: {result['ranked_materials'][0]['name']}")
    else:
        report("FAIL", "deterministic query returned no candidates")

    if args.llm and status["daemon"] and status["installed"]:
        outcome = extract_hints(SAMPLE_BRIEF, base_url=base_url, model=model)
        if outcome["hints"] is not None:
            report("PASS", f"language-model interpretation answered in {outcome['latency_s']:.1f} s "
                           f"(governing index: {outcome['hints'].get('governing_index', 'not given')})")
        else:
            report("FAIL", f"language-model interpretation failed: {outcome['error']}")

    print(f"\n{lines.count('PASS')} passed, {lines.count('WARN')} warnings, {lines.count('FAIL')} failures")
    return 1 if "FAIL" in lines else 0


if __name__ == "__main__":
    sys.exit(main())
