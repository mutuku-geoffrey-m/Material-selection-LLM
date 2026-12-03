"""Entry point of EMS-OS.exe.

The executable only starts launcher/launcher.py from the project folder, so that updates to the launcher arrive with every
update of the repository and the executable itself rarely needs rebuilding. The imports below make PyInstaller bundle the
standard-library modules that launcher.py and updater.py use.
"""
import base64, ctypes, datetime, errno, fnmatch, glob, hashlib, http.client, io, json, platform, re, runpy, shutil, socket  # noqa: F401,E401
import ssl, stat, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, uuid, webbrowser, zipfile  # noqa: F401,E401
from pathlib import Path

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
TARGET = ROOT / "launcher" / "launcher.py"

if not TARGET.exists():
    print(f"launcher\\launcher.py was not found in {ROOT}. Keep EMS-OS.exe in the project folder.")
    input("Press Enter to close ...")
    sys.exit(1)

sys.path.insert(0, str(TARGET.parent))
runpy.run_path(str(TARGET), run_name="__main__")
