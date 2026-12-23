"""Modrinth App (Tauri). The Vue frontend is embedded in the exe as brotli assets.

Patches: hasPlus=true (no sidebar ad / promo / consent popup / upgrade link),
init_ads_window no-op (ad webview never created), consent popup check false,
native ad URL -> about:blank. The Authenticode signature is stripped.
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

import brotli

from ..common import (PE, AlreadyPatched, BackupStore, Log, PatchError, Unsupported, atomic_write,
                      local_appdata_dirs, program_files_dirs, sha256_bytes)
from .base import Inspection, Target

MARKER = b"\n/*modrinth-noads*/\n"
AD_LINK = b"https://modrinth.com/wrapper/app-ads-cookie"
EXE_NAME = "Modrinth App.exe"
ID = rb"[\w$]+"
Q = rb"[`\"']"


class Asset:
    __slots__ = ("key", "entry_off", "data_off", "clen")

    def __init__(self, key, entry_off, data_off, clen):
        self.key, self.entry_off, self.data_off, self.clen = key, entry_off, data_off, clen


def find_assets(pe: PE) -> list[Asset]:
    """Locate Tauri's phf asset table: [(&str key, &[u8] brotli_data); N]."""
    data = pe.data

    def entry_at(o: int):
        if o < 0 or o + 32 > len(data):
            return None
        kp, kl, dp, dl = struct.unpack_from("<QQQQ", data, o)
        if not (0 < kl < 512 and 0 < dl < len(data)):
            return None
        ko, do = pe.va2off(kp), pe.va2off(dp)
        if ko is None or do is None or data[ko:ko + 1] != b"/":
            return None
        try:
            key = bytes(data[ko:ko + kl]).decode("utf-8")
        except UnicodeDecodeError:
            return None
        return Asset(key, o, do, dl)

    for m in re.finditer(rb"/index\.html", data):
        va = pe.off2va(m.start())
        if va is None:
            continue
        for ref in re.finditer(re.escape(struct.pack("<QQ", va, 11)), data):
            if entry_at(ref.start()) is None:
                continue
            start = end = ref.start()
            while entry_at(start - 32):
                start -= 32
            while entry_at(end):
                end += 32
            assets = [entry_at(o) for o in range(start, end, 32)]
            if len(assets) > 10:
                return assets
    raise Unsupported("could not locate the embedded frontend")


def patch_js(js: bytes) -> tuple[bytes, list[str]]:
    applied = []
    # showAd = computed(() => visible && !hasPlus && creds !== undefined && !offline)
    # adConsentAvailable = computed(() => creds !== undefined && !hasPlus)
    pair = re.compile(
        rb"(?P<show>" + ID + rb")=(?P<c>" + ID + rb")\(\(\)=>" + ID + rb"\.value&&!(?P<plus>" + ID
        + rb")\.value&&(?P<creds>" + ID + rb")\.value!==void 0&&!" + ID + rb"\.value\),"
        + ID + rb"=(?P=c)\(\(\)=>(?P=creds)\.value!==void 0&&!(?P=plus)\.value\)")
    m = pair.search(js)
    if m:
        computed_fn, plus = m.group("c"), m.group("plus")
        definition = re.compile(rb"(?<![\w$.])" + re.escape(plus) + rb"=" + re.escape(computed_fn) + rb"\(")
        defs = [d for d in definition.finditer(js) if m.start() - 4000 < d.start() < m.start()]
        if defs:
            # computed(getter, debugOptions): a constant getter goes first; the original
            # getter becomes the debugOptions argument, which production Vue ignores.
            d = defs[-1]
            js = js[:d.end()] + b"()=>!0," + js[d.end():]
            applied.append("hasPlus=true")
        else:
            seg = m.group(0).replace(b"!" + plus + b".value", b"!1")
            js = js[:m.start()] + seg + js[m.end():]
            applied.append("showAd=false")

    js, n = re.subn(rb"return await " + ID + rb"\(" + Q + rb"plugin:ads\|init_ads_window" + Q
                    + rb",\{[^{}]*\}\)", b"return", js)
    if n:
        applied.append("init_ads_window=noop")

    js, n = re.subn(rb"return await " + ID + rb"\(" + Q + rb"plugin:ads\|should_show_ads_consent_popup"
                    + Q + rb"\)", b"return!1", js)
    if n:
        applied.append("consent_popup=false")
    return js, applied


