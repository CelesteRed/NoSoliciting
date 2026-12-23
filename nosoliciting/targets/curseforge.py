"""CurseForge (Overwolf ow-electron). The UI lives in resources/app.asar.

Patches the desktop and in-game dashboard bundles: the ad column never mounts,
the electron ads SDK start() is a no-op (no <owadview>), and the startup ad
consent prompt is skipped. Premium features are not unlocked. CurseForge.exe
validates app.asar, so the hash embedded in the exe is updated to match.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ..common import (AlreadyPatched, Asar, BackupStore, Log, Unsupported, asar_integrity_fuse,
                      local_appdata_dirs, swap_asar_hash, write_asar_and_exe)
from .base import Inspection, Target

MARKER = b"\n/*curseforge-noads*/\n"
ID = rb"[\w$]+"
MARKED_FILE = "dist/desktop/desktop.js"


def patch_js(js: bytes) -> tuple[bytes, list[str]]:
    applied = []
    # showAds = !subscribed && adsConsent === "done"  ->  false
    js, n = re.subn(
        rb"(hideSideWhenSubscribed:" + ID + rb"\}=" + ID + rb",[^;]{0,800}?," + ID + rb"=)!" + ID
        + rb"&&\"done\"===" + ID + rb";", rb"\1!1;", js, count=1)
    if n:
        applied.append("ad-column")
    js, n = re.subn(
        rb"(start\((" + ID + rb"),(" + ID + rb")\)\{)(this\.stop\(\),this\.container=\2,"
        rb"[\w$.]+\.log\(\"Starting electron ads sdk\")", rb"\1return;\4", js)
    if n:
        applied.append("ads-sdk")
    js, n = re.subn(
        rb"if\(await " + ID + rb"\(" + ID + rb"\)\)(\{if\(" + ID + rb"\.aborted\)return;" + ID
        + rb"\(\"pending\"\))", rb"if(!1)\1", js)
    if n:
        applied.append("consent-prompt")
    return js, applied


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
    """Pure function: returns (new_asar, new_exe_or_None, backup_meta, report)."""
    asar = Asar(raw_asar)
    if _is_patched(asar):
        raise AlreadyPatched()
    old_hash = asar.header_hash()
    report, applied_all = [], set()
    for path, node in list(asar.files()):
        if not (path.startswith("dist/") and path.endswith(".js")) or node.get("unpacked"):
            continue
        js = asar.read(path)
        if b"Starting electron ads sdk" not in js and b"hideSideWhenSubscribed" not in js:
            continue
        new_js, applied = patch_js(js)
        if not applied:
            continue
        if path == MARKED_FILE:
            new_js += MARKER
        asar.write(path, new_js)
        applied_all.update(applied)
        report.append(f"{path}: {', '.join(applied)}")
    if not {"ad-column", "ads-sdk"} <= applied_all:
        raise Unsupported(f"ad code not recognised (matched: {sorted(applied_all) or 'nothing'})")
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
        report.append("updated the app.asar hash inside CurseForge.exe")
    meta = {"original_header_hash": old_hash, "patched_header_hash": new_hash, "exe_hash_swapped": new_exe is not None}
    return new_raw, new_exe, meta, report


class CurseForge(Target):
    key = "curseforge"
    name = "CurseForge"
    process_names = ("CurseForge.exe", "Curse.Agent.Host.exe")

    def find(self) -> Path | None:
        for base in local_appdata_dirs():
            root = base / "Programs" / "CurseForge Windows"
            if (root / "resources" / "app.asar").is_file():
                return root
        return None

    def launch_path(self, root: Path) -> Path:
        return root / "CurseForge.exe"

    def watch_paths(self, root: Path) -> list[Path]:
        return [root / "resources" / "app.asar", root / "CurseForge.exe"]

    def inspect(self, root: Path) -> Inspection:
        asar = Asar((root / "resources" / "app.asar").read_bytes())
        return Inspection(_version(asar), _is_patched(asar))

    def patch(self, root: Path, log: Log) -> list[str]:
        asar_path, exe = root / "resources" / "app.asar", root / "CurseForge.exe"
        raw = asar_path.read_bytes()
        new_asar, new_exe, meta, report = patch_files(raw, exe.read_bytes())
        store = BackupStore(self.key)
        backup = store.save(raw, version=_version(Asar(raw)), original_id=meta["original_header_hash"],
                            patched_id=meta["patched_header_hash"], suffix=".asar", extra=meta)
        write_asar_and_exe(asar_path, new_asar, exe if new_exe else None, new_exe)
        store.prune(backup)
        return report

    def restore(self, root: Path, log: Log) -> None:
        asar_path, exe = root / "resources" / "app.asar", root / "CurseForge.exe"
        current = Asar(asar_path.read_bytes()).header_hash()
        backup = BackupStore(self.key).find(current)
        new_exe = None
        if backup.meta.get("exe_hash_swapped"):
            new_exe = swap_asar_hash(exe.read_bytes(), current, backup.meta["original_header_hash"])
        write_asar_and_exe(asar_path, backup.path.read_bytes(), exe if new_exe else None, new_exe)
