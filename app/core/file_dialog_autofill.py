"""Fill EOS Utility 3's standard Windows "Open" dialog with the prepared PF3 location.

Scope (deliberately narrow)
- Only the Windows common file dialog (top-level window class ``#32770``) that belongs to the
  target EOS Utility 3 PID is touched. EU3's own controls (tabs, folder button, OK / delete
  buttons, ...) are never clicked: the user opens the dialog, this module only types the file
  name and presses that dialog's own Open button.
- Pure ``ctypes`` Win32 messages to the two controls. No input synthesis, no mouse movement,
  no extra packages.

Strict target checks (all required)
1. top-level class ``#32770``, visible and enabled,
2. owning process PID == the EU3 PID given by the hook,
3. it has the standard file-name control (ID ``FILENAME_CTRL_ID``: an ``Edit``, or
   ``ComboBoxEx32`` -> ``ComboBox`` -> ``Edit``) *and* the default button (``IDOK`` = 1),
4. not handled before (one attempt per dialog window, one injection per watcher).

Injection sequence (any deviation stops at once and leaves the dialog to the user)
1. ``WM_SETTEXT`` the ASCII absolute path into the file-name ``Edit``,
2. ``WM_GETTEXT`` it back and require an exact match (UIPI refusal / mismatch -> stop),
3. post ``WM_COMMAND(IDOK)`` to the dialog,
4. require the dialog to close (``IsWindow`` false) within ``close_timeout`` seconds; if it stays
   open or a new dialog of that process appears (an error box), nothing else is pressed.

The watcher only acts once :meth:`FileDialogAutofill.arm` was called (the caller arms it after
EU3 is ready for exactly this file) and stops for good after its single attempt or ``stop()``.
"""

from __future__ import annotations

import ctypes
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Optional

log = logging.getLogger(__name__)

DIALOG_CLASS = "#32770"
FILENAME_CTRL_ID = 0x47C          # cmb13 / edt1 file-name control of the common file dialog
IDOK = 1
EDIT_CLASS = "Edit"
COMBOBOX_CLASSES = ("ComboBoxEx32", "ComboBox")
BUTTON_CLASS = "Button"

WM_SETTEXT = 0x000C
WM_GETTEXT = 0x000D
WM_GETTEXTLENGTH = 0x000E
WM_COMMAND = 0x0111
BN_CLICKED = 0
SMTO_ABORTIFHUNG = 0x0002
SEND_TIMEOUT_MS = 1500
MAX_PATH_CHARS = 1024


class AutofillOutcome(str, Enum):
    FILLED = "filled"                      # path typed, verified, Open pressed, dialog closed
    SET_TEXT_FAILED = "set_text_failed"    # WM_SETTEXT refused (e.g. UIPI)
    VERIFY_MISMATCH = "verify_mismatch"    # WM_GETTEXT did not read back the exact path
    CLICK_FAILED = "click_failed"          # Open could not be posted
    NOT_CLOSED = "not_closed"              # dialog still open after close_timeout
    ERROR_DIALOG = "error_dialog"          # a new dialog of EU3 appeared (error box)
    INVALID_PATH = "invalid_path"          # path not ASCII / not absolute / missing


@dataclass(frozen=True)
class AutofillResult:
    outcome: AutofillOutcome
    detail_internal: str = ""

    @property
    def ok(self) -> bool:
        return self.outcome is AutofillOutcome.FILLED


