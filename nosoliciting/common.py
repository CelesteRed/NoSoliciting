"""Shared plumbing: paths, logging, processes, backups, ASAR and PE helpers."""
from __future__ import annotations

import array
import glob
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200

Log = Callable[[str], None]


class PatchError(Exception):
    """Something went wrong; nothing was written."""


class AlreadyPatched(PatchError):
    pass


class Unsupported(PatchError):
    """The app's ad code was not recognised (usually a new app version)."""


class NothingToRestore(PatchError):
    pass


# ---------------------------------------------------------------------- paths


def local_appdata_dirs() -> list[Path]:
    if IS_WINDOWS:
        v = os.environ.get("LOCALAPPDATA")
        return [Path(v)] if v else []
    # WSL development: look at the Windows user profiles
    return [Path(p) for p in sorted(glob.glob("/mnt/c/Users/*/AppData/Local"))]


def program_files_dirs() -> list[Path]:
    if IS_WINDOWS:
        return [Path(os.environ[k]) for k in ("ProgramFiles", "ProgramFiles(x86)") if os.environ.get(k)]
    return [Path("/mnt/c/Program Files"), Path("/mnt/c/Program Files (x86)")]


def data_dir() -> Path:
    override = os.environ.get("NOSOLICITING_HOME")
    if override:
        p = Path(override)
    elif IS_WINDOWS and local_appdata_dirs():
        p = local_appdata_dirs()[0] / "NoSoliciting"
    else:
        p = Path.home() / ".nosoliciting"
    p.mkdir(parents=True, exist_ok=True)
    return p


def file_log(message: str) -> None:
    try:
        log = data_dir() / "nosoliciting.log"
        if log.exists() and log.stat().st_size > 1_000_000:
            log.replace(log.with_suffix(".log.1"))
        with log.open("a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] ") + message + "\n")
    except OSError:
        pass


def atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".nosoliciting-tmp")
    tmp.write_bytes(data)
    try:
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------------ processes


def _system32(tool: str) -> str:
    if IS_WINDOWS:
        root = os.environ.get("SystemRoot", r"C:\Windows")
        p = Path(root) / "System32" / f"{tool}.exe"
        return str(p) if p.exists() else tool
    return f"/mnt/c/Windows/System32/{tool}.exe"


def _run_quiet(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess:
    kw = {"creationflags": CREATE_NO_WINDOW} if IS_WINDOWS else {}
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout, **kw)


def _toolhelp_process_names() -> set[str]:
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return set()
    names: set[str] = set()
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.add(entry.szExeFile.lower())
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return names


def running_processes() -> set[str]:
    """Lower-case image names of every running process."""
    if IS_WINDOWS:
        try:
            return _toolhelp_process_names()
        except OSError:
            pass
    try:
        out = _run_quiet([_system32("tasklist"), "/FO", "CSV", "/NH"]).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line.startswith('"')}


def close_processes(names: Iterable[str], graceful_wait: float = 6, force_wait: float = 10) -> None:
    """Ask the processes to close, then force them. Never kills child trees (games survive)."""
    names = [n for n in names]
    wanted = {n.lower() for n in names}
    for force, wait in ((False, graceful_wait), (True, force_wait)):
        for n in names:
            try:
                _run_quiet([_system32("taskkill"), "/IM", n] + (["/F"] if force else []))
            except (OSError, subprocess.SubprocessError):
                pass
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline:
            if not wanted & running_processes():
                return
            time.sleep(0.4)
    still = wanted & running_processes()
    if still:
        raise PatchError(f"could not close {', '.join(sorted(still))}")


def wait_until_settled(paths: Iterable[Path], quiet: float = 3.0, timeout: float = 90.0) -> bool:
    """Wait until every path exists, can be opened for writing and has not changed for `quiet` seconds.

    Apps like Modrinth (Tauri/NSIS) and Medal (Velopack) install pending updates as they
    exit; this lets that finish before the files are read or replaced.
    """
    paths = list(paths)

    def snapshot():
        sig = []
        for p in paths:
            try:
                st = p.stat()
                with open(p, "r+b"):
                    pass
                sig.append((st.st_size, st.st_mtime_ns))
            except OSError:
                return None
        return tuple(sig)

    deadline = time.monotonic() + timeout
    last, since = object(), time.monotonic()
    while time.monotonic() < deadline:
        cur, now = snapshot(), time.monotonic()
        if cur is None or cur != last:
            last, since = cur, now
        elif now - since >= quiet:
            return True
        time.sleep(0.5)
    return False


