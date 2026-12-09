"""EOS Utility 3 compiler preload + standard file dialog autofill + their use in the flows.

- ``eu3_preload``: fake instrumentation device (call order, statuses, failures swallowed), the
  script's path rule, and one real end-to-end run against a harmless stand-in process named like
  EU3 (a renamed Python runtime with a renamed system runtime DLL next to it).
- ``file_dialog_autofill``: a fake window tree for every target check / failure branch, plus a
  real in-process Win32 dialog (class ``#32770`` with the standard file-name and OK controls).
- ``RegistrationSession`` / ``ObservationProbe``: preload on ``attached``, autofill only after the
  file was armed (registration) or write blocking was confirmed (observation), stop rules.

No camera and no EOS Utility 3 are needed. Run: python -m unittest app.tests.test_eu3_autofill
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.core import eu3_preload, file_dialog_autofill as fda, registrar
from app.core.eu3_preload import Eu3Preloader, PreloadResult
from app.core.file_dialog_autofill import AutofillOutcome, AutofillResult, FileDialogAutofill
from app.core.lut_math import Adjustments, LutDocument, identity_lut33
from app.core.registrar import (
    AUTOFILL_FILLED, AUTOFILL_MANUAL, AUTOFILL_PRELOAD_FAILED, ObservationProbe, ObservePhase,
    RegistrationSession, RegistrationStage, TERMINAL_STAGES,
)
from app.tests.test_camera_compat_flow import SNAPSHOT, FakeInstaller, installer_factory, wait_until
from app.tests.test_diagnostics_and_register import synthetic_pf3_bytes

EU3_PID = 4321


# ===========================================================================
# eu3_preload
# ===========================================================================
class FakeScript:
    def __init__(self, owner, payload, load_error=None, unload_error=None):
        self.owner = owner
        self.payload = payload
        self.load_error = load_error
        self.unload_error = unload_error
        self.handler = None

    def on(self, signal, handler):
        self.owner.calls.append(("on", signal))
        self.handler = handler

    def load(self):
        self.owner.calls.append(("load",))
        if self.load_error is not None:
            raise self.load_error
        if self.payload is not None:
            self.handler({"type": "send", "payload": dict(self.payload)}, None)

    def unload(self):
        self.owner.calls.append(("unload",))
        if self.unload_error is not None:
            raise self.unload_error


class FakeSession:
    def __init__(self, owner, script):
        self.owner = owner
        self.script = script

    def create_script(self, source):
        self.owner.calls.append(("create_script",))
        self.owner.sources.append(source)
        return self.script

    def detach(self):
        self.owner.calls.append(("detach",))


class FakeDevice:
    def __init__(self, payload=None, attach_error=None, **script_opts):
        self.calls: list[tuple] = []
        self.sources: list[str] = []
        self.payload = payload
        self.attach_error = attach_error
        self.script_opts = script_opts

    def attach(self, pid):
        self.calls.append(("attach", pid))
        if self.attach_error is not None:
            raise self.attach_error
        return FakeSession(self, FakeScript(self, self.payload, **self.script_opts))


def preload_payload(status, path="X:\\EU3\\EdsCFParse.dll"):
    return {"type": "eu3_preload", "status": status, "path": path, "mainPath": "X:\\EU3\\EOS Utility 3.exe"}


class PreloaderFakeDeviceTest(unittest.TestCase):
    def run_preload(self, device, pid=EU3_PID, timeout=2.0):
        results = []
        preloader = Eu3Preloader(device_factory=lambda: device, timeout=timeout, on_result=results.append)
        result = preloader.preload(pid)
        self.assertEqual(results, [result])
        self.assertIs(preloader.result, result)
        self.assertTrue(preloader.wait(0))
        return result

    def test_already_loaded_is_skipped(self):
        device = FakeDevice(preload_payload(eu3_preload.STATUS_ALREADY_LOADED))
        result = self.run_preload(device)
        self.assertEqual(result.status, "already_loaded")
        self.assertTrue(result.ok)
        self.assertEqual(device.calls, [("attach", EU3_PID), ("create_script",), ("on", "message"), ("load",),
                                        ("unload",), ("detach",)])
        self.assertEqual(device.sources, [eu3_preload.PRELOAD_SCRIPT])

    def test_not_loaded_is_loaded(self):
        device = FakeDevice(preload_payload(eu3_preload.STATUS_LOADED))
        result = self.run_preload(device)
        self.assertEqual(result.status, "loaded")
        self.assertTrue(result.ok)
        self.assertEqual(device.calls[-2:], [("unload",), ("detach",)])

    def test_failures_are_swallowed_and_always_detach(self):
        cases = {
            "load_failed": (FakeDevice(preload_payload(eu3_preload.STATUS_LOAD_FAILED)), "load_failed"),
            "wrong_process": (FakeDevice(preload_payload(eu3_preload.STATUS_WRONG_PROCESS)), "wrong_process"),
            "script_error": (FakeDevice({"type": "eu3_preload", "status": "error", "error": "boom"}), "error"),
            "attach_refused": (FakeDevice(attach_error=RuntimeError("access denied")), "failed"),
            "script_load_raises": (FakeDevice(load_error=RuntimeError("script crashed")), "failed"),
            "timeout": (FakeDevice(payload=None), "failed"),
            "unload_raises": (FakeDevice(preload_payload("loaded"), unload_error=RuntimeError("gone")), "loaded"),
        }
        for name, (device, status) in cases.items():
            with self.subTest(name):
                result = self.run_preload(device, timeout=0.2)
                self.assertEqual(result.status, status)
                self.assertEqual(result.ok, status in eu3_preload.SUCCESS_STATUSES)
                if ("attach", EU3_PID) in device.calls and name != "attach_refused":
                    self.assertIn(("detach",), device.calls, "session not detached")
                    self.assertIn(("unload",), device.calls, "script not unloaded")

    def test_device_factory_failure_and_invalid_pid(self):
        def broken():
            raise ImportError("runtime missing")
        result = Eu3Preloader(device_factory=broken).preload(EU3_PID)
        self.assertEqual(result.status, "failed")
        device = FakeDevice(preload_payload("loaded"))
        for pid in (0, -1, None, True, "4321"):
            with self.subTest(pid=pid):
                self.assertEqual(Eu3Preloader(device_factory=lambda: device).preload(pid).status, "failed")
        self.assertEqual(device.calls, [], "must not attach to an invalid pid")

    def test_callback_errors_are_contained(self):
        def bad(_result):
            raise ValueError("ui gone")
        preloader = Eu3Preloader(device_factory=lambda: FakeDevice(preload_payload("loaded")), on_result=bad)
        self.assertEqual(preloader.preload(EU3_PID).status, "loaded")

    def test_background_start(self):
        device = FakeDevice(preload_payload("already_loaded"))
        results = []
        thread = Eu3Preloader(device_factory=lambda: device, on_result=results.append).start(EU3_PID)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual([r.status for r in results], ["already_loaded"])


class PreloadScriptRuleTest(unittest.TestCase):
    """The path rule inside the instrumentation script (executed for real in PreloadRealProcessTest)."""

    def setUp(self):
        self.src = eu3_preload.PRELOAD_SCRIPT

    def test_path_comes_from_main_module_directory(self):
        self.assertIn("Process.mainModule.path", self.src)
        self.assertIn("mainPath.substring(0, cut) + '\\\\' + MODULE_NAME", self.src)
        self.assertIn("var MODULE_NAME = 'EdsCFParse.dll';", self.src)
        self.assertIn("mainPath.lastIndexOf('\\\\')", self.src)     # JS source text: lastIndexOf('\\')
        self.assertIn("var EXPECTED_EXE = 'eos utility 3.exe';", self.src)

    def test_checks_loaded_before_loading(self):
        get_handle = self.src.index("GetModuleHandleW(wide)") if "GetModuleHandleW(wide)" in self.src \
            else self.src.index("getModuleHandleW(wide)")
        load = self.src.index("loadLibraryW(wide)")
        self.assertLess(get_handle, load)
        # LoadLibraryW only in the branch where GetModuleHandleW returned NULL
        branch = self.src[get_handle:load]
        self.assertIn("'already_loaded'", branch)
        self.assertIn("} else {", branch)
        self.assertEqual(len(re.findall(r"LoadLibraryW", self.src)), 1)
        self.assertNotIn("FreeLibrary", self.src)

    def test_no_camera_or_input_apis(self):
        from app.tests.test_packaging_audit import SHOOTING_PATTERNS
        for term in (*SHOOTING_PATTERNS, "EdsSetPropertyData", "SendInput", "mouse_event", "keybd_event"):
            self.assertNotIn(term, self.src)

    def test_sends_exactly_once_even_on_error(self):
        self.assertEqual(self.src.count("send(result)"), 1)
        self.assertIn("catch (error)", self.src)


class PreloadRealProcessTest(unittest.TestCase):
    """Real instrumentation run against a stand-in process named like EOS Utility 3.

    The stand-in is a copy of the Python runtime named ``EOS Utility 3.exe``; next to it a copy of
    the C runtime DLL named ``EdsCFParse.dll`` (harmless to load). Only this child is touched.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_preload_"))
        base = Path(sys.base_prefix)
        self.exe = self.tmp / "EOS Utility 3.exe"
        shutil.copy2(base / "python.exe", self.exe)
        for dll in base.glob("python3*.dll"):
            shutil.copy2(dll, self.tmp / dll.name)
        shutil.copy2(base / "vcruntime140.dll", self.tmp / "EdsCFParse.dll")
        env = dict(os.environ, PYTHONHOME=str(base))
        self.proc = subprocess.Popen([str(self.exe), "-c", "import time; time.sleep(60)"], env=env,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(self._cleanup)
        self.assertTrue(wait_until(lambda: self.proc.poll() is None, 2.0))
        time.sleep(0.5)

    def _cleanup(self):
        if self.proc.poll() is None:
            self.proc.kill()                 # our own stand-in child only
        self.proc.wait(10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_loads_once_then_skips(self):
        expected = os.path.normcase(str(self.tmp / "EdsCFParse.dll"))
        first = Eu3Preloader(timeout=20).preload(self.proc.pid)
        self.assertEqual(first.status, "loaded", first.detail_internal)
        self.assertIn(f"path={expected}", os.path.normcase(first.detail_internal))
        second = Eu3Preloader(timeout=20).preload(self.proc.pid)
        self.assertEqual(second.status, "already_loaded", second.detail_internal)
        self.assertIsNone(self.proc.poll(), "stand-in process must keep running")

    def test_other_process_is_refused(self):
        # A process that is not EOS Utility 3 is never asked to load anything.
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            time.sleep(0.5)
            result = Eu3Preloader(timeout=20).preload(other.pid)
            self.assertEqual(result.status, "wrong_process", result.detail_internal)
        finally:
            other.kill()
            other.wait(10)


# ===========================================================================
# file_dialog_autofill: fake window tree
# ===========================================================================
class FakeWin:
    def __init__(self, hwnd, cls, pid=EU3_PID, ctrl_id=0, visible=True, enabled=True, children=()):
        self.hwnd, self.cls, self.pid, self.ctrl_id = hwnd, cls, pid, ctrl_id
        self.visible, self.enabled = visible, enabled
        self.children = list(children)
        self.text = ""
        self.alive = True


class FakeApi:
    """Window tree + message recorder. ``on_ok`` decides what pressing OK does."""

    def __init__(self, on_ok="close", set_ok=True, readback=None):
        self.wins: dict[int, FakeWin] = {}
        self.top: list[int] = []
        self.on_ok = on_ok
        self.set_ok = set_ok
        self.readback = readback
        self.set_calls: list[tuple[int, str]] = []
        self.ok_calls: list[tuple[int, int]] = []
        self.next_hwnd = 9000

    def add(self, win: FakeWin, top=False) -> FakeWin:
        self.wins[win.hwnd] = win
        if top:
            self.top.append(win.hwnd)
        return win

    def file_dialog(self, hwnd=100, pid=EU3_PID, kind="edit", cls="#32770", ok=True, visible=True,
                    enabled=True):
        """kind: edit (direct Edit 0x47C) | comboex (ComboBoxEx32 -> ComboBox -> Edit) | none."""
        children = []
        if kind == "edit":
            children.append(self.add(FakeWin(hwnd + 1, "Edit", pid, fda.FILENAME_CTRL_ID)).hwnd)
        elif kind == "comboex":
            edit = self.add(FakeWin(hwnd + 3, "Edit", pid, 1001))
            combo = self.add(FakeWin(hwnd + 2, "ComboBox", pid, 1001, children=[edit.hwnd]))
            children.append(self.add(FakeWin(hwnd + 1, "ComboBoxEx32", pid, fda.FILENAME_CTRL_ID,
                                             children=[combo.hwnd])).hwnd)
        if ok:
            children.append(self.add(FakeWin(hwnd + 5, "Button", pid, fda.IDOK)).hwnd)
        return self.add(FakeWin(hwnd, cls, pid, visible=visible, enabled=enabled, children=children), top=True)

    def edit_of(self, dialog: FakeWin) -> FakeWin:
        for h in self.descendants(dialog.hwnd):
            if self.wins[h].cls == "Edit":
                return self.wins[h]
        raise AssertionError("no edit")

    # -- api surface ---------------------------------------------------------------
    def top_level_windows(self):
        return [h for h in self.top if self.wins[h].alive]

    def descendants(self, hwnd):
        out = []
        for child in self.wins[hwnd].children:
            out.append(child)
            out.extend(self.descendants(child))
        return out

    def class_name(self, h):
        return self.wins[h].cls

    def window_pid(self, h):
        return self.wins[h].pid

    def is_visible(self, h):
        return self.wins[h].visible

    def is_enabled(self, h):
        return self.wins[h].enabled

    def is_window(self, h):
        return h in self.wins and self.wins[h].alive

    def control_id(self, h):
        return self.wins[h].ctrl_id

    def dialog_item(self, h, ctrl_id):
        for child in self.wins[h].children:
            if self.wins[child].ctrl_id == ctrl_id:
                return child
        return None

    def set_text(self, h, text):
        self.set_calls.append((h, text))
        if self.set_ok:
            self.wins[h].text = text
        return self.set_ok

    def get_text(self, h):
        return self.readback if self.readback is not None else self.wins[h].text

    def press_ok(self, dialog, button):
        self.ok_calls.append((dialog, button))
        if self.on_ok == "close":
            self.wins[dialog].alive = False
        elif self.on_ok == "error":
            self.add(FakeWin(self.next_hwnd, "#32770", self.wins[dialog].pid), top=True)
            self.next_hwnd += 1
        return self.on_ok != "refused"


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.t += dt


class AutofillFakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_af_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pf3 = self.tmp / "Look_v1.pf3"
        self.pf3.write_bytes(b"x")
        self.results: list[AutofillResult] = []

    def watcher(self, api, path=None, armed=True, **kwargs):
        clock = FakeClock()
        w = FileDialogAutofill(EU3_PID, path or self.pf3, api=api, on_result=self.results.append,
                               clock=clock, sleep=clock.sleep, **kwargs)
        if armed:
            w.arm()
        return w

    def assert_untouched(self, api, watcher):
        self.assertIsNone(watcher.poll_once())
        self.assertEqual(api.set_calls, [])
        self.assertEqual(api.ok_calls, [])
        self.assertEqual(self.results, [])
        self.assertFalse(watcher.finished)

    def test_normal_single_injection_closes_dialog(self):
        for kind in ("edit", "comboex"):
            with self.subTest(kind=kind):
                self.results.clear()
                api = FakeApi()
                dialog = api.file_dialog(kind=kind)
                w = self.watcher(api)
                result = w.poll_once()
                self.assertEqual(result.outcome, AutofillOutcome.FILLED)
                self.assertTrue(result.ok)
                edit = api.edit_of(dialog)
                self.assertEqual(api.set_calls, [(edit.hwnd, str(self.pf3))])
                self.assertEqual(api.ok_calls, [(dialog.hwnd, dialog.hwnd + 5)])
                self.assertEqual(self.results, [result])
                self.assertTrue(w.finished)
                self.assertEqual(w.processed_windows, frozenset({dialog.hwnd}))
                # Session cap: a second file dialog is never touched by the same watcher.
                api.file_dialog(hwnd=200, kind=kind)
                self.assertIsNone(w.poll_once())
                self.assertEqual(len(api.set_calls), 1)
                self.assertEqual(len(api.ok_calls), 1)

    def test_pid_mismatch_is_ignored(self):
        api = FakeApi()
        api.file_dialog(pid=EU3_PID + 1)
        self.assert_untouched(api, self.watcher(api))

    def test_class_mismatch_is_ignored(self):
        for cls in ("#32771", "WindowsForms10.Window.8.app.0.141b42a_r9_ad1", "Edit"):
            with self.subTest(cls=cls):
                api = FakeApi()
                api.file_dialog(cls=cls)
                self.assert_untouched(api, self.watcher(api))

    def test_missing_filename_control_is_ignored(self):
        api = FakeApi()
        dialog = api.file_dialog(kind="none")         # e.g. an EU3 message box: OK button only
        api.add(FakeWin(dialog.hwnd + 7, "Edit", EU3_PID, 1152))   # some other edit, wrong ID
        dialog.children.append(dialog.hwnd + 7)
        self.assert_untouched(api, self.watcher(api))

    def test_missing_ok_button_is_ignored(self):
        api = FakeApi()
        api.file_dialog(ok=False)
        self.assert_untouched(api, self.watcher(api))

    def test_hidden_or_disabled_dialog_is_ignored(self):
        for opts in ({"visible": False}, {"enabled": False}):
            with self.subTest(**opts):
                api = FakeApi()
                api.file_dialog(**opts)
                self.assert_untouched(api, self.watcher(api))

    def test_readback_mismatch_stops_before_ok(self):
        api = FakeApi(readback="C:\\other.pf3")
        dialog = api.file_dialog()
        w = self.watcher(api)
        result = w.poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.VERIFY_MISMATCH)
        self.assertEqual(len(api.set_calls), 1)
        self.assertEqual(api.ok_calls, [], "OK must not be pressed after a read-back mismatch")
        self.assertEqual(self.results, [result])
        # The same HWND (still open) is never handled again.
        self.assertIn(dialog.hwnd, w.processed_windows)
        self.assertIsNone(w.poll_once())
        self.assertEqual(len(api.set_calls), 1)

    def test_set_text_refused_stops(self):
        api = FakeApi(set_ok=False)
        api.file_dialog()
        result = self.watcher(api).poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.SET_TEXT_FAILED)
        self.assertEqual(api.ok_calls, [])

    def test_already_processed_hwnd_is_skipped(self):
        api = FakeApi()
        dialog = api.file_dialog()
        w = self.watcher(api)
        w._state.processed.add(dialog.hwnd)
        self.assert_untouched(api, w)

    def test_waits_until_armed(self):
        api = FakeApi()
        api.file_dialog()
        w = self.watcher(api, armed=False)
        for _ in range(3):
            self.assertIsNone(w.poll_once())
        self.assertEqual((api.set_calls, api.ok_calls, self.results), ([], [], []))
        self.assertFalse(w.armed)
        w.arm()                                  # e.g. after prepare_and_arm (WAITING_EU3_FILE)
        self.assertEqual(w.poll_once().outcome, AutofillOutcome.FILLED)

    def test_dialog_not_closed_within_timeout_stops(self):
        api = FakeApi(on_ok="stay")
        dialog = api.file_dialog()
        w = self.watcher(api, close_timeout=3.0)
        result = w.poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.NOT_CLOSED)
        self.assertEqual(len(api.ok_calls), 1, "OK pressed exactly once")
        self.assertTrue(api.is_window(dialog.hwnd))
        self.assertGreaterEqual(w.clock(), 3.0)
        self.assertLess(w.clock(), 3.2)
        self.assertIsNone(w.poll_once())         # nothing else is ever pressed
        self.assertEqual(len(api.ok_calls), 1)

    def test_error_dialog_stops_without_pressing(self):
        api = FakeApi(on_ok="error")
        api.file_dialog()
        w = self.watcher(api)
        result = w.poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.ERROR_DIALOG)
        self.assertEqual(len(api.ok_calls), 1)
        self.assertIsNone(w.poll_once())
        self.assertEqual(len(api.ok_calls), 1)

    def test_click_refused(self):
        api = FakeApi(on_ok="refused")
        api.file_dialog()
        self.assertEqual(self.watcher(api).poll_once().outcome, AutofillOutcome.CLICK_FAILED)

    def test_stopped_watcher_does_nothing(self):
        api = FakeApi()
        api.file_dialog()
        w = self.watcher(api)
        w.stop()
        self.assertIsNone(w.poll_once())
        self.assertEqual((api.set_calls, api.ok_calls), ([], []))
        self.assertTrue(w.finished)

    def test_invalid_paths_are_never_typed(self):
        bad = self.tmp / "사진.pf3"
        bad.write_bytes(b"x")
        for path in (bad, Path("relative.pf3"), self.tmp / "missing.pf3"):
            with self.subTest(path=str(path)):
                self.results.clear()
                api = FakeApi()
                api.file_dialog()
                result = self.watcher(api, path=path).poll_once()
                self.assertEqual(result.outcome, AutofillOutcome.INVALID_PATH)
                self.assertEqual((api.set_calls, api.ok_calls), ([], []))

    def test_background_thread_reports_once(self):
        api = FakeApi()
        w = FileDialogAutofill(EU3_PID, self.pf3, api=api, on_result=self.results.append, poll_interval=0.01)
        thread = w.start(armed=True)
        time.sleep(0.05)
        self.assertEqual(self.results, [])       # no dialog yet: keeps watching
        api.file_dialog()                        # user clicks EU3's folder icon
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual([r.outcome for r in self.results], [AutofillOutcome.FILLED])

    def test_background_thread_stops_on_stop(self):
        w = FileDialogAutofill(EU3_PID, self.pf3, api=FakeApi(), poll_interval=0.01)
        thread = w.start(armed=True)
        w.stop()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(w.result)

    def test_module_never_synthesizes_input(self):
        source = Path(fda.__file__).read_text(encoding="utf-8")
        for term in ("SendInput", "mouse_event", "keybd_event", "SetCursorPos", "BM_CLICK_EU3",
                     "SetForegroundWindow"):
            self.assertNotIn(term, source)


