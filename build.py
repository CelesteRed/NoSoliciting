"""Build dist/NoSoliciting.exe (+ .sha256). Run on Windows: python build.py [--version v1.2.3]"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION_FILE = ROOT / "nosoliciting" / "_version.py"


def stamp_version(tag: str) -> str:
    m = re.fullmatch(r"v?(\d+\.\d+\.\d+)", tag.strip())
    if not m:
        sys.exit(f"bad version tag: {tag!r} (expected v1.2.3)")
    VERSION_FILE.write_text(f'__version__ = "{m.group(1)}"\n')
    return m.group(1)


def version_resource(version: str, path: Path) -> Path:
    nums = tuple(int(x) for x in version.split(".")) + (0,)
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={nums}, prodvers={nums}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'CelesteRed'),
    StringStruct('FileDescription', 'NoSoliciting - removes launcher ads'),
    StringStruct('FileVersion', '{version}'),
    StringStruct('InternalName', 'NoSoliciting'),
    StringStruct('OriginalFilename', 'NoSoliciting.exe'),
    StringStruct('ProductName', 'NoSoliciting'),
    StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""")
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", help="release tag to stamp into the build, e.g. v1.2.3")
    args = ap.parse_args()
    if args.version:
        version = stamp_version(args.version)
    else:
        version = re.search(r'"([^"]+)"', VERSION_FILE.read_text()).group(1)

    import PyInstaller.__main__

    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    icon = ROOT / "assets" / "icon.ico"
    PyInstaller.__main__.run([
        str(ROOT / "run.py"),
        "--name", "NoSoliciting", "--onefile", "--windowed", "--noconfirm", "--clean",
        "--icon", str(icon),
        "--add-data", f"{ROOT / 'assets'}{os.pathsep}assets",
        "--version-file", str(version_resource(version, work / "version_info.txt")),
        "--distpath", str(ROOT / "dist"), "--workpath", str(work / "pyinstaller"), "--specpath", str(work),
    ])
    exe = ROOT / "dist" / "NoSoliciting.exe"
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (ROOT / "dist" / "NoSoliciting.exe.sha256").write_text(f"{digest}  NoSoliciting.exe\n")
    print(f"built {exe} v{version} sha256={digest}")


if __name__ == "__main__":
    main()
