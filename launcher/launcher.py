"""
EMS-OS one-click launcher (Windows).

First run : installs whatever is missing (Python, Ollama, project dependencies, the language model),
            creates a desktop shortcut, then opens the Streamlit workbench.
Later runs: first installs any update from the GitHub repository, then checks that everything is still in place, starts Ollama / Streamlit if they are
            not already running, and opens the browser.

Build the .exe once with build_exe.bat (PyInstaller). Placed in the project root, the exe and the
desktop shortcut both run this same code.
"""
import hashlib, json, os, shutil, socket, subprocess, sys, threading, time, urllib.request, webbrowser
from pathlib import Path

APP_PORT = int(os.getenv("STREAMLIT_SERVER_PORT", "8501"))
OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
MODEL = os.getenv("LOCAL_MODEL", "")  # resolved in main(): LOCAL_MODEL, else the model recommended for this computer
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import updater  # noqa: E402  (launcher/updater.py)

STATE_DIR = updater.state_dir(ROOT)  # state and log live outside the repository, so updates never touch them
STATE = STATE_DIR / "setup_state.json"
LOG = STATE_DIR / "launcher.log"
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"


def say(msg):
    line = f"[EMS-OS] {msg}"
    print(line, flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=ROOT, **kw)


def http_ok(url, timeout=2):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def port_open(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def load_state():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(d):
    STATE.write_text(json.dumps(d, indent=2), encoding="utf-8")


def download(url, dest):
    say(f"Downloading {url}")
    urllib.request.urlretrieve(url, dest)


# ---------------------------------------------------------------- Python
def find_python():
    for cmd in (["py", "-3.12"], ["py", "-3.11"], ["py", "-3.10"], ["python"]):
        try:
            out = subprocess.run(cmd + ["-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
                                 capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
            if out.returncode == 0 and out.stdout.strip() in ("3.10", "3.11", "3.12"):
                return cmd
        except Exception:
            pass
    local = Path(os.getenv("LOCALAPPDATA", "")) / "Programs" / "Python"
    for v in ("Python312", "Python311", "Python310"):
        exe = local / v / "python.exe"
        if exe.exists():
            return [str(exe)]
    return None


def ensure_python():
    py = find_python()
    if py:
        return py
    say("Python 3.10-3.12 not found. Installing Python 3.12 ...")
    if shutil.which("winget"):
        run(["winget", "install", "-e", "--id", "Python.Python.3.12", "--silent",
             "--accept-package-agreements", "--accept-source-agreements"])
    py = find_python()
    if not py:
        installer = ROOT / "python-installer.exe"
        download("https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe", installer)
        run([str(installer), "/quiet", "InstallAllUsers=0", "PrependPath=1", "Include_launcher=1"])
        installer.unlink(missing_ok=True)
        py = find_python()
    if not py:
        sys.exit("Could not install Python automatically. Install Python 3.12 from python.org and run again.")
    return py


# ---------------------------------------------------------------- venv + packages
REQUIRED_MODULES = "streamlit, chromadb, plotly, pandas, numpy, dotenv"


def venv_python_works():
    """The interpreter of the virtual environment starts (a copied or half-deleted .venv does not)."""
    if not VENV_PY.exists():
        return False
    try:
        return subprocess.run([str(VENV_PY), "-c", "import sys"], capture_output=True, timeout=60,
                              creationflags=NO_WINDOW).returncode == 0
    except Exception:
        return False


def dependencies_present():
    """Every package the application imports is installed in the virtual environment."""
    if not venv_python_works():
        return False
    try:
        return subprocess.run([str(VENV_PY), "-c", f"import {REQUIRED_MODULES}"], capture_output=True, timeout=120,
                              creationflags=NO_WINDOW).returncode == 0
    except Exception:
        return False


def pip_works():
    try:
        return subprocess.run([str(VENV_PY), "-m", "pip", "--version"], capture_output=True, timeout=60,
                              creationflags=NO_WINDOW).returncode == 0
    except Exception:
        return False


def ensure_pip():
    """pip is present in the virtual environment; ensurepip restores it when a venv was created without it."""
    if pip_works():
        return True
    say("pip is missing from the virtual environment - restoring it ...")
    run([str(VENV_PY), "-m", "ensurepip", "--upgrade"])
    return pip_works()


def install_dependencies():
    if not ensure_pip():
        raise RuntimeError("pip cannot be restored in the .venv folder. Delete the .venv folder and start EMS-OS again.")
    say("Installing project dependencies (first run takes a few minutes) ...")
    run([str(VENV_PY), "-m", "pip", "install", "--upgrade", "pip"])
    run([str(VENV_PY), "-m", "pip", "install", "-r", "requirements.txt"], check=True)
    if not dependencies_present():
        raise RuntimeError("The packages were installed but cannot be imported. Delete the .venv folder and start EMS-OS again.")
    save_state({"requirements_sha": hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()})


def ensure_venv(get_python):
    """Create the virtual environment if it is missing or unusable and install the packages if any is missing."""
    if VENV_PY.exists() and not (venv_python_works() and ensure_pip()):
        say("The virtual environment is unusable - recreating it ...")
        shutil.rmtree(ROOT / ".venv", ignore_errors=True)
    if not VENV_PY.exists():
        say("Creating virtual environment (.venv) ...")
        run(get_python() + ["-m", "venv", ".venv"], check=True)
    digest = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    if load_state().get("requirements_sha") != digest or not dependencies_present():
        install_dependencies()


# ---------------------------------------------------------------- Ollama
def find_ollama():
    exe = shutil.which("ollama")
    if exe:
        return exe
    for base in (os.getenv("LOCALAPPDATA", ""), os.getenv("ProgramFiles", "")):
        cand = Path(base) / "Programs" / "Ollama" / "ollama.exe" if base else None
        if cand and cand.exists():
            return str(cand)
        cand = Path(base) / "Ollama" / "ollama.exe" if base else None
        if cand and cand.exists():
            return str(cand)
    return None


def ensure_ollama():
    exe = find_ollama()
    if not exe:
        say("Ollama not found. Installing ...")
        if shutil.which("winget"):
            run(["winget", "install", "-e", "--id", "Ollama.Ollama", "--silent",
                 "--accept-package-agreements", "--accept-source-agreements"])
        exe = find_ollama()
        if not exe:
            installer = ROOT / "OllamaSetup.exe"
            download("https://ollama.com/download/OllamaSetup.exe", installer)
            run([str(installer), "/VERYSILENT", "/NORESTART"])
            installer.unlink(missing_ok=True)
            exe = find_ollama()
    if not exe:
        say("WARNING: Ollama could not be installed. The system will still run in deterministic mode.")
        return None
    say(f"Ollama found: {exe}")
    if http_ok(OLLAMA_URL + "/api/tags"):
        say("Ollama service is already running.")
    else:
        say("Starting Ollama service ...")
        subprocess.Popen([exe, "serve"], creationflags=NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(40):
            if http_ok(OLLAMA_URL + "/api/tags"):
                break
            time.sleep(1)
        if http_ok(OLLAMA_URL + "/api/tags"):
            say("Ollama service started and responding.")
        else:
            say("WARNING: Ollama did not respond within 40 s. LLM commentary will be skipped until it is running "
                "(rankings and costs are unaffected). Try opening the Ollama app from the Start menu.")
    return exe


def ensure_model(exe):
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=5) as r:
            names = [m.get("name", "") for m in json.loads(r.read().decode()).get("models", [])]
    except Exception:
        say("WARNING: could not query Ollama for installed models.")
        return
    wanted = MODEL if ":" in MODEL else MODEL + ":latest"
    if wanted in names:
        say(f"Model {MODEL} is installed.")
    else:
        say(f"Downloading model {MODEL} (about 2 GB, first run only) ...")
        run([exe, "pull", MODEL])


def ollama_options(**extra):
    """Same context length and thread count as the application, so Ollama does not reload the model between requests."""
    sys.path.insert(0, str(ROOT))
    try:
        from src.ollama_settings import base_options
        return base_options(**extra)
    except Exception:
        return {"num_ctx": 2048, "num_thread": max(2, (os.cpu_count() or 4) // 2), **extra}


def total_ram_gb():
    try:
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
    except Exception:
        return None, None


def report_loaded_model():
    """Ask Ollama which model is resident in memory and compare its size with the available RAM."""
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/ps", timeout=5) as r:
            loaded = json.loads(r.read().decode()).get("models", [])
        names = ", ".join(f"{m.get('name')} ({m.get('size', 0) / 1e9:.1f} GB)" for m in loaded) or "none"
        say(f"Resident in memory (Ollama): {names}")
        total, available = total_ram_gb()
        if total:
            say(f"System memory: {total:.1f} GB total, {available:.1f} GB available.")
            if available < 1.0:
                say("WARNING: little free memory. Close other programs, or use a smaller model (LOCAL_MODEL in .env).")
    except Exception as exc:
        say(f"Could not read the loaded-model list: {type(exc).__name__}")


def warm_model():
    """Load the model into memory so the first query does not pay the cold-start cost."""
    def _go():
        try:
            body = json.dumps({"model": MODEL, "prompt": "ok", "stream": False, "keep_alive": "30m",
                               "options": ollama_options(num_predict=1)}).encode()
            req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=body,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=300).read()
            say(f"Model {MODEL} is loaded in memory and ready.")
            report_loaded_model()
        except Exception as exc:
            say(f"WARNING: model warm-up failed ({type(exc).__name__}); the first LLM request may be slow.")
    say(f"Loading {MODEL} into memory in the background ...")
    threading.Thread(target=_go, daemon=True).start()


# ---------------------------------------------------------------- shortcut
def ensure_shortcut():
    state = load_state()
    target = sys.executable if FROZEN else str(ROOT / "Start_EMS-OS.bat")
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(\"$d\\EMS-OS.lnk\");"
        f"$s.TargetPath='{target}';$s.WorkingDirectory='{ROOT}';"
        "$s.Description='EMS-OS Material Selection Workbench';$s.Save();Write-Output \"$d\\EMS-OS.lnk\""
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True,
                         creationflags=NO_WINDOW)
    if out.returncode == 0:
        state["shortcut"] = out.stdout.strip()
        save_state(state)
        say("Desktop shortcut created: EMS-OS")


def shortcut_exists():
    p = load_state().get("shortcut")
    return bool(p) and Path(p).exists()


# ---------------------------------------------------------------- main
def read_env_file():
    """Read .env into the process environment (values already set in the environment win)."""
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.split("#")[0].strip())


def check_for_updates():
    """First step of every start: install the newest version from the repository, then restart if the launcher itself changed."""
    if os.getenv("EMS_UPDATED") == "1":
        return
    say("Checking GitHub for updates ...")
    result = updater.check_and_update(ROOT)
    say(result.message)
    if result.status == "updated" and result.changed_launcher:
        say("The launcher was updated - restarting with the new version.")
        command = [sys.executable] + ([] if FROZEN else [str(Path(__file__).resolve())])
        sys.exit(subprocess.call(command, env=dict(os.environ, EMS_UPDATED="1"), cwd=ROOT))


def load_env_file():
    """Read .env (LOCAL_MODEL, OLLAMA_BASE_URL, ...) so the launcher uses the same settings as the app."""
    global MODEL, OLLAMA_URL, APP_PORT
    read_env_file()
    MODEL = os.getenv("LOCAL_MODEL") or MODEL
    if not MODEL:
        sys.path.insert(0, str(ROOT))
        try:
            from src.hardware import recommended_model, ram_gb
            MODEL = recommended_model()
            memory = ram_gb()["total"]
            say(f"Detected {memory:.1f} GB of memory: using {MODEL} (set LOCAL_MODEL in .env to choose another model)." if memory
                else f"Memory could not be read: using {MODEL}.")
        except Exception:
            MODEL = "llama3.2:1b"
    OLLAMA_URL = os.getenv("OLLAMA_BASE_URL", OLLAMA_URL).rstrip("/")
    APP_PORT = int(os.getenv("STREAMLIT_SERVER_PORT", str(APP_PORT)))


def main():
    os.chdir(ROOT)
    if not (ROOT / "app.py").exists():
        sys.exit(f"app.py not found in {ROOT}. Keep EMS-OS.exe in the project folder.")
    if port_open(APP_PORT):
        say("EMS-OS is already running - opening the browser.")
        webbrowser.open(f"http://localhost:{APP_PORT}")
        return

    read_env_file()
    check_for_updates()

    digest = hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest()
    if load_state().get("requirements_sha") == digest and dependencies_present():
        say("Setup already complete - starting EMS-OS.")
    else:
        if VENV_PY.exists() and load_state().get("requirements_sha") == digest:
            say("The virtual environment is incomplete (packages are missing) - repairing it.")
        else:
            say("First-time setup. This needs an internet connection and may take 10-20 minutes.")
        ensure_venv(ensure_python)

    if not (ROOT / ".env").exists() and (ROOT / ".env.example").exists():
        shutil.copy(ROOT / ".env.example", ROOT / ".env")
    load_env_file()

    exe = ensure_ollama()
    if exe:
        ensure_model(exe)
        warm_model()
    if not shortcut_exists():
        ensure_shortcut()

    say(f"Launching the workbench at http://localhost:{APP_PORT}")
    def launch():
        return subprocess.Popen([str(VENV_PY), "-m", "streamlit", "run", "app.py",
                                 "--server.port", str(APP_PORT), "--server.address", "127.0.0.1", "--server.headless", "true",
                                 "--browser.gatherUsageStats", "false"], cwd=ROOT,
                                env=dict(os.environ, EMS_VERSION=updater.current_version(ROOT)))

    proc = launch()
    repaired = False
    while True:
        for _ in range(90):
            if port_open(APP_PORT) or proc.poll() is not None:
                break
            time.sleep(1)
        if port_open(APP_PORT):
            break
        if proc.poll() is not None and not repaired:
            say(f"The interface stopped with exit code {proc.returncode}. Repairing the packages and trying once more ...")
            repaired = True
            install_dependencies()
            proc = launch()
            continue
        say("EMS-OS could not be started. Read the messages above; the log is in " + str(LOG.parent))
        input("Press Enter to close ...")
        return
    webbrowser.open(f"http://localhost:{APP_PORT}")
    say("Running. Close this window to stop EMS-OS.")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        say(f"ERROR: {exc!r}  (see launcher.log)")
        input("Press Enter to close ...")