def _version(data: bytes) -> str:
    m = re.search(rb"ModrinthApp/(\d+\.\d+\.\d+[\w.-]*)", data)
    return m.group(1).decode() if m else "unknown"


def _is_patched(data: bytes, assets: list[Asset]) -> bool:
    for a in assets:
        if a.key.endswith(".js") and a.key.startswith("/assets/index-"):
            try:
                if brotli.decompress(bytes(data[a.data_off:a.data_off + a.clen])).endswith(MARKER):
                    return True
            except brotli.error:
                pass
    return False


def patch_exe(src: bytes, log: Log = lambda _m: None) -> tuple[bytes, list[str]]:
    data = bytearray(src)
    assets = find_assets(PE(data))
    if _is_patched(data, assets):
        raise AlreadyPatched()

    report: list[str] = []
    applied_all: set[str] = set()
    for a in assets:
        if not a.key.endswith(".js"):
            continue
        js = brotli.decompress(bytes(data[a.data_off:a.data_off + a.clen]))
        if b"plugin:ads|" not in js and b"pride_26" not in js:
            continue
        new_js, applied = patch_js(js)
        if not applied:
            continue
        comp = brotli.compress(new_js + MARKER, quality=11, lgwin=22)
        if len(comp) > a.clen:
            raise PatchError(f"{a.key}: patched asset does not fit its slot")
        data[a.data_off:a.data_off + a.clen] = comp + b"\0" * (a.clen - len(comp))
        struct.pack_into("<Q", data, a.entry_off + 24, len(comp))
        applied_all.update(applied)
        report.append(f"{a.key}: {', '.join(applied)}")

    if "init_ads_window=noop" not in applied_all or not ({"hasPlus=true", "showAd=false"} & applied_all):
        raise Unsupported(f"ad code not recognised (matched: {sorted(applied_all) or 'nothing'})")

    if AD_LINK in data:
        blank = b"about:blank#"
        data[:] = data.replace(AD_LINK, blank + b"-" * (len(AD_LINK) - len(blank)))
        report.append("native ad URL -> about:blank")
    if PE(data).strip_signature():
        report.append("stripped the now-invalid signature")

    out = bytes(data)
    check = PE(bytearray(out))
    assets = find_assets(check)
    for a in assets:
        brotli.decompress(out[a.data_off:a.data_off + a.clen])
    if not _is_patched(out, assets):
        raise PatchError("verification failed after patching")
    return out, report


class Modrinth(Target):
    key = "modrinth"
    name = "Modrinth App"
    process_names = (EXE_NAME,)

    def find(self) -> Path | None:
        for base in local_appdata_dirs() + program_files_dirs():
            if (base / "Modrinth App" / EXE_NAME).is_file():
                return base / "Modrinth App"
        return None

    def launch_path(self, root: Path) -> Path:
        return root / EXE_NAME

    def watch_paths(self, root: Path) -> list[Path]:
        return [root / EXE_NAME]

    def inspect(self, root: Path) -> Inspection:
        data = (root / EXE_NAME).read_bytes()
        return Inspection(_version(data), _is_patched(data, find_assets(PE(bytearray(data)))))

    def patch(self, root: Path, log: Log) -> list[str]:
        exe = root / EXE_NAME
        src = exe.read_bytes()
        out, report = patch_exe(src, log)
        store = BackupStore(self.key)
        backup = store.save(src, version=_version(src), original_id=sha256_bytes(src),
                            patched_id=sha256_bytes(out), suffix=".exe")
        atomic_write(exe, out)
        store.prune(backup)
        return report

    def restore(self, root: Path, log: Log) -> None:
        exe = root / EXE_NAME
        backup = BackupStore(self.key).find(sha256_bytes(exe.read_bytes()))
        atomic_write(exe, backup.path.read_bytes())