# ===========================================================================
# file_dialog_autofill: real Win32 dialog in this process
# ===========================================================================
if os.name == "nt":
    from ctypes import wintypes

    _LRESULT = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class NativeDialogHost(threading.Thread):
    """Creates ``#32770`` + Edit(0x47C) + Button(IDOK) on its own UI thread and pumps messages."""

    WS_POPUP, WS_VISIBLE, WS_CHILD = 0x80000000, 0x10000000, 0x40000000
    WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000
    WM_QUIT, WM_COMMAND = 0x0012, 0x0111
    GWLP_WNDPROC = -4

    def __init__(self, close_on_ok: bool):
        super().__init__(daemon=True)
        self.close_on_ok = close_on_ok
        self.ready = threading.Event()
        self.dialog = self.edit = self.button = None
        self.tid = None
        self.ok_seen = 0

    def run(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                      ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      ctypes.c_void_p, wintypes.HINSTANCE, ctypes.c_void_p]
        u.SetWindowLongPtrW.restype = ctypes.c_void_p
        u.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        u.CallWindowProcW.restype = _LRESULT
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                      wintypes.LPARAM]
        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.IsWindow.argtypes = [wintypes.HWND]
        u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        k.GetModuleHandleW.restype = wintypes.HMODULE
        self.tid = k.GetCurrentThreadId()
        hinst = k.GetModuleHandleW(None)
        self.dialog = u.CreateWindowExW(self.WS_EX_TOOLWINDOW | self.WS_EX_NOACTIVATE, "#32770", "Open",
                                        self.WS_POPUP | self.WS_VISIBLE, -32000, -32000, 200, 100,
                                        None, None, hinst, None)
        self.edit = u.CreateWindowExW(0, "Edit", "", self.WS_CHILD | self.WS_VISIBLE, 0, 0, 150, 20,
                                      self.dialog, ctypes.c_void_p(fda.FILENAME_CTRL_ID), hinst, None)
        self.button = u.CreateWindowExW(0, "Button", "Open", self.WS_CHILD | self.WS_VISIBLE, 0, 30, 60, 20,
                                        self.dialog, ctypes.c_void_p(fda.IDOK), hinst, None)
        original = u.SetWindowLongPtrW(self.dialog, self.GWLP_WNDPROC, None)

        def proc(hwnd, msg, wparam, lparam):
            if msg == self.WM_COMMAND and (wparam & 0xFFFF) == fda.IDOK:
                self.ok_seen += 1
                if self.close_on_ok:
                    u.DestroyWindow(hwnd)
                    return 0
            return u.CallWindowProcW(original, hwnd, msg, wparam, lparam)

        self._proc = _WNDPROC(proc)
        u.SetWindowLongPtrW(self.dialog, self.GWLP_WNDPROC, ctypes.cast(self._proc, ctypes.c_void_p))
        self.ready.set()
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))
        if self.dialog and u.IsWindow(self.dialog):
            u.SetWindowLongPtrW(self.dialog, self.GWLP_WNDPROC, original)
            u.DestroyWindow(self.dialog)

    def quit(self):
        u = ctypes.WinDLL("user32")
        u.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        if self.tid:
            u.PostThreadMessageW(self.tid, self.WM_QUIT, 0, 0)
        self.join(5)


