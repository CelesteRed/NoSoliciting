"""NoSoliciting entry point.

  NoSoliciting.exe            open the window
  NoSoliciting.exe --patch    remove ads without a window (exit code 1 on failure)
  NoSoliciting.exe --restore  put the originals back without a window
  NoSoliciting.exe --status   write each app's status to the log
Everything is also logged to %LOCALAPPDATA%\\NoSoliciting\\nosoliciting.log.
"""
from __future__ import annotations

import argparse
import sys
import traceback

from . import APP_NAME, __version__
from .common import IS_WINDOWS, file_log

_mutex = None


def single_instance(wait_ms: int) -> bool:
    """Hold a named mutex; a freshly updated exe waits for the old one to exit."""
    global _mutex
    if not IS_WINDOWS:
        return True
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _mutex = k32.CreateMutexW(None, False, "Local\\NoSoliciting.SingleInstance")
    if not _mutex:
        return True
    return k32.WaitForSingleObject(_mutex, wait_ms) in (0, 0x80)  # WAIT_OBJECT_0, WAIT_ABANDONED


def setup_windows_ui() -> None:
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CelesteRed.NoSoliciting")
    except (AttributeError, OSError):
        pass


def out(msg: str, log_to_file: bool = True) -> None:
    if log_to_file:
        file_log(msg)
    if sys.stdout is not None:
        try:
            print(msg, flush=True)
        except (OSError, UnicodeEncodeError):
            pass


def headless(mode: str) -> int:
    from . import engine
    from .targets import all_targets
    out(f"{APP_NAME} {__version__} --{mode}")
    if mode == "status":
        for t in all_targets():
            st = engine.status(t)
            state = ("not installed" if not st.installed else f"error: {st.error}" if st.error
                     else "ads removed" if st.patched else "ads showing")
            out(f"{t.name}: {state}" + (f" (version {st.version}{', open' if st.running else ''})" if st.version else ""))
        return 0
    res = engine.run(all_targets(), mode, lambda m: out(m, log_to_file=False))  # engine logs to file itself
    return 1 if res.failed else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=APP_NAME, description="Removes ads from CurseForge, Modrinth App and Medal.")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--patch", action="store_true", help="remove ads without opening the window")
    g.add_argument("--restore", action="store_true", help="restore the original apps without opening the window")
    g.add_argument("--status", action="store_true", help="log each app's status")
    ap.add_argument("--updated-from", metavar="VERSION", help=argparse.SUPPRESS)
    ap.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = ap.parse_args(argv)

    wait = 15000 if args.updated_from else 0
    if not single_instance(wait):
        if args.patch or args.restore or args.status:
            out(f"{APP_NAME} is already running")
            return 2
        if IS_WINDOWS:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"{APP_NAME} is already open.", APP_NAME, 0x40)
        return 2

    if args.patch or args.restore or args.status:
        return headless("patch" if args.patch else "restore" if args.restore else "status")

    if IS_WINDOWS:
        setup_windows_ui()
    try:
        from .ui import App
        if args.updated_from:
            file_log(f"started after updating from {args.updated_from} to {__version__}")
        App(updated_from=args.updated_from).run()
    except Exception:
        tb = traceback.format_exc()
        file_log(tb)
        if IS_WINDOWS:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"{APP_NAME} hit an error:\n\n{tb[-1500:]}", APP_NAME, 0x10)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