# ---------------------------------------------------------------------------
# Win32 access (real implementation; tests inject a fake with the same methods)
# ---------------------------------------------------------------------------
class Win32WindowApi:
    """Thin ctypes wrapper. Every method is total: failures return False / None / ''."""

    def __init__(self) -> None:
        if os.name != "nt":
            raise OSError("Windows is required")
        from ctypes import wintypes
        self._wt = wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32 = user32
        LRESULT = ctypes.c_ssize_t
        self._enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def fn(name, restype, *argtypes):
            func = getattr(user32, name)
            func.restype = restype
            func.argtypes = list(argtypes)
            return func

        self._EnumWindows = fn("EnumWindows", wintypes.BOOL, self._enum_proc_type, wintypes.LPARAM)
        self._EnumChildWindows = fn("EnumChildWindows", wintypes.BOOL, wintypes.HWND,
                                    self._enum_proc_type, wintypes.LPARAM)
        self._GetClassNameW = fn("GetClassNameW", ctypes.c_int, wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self._GetWindowThreadProcessId = fn("GetWindowThreadProcessId", wintypes.DWORD, wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD))
        self._IsWindowVisible = fn("IsWindowVisible", wintypes.BOOL, wintypes.HWND)
        self._IsWindowEnabled = fn("IsWindowEnabled", wintypes.BOOL, wintypes.HWND)
        self._IsWindow = fn("IsWindow", wintypes.BOOL, wintypes.HWND)
        self._GetDlgCtrlID = fn("GetDlgCtrlID", ctypes.c_int, wintypes.HWND)
        self._GetDlgItem = fn("GetDlgItem", wintypes.HWND, wintypes.HWND, ctypes.c_int)
        self._SendMessageTimeoutW = fn("SendMessageTimeoutW", LRESULT, wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_size_t))
        self._PostMessageW = fn("PostMessageW", wintypes.BOOL, wintypes.HWND, wintypes.UINT,
                                wintypes.WPARAM, wintypes.LPARAM)

    # -- enumeration -------------------------------------------------------------
    def _collect(self, enum_fn, *args) -> list[int]:
        found: list[int] = []

        def callback(hwnd, _lparam):
            if hwnd:
                found.append(int(hwnd))
            return True

        proc = self._enum_proc_type(callback)
        try:
            enum_fn(*args, proc, 0)
        except OSError:
            return []
        return found

    def top_level_windows(self) -> list[int]:
        return self._collect(self._EnumWindows)

    def descendants(self, hwnd: int) -> list[int]:
        return self._collect(self._EnumChildWindows, hwnd)

    # -- properties ----------------------------------------------------------------
    def class_name(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        n = self._GetClassNameW(hwnd, buf, len(buf))
        return buf.value[:n] if n > 0 else ""

    def window_pid(self, hwnd: int) -> int:
        pid = self._wt.DWORD(0)
        self._GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def is_visible(self, hwnd: int) -> bool:
        return bool(self._IsWindowVisible(hwnd))

    def is_enabled(self, hwnd: int) -> bool:
        return bool(self._IsWindowEnabled(hwnd))

    def is_window(self, hwnd: int) -> bool:
        return bool(self._IsWindow(hwnd))

    def control_id(self, hwnd: int) -> int:
        return int(self._GetDlgCtrlID(hwnd))

    def dialog_item(self, hwnd: int, ctrl_id: int) -> Optional[int]:
        item = self._GetDlgItem(hwnd, ctrl_id)
        return int(item) if item else None

    # -- messages ----------------------------------------------------------------
    def _send(self, hwnd: int, msg: int, wparam: int, lparam) -> Optional[int]:
        result = ctypes.c_size_t(0)
        ok = self._SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, SEND_TIMEOUT_MS,
                                       ctypes.byref(result))
        return int(result.value) if ok else None

    def set_text(self, hwnd: int, text: str) -> bool:
        buf = ctypes.create_unicode_buffer(text)
        result = self._send(hwnd, WM_SETTEXT, 0, ctypes.cast(buf, ctypes.c_void_p).value)
        return bool(result)                  # TRUE when the text was set

    def get_text(self, hwnd: int) -> Optional[str]:
        length = self._send(hwnd, WM_GETTEXTLENGTH, 0, 0)
        if length is None:
            return None
        size = min(max(int(length), 0), MAX_PATH_CHARS) + 1
        buf = ctypes.create_unicode_buffer(size)
        copied = self._send(hwnd, WM_GETTEXT, size, ctypes.cast(buf, ctypes.c_void_p).value)
        if copied is None:
            return None
        return buf.value

    def press_ok(self, dialog: int, button: int) -> bool:
        # WM_COMMAND(IDOK, BN_CLICKED) from the dialog's own default button. Posted, so a busy
        # EU3 UI thread can never block this watcher.
        wparam = (BN_CLICKED << 16) | IDOK
        return bool(self._PostMessageW(dialog, WM_COMMAND, wparam, button))