class AutofillRealWin32Test(unittest.TestCase):
    def setUp(self):
        self.assertEqual(os.name, "nt", "Track A targets Windows only")
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_af_real_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pf3 = self.tmp / "Look_v1.pf3"
        self.pf3.write_bytes(b"x")
        self.assertTrue(str(self.pf3).isascii())

    def host(self, close_on_ok):
        host = NativeDialogHost(close_on_ok)
        host.start()
        self.assertTrue(host.ready.wait(5), "native dialog was not created")
        self.addCleanup(host.quit)
        return host

    def test_real_dialog_is_filled_verified_and_closed(self):
        host = self.host(close_on_ok=True)
        api = fda.Win32WindowApi()
        pid = os.getpid()
        self.assertIn(host.dialog, fda.process_dialogs(api, pid))
        self.assertEqual(fda.find_filename_edit(api, host.dialog), host.edit)
        self.assertEqual(fda.find_ok_button(api, host.dialog), host.button)
        w = FileDialogAutofill(pid, self.pf3, api=api)
        w.arm()
        result = w.poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.FILLED, result.detail_internal)
        self.assertEqual(host.ok_seen, 1)
        self.assertFalse(api.is_window(host.dialog))

    def test_real_dialog_left_open_is_not_pressed_again(self):
        host = self.host(close_on_ok=False)
        api = fda.Win32WindowApi()
        w = FileDialogAutofill(os.getpid(), self.pf3, api=api, close_timeout=0.4)
        w.arm()
        result = w.poll_once()
        self.assertEqual(result.outcome, AutofillOutcome.NOT_CLOSED)
        self.assertEqual(api.get_text(host.edit), str(self.pf3))     # real WM_GETTEXT read-back
        self.assertIsNone(w.poll_once())
        time.sleep(0.1)
        self.assertEqual(host.ok_seen, 1)

    def test_other_pid_is_never_touched(self):
        host = self.host(close_on_ok=True)
        api = fda.Win32WindowApi()
        w = FileDialogAutofill(os.getpid() + 1, self.pf3, api=api)
        w.arm()
        self.assertIsNone(w.poll_once())
        self.assertEqual(api.get_text(host.edit), "")
        self.assertTrue(api.is_window(host.dialog))
        self.assertEqual(host.ok_seen, 0)


