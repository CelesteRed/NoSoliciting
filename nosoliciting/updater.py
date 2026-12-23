"""Self-update from the latest GitHub release.

A release carries NoSoliciting.exe and NoSoliciting.exe.sha256. The running exe
is renamed (Windows allows renaming a running executable), the verified new exe
takes its place, and the new exe is started.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import GITHUB_REPO, __version__
from .common import CREATE_NEW_PROCESS_GROUP, DETACHED_PROCESS, IS_WINDOWS, child_env, file_log

ASSET = "NoSoliciting.exe"
TIMEOUT = 15


def api_url() -> str:
    return os.environ.get("NOSOLICITING_UPDATE_URL") or f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.match(r"^\s*v?(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else None  # type: ignore[return-value]


def is_newer(remote: str, local: str = __version__) -> bool:
    r, l = parse_version(remote), parse_version(local)
    return bool(r and l and r > l)


@dataclass
class Release:
    version: str
    exe_url: str
    sha_url: str | None
    size: int
    page_url: str


def _get(url: str, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": f"NoSoliciting/{__version__}"})
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def parse_release(data: dict) -> Release | None:
    if data.get("draft") or data.get("prerelease"):
        return None
    tag = data.get("tag_name") or ""
    if not parse_version(tag):
        return None
    assets = {a.get("name"): a for a in data.get("assets", [])}
    exe = assets.get(ASSET)
    if not exe:
        return None  # release still uploading, or not a Windows build
    sha = assets.get(ASSET + ".sha256")
    return Release(tag.lstrip("v"), exe["browser_download_url"], sha and sha["browser_download_url"],
                   int(exe.get("size") or 0), data.get("html_url", ""))


def fetch_latest() -> Release | None:
    with _get(api_url()) as r:
        return parse_release(json.load(r))


def current_exe() -> Path | None:
    return Path(sys.executable) if getattr(sys, "frozen", False) else None


def can_self_update() -> bool:
    exe = current_exe()
    return bool(exe and os.access(exe.parent, os.W_OK))


def download(rel: Release, dest: Path, progress: Callable[[int, int], None] | None = None) -> Path:
    expected = None
    if rel.sha_url:
        with _get(rel.sha_url, accept="application/octet-stream") as r:
            expected = r.read().decode("utf-8", "replace").split()[0].lower()
    h = hashlib.sha256()
    done = 0
    tmp = dest.with_name(dest.name + ".part")
    with _get(rel.exe_url, accept="application/octet-stream") as r, tmp.open("wb") as f:
        total = int(r.headers.get("Content-Length") or rel.size or 0)
        while chunk := r.read(256 * 1024):
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    if rel.size and done != rel.size:
        tmp.unlink(missing_ok=True)
        raise IOError(f"download incomplete ({done} of {rel.size} bytes)")
    if expected and h.hexdigest() != expected:
        tmp.unlink(missing_ok=True)
        raise IOError("downloaded file failed its checksum")
    os.replace(tmp, dest)
    return dest


def install_and_restart(new_exe: Path, old_version: str = __version__) -> None:
    """Swap the running exe for new_exe and start it. Caller must exit right after."""
    exe = current_exe()
    if not exe:
        raise RuntimeError("not running as a packaged exe")
    old = exe.with_name(f"{exe.stem}.old.exe")
    if old.exists():
        try:
            old.unlink()
        except OSError:
            old = exe.with_name(f"{exe.stem}.old-{int(time.time())}.exe")
    os.replace(exe, old)
    try:
        os.replace(new_exe, exe)
    except BaseException:
        os.replace(old, exe)
        raise
    file_log(f"updated {old_version} -> new exe installed at {exe}")
    flags = DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0
    subprocess.Popen([str(exe), "--updated-from", old_version], cwd=str(exe.parent), close_fds=True,
                     env=child_env(restart_self=True), creationflags=flags)


def cleanup_old(wait: float = 20) -> None:
    """Delete exes left behind by a previous update (retry while the old process exits)."""
    exe = current_exe()
    if not exe:
        return
    deadline = time.monotonic() + wait
    while True:
        leftovers = list(exe.parent.glob(f"{exe.stem}.old*.exe")) + list(exe.parent.glob(f"{exe.stem}.download*"))
        remaining = []
        for p in leftovers:
            try:
                p.unlink()
            except OSError:
                remaining.append(p)
        if not remaining or time.monotonic() > deadline:
            return
        time.sleep(1)
