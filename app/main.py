"""Better Picture Style (Track A) entrypoint.

A0: single-instance guard stub + startup hook. A1/A2 plug the PySide6 main
window in via :func:`register_window_factory` (or by replacing
:func:`_default_window_factory`).
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from typing import Callable, Optional

APP_ID = "BetterPictureStyle.TrackA"
_MUTEX_NAME = "Local\\" + APP_ID + ".SingleInstance"

EXIT_ALREADY_RUNNING = 1
EXIT_STARTUP_FAILED = 2

# Modules whose own absence means "no UI built into this package" (not a broken install).
_UI_MODULE_NAMES = frozenset({"app.ui", "app.ui.main_window"})

_window_factory: Optional[Callable[[list[str]], int]] = None
_mutex_handle = None

log = logging.getLogger("app.main")   # child of the ``app`` logger -> rotating app.log

_MB_OK = 0x0
_MB_ICONERROR = 0x10
_MB_ICONINFORMATION = 0x40
_MB_SETFOREGROUND = 0x10000


def _native_message_box(title: str, text: str, error: bool = True) -> None:
    """Win32 MessageBoxW (no Qt: Qt itself may be what failed to load). Never raises."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
        user32.MessageBoxW.restype = ctypes.c_int
        flags = _MB_OK | _MB_SETFOREGROUND | (_MB_ICONERROR if error else _MB_ICONINFORMATION)
        user32.MessageBoxW(None, str(text), str(title), flags)
    except Exception:  # noqa: BLE001
        log.debug("native message box failed", exc_info=True)


# Patchable seam (tests replace this so no real dialog ever appears): (title, text, error) -> None
message_box: Callable[..., None] = _native_message_box


def _app_text(key: str, fallback: str) -> str:
    try:
        from app.core import strings_ko

        return str(strings_ko.APP.get(key) or fallback)
    except Exception:  # noqa: BLE001 - a broken install must still be able to say something
        return fallback


def _app_title() -> str:
    return _app_text("title", "Better Picture Style")


def _stderr(text: str) -> None:
    if sys.stderr is None:               # windowed EXE
        return
    try:
        print(text, file=sys.stderr)
    except (OSError, ValueError):
        pass


def _configure_logging() -> None:
    """Rotating app log (same setup the main window uses). Failure never blocks startup."""
    try:
        from app.core import diagnostics

        diagnostics.configure_logging()
    except Exception:  # noqa: BLE001
        _stderr("Better Picture Style: logging could not be set up.")


def _log_uncaught(exc_type, exc_value, exc_tb, where: str = "main thread") -> None:
    try:
        log.critical("uncaught exception (%s)", where, exc_info=(exc_type, exc_value, exc_tb))
    except Exception:  # noqa: BLE001
        pass


def install_exception_hooks() -> tuple:
    """Route uncaught exceptions (incl. Qt slots and worker threads) to the app log.

    Returns the previous ``(sys.excepthook, threading.excepthook)`` so callers / tests can restore.
    """
    previous_sys = sys.excepthook
    previous_thread = threading.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb):
        if not (isinstance(exc_type, type) and issubclass(exc_type, KeyboardInterrupt)):
            _log_uncaught(exc_type, exc_value, exc_tb)
        if sys.stderr is not None:
            try:
                previous_sys(exc_type, exc_value, exc_tb)
            except Exception:  # noqa: BLE001
                pass

    def _thread_hook(args):
        if args.exc_type is not SystemExit:
            name = getattr(args.thread, "name", None) or "unknown"
            _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback, f"thread {name}")
        if sys.stderr is not None:
            try:
                previous_thread(args)
            except Exception:  # noqa: BLE001
                pass

    sys.excepthook = _sys_hook
    threading.excepthook = _thread_hook
    return previous_sys, previous_thread


def _report_startup_failure(exc: BaseException) -> int:
    """Log the traceback and tell the user (a windowed EXE has no console)."""
    try:
        log.critical("startup failed", exc_info=(type(exc), exc, exc.__traceback__))
    except Exception:  # noqa: BLE001
        pass
    text = _app_text("startup_failed", "Better Picture Style could not start. Please reinstall the program.")
    _stderr(f"Better Picture Style: startup failed ({type(exc).__name__}).")
    message_box(_app_title(), text, True)
    return EXIT_STARTUP_FAILED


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
    except ImportError as exc:
        if getattr(exc, "name", None) in _UI_MODULE_NAMES:
            # The UI module itself is not part of this build (headless / A0 package).
            _stderr("Better Picture Style: UI is not available yet (Milestone A1).")
            return 0
        # A dependency of the UI failed to import (missing / quarantined DLL, broken PySide6 ...).
        return _report_startup_failure(exc)
    except Exception as exc:  # noqa: BLE001 - e.g. OSError from a DLL loader at import time
        return _report_startup_failure(exc)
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
    _configure_logging()
    try:
        install_exception_hooks()
    except Exception:  # noqa: BLE001 - never block startup on diagnostics
        _stderr("Better Picture Style: exception hooks could not be installed.")
    if "--probe" in argv:
        out_path = None
        if "--probe-out" in argv:
            index = argv.index("--probe-out")
            out_path = argv[index + 1] if index + 1 < len(argv) else None
        _probe_environment(out_path)
        return 0
    guard = SingleInstance()
    if not guard.acquire():
        text = _app_text("already_running", "Better Picture Style is already running.")
        _stderr(text)
        log.info("second instance refused")
        message_box(_app_title(), text, False)
        return EXIT_ALREADY_RUNNING
    try:
        return (_window_factory or _default_window_factory)(argv)
    except Exception as exc:  # noqa: BLE001 - last resort: log + tell the user, never vanish
        return _report_startup_failure(exc)
    finally:
        guard.release()


if __name__ == "__main__":
    sys.exit(main())
