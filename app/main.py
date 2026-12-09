"""Better Picture Style (Track A) entrypoint.

A0: single-instance guard stub + startup hook. A1/A2 plug the PySide6 main
window in via :func:`register_window_factory` (or by replacing
:func:`_default_window_factory`).
"""

from __future__ import annotations

import os
import sys
from typing import Callable, Optional

APP_ID = "BetterPictureStyle.TrackA"
_MUTEX_NAME = "Local\\" + APP_ID + ".SingleInstance"

_window_factory: Optional[Callable[[list[str]], int]] = None
_mutex_handle = None


class SingleInstance:
    """Named-mutex single-instance guard (Windows). Always 'first' elsewhere.

    A1 will add focusing the already-running window (e.g. QLocalServer).
    """

    def __init__(self, name: str = _MUTEX_NAME):
        self.name = name
        self.handle = None
        self.already_running = False

    def acquire(self) -> bool:
        if os.name != "nt":
            return True
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            self.handle = kernel32.CreateMutexW(None, False, self.name)
            self.already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
        except Exception:
            self.already_running = False  # never block startup on guard failure
        return not self.already_running

    def release(self) -> None:
        if self.handle and os.name == "nt":
            try:
                import ctypes

                ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self.handle))
            except Exception:
                pass
        self.handle = None


def register_window_factory(factory: Callable[[list[str]], int]) -> None:
    """A1/A2 hook: factory(argv) -> exit code (creates QApplication + main window)."""
    global _window_factory
    _window_factory = factory


def _default_window_factory(argv: list[str]) -> int:
    try:
        from app.ui.main_window import run  # type: ignore  # provided in A1
    except ImportError:
        print("Better Picture Style: UI is not available yet (Milestone A1).", file=sys.stderr)
        return 0
    return int(run() or 0)  # main_window.run() builds QApplication from sys.argv


def _probe_environment(out_path: Optional[str] = None) -> None:
    """--probe [--probe-out FILE]: print detected Canon environment (developer diagnostics).

    ``--probe-out`` also writes the JSON to a file, because a windowed EXE may have no stdout.
    """
    import json

    from app.core.env_detect import detect_environment

    text = json.dumps(detect_environment().to_dict(), indent=2, ensure_ascii=False)
    if out_path:
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(text)
    if sys.stdout is not None:
        try:
            sys.stdout.write(text + "\n")
            sys.stdout.flush()
        except (OSError, ValueError):
            pass


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if "--probe" in argv:
        out_path = None
        if "--probe-out" in argv:
            index = argv.index("--probe-out")
            out_path = argv[index + 1] if index + 1 < len(argv) else None
        _probe_environment(out_path)
        return 0
    guard = SingleInstance()
    if not guard.acquire():
        from app.core.strings_ko import APP

        print(APP.get("already_running", "Better Picture Style is already running."), file=sys.stderr)
        return 1
    try:
        return (_window_factory or _default_window_factory)(argv)
    finally:
        guard.release()


if __name__ == "__main__":
    sys.exit(main())