# ---------------------------------------------------------------------------
# Target detection (pure over the api object)
# ---------------------------------------------------------------------------
def _first_descendant(api, root: int, predicate) -> Optional[int]:
    for hwnd in api.descendants(root):
        try:
            if predicate(hwnd):
                return hwnd
        except Exception:  # noqa: BLE001
            continue
    return None


def find_filename_edit(api, dialog: int) -> Optional[int]:
    """The ``Edit`` behind the standard file-name control (ID 0x47C) of ``dialog``, else None."""
    control = _first_descendant(api, dialog, lambda h: api.control_id(h) == FILENAME_CTRL_ID
                                and api.class_name(h) in (EDIT_CLASS, *COMBOBOX_CLASSES))
    if control is None:
        return None
    if api.class_name(control) == EDIT_CLASS:
        return control
    # ComboBoxEx32 -> ComboBox -> Edit (or ComboBox -> Edit)
    return _first_descendant(api, control, lambda h: api.class_name(h) == EDIT_CLASS)


def find_ok_button(api, dialog: int) -> Optional[int]:
    """The dialog's own default button (IDOK = 1, class ``Button``), else None."""
    item = api.dialog_item(dialog, IDOK)
    if item and api.class_name(item) == BUTTON_CLASS:
        return item
    return _first_descendant(api, dialog, lambda h: api.control_id(h) == IDOK
                             and api.class_name(h) == BUTTON_CLASS)


def process_dialogs(api, pid: int) -> list[int]:
    """Visible + enabled top-level ``#32770`` windows owned by ``pid``."""
    out: list[int] = []
    for hwnd in api.top_level_windows():
        try:
            if (api.class_name(hwnd) == DIALOG_CLASS and api.window_pid(hwnd) == pid
                    and api.is_visible(hwnd) and api.is_enabled(hwnd)):
                out.append(hwnd)
        except Exception:  # noqa: BLE001
            continue
    return out


def path_is_injectable(path: str) -> bool:
    return bool(path) and path.isascii() and os.path.isabs(path) and os.path.isfile(path) \
        and len(path) < MAX_PATH_CHARS


# ---------------------------------------------------------------------------
# Watcher
# ---------------------------------------------------------------------------
@dataclass
class _State:
    armed: bool = False
    stopped: bool = False
    attempted: bool = False
    processed: set = field(default_factory=set)


