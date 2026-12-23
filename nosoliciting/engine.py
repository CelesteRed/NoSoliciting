"""Runs targets: inspect, close what is running, patch/restore, reopen."""
from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from pathlib import Path

from .common import (AlreadyPatched, NothingToRestore, PatchError, Unsupported, close_processes, file_log,
                     launch, running_processes, wait_until_settled)
from .targets import Target


@dataclass
class AppStatus:
    key: str
    name: str
    root: Path | None = None
    version: str | None = None
    patched: bool | None = None
    running: bool = False
    error: str | None = None

    @property
    def installed(self) -> bool:
        return self.root is not None


@dataclass
class RunResult:
    changed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def status(target: Target, running: set[str] | None = None) -> AppStatus:
    running = running_processes() if running is None else running
    st = AppStatus(target.key, target.name)
    try:
        st.root = target.find()
        if st.root:
            info = target.inspect(st.root)
            st.version, st.patched = info.version, info.patched
            st.running = any(p.lower() in running for p in target.process_names)
    except Exception as e:  # noqa: BLE001 - shown to the user
        st.error = str(e) or type(e).__name__
        file_log(f"status {target.key}: {traceback.format_exc()}")
    return st


def run(targets: list[Target], mode: str, log, close_running: bool = True, relaunch: bool = True) -> RunResult:
    """mode: 'patch' removes ads, 'restore' puts the originals back."""
    assert mode in ("patch", "restore")

    def say(msg: str) -> None:
        file_log(msg)
        log(msg)

    result = RunResult()
    running = running_processes()
    for t in targets:
        st = status(t, running)
        if not st.installed:
            result.missing.append(t.name)
            continue
        if st.error:
            say(f"{t.name}: could not read the install ({st.error})")
            result.failed.append(t.name)
            continue
        if (mode == "patch") == bool(st.patched):
            say(f"{t.name} {st.version}: " + ("ads already removed" if mode == "patch" else "already original"))
            result.unchanged.append(t.name)
            continue

        reopen = False
        try:
            if st.running:
                if not close_running:
                    say(f"{t.name} is open; close it and try again")
                    result.failed.append(t.name)
                    continue
                reopen = relaunch
                st = close_and_settle(t, st, say)
                if (mode == "patch") == bool(st.patched):
                    say(f"{t.name} {st.version}: " + ("ads already removed" if mode == "patch" else "already original"))
                    result.unchanged.append(t.name)
                    continue
            say(f"{'Removing ads from' if mode == 'patch' else 'Restoring'} {t.name} {st.version}…")
            if mode == "patch":
                for line in t.patch(st.root, say):
                    file_log(f"  {t.key}: {line}")
                say(f"✓ {t.name}: ads removed")
            else:
                t.restore(st.root, say)
                say(f"✓ {t.name}: original restored")
            result.changed.append(t.name)
        except AlreadyPatched:
            say(f"{t.name}: ads already removed")
            result.unchanged.append(t.name)
        except Unsupported as e:
            say(f"✗ {t.name} {st.version}: this version isn't supported yet ({e}). Nothing was changed.")
            result.failed.append(t.name)
        except NothingToRestore as e:
            say(f"✗ {t.name}: {e}")
            result.failed.append(t.name)
        except PermissionError:
            say(f"✗ {t.name}: Windows denied access. Close the app, or run NoSoliciting as administrator.")
            result.failed.append(t.name)
        except (PatchError, OSError) as e:
            say(f"✗ {t.name}: {e}. Nothing was changed.")
            file_log(traceback.format_exc())
            result.failed.append(t.name)
        except Exception as e:  # noqa: BLE001
            say(f"✗ {t.name}: unexpected error: {e}")
            file_log(traceback.format_exc())
            result.failed.append(t.name)
        finally:
            if reopen:
                reopen_app(t, st.root, say)
    return result


def close_and_settle(t: Target, st: AppStatus, say) -> AppStatus:
    """Close the app, let any update it installs on exit finish, and re-read its state."""
    before = st.version
    for attempt in range(3):
        say(f"Closing {t.name}…" if attempt == 0 else f"{t.name} reopened itself; closing it again…")
        close_processes(t.process_names)
        if not wait_until_settled(t.watch_paths(st.root)):
            say(f"{t.name}'s files are still busy; continuing anyway")
        st = status(t)
        if st.error or not st.installed:
            raise PatchError(st.error or "the app disappeared while closing")
        if not st.running:
            if st.version != before:
                say(f"{t.name} updated itself from {before} to {st.version} while closing")
            return st
    raise PatchError("it keeps reopening itself")


def reopen_app(t: Target, root: Path, say) -> None:
    wait_until_settled(t.watch_paths(root), quiet=1.5, timeout=30)
    if any(p.lower() in running_processes() for p in t.process_names):
        say(f"{t.name} is already open again")
        return
    try:
        launch(t.launch_path(root))
        say(f"Reopened {t.name}")
    except OSError as e:
        say(f"Could not reopen {t.name}: {e}")
