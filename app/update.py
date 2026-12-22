"""Check GitHub for Homelab Monitor releases and apply an available update."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT_DIR / "VERSION"
GITHUB_OWNER = "midnightmindplay"
GITHUB_REPO = "homelab-monitor"
GITHUB_API = "https://api.github.com"
CACHE_SECONDS = 15 * 60
PRESERVE_NAMES = {".git", ".venv", "data", "reports", "__pycache__"}
TAG_RE = re.compile(r"^v?[0-9]+(?:\.[0-9]+)*(?:[A-Za-z0-9._-]*)?$")

_cache_lock = threading.Lock()
_cache: dict[str, object] = {"checked_at": 0.0, "payload": None}
_apply_lock = threading.Lock()


def current_version() -> str:
    try:
        value = VERSION_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        value = ""
    return value or "0.0.0"


def normalize_version(value: str) -> str:
    return (value or "").strip().lstrip("vV")


def version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in normalize_version(value).split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple(parts or (0,))


def is_newer(latest: str, current: str) -> bool:
    return version_tuple(latest) > version_tuple(current)


def _github_token() -> str:
    return (os.environ.get("HOMELAB_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()


def _github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "homelab-monitor-update",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = _github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_json(path: str) -> object:
    request = urllib.request.Request(f"{GITHUB_API}{path}", headers=_github_headers())
    with urllib.request.urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def _github_text(path: str) -> str:
    headers = _github_headers()
    headers["Accept"] = "application/vnd.github.raw"
    request = urllib.request.Request(f"{GITHUB_API}{path}", headers=headers)
    with urllib.request.urlopen(request, timeout=12) as response:
        return response.read().decode("utf-8")


NOTE_SECTIONS = (
    ("new_functionality", "New functionality"),
    ("user_documentation", "Added user documentation"),
    ("gui_changes", "GUI changes"),
    ("security_updates", "Security updates"),
)


def empty_release_notes() -> dict[str, list[str]]:
    return {key: [] for key, _label in NOTE_SECTIONS}


def parse_release_notes(text: str) -> dict[str, list[str]]:
    notes = empty_release_notes()
    current = ""
    labels = {label.lower(): key for key, label in NOTE_SECTIONS}
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        heading = line.lstrip("#").strip().lower()
        if heading in labels:
            current = labels[heading]
            continue
        if line.startswith("#"):
            current = ""
            continue
        if not current or not line:
            continue
        if line.startswith(("- ", "* ")):
            item = line[2:].strip()
        else:
            item = line
        if item and item.lower() != "none." and item.lower() != "none":
            notes[current].append(item)
    return notes


def fetch_release_notes(tag: str) -> dict[str, object]:
    notes = empty_release_notes()
    detail = ""
    if not tag:
        return {"sections": notes, "detail": "No release tag is available."}
    try:
        readme = _github_text(f"/repos/{GITHUB_OWNER}/{GITHUB_REPO}/contents/README.md?ref={tag}")
        notes = parse_release_notes(readme)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        detail = "Release notes could not be loaded from GitHub."
    return {"sections": notes, "detail": detail}


def _latest_from_github() -> dict[str, str]:
    try:
        release = _github_json(f"/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest")
        if isinstance(release, dict) and release.get("tag_name"):
            tag = _safe_tag(str(release["tag_name"]))
            return {
                "latest_version": normalize_version(tag),
                "latest_tag": tag,
                "source": "release",
                "notes": str(release.get("name") or tag),
            }
    except urllib.error.HTTPError as exc:
        if exc.code not in {403, 404}:
            raise
    tags = _github_json(f"/repos/{GITHUB_OWNER}/{GITHUB_REPO}/tags")
    if not isinstance(tags, list) or not tags:
        return {"latest_version": "", "latest_tag": "", "source": "", "notes": ""}
    ranked = []
    for item in tags:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        tag = str(item["name"])
        if not TAG_RE.fullmatch(tag):
            continue
        ranked.append((version_tuple(tag), tag))
    if not ranked:
        return {"latest_version": "", "latest_tag": "", "source": "", "notes": ""}
    ranked.sort()
    tag = ranked[-1][1]
    return {
        "latest_version": normalize_version(tag),
        "latest_tag": tag,
        "source": "tag",
        "notes": tag,
    }


def check_for_update(force: bool = False) -> dict[str, object]:
    now = time.time()
    with _cache_lock:
        cached = _cache.get("payload")
        checked_at = float(_cache.get("checked_at") or 0)
        if not force and cached and now - checked_at < CACHE_SECONDS:
            return dict(cached)

    current = current_version()
    payload: dict[str, object] = {
        "current_version": current,
        "latest_version": current,
        "latest_tag": "",
        "update_available": False,
        "source": "",
        "notes": "",
        "release_notes": empty_release_notes(),
        "notes_detail": "",
        "checked": False,
        "detail": "",
    }
    try:
        latest = _latest_from_github()
        latest_version = latest.get("latest_version") or current
        latest_tag = latest.get("latest_tag") or ""
        update_available = bool(latest_tag) and is_newer(latest_version, current)
        notes_payload = fetch_release_notes(latest_tag) if update_available else {"sections": empty_release_notes(), "detail": ""}
        payload.update(
            {
                "latest_version": latest_version,
                "latest_tag": latest_tag,
                "update_available": update_available,
                "source": latest.get("source") or "",
                "notes": latest.get("notes") or "",
                "release_notes": notes_payload.get("sections") or empty_release_notes(),
                "notes_detail": notes_payload.get("detail") or "",
                "checked": True,
                "detail": "",
            }
        )
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        payload["detail"] = "Could not check GitHub for a newer release."
        payload["checked"] = False
        payload["error"] = str(exc.__class__.__name__)

    with _cache_lock:
        _cache["checked_at"] = now
        _cache["payload"] = dict(payload)
    return payload


def _safe_tag(tag: str) -> str:
    value = (tag or "").strip()
    if not TAG_RE.fullmatch(value):
        raise RuntimeError("The release tag is not a safe GitHub tag name.")
    return value


def _download_tag_archive(tag: str, destination: Path) -> None:
    tag = _safe_tag(tag)
    url = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/tags/{tag}.tar.gz"
    request = urllib.request.Request(url, headers=_github_headers())
    with urllib.request.urlopen(request, timeout=60) as response, destination.open("wb") as handle:
        shutil.copyfileobj(response, handle)


def _extract_archive(archive: Path, destination: Path) -> Path:
    with tarfile.open(archive, "r:gz") as tar:
        try:
            tar.extractall(destination, filter="data")
        except TypeError:
            tar.extractall(destination)
    children = [path for path in destination.iterdir() if path.is_dir()]
    if len(children) != 1:
        raise RuntimeError("The release archive did not contain a single project directory.")
    return children[0]


def _copy_release(source: Path, destination: Path) -> None:
    for item in source.iterdir():
        if item.name in PRESERVE_NAMES:
            continue
        target = destination / item.name
        if item.is_dir():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(item, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(item, target)


def apply_update() -> dict[str, object]:
    status = check_for_update(force=True)
    if not status.get("update_available"):
        raise RuntimeError("No newer release is available.")
    tag = str(status.get("latest_tag") or "")
    if not tag:
        raise RuntimeError("The latest release tag is missing.")
    if not _apply_lock.acquire(blocking=False):
        raise RuntimeError("An update is already running.")
    try:
        with tempfile.TemporaryDirectory(prefix="homelab-monitor-update-") as tmp:
            tmp_dir = Path(tmp)
            archive = tmp_dir / "release.tar.gz"
            _download_tag_archive(tag, archive)
            extracted = _extract_archive(archive, tmp_dir / "src")
            if not (extracted / "app" / "main.py").exists() or not (extracted / "VERSION").exists():
                raise RuntimeError("The release archive is missing required Homelab Monitor files.")
            _copy_release(extracted, ROOT_DIR)
        pip = ROOT_DIR / ".venv" / "bin" / "pip"
        requirements = ROOT_DIR / "requirements.txt"
        if pip.exists() and requirements.exists():
            subprocess.check_call([str(pip), "install", "-r", str(requirements)])
        with _cache_lock:
            _cache["checked_at"] = 0.0
            _cache["payload"] = None
        return {
            "updated": True,
            "current_version": current_version(),
            "latest_tag": tag,
            "restart_required": True,
        }
    finally:
        _apply_lock.release()