# ===========================================================================
# RegistrationSession: preload on attach, autofill only after arming
# ===========================================================================
class PidHook:
    """Fake EosRpInstaller with connect(): reports ``attached`` with the EU3 PID, like the real one."""

    def __init__(self, event_callback, events=(), arm_error=None, pid=EU3_PID, emit_attached=True):
        self.event_callback = event_callback
        self.events = list(events)
        self.arm_error = arm_error
        self.pid = None
        self._pid = pid
        self.emit_attached = emit_attached
        self.armed = False
        self.closed = threading.Event()

    def connect(self, timeout=35.0, launch_if_missing=True):
        self.pid = self._pid
        if self.emit_attached:
            self.event_callback({"type": "attached", "pid": self._pid, "process": "EOS Utility 3.exe"})
        self.event_callback({"type": "ready"})

    def prepare_and_arm(self, pf3_path, slot, style_name, output_dir, launch_eos=True):
        if self.arm_error is not None:
            raise self.arm_error
        self.armed = True
        for event in self.events:
            self.event_callback(event)
        return {"pf3": Path(pf3_path), "slot": slot}

    def close(self):
        self.closed.set()


class FakeWatcher:
    instances: list["FakeWatcher"] = []

    def __init__(self, pid, path, on_result, outcome=None, session=None):
        self.pid, self.path, self.on_result = pid, Path(path), on_result
        self.outcome = outcome
        self.session = session
        self.started_armed = None
        self.start_stage = None
        self.hook_armed_at_start = None
        self.stopped = threading.Event()
        FakeWatcher.instances.append(self)

    def start(self, armed=False):
        self.started_armed = armed
        if self.session is not None:
            self.start_stage = self.session.stage
            self.hook_armed_at_start = self.session._installer.armed
        if self.outcome is not None:
            self.on_result(AutofillResult(self.outcome))

    def stop(self):
        self.stopped.set()


