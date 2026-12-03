"""Automatic update of EMS-OS from its GitHub repository.

Before every start the launcher asks GitHub for the newest commit of the project's default branch and installs it:

* in a git clone with no local changes it fast-forwards the checkout (git is found on the PATH or inside GitHub Desktop);
* in a git clone with local changes, or without a usable git, it changes nothing and says so, so that work is never overwritten;
* in a folder that is not a git clone (for example an unpacked download) it downloads the exact commit as a zip file and copies the
  files over the installation, leaving user data in place and removing only files that an earlier update installed.

Set EMS_AUTO_UPDATE=0 to switch updates off, EMS_REPO=owner/name to use another repository, and EMS_GITHUB_TOKEN for a private
repository (keep the token out of the repository). Every failure, including a missing network, is reported and the installed
version is started.
"""
import glob
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

DEFAULT_REPO = "mutuku-geoffrey-m/Material-selection-LLM"
API = "https://api.github.com"
PRESERVE_NAMES = {".env", ".venv", "venv", "chroma_db_store", ".git", "EMS-OS.exe", "benchmark_summary.json",
                  "language_model_comparison.csv", "__pycache__"}
PRESERVE_SUFFIXES = (".log", ".pyc")
LAUNCHER_FILES = ("launcher/launcher.py", "launcher/updater.py", "launcher/bootstrap.py")


@dataclass
class UpdateResult:
    status: str  # up-to-date | updated | skipped | offline | failed
    message: str
    changed_launcher: bool = False
    sha: Optional[str] = None


def repo_slug() -> str:
    return os.getenv("EMS_REPO", DEFAULT_REPO)


