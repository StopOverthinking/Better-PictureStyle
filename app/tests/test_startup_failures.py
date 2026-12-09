"""Startup failures and uncaught exceptions never vanish silently (U-2).

No real message box is ever shown: ``app.main.message_box`` is replaced by a stub.
Run: python -m unittest app.tests.test_startup_failures
"""

from __future__ import annotations

import builtins
import os
import sys
import threading
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import main as app_main  # noqa: E402
from app.core import strings_ko  # noqa: E402

_real_import = builtins.__import__


def _import_failing(name_to_fail: str, exc: BaseException):
    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == name_to_fail:
            raise exc
        return _real_import(name, globals, locals, fromlist, level)
    return fake_import


class _MainCase(unittest.TestCase):
    def setUp(self):
        self.box = mock.Mock(name="message_box")
        for target, value in (("message_box", self.box),
                              ("_configure_logging", mock.Mock()),
                              ("install_exception_hooks", mock.Mock(return_value=(None, None)))):
            patcher = mock.patch.object(app_main, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        acquire = mock.patch.object(app_main.SingleInstance, "acquire", return_value=True)
        acquire.start()
        self.addCleanup(acquire.stop)
        stderr = mock.patch.object(sys, "stderr", None)      # behave like a windowed EXE
        stderr.start()
        self.addCleanup(stderr.stop)


class WindowFactoryImportTest(_MainCase):
    def test_dependency_import_error_is_reported_and_non_zero(self):
        exc = ImportError("DLL load failed while importing QtWidgets", name="PySide6.QtWidgets")
        with mock.patch.object(builtins, "__import__", _import_failing("app.ui.main_window", exc)), \
                self.assertLogs("app.main", level="CRITICAL") as logs:
            code = app_main.main(["app"])
        self.assertEqual(code, app_main.EXIT_STARTUP_FAILED)
        self.assertNotEqual(code, 0)
        self.box.assert_called_once_with(strings_ko.APP["title"], strings_ko.APP["startup_failed"], True)
        joined = "\n".join(logs.output)
        self.assertIn("startup failed", joined)
        self.assertIn("Traceback", joined)
        self.assertIn("DLL load failed", joined)

    def test_module_not_found_for_a_dependency_is_a_failure(self):
        exc = ModuleNotFoundError("No module named 'numpy'", name="numpy")
        with mock.patch.object(builtins, "__import__", _import_failing("app.ui.main_window", exc)), \
                self.assertLogs("app.main", level="CRITICAL"):
            self.assertEqual(app_main._default_window_factory(["app"]), app_main.EXIT_STARTUP_FAILED)
        self.box.assert_called_once()

    def test_non_import_error_during_import_is_a_failure(self):
        exc = OSError("[WinError 126] module could not be found")
        with mock.patch.object(builtins, "__import__", _import_failing("app.ui.main_window", exc)), \
                self.assertLogs("app.main", level="CRITICAL"):
            self.assertEqual(app_main._default_window_factory(["app"]), app_main.EXIT_STARTUP_FAILED)
        self.box.assert_called_once()

    def test_genuinely_missing_ui_module_keeps_old_behaviour(self):
        with mock.patch.dict(sys.modules, {"app.ui.main_window": None}):
            code = app_main._default_window_factory(["app"])
        self.assertEqual(code, 0)
        self.box.assert_not_called()

    def test_genuinely_missing_ui_package_keeps_old_behaviour(self):
        exc = ModuleNotFoundError("No module named 'app.ui'", name="app.ui")
        with mock.patch.object(builtins, "__import__", _import_failing("app.ui.main_window", exc)):
            self.assertEqual(app_main._default_window_factory(["app"]), 0)
        self.box.assert_not_called()

    def test_genuinely_missing_ui_prints_when_console_exists(self):
        import io
        buf = io.StringIO()
        with mock.patch.object(sys, "stderr", buf), mock.patch.dict(sys.modules, {"app.ui.main_window": None}):
            self.assertEqual(app_main._default_window_factory(["app"]), 0)
        self.assertIn("UI is not available", buf.getvalue())


class MainEntryTest(_MainCase):
    def test_factory_exception_is_logged_and_shown(self):
        def boom(_argv):
            raise RuntimeError("window construction failed")
        with mock.patch.object(app_main, "_window_factory", boom), \
                self.assertLogs("app.main", level="CRITICAL") as logs:
            code = app_main.main(["app"])
        self.assertEqual(code, app_main.EXIT_STARTUP_FAILED)
        self.box.assert_called_once()
        self.assertIn("window construction failed", "\n".join(logs.output))

    def test_second_instance_tells_the_user(self):
        factory = mock.Mock(return_value=0)
        with mock.patch.object(app_main.SingleInstance, "acquire", return_value=False), \
                mock.patch.object(app_main, "_window_factory", factory):
            code = app_main.main(["app"])
        self.assertEqual(code, app_main.EXIT_ALREADY_RUNNING)
        factory.assert_not_called()
        self.box.assert_called_once_with(strings_ko.APP["title"], strings_ko.APP["already_running"], False)

    def test_success_path_returns_factory_code_without_dialog(self):
        with mock.patch.object(app_main, "_window_factory", mock.Mock(return_value=0)):
            self.assertEqual(app_main.main(["app"]), 0)
        self.box.assert_not_called()
        app_main._configure_logging.assert_called_once()
        app_main.install_exception_hooks.assert_called_once()

    def test_hook_install_failure_does_not_block_startup(self):
        with mock.patch.object(app_main, "install_exception_hooks", side_effect=RuntimeError("x")), \
                mock.patch.object(app_main, "_window_factory", mock.Mock(return_value=0)):
            self.assertEqual(app_main.main(["app"]), 0)


class LoggingSetupTest(unittest.TestCase):
    def test_logging_setup_failure_never_raises(self):
        from app.core import diagnostics
        with mock.patch.object(diagnostics, "configure_logging", side_effect=PermissionError("denied")), \
                mock.patch.object(sys, "stderr", None):
            app_main._configure_logging()                    # must not raise

    def test_logging_setup_uses_diagnostics(self):
        from app.core import diagnostics
        with mock.patch.object(diagnostics, "configure_logging") as configure:
            app_main._configure_logging()
        configure.assert_called_once_with()

    def test_main_starts_even_if_logging_setup_fails(self):
        from app.core import diagnostics
        box = mock.Mock()
        with mock.patch.object(diagnostics, "configure_logging", side_effect=OSError("read-only")), \
                mock.patch.object(app_main, "install_exception_hooks", mock.Mock()), \
                mock.patch.object(app_main, "message_box", box), \
                mock.patch.object(app_main.SingleInstance, "acquire", return_value=True), \
                mock.patch.object(app_main, "_window_factory", mock.Mock(return_value=0)), \
                mock.patch.object(sys, "stderr", None):
            self.assertEqual(app_main.main(["app"]), 0)
        box.assert_not_called()


class ExceptionHookTest(unittest.TestCase):
    def setUp(self):
        saved = (sys.excepthook, threading.excepthook)

        def restore():
            sys.excepthook, threading.excepthook = saved
        self.addCleanup(restore)
        stderr = mock.patch.object(sys, "stderr", None)
        stderr.start()
        self.addCleanup(stderr.stop)
        self.previous = app_main.install_exception_hooks()

    def test_returns_previous_hooks(self):
        self.assertEqual(len(self.previous), 2)
        self.assertIsNot(sys.excepthook, self.previous[0])
        self.assertIsNot(threading.excepthook, self.previous[1])

    def test_sys_excepthook_logs(self):
        try:
            raise ValueError("slot went wrong")
        except ValueError as exc:
            info = (type(exc), exc, exc.__traceback__)
        with self.assertLogs("app.main", level="CRITICAL") as logs:
            sys.excepthook(*info)
        joined = "\n".join(logs.output)
        self.assertIn("uncaught exception", joined)
        self.assertIn("slot went wrong", joined)
        self.assertIn("Traceback", joined)

    def test_threading_excepthook_logs(self):
        def worker():
            raise RuntimeError("worker went wrong")
        with self.assertLogs("app.main", level="CRITICAL") as logs:
            t = threading.Thread(target=worker, name="file-load")
            t.start()
            t.join(5)
        joined = "\n".join(logs.output)
        self.assertIn("worker went wrong", joined)
        self.assertIn("file-load", joined)

    def test_keyboard_interrupt_is_not_logged_as_crash(self):
        with mock.patch.object(app_main.log, "critical") as critical:
            sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        critical.assert_not_called()

    def test_exception_in_qt_slot_reaches_the_log(self):
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtWidgets import QApplication

        QApplication.instance() or QApplication([])

        class Emitter(QObject):
            fired = Signal()

        def bad_slot():
            raise LookupError("qt slot failure")

        emitter = Emitter()
        emitter.fired.connect(bad_slot)
        with self.assertLogs("app.main", level="CRITICAL") as logs:
            emitter.fired.emit()
        self.assertIn("qt slot failure", "\n".join(logs.output))


class NativeMessageBoxTest(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Win32 only")
    def test_message_box_sets_argtypes_and_never_raises(self):
        fake_user32 = mock.MagicMock()
        with mock.patch("ctypes.WinDLL", return_value=fake_user32) as windll:
            app_main._native_message_box("Title", "본문", True)
        windll.assert_called_once()
        fn = fake_user32.MessageBoxW
        self.assertEqual(len(fn.argtypes), 4)
        args = fn.call_args.args
        self.assertEqual((args[1], args[2]), ("본문", "Title"))
        self.assertTrue(args[3] & app_main._MB_ICONERROR)

    def test_message_box_failure_is_swallowed(self):
        with mock.patch("ctypes.WinDLL", side_effect=OSError("no user32")):
            app_main._native_message_box("Title", "text")   # must not raise

    def test_default_seam_is_the_native_box(self):
        self.assertIs(app_main.message_box, app_main._native_message_box)


if __name__ == "__main__":
    unittest.main()