class RegistrationAutofillTest(unittest.TestCase):
    def setUp(self):
        FakeWatcher.instances.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_regaf_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        src = self.tmp / "source.pf3"
        data = synthetic_pf3_bytes()
        src.write_bytes(data)
        identity = identity_lut33()
        self.doc = LutDocument(path=src, kind="pf3", style_name="Orig", table_a=identity, table_b=identity,
                               raw_bytes=data)
        self.updates = []
        self.preloads: list[int] = []

    def session(self, events=(), preload_ok=True, outcome=None, slot=2, hook_opts=None, autofill=True):
        hook_opts = hook_opts or {}
        holder = {}

        def hook_factory(event_callback):
            return PidHook(event_callback, events, **hook_opts)

        def preload_fn(pid, on_result=None):
            self.preloads.append(pid)
            if on_result is not None:
                on_result(PreloadResult("loaded" if preload_ok else "load_failed"))

        def autofill_factory(pid, path, on_result):
            return FakeWatcher(pid, path, on_result, outcome, holder["session"])

        session = RegistrationSession(self.doc, Adjustments(), "Orig", slot, self.updates.append,
                                      hook_factory=hook_factory, event_timeout=5.0, preload_fn=preload_fn,
                                      autofill_factory=autofill_factory if autofill else None)
        holder["session"] = session
        return session

    def stages(self):
        return [u.stage for u in self.updates]

    def test_happy_path_preloads_then_fills_after_arming(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True},
                  {"type": "install_success", "slot": 2}]
        session = self.session(events, outcome=AutofillOutcome.FILLED)
        self.assertIs(session.run_blocking(), RegistrationStage.DONE)
        self.assertEqual(self.preloads, [EU3_PID], "preload once, for the attached EU3 PID")
        self.assertEqual(len(FakeWatcher.instances), 1)
        watcher = FakeWatcher.instances[0]
        self.assertEqual(watcher.pid, EU3_PID)
        self.assertTrue(watcher.started_armed)
        self.assertIs(watcher.start_stage, RegistrationStage.WAITING_EU3_FILE)
        self.assertTrue(watcher.hook_armed_at_start, "autofill must start only after prepare_and_arm")
        self.assertTrue(str(watcher.path).isascii())
        self.assertEqual(watcher.path.name, "Orig.pf3")
        self.assertTrue(watcher.stopped.is_set(), "watcher not stopped after the compiler took the file")
        filled = [u for u in self.updates if u.autofill == AUTOFILL_FILLED]
        self.assertEqual([u.stage for u in filled], [RegistrationStage.WAITING_EU3_FILE])
        self.assertEqual(self.stages()[-1], RegistrationStage.DONE)
        self.assertFalse(self.updates[-1].slot_mismatch)
        self.assertEqual(len([u for u in self.updates if u.stage in TERMINAL_STAGES]), 1)

    def test_preload_failure_is_reported_while_waiting_for_window(self):
        session = self.session([{"type": "install_success", "slot": 2}], preload_ok=False)
        session.run_blocking()
        hints = [u for u in self.updates if u.autofill == AUTOFILL_PRELOAD_FAILED]
        self.assertEqual([u.stage for u in hints], [RegistrationStage.WAITING_EU3_READY])
        waiting_file = [u for u in self.updates if u.stage is RegistrationStage.WAITING_EU3_FILE]
        self.assertTrue(waiting_file)
        self.assertIsNone(waiting_file[0].autofill, "preload hint must not leak into the next step")

    def test_autofill_failure_falls_back_to_manual(self):
        for outcome in (AutofillOutcome.VERIFY_MISMATCH, AutofillOutcome.NOT_CLOSED, AutofillOutcome.ERROR_DIALOG):
            with self.subTest(outcome=outcome):
                self.updates.clear()
                FakeWatcher.instances.clear()
                session = self.session([{"type": "install_success", "slot": 2}], outcome=outcome)
                self.assertIs(session.run_blocking(), RegistrationStage.DONE)
                manual = [u for u in self.updates if u.autofill == AUTOFILL_MANUAL]
                self.assertEqual([u.stage for u in manual], [RegistrationStage.WAITING_EU3_FILE])

    def test_no_autofill_when_arm_fails(self):
        session = self.session(hook_opts={"arm_error": RuntimeError("EOS Utility hook did not arm")})
        session.run_blocking()
        self.assertEqual(self.stages()[-1], RegistrationStage.FAILED)
        self.assertEqual(FakeWatcher.instances, [])
        self.assertEqual(self.preloads, [EU3_PID])

    def test_unknown_pid_means_manual(self):
        session = self.session([{"type": "install_success", "slot": 2}],
                               hook_opts={"pid": None, "emit_attached": False})
        session.run_blocking()
        self.assertEqual(self.preloads, [])
        self.assertEqual(FakeWatcher.instances, [])
        self.assertIn(AUTOFILL_MANUAL, [u.autofill for u in self.updates])

    def test_cancel_stops_watcher(self):
        session = self.session(events=[])
        session.event_timeout = None
        waiting = threading.Event()
        session.on_update = lambda u: (self.updates.append(u),
                                       waiting.set() if u.stage is RegistrationStage.WAITING_EU3_FILE else None)
        thread = session.start()
        self.assertTrue(waiting.wait(5))
        self.assertTrue(wait_until(lambda: FakeWatcher.instances, 2))
        session.cancel()
        thread.join(5)
        self.assertTrue(FakeWatcher.instances[0].stopped.is_set())
        self.assertEqual(self.stages()[-1], RegistrationStage.CANCELLED)

    def test_late_autofill_result_after_terminal_is_dropped(self):
        session = self.session([{"type": "install_success", "slot": 2}])
        session.run_blocking()
        count = len(self.updates)
        FakeWatcher.instances[0].on_result(AutofillResult(AutofillOutcome.FILLED))
        session._on_preload_result(PreloadResult("failed"))
        self.assertEqual(len(self.updates), count)

    def test_slot_mismatch_is_flagged_on_done(self):
        session = self.session([{"type": "install_success", "slot": 3}], slot=1)
        session.run_blocking()
        done = self.updates[-1]
        self.assertEqual((done.stage, done.slot, done.registered_slot), (RegistrationStage.DONE, 1, 3))
        self.assertTrue(done.slot_mismatch)

    def test_real_runtime_defaults(self):
        real = RegistrationSession(self.doc, Adjustments(), "Orig", 1, lambda u: None)
        self.assertIs(real.preload_fn, registrar._default_preload_fn)
        self.assertIs(real.autofill_factory, registrar._default_autofill_factory)
        fake = RegistrationSession(self.doc, Adjustments(), "Orig", 1, lambda u: None,
                                   hook_factory=lambda event_callback: None)
        self.assertIsNone(fake.preload_fn)
        self.assertIsNone(fake.autofill_factory)