class FileDialogAutofill:
    """Watches for EU3's file dialog and fills it once. Never raises out of its thread."""

    def __init__(self, pid: int, path, *, api=None,
                 on_result: Optional[Callable[[AutofillResult], None]] = None,
                 poll_interval: float = 0.2, close_timeout: float = 3.0,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.pid = int(pid)
        self.path = str(path)
        self._api = api
        self.on_result = on_result
        self.poll_interval = float(poll_interval)
        self.close_timeout = float(close_timeout)
        self.clock = clock
        self.sleep = sleep
        self.result: Optional[AutofillResult] = None
        self._state = _State()
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # -- public ------------------------------------------------------------------
    @property
    def api(self):
        if self._api is None:
            self._api = Win32WindowApi()
        return self._api

    @property
    def armed(self) -> bool:
        return self._state.armed

    @property
    def finished(self) -> bool:
        return self._state.stopped or self._state.attempted

    @property
    def processed_windows(self) -> frozenset:
        with self._lock:
            return frozenset(self._state.processed)

    def arm(self) -> None:
        with self._lock:
            self._state.armed = True
        self._wake.set()

    def stop(self) -> None:
        with self._lock:
            self._state.stopped = True
        self._wake.set()

    def start(self, *, armed: bool = False) -> threading.Thread:
        if armed:
            self.arm()
        with self._lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, name="cbps-file-dialog-autofill",
                                                daemon=True)
                self._thread.start()
            return self._thread

    def poll_once(self) -> Optional[AutofillResult]:
        """One scan. Returns the result of an attempt, or None when nothing was done."""
        with self._lock:
            if self._state.stopped or self._state.attempted or not self._state.armed:
                return None
        if not path_is_injectable(self.path):
            return self._conclude(AutofillResult(AutofillOutcome.INVALID_PATH, "path not injectable"))
        api = self.api
        for dialog in process_dialogs(api, self.pid):
            with self._lock:
                if dialog in self._state.processed or self._state.stopped:
                    continue
            edit = find_filename_edit(api, dialog)
            button = find_ok_button(api, dialog)
            if edit is None or button is None:
                continue                     # not a file dialog (message box, ...): never touched
            with self._lock:
                if self._state.stopped or self._state.attempted:
                    return None
                self._state.processed.add(dialog)
                self._state.attempted = True  # one injection per watcher, whatever happens next
            return self._conclude(self._inject(api, dialog, edit, button))
        return None

    # -- internals -------------------------------------------------------------
    def _loop(self) -> None:
        try:
            while not self.finished:
                try:
                    self.poll_once()
                except Exception as exc:  # noqa: BLE001 - stop quietly, user continues by hand
                    log.warning("file dialog autofill stopped: %s", type(exc).__name__)
                    with self._lock:
                        self._state.stopped = True
                    break
                if self.finished:
                    break
                self._wake.wait(self.poll_interval)
                self._wake.clear()
        finally:
            log.debug("file dialog autofill watcher ended")

    def _inject(self, api, dialog: int, edit: int, button: int) -> AutofillResult:
        if not api.set_text(edit, self.path):
            return AutofillResult(AutofillOutcome.SET_TEXT_FAILED, "set text refused")
        readback = api.get_text(edit)
        if readback != self.path:
            return AutofillResult(AutofillOutcome.VERIFY_MISMATCH, "read-back differs")
        with self._lock:
            if self._state.stopped:
                return AutofillResult(AutofillOutcome.CLICK_FAILED, "stopped before confirming")
        before = set(process_dialogs(api, self.pid))
        if not api.press_ok(dialog, button):
            return AutofillResult(AutofillOutcome.CLICK_FAILED, "confirm not delivered")
        deadline = self.clock() + self.close_timeout
        while True:
            if not api.is_window(dialog):
                return AutofillResult(AutofillOutcome.FILLED)
            new = set(process_dialogs(api, self.pid)) - before
            if new:
                return AutofillResult(AutofillOutcome.ERROR_DIALOG, "another dialog appeared")
            if self.clock() >= deadline:
                return AutofillResult(AutofillOutcome.NOT_CLOSED, "dialog stayed open")
            self.sleep(0.05)

    def _conclude(self, result: AutofillResult) -> AutofillResult:
        with self._lock:
            self._state.attempted = True
            first = self.result is None
            if first:
                self.result = result
        if not first:
            return result
        if result.ok:
            log.info("file dialog autofill: filled")
        else:
            log.info("file dialog autofill: %s (%s); manual selection", result.outcome.value,
                     result.detail_internal)
        if self.on_result is not None:
            try:
                self.on_result(result)
            except Exception:  # noqa: BLE001
                log.exception("autofill result callback failed")
        return result


__all__ = [
    "DIALOG_CLASS", "FILENAME_CTRL_ID", "IDOK", "AutofillOutcome", "AutofillResult",
    "Win32WindowApi", "FileDialogAutofill", "find_filename_edit", "find_ok_button",
    "process_dialogs", "path_is_injectable",
]