def state_dir(root: Path) -> Path:
    """Per-installation folder outside the repository for the launcher's state and log."""
    tag = hashlib.sha256(str(Path(root).resolve()).lower().encode()).hexdigest()[:8]
    base = Path(os.getenv("LOCALAPPDATA") or Path.home() / ".ems-os")
    folder = base / "EMS-OS" / tag if os.getenv("LOCALAPPDATA") else base / tag
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _headers() -> Dict[str, str]:
    headers = {"User-Agent": "EMS-OS-updater", "Accept": "application/vnd.github+json"}
    token = os.getenv("EMS_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _http_json(url: str, timeout: float = 8.0) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers=_headers()), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _download(url: str, destination: Path, timeout: float = 60.0) -> None:
    with urllib.request.urlopen(urllib.request.Request(url, headers=_headers()), timeout=timeout) as response, open(destination, "wb") as out:
        shutil.copyfileobj(response, out)


def find_git() -> Optional[str]:
    """git on the PATH, else the copy bundled with GitHub Desktop."""
    found = shutil.which("git")
    if found:
        return found
    local = os.getenv("LOCALAPPDATA")
    if local:
        for pattern in ("GitHubDesktop/app-*/resources/app/git/cmd/git.exe", "GitHubDesktop/app-*/resources/app/git/mingw64/bin/git.exe"):
            matches = sorted(glob.glob(os.path.join(local, pattern)))
            if matches:
                return matches[-1]
    return None


def _run_git(git: str, root: Path, *args: str, timeout: float = 60.0) -> Tuple[int, str]:
    completed = subprocess.run([git, "-C", str(root), *args], capture_output=True, text=True, timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return completed.returncode, (completed.stdout or "").strip()


def remote_head(slug: str, http_json: Callable[[str], dict]) -> Tuple[str, str, str]:
    """(sha, first line of the commit message, branch) of the newest commit on the default branch."""
    branch = http_json(f"{API}/repos/{slug}")["default_branch"]
    commit = http_json(f"{API}/repos/{slug}/commits/{branch}")
    return commit["sha"], commit["commit"]["message"].splitlines()[0][:80], branch


def _file_digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _launcher_digest(root: Path) -> str:
    return "|".join(_file_digest(Path(root) / name) for name in LAUNCHER_FILES)


def _preserved(rel: Path) -> bool:
    return bool(set(rel.parts) & PRESERVE_NAMES) or rel.name.endswith(PRESERVE_SUFFIXES)


def apply_zip(zip_path: Path, root: Path, old_manifest: List[str]) -> List[str]:
    """Copy the files of a GitHub archive over the installation. Returns the list of installed relative paths."""
    root = Path(root).resolve()
    installed: List[str] = []
    with zipfile.ZipFile(zip_path) as archive:
        for member in archive.infolist():
            parts = Path(member.filename).parts[1:]  # drop the "<repo>-<sha>" top folder
            if member.is_dir() or not parts:
                continue
            rel = Path(*parts)
            if ".." in rel.parts or rel.is_absolute() or ":" in parts[0]:
                raise ValueError(f"unsafe path in update archive: {member.filename}")
            if _preserved(rel):
                continue
            target = (root / rel).resolve()
            if root not in target.parents:
                raise ValueError(f"unsafe path in update archive: {member.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
            installed.append(rel.as_posix())
    for stale in sorted(set(old_manifest) - set(installed)):  # only files that an earlier update installed
        path = root / stale
        if path.exists() and not _preserved(Path(stale)):
            path.unlink()
    return sorted(installed)


def current_version(root: Path) -> str:
    """Short commit identifier of the installed version, or an empty string when it cannot be determined."""
    try:
        state = json.loads((state_dir(root) / "update_state.json").read_text(encoding="utf-8"))
        if state.get("installed_sha"):
            return state["installed_sha"][:7]
    except Exception:
        pass
    git = find_git()
    if git and (Path(root) / ".git").exists():
        try:
            code, out = _run_git(git, Path(root), "rev-parse", "--short", "HEAD", timeout=10)
            return out if code == 0 else ""
        except Exception:
            return ""
    return ""


def check_and_update(root: Path, http_json: Optional[Callable[[str], dict]] = None, download: Optional[Callable[[str, Path], None]] = None,
                     git: Optional[str] = None) -> UpdateResult:
    """Install the newest commit of the repository. Never raises: every problem is returned as a result."""
    root = Path(root).resolve()
    if os.getenv("EMS_AUTO_UPDATE", "1") == "0":
        return UpdateResult("skipped", "Automatic updates are switched off (EMS_AUTO_UPDATE=0).")
    http_json = http_json or _http_json
    download = download or _download
    slug = repo_slug()
    try:
        sha, headline, _ = remote_head(slug, http_json)
    except urllib.error.HTTPError as exc:
        return UpdateResult("failed", f"Could not read {slug} from GitHub (HTTP {exc.code}); starting the installed version.")
    except Exception:
        return UpdateResult("offline", "Could not reach GitHub to check for updates; starting the installed version.")

    before = _launcher_digest(root)
    try:
        if (root / ".git").exists():
            git = git or find_git()
            if not git:
                return UpdateResult("skipped", "This folder is a git clone but git was not found; update it with GitHub Desktop or git pull.", sha=sha)
            _, origin = _run_git(git, root, "remote", "get-url", "origin")
            if slug.lower() not in origin.lower():
                return UpdateResult("skipped", f"The clone's origin is not {slug}; no update was applied.", sha=sha)
            _, local = _run_git(git, root, "rev-parse", "HEAD")
            if local == sha:
                return UpdateResult("up-to-date", f"EMS-OS is up to date ({sha[:7]}).", sha=sha)
            _, dirty = _run_git(git, root, "status", "--porcelain", "--untracked-files=no")
            if dirty:
                return UpdateResult("skipped", "A newer version exists, but this checkout has local changes, so nothing was changed.", sha=sha)
            if _run_git(git, root, "fetch", "--quiet", "origin")[0] != 0:
                return UpdateResult("failed", "git fetch failed; starting the installed version.", sha=sha)
            if _run_git(git, root, "merge", "--ff-only", sha)[0] != 0:
                return UpdateResult("skipped", "The local history differs from GitHub (not a fast-forward), so nothing was changed.", sha=sha)
        else:
            state_file = state_dir(root) / "update_state.json"
            state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
            if state.get("installed_sha") == sha:
                return UpdateResult("up-to-date", f"EMS-OS is up to date ({sha[:7]}).", sha=sha)
            with tempfile.TemporaryDirectory() as scratch:
                archive = Path(scratch) / "update.zip"
                download(f"https://codeload.github.com/{slug}/zip/{sha}", archive)
                manifest = apply_zip(archive, root, state.get("manifest", []))
            state_file.write_text(json.dumps({"installed_sha": sha, "manifest": manifest}), encoding="utf-8")
    except Exception as exc:
        return UpdateResult("failed", f"The update could not be applied ({type(exc).__name__}: {str(exc)[:80]}); starting the installed version.", sha=sha)
    return UpdateResult("updated", f"Updated EMS-OS to {sha[:7]}: {headline}", changed_launcher=_launcher_digest(root) != before, sha=sha)