def child_env(restart_self: bool = False) -> dict[str, str]:
    """Environment for processes we start, without PyInstaller's private variables.

    A restarted NoSoliciting must not reuse this process's temporary unpack folder,
    which is deleted when this process exits.
    """
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("_PYI", "_MEIPASS")) and k.upper() not in ("TCL_LIBRARY", "TK_LIBRARY")}
    if restart_self:
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def launch(path: Path) -> None:
    if IS_WINDOWS:
        subprocess.Popen([str(path)], cwd=str(path.parent), close_fds=True, env=child_env(),
                         creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
        return
    win = _run_quiet(["wslpath", "-w", str(path)]).stdout.strip()
    subprocess.Popen([_system32("WindowsPowerShell/v1.0/powershell"), "-NoProfile", "-Command",
                      f"Start-Process -FilePath '{win}'"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# -------------------------------------------------------------------- backups


@dataclass
class Backup:
    meta: dict
    path: Path


class BackupStore:
    """Original files saved before patching, keyed by the patched file's identity."""

    def __init__(self, key: str):
        self.dir = data_dir() / "backups" / key

    def save(self, original: bytes, *, version: str, original_id: str, patched_id: str,
             suffix: str, extra: dict | None = None) -> Path:
        self.dir.mkdir(parents=True, exist_ok=True)
        stem = f"{version}-{original_id[:12]}"
        path = self.dir / f"{stem}{suffix}"
        if not path.exists() or path.stat().st_size != len(original):
            atomic_write(path, original)
        meta = {"version": version, "original_id": original_id, "patched_id": patched_id,
                "file": path.name, "saved": time.strftime("%Y-%m-%d %H:%M:%S"), **(extra or {})}
        (self.dir / f"{stem}.json").write_text(json.dumps(meta, indent=1))
        return path

    def prune(self, keep: Path) -> None:
        """Keep only the backup for the version that was just patched."""
        stem = keep.name[: -len(keep.suffix)] if keep.suffix else keep.name
        for p in self.dir.glob("*"):
            if p.name not in (keep.name, f"{stem}.json"):
                try:
                    p.unlink()
                except OSError:
                    pass

    def find(self, patched_id: str) -> Backup:
        for meta_path in sorted(self.dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                meta = json.loads(meta_path.read_text())
            except (OSError, ValueError):
                continue
            if meta.get("patched_id") == patched_id and (self.dir / meta["file"]).exists():
                return Backup(meta, self.dir / meta["file"])
        raise NothingToRestore("no NoSoliciting backup matches the installed files; reinstall the app to restore it")


# ----------------------------------------------------------------------- asar


class Asar:
    """Minimal Electron ASAR reader/writer (packed files only, offsets preserved)."""

    def __init__(self, raw: bytes):
        size_pickle, self.header_size = struct.unpack_from("<II", raw, 0)
        if size_pickle != 4:
            raise PatchError("not an asar archive")
        strlen, = struct.unpack_from("<I", raw, 12)
        self.header_bytes = raw[16:16 + strlen]
        self.header = json.loads(self.header_bytes)
        self.data = bytearray(raw[8 + self.header_size:])

    def node(self, path: str) -> dict:
        n = self.header
        for part in path.split("/"):
            n = n["files"][part]
        return n

    def files(self, n=None, prefix=""):
        n = n or self.header
        for name, child in n.get("files", {}).items():
            p = f"{prefix}{name}"
            if "files" in child:
                yield from self.files(child, p + "/")
            elif "link" not in child:
                yield p, child

    def read(self, path: str) -> bytes:
        n = self.node(path)
        o = int(n["offset"])
        return bytes(self.data[o:o + n["size"]])

    def write(self, path: str, content: bytes) -> None:
        """Append the new content and repoint the entry; other files keep their offsets."""
        n = self.node(path)
        n["offset"] = str(len(self.data))
        n["size"] = len(content)
        self.data += content
        integ = n.get("integrity")
        if integ:
            bs = integ.get("blockSize", 4 * 1024 * 1024)
            integ["hash"] = sha256_bytes(content)
            integ["blocks"] = [sha256_bytes(content[i:i + bs]) for i in range(0, max(len(content), 1), bs)]

    def serialize(self) -> tuple[bytes, str]:
        hdr = json.dumps(self.header, separators=(",", ":"), ensure_ascii=False).encode()
        string_part = struct.pack("<I", len(hdr)) + hdr
        string_part += b"\0" * (-len(string_part) % 4)
        header_pickle = struct.pack("<I", len(string_part)) + string_part
        return struct.pack("<II", 4, len(header_pickle)) + header_pickle + bytes(self.data), sha256_bytes(hdr)

    def header_hash(self) -> str:
        return sha256_bytes(self.header_bytes)

    def verify(self) -> int:
        n = 0
        for path, node in self.files():
            if node.get("unpacked"):
                continue
            integ = node.get("integrity")
            if integ and sha256_bytes(self.read(path)) != integ["hash"]:
                raise PatchError(f"asar integrity mismatch: {path}")
            n += 1
        return n


FUSE_SENTINEL = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"
FUSE_ASAR_INTEGRITY = 4


def asar_integrity_fuse(exe_data: bytes) -> bool:
    """True if Electron's EnableEmbeddedAsarIntegrityValidation fuse is on."""
    i = exe_data.find(FUSE_SENTINEL)
    if i < 0:
        return False
    base = i + len(FUSE_SENTINEL)  # [version][count][fuse bytes...]
    count = exe_data[base + 1]
    return count > FUSE_ASAR_INTEGRITY and exe_data[base + 2 + FUSE_ASAR_INTEGRITY] == ord("1")


def swap_asar_hash(exe_data: bytes, old: str, new: str) -> bytes:
    needle = b'"value":"' + old.encode() + b'"'
    hits = [m.start() for m in re.finditer(re.escape(needle), exe_data)]
    if len(hits) != 1:
        raise PatchError(f"expected one ASAR integrity hash in the exe, found {len(hits)}")
    pos = hits[0] + len(b'"value":"')
    out = bytearray(exe_data)
    out[pos:pos + 64] = new.encode()
    return bytes(out)


def write_asar_and_exe(asar_path: Path, new_asar: bytes, exe: Path | None, new_exe: bytes | None) -> None:
    """Replace app.asar (and the exe holding its hash) so a failure never leaves them mismatched."""
    tmp = asar_path.with_name(asar_path.name + ".nosoliciting-tmp")
    tmp.write_bytes(new_asar)
    old_exe = exe.read_bytes() if exe and new_exe is not None else None
    try:
        if exe and new_exe is not None:
            atomic_write(exe, new_exe)
        os.replace(tmp, asar_path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        if old_exe is not None:
            atomic_write(exe, old_exe)
        raise


# ------------------------------------------------------------------------- PE


class PE:
    """Just enough PE32+ parsing to map file offsets and drop an Authenticode signature."""

    def __init__(self, data: bytearray):
        self.data = data
        if data[:2] != b"MZ":
            raise PatchError("not a PE file")
        pe_off, = struct.unpack_from("<I", data, 0x3C)
        if data[pe_off:pe_off + 4] != b"PE\0\0":
            raise PatchError("bad PE signature")
        coff = pe_off + 4
        nsec, = struct.unpack_from("<H", data, coff + 2)
        opt_size, = struct.unpack_from("<H", data, coff + 16)
        opt = coff + 20
        if struct.unpack_from("<H", data, opt)[0] != 0x20B:
            raise PatchError("expected a 64-bit executable")
        self.image_base, = struct.unpack_from("<Q", data, opt + 24)
        self.checksum_off = opt + 64
        self.datadir_off = opt + 112
        self.sections = []
        for i in range(nsec):
            o = opt + opt_size + i * 40
            vsize, va, rawsize, rawptr = struct.unpack_from("<IIII", data, o + 8)
            self.sections.append((va, rawptr, rawsize))

    def off2va(self, off: int) -> int | None:
        for va, rawptr, rawsize in self.sections:
            if rawptr <= off < rawptr + rawsize:
                return self.image_base + va + off - rawptr
        return None

    def va2off(self, addr: int) -> int | None:
        rva = addr - self.image_base
        for va, rawptr, rawsize in self.sections:
            if va <= rva < va + rawsize:
                return rawptr + rva - va
        return None

    def strip_signature(self) -> bool:
        off, size = struct.unpack_from("<II", self.data, self.datadir_off + 32)
        if not off or not size:
            return False
        struct.pack_into("<II", self.data, self.datadir_off + 32, 0, 0)
        if off + size == len(self.data):
            del self.data[off:]
        struct.pack_into("<I", self.data, self.checksum_off, 0)
        struct.pack_into("<I", self.data, self.checksum_off, pe_checksum(self.data, self.checksum_off))
        return True


def pe_checksum(data: bytes, checksum_off: int) -> int:
    n = len(data)
    words = array.array("H")
    words.frombytes(bytes(data) + b"\0" * (n % 2))
    if sys.byteorder != "little":
        words.byteswap()
    skip = checksum_off // 2
    total = sum(words) - words[skip] - words[skip + 1]
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (total + n) & 0xFFFFFFFF