# ===========================================================================
# ObservationProbe: preload after write blocking, optional autofill
# ===========================================================================
class ObservationAutofillTest(unittest.TestCase):
    def setUp(self):
        FakeInstaller.instances.clear()
        FakeWatcher.instances.clear()
        self.phases: list[ObservePhase] = []
        self.preloads: list[int] = []

    def probe(self, source=None, outcome=None, **installer_opts):
        def preload_fn(pid, on_result=None):
            self.preloads.append(pid)

        def autofill_factory(pid, path, on_result):
            self.copy_seen = Path(path).read_bytes() if Path(path).is_file() else None
            return FakeWatcher(pid, path, on_result, outcome)

        return ObservationProbe(on_phase=self.phases.append, installer_factory=installer_factory(**installer_opts),
                                process_running_fn=lambda: True, poll_interval=0.01, process_poll_interval=0.02,
                                ready_timeout=5.0, observe_window=1.0, preload_fn=preload_fn,
                                autofill_source=source, autofill_factory=autofill_factory)

    def test_preload_after_write_blocking_confirmed(self):
        outcome = self.probe(after_ready=[{"type": "observe_compile_seen", "size": 83076}])(SNAPSHOT)
        self.assertEqual(outcome.status.value, "compatible")
        self.assertEqual(self.preloads, [4242])
        self.assertEqual(self.phases, [ObservePhase.CONNECTING, ObservePhase.OPEN_WINDOW, ObservePhase.SELECT_FILE])

    def test_no_preload_without_write_blocking(self):
        for opts in ({"block_writes_event": False}, {"setobserveonly_fails": True}):
            with self.subTest(**opts):
                self.preloads.clear()
                outcome = self.probe(**opts)(SNAPSHOT)
                self.assertNotEqual(outcome.status.value, "compatible")
                self.assertEqual(self.preloads, [])
                self.assertEqual(FakeWatcher.instances, [])

    def test_autofill_with_open_pf3_copy(self):
        data = synthetic_pf3_bytes()
        probe = self.probe(source=lambda: data, after_ready=[{"type": "observe_compile_seen", "size": 83076}])
        outcome = probe(SNAPSHOT)
        self.assertEqual(outcome.status.value, "compatible")
        self.assertEqual(self.phases[-1], ObservePhase.SELECT_FILE_AUTO)
        self.assertEqual(len(FakeWatcher.instances), 1)
        watcher = FakeWatcher.instances[0]
        self.assertEqual(watcher.pid, 4242)
        self.assertTrue(watcher.started_armed)
        self.assertTrue(str(watcher.path).isascii())
        self.assertEqual(self.copy_seen, data, "autofill must use an exact temporary copy")
        self.assertTrue(watcher.stopped.is_set())
        self.assertFalse(watcher.path.exists(), "temporary copy not removed")
        self.assertTrue(FakeInstaller.instances[0].kwargs["observe_only"])
        self.assertTrue(FakeInstaller.instances[0].kwargs["block_writes_in_observe_only"])

    def test_no_or_invalid_document_means_manual_pick(self):
        for source in (lambda: None, lambda: b"not a pf3", lambda: (_ for _ in ()).throw(RuntimeError("x"))):
            with self.subTest(source=source):
                self.phases.clear()
                FakeWatcher.instances.clear()
                self.probe(source=source, after_ready=[{"type": "observe_compile_seen", "size": 83076}])(SNAPSHOT)
                self.assertEqual(self.phases[-1], ObservePhase.SELECT_FILE)
                self.assertEqual(FakeWatcher.instances, [])

    def test_autofill_failure_switches_to_manual_guidance(self):
        data = synthetic_pf3_bytes()
        outcome = self.probe(source=lambda: data, outcome=AutofillOutcome.NOT_CLOSED)(SNAPSHOT)
        self.assertEqual(outcome.reason_code, "compat_observe_timeout")
        self.assertEqual(self.phases[-2:], [ObservePhase.SELECT_FILE_AUTO, ObservePhase.SELECT_FILE])

    def test_real_runtime_defaults(self):
        real = ObservationProbe()
        self.assertIs(real.preload_fn, registrar._default_preload_fn)
        self.assertIs(real.autofill_factory, registrar._default_autofill_factory)
        fake = ObservationProbe(installer_factory=installer_factory())
        self.assertIsNone(fake.preload_fn)
        self.assertIsNone(fake.autofill_factory)


class NoUiTextInNewModulesTest(unittest.TestCase):
    def test_no_korean_literals(self):
        import ast
        hangul = re.compile(r"[가-힣]")
        for module in (eu3_preload, fda):
            with self.subTest(module=module.__name__):
                tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
                docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
                        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))}
                korean = [n.value for n in ast.walk(tree)
                          if isinstance(n, ast.Constant) and isinstance(n.value, str)
                          and n.value not in docs and hangul.search(n.value)]
                self.assertEqual(korean, [], "user-facing text belongs in strings_ko.py")


if __name__ == "__main__":
    unittest.main()
