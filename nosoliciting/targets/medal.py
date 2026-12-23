"""Medal (Electron + Velopack). The UI lives in current/resources/app.asar.

Patches: the shared ad gate (useShouldShowAdUnit) is false, the ad card renders
nothing, the ad <webview> never renders, and the library grid gets no ad or
sponsored tiles. Premium is not unlocked; the year-recap card is kept.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..common import (AlreadyPatched, Asar, BackupStore, Log, Unsupported, asar_integrity_fuse,
                      local_appdata_dirs, swap_asar_hash, write_asar_and_exe)
from .base import Inspection, Target

MARKER = b"\n/*medal-noads*/\n"
ID = rb"[\w$]+"
MARKED_FILE = "renderer.min.js"

PATCHES = [
    ("ad-gate",
     rb"(\"ads-enabled\",!0\)," + ID + rb"=)[^;,]*?\.SKIP_ADS\]===!1&&" + ID,
     rb"\1!1"),
    ("ad-card",
     rb"(function " + ID + rb"\(\{adContent:" + ID + rb",fallbackContent:" + ID + rb",[^}]*\}\)\{)",
     rb"\1return null;"),
    ("ad-webview",
     ID + rb"\?null:(\(0," + ID + rb"\.jsxs\)\(" + ID + rb"\.Fragment,\{children:\[\(0," + ID
     + rb"\.jsx\)\(\"webview\",\{ref:" + ID + rb",src:" + ID
     + rb",preload:`file://\$\{MedalEnv\.appPath\}/ad-webview-preload\.js`)",
     rb"!0?null:\1"),
    ("library-ads",
     rb"(function " + ID + rb"\(\{shouldShowAds:(" + ID + rb"),sponsorCard:(" + ID + rb")=null,[^}]*\}\)\{)",
     rb"\1\2=!1;\3=null;"),
]
TRIGGERS = (b"ads-enabled", b"adContent:", b"ad-webview-preload", b"shouldShowAds:")


def patch_js(js: bytes) -> tuple[bytes, dict[str, int]]:
    counts = {}
    for name, pat, rep in PATCHES:
        js, n = re.subn(pat, rep, js)
        if n:
            counts[name] = n
    return js, counts


def _version(asar: Asar) -> str:
    try:
        return json.loads(asar.read("package.json"))["version"]
    except Exception:
        return "unknown"


def _is_patched(asar: Asar) -> bool:
    try:
        return asar.read(MARKED_FILE).endswith(MARKER)
    except KeyError:
        return False


def patch_files(raw_asar: bytes, exe_data: bytes | None) -> tuple[bytes, bytes | None, dict, list[str]]:
    asar = Asar(raw_asar)
    if _is_patched(asar):
        raise AlreadyPatched()
    old_hash = asar.header_hash()
    totals = {name: 0 for name, _, _ in PATCHES}
    report = []
    for path, node in list(asar.files()):
        if not path.endswith(".js") or node.get("unpacked") or path.startswith("node_modules/"):
            continue
        js = asar.read(path)
        if not any(t in js for t in TRIGGERS):
            continue
        new_js, counts = patch_js(js)
        if counts:
            if path == MARKED_FILE:
                new_js += MARKER
            asar.write(path, new_js)
            for k, v in counts.items():
                totals[k] += v
            report.append(f"{path}: {', '.join(counts)}")
    missing = [k for k, v in totals.items() if not v]
    if missing:
        raise Unsupported(f"ad code not recognised (missing: {', '.join(missing)})")
    if not _is_patched(asar):
        asar.write(MARKED_FILE, asar.read(MARKED_FILE) + MARKER)

    new_raw, new_hash = asar.serialize()
    check = Asar(new_raw)
    files = check.verify()
    if check.header_hash() != new_hash or not _is_patched(check):
        raise Unsupported("verification failed after patching")
    report.append(f"{files} files verified")

    new_exe = None
    if exe_data is not None and asar_integrity_fuse(exe_data):
        new_exe = swap_asar_hash(exe_data, old_hash, new_hash)
        report.append("updated the app.asar hash inside Medal.exe")
    meta = {"original_header_hash": old_hash, "patched_header_hash": new_hash, "exe_hash_swapped": new_exe is not None}
    return new_raw, new_exe, meta, report


class Medal(Target):
    key = "medal"
    name = "Medal"
    process_names = ("Medal.exe", "MedalEncoder.exe", "MedalToast.exe")

    def find(self) -> Path | None:
        for base in local_appdata_dirs():
            root = base / "Medal"
            if (root / "current" / "resources" / "app.asar").is_file():
                return root
        return None

    def launch_path(self, root: Path) -> Path:
        return root / "current" / "Medal.exe"

    def watch_paths(self, root: Path) -> list[Path]:
        return [root / "current" / "resources" / "app.asar", root / "current" / "Medal.exe"]

    def inspect(self, root: Path) -> Inspection:
        asar = Asar((root / "current" / "resources" / "app.asar").read_bytes())
        return Inspection(_version(asar), _is_patched(asar))

    def patch(self, root: Path, log: Log) -> list[str]:
        cur = root / "current"
        asar_path, exe = cur / "resources" / "app.asar", cur / "Medal.exe"
        raw = asar_path.read_bytes()
        new_asar, new_exe, meta, report = patch_files(raw, exe.read_bytes())
        store = BackupStore(self.key)
        backup = store.save(raw, version=_version(Asar(raw)), original_id=meta["original_header_hash"],
                            patched_id=meta["patched_header_hash"], suffix=".asar", extra=meta)
        # write inside current\resources only: Medal compares current\'s own timestamp at startup
        write_asar_and_exe(asar_path, new_asar, exe if new_exe else None, new_exe)
        store.prune(backup)
        return report

    def restore(self, root: Path, log: Log) -> None:
        cur = root / "current"
        asar_path, exe = cur / "resources" / "app.asar", cur / "Medal.exe"
        current = Asar(asar_path.read_bytes()).header_hash()
        backup = BackupStore(self.key).find(current)
        new_exe = None
        if backup.meta.get("exe_hash_swapped"):
            new_exe = swap_asar_hash(exe.read_bytes(), current, backup.meta["original_header_hash"])
        write_asar_and_exe(asar_path, backup.path.read_bytes(), exe if new_exe else None, new_exe)
