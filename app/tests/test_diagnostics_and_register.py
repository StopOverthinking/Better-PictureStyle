"""A3 tests: diagnostics (sanitizing, report ZIP, logging) and RegistrationSession.

No camera, Canon software or Frida needed: EOS Utility 3 is replaced by a fake hook.
Run: python -m unittest app.tests.test_diagnostics_and_register
"""

from __future__ import annotations

import ast
import json
import logging
import os
import re
import shutil
import struct
import tempfile
import threading
import unittest
import zipfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core import diagnostics, pf3_codec as pc, registrar
from app.core.compat_cache import CompatibilityStatus
from app.core.lut_math import Adjustments, LutDocument, identity_lut33
from app.core.registrar import RegistrationSession, RegistrationStage, TERMINAL_STAGES

FAKE_USER, FAKE_HOST = "zorbatest", "ZORBA-PC"
FAKE_ENV = {"USERNAME": FAKE_USER, "COMPUTERNAME": FAKE_HOST}


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="diagreg_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)


# ---------------------------------------------------------------------------
# Diagnostics
# ---------------------------------------------------------------------------
class DiagnosticsTest(TempDirTest):
    def test_sanitize_text(self):
        text = (r"open C:\Users\Alice\secret.pf3 and D:\Photos\file.pf3 via \\server\share\x "
                f"serial=1234567890 user {FAKE_USER} on {FAKE_HOST}")
        with mock.patch.dict(os.environ, FAKE_ENV):
            out = diagnostics.sanitize_text(text)
        for secret in ("Alice", r"C:\Users", r"D:\Photos", "file.pf3", "server", "share",
                       "1234567890", FAKE_USER, FAKE_HOST):
            self.assertNotIn(secret.lower(), out.lower(), f"{secret!r} survived: {out}")
        for token in ("<USER_DIR>", "<PATH>", "serial=<REDACTED>", "<USER>", "<HOST>"):
            self.assertIn(token, out)
        self.assertIn("open", out)  # ordinary words are kept

    def _fake_env(self):
        dll = SimpleNamespace(path=Path(r"C:\Program Files (x86)\Canon\EOS Utility\EU3\EdsCFParse.dll"),
                              arch=32, file_version="1.2.3.4")
        eu3 = SimpleNamespace(root=dll.path.parent, exe=dll.path.parent / "EOS Utility 3.exe",
                              version="3.21.11.2", edscfparse=dll)
        return SimpleNamespace(eu3=eu3, pse=None, python_bits=64)

    def _fake_report(self):
        snapshot = SimpleNamespace(camera_model="EOS R7", camera_firmware="1.4.0",
                                   eos_utility_version="3.21.11.2", serial_number="SN-987654321")
        return SimpleNamespace(status=CompatibilityStatus.COMPATIBLE, from_cache=True, can_register=True,
                               error_code=None, checked_at="2026-12-09T00:00:00+00:00", snapshot=snapshot)

    def test_diagnostic_zip_contents_are_clean(self):
        log_dir = self.tmp / "logs"
        log_dir.mkdir()
        (log_dir / diagnostics.LOG_FILE_NAME).write_text(
            "\n".join([
                r"INFO loaded C:\Users\Alice\Pictures\look.pf3",
                r"INFO saved D:\Work\out.pf3 and \\nas\share\backup.pf3",
                f"INFO camera serial: ABC123XYZ user={FAKE_USER} host={FAKE_HOST}",
            ]) + "\n", encoding="utf-8")
        dst = self.tmp / "out" / "report.zip"
        with mock.patch.dict(os.environ, FAKE_ENV):
            result = diagnostics.create_diagnostic_zip(dst, env=self._fake_env(),
                                                       compat_report=self._fake_report(), log_dir=log_dir)
        self.assertEqual(result, dst)
        self.assertTrue(zipfile.is_zipfile(dst))
        self.assertEqual(list(dst.parent.glob(".*.tmp")), [], "temp file left behind")
        with zipfile.ZipFile(dst) as archive:
            self.assertEqual(sorted(archive.namelist()), ["recent_log.txt", "summary.json"])
            summary_text = archive.read("summary.json").decode("utf-8")
            log_text = archive.read("recent_log.txt").decode("utf-8")
        summary = json.loads(summary_text)
        self.assertEqual(summary["compatibility"]["status"], "compatible")
        self.assertEqual(summary["canon_environment"]["eos_utility"]["version"], "3.21.11.2")
        self.assertIn("INFO", log_text)
        blob = (summary_text + "\n" + log_text).lower()
        # Note: sanitize_text replaces the "C:\Users\<name>" prefix; the remainder of such a path stays.
        forbidden = ["alice", "out.pf3", "nas", "backup.pf3", "abc123xyz",
                     "sn-987654321", "serial_number", "program files", "edscfparse.dll", "c:\\", "d:\\",
                     FAKE_USER, FAKE_HOST]
        try:
            forbidden.append(os.getlogin())
        except OSError:
            pass
        node = diagnostics.platform.node()
        if node and len(node) >= 2:
            forbidden.append(node)
        for secret in forbidden:
            pattern = rf"(?<![a-z0-9]){re.escape(secret.lower())}(?![a-z0-9])"
            self.assertIsNone(re.search(pattern, blob), f"{secret!r} leaked into the report")

    def test_diagnostic_zip_failure_code(self):
        blocker = self.tmp / "not_a_dir"
        blocker.write_text("x", encoding="utf-8")
        with self.assertRaises(diagnostics.DiagnosticError) as ctx:
            diagnostics.create_diagnostic_zip(blocker / "report.zip", env=self._fake_env(), log_dir=self.tmp)
        self.assertEqual(ctx.exception.code, "diagnostics_failed")

    def test_configure_logging_idempotent(self):
        logger = logging.getLogger(diagnostics.ROOT_LOGGER)
        saved_handlers, saved_level = list(logger.handlers), logger.level

        def restore():
            for handler in list(logger.handlers):
                if handler not in saved_handlers:
                    logger.removeHandler(handler)
                    handler.close()
            for handler in saved_handlers:
                if handler not in logger.handlers:
                    logger.addHandler(handler)
            logger.setLevel(saved_level)
        self.addCleanup(restore)

        log_dir = self.tmp / "logs"
        path = diagnostics.configure_logging(log_dir)
        self.assertEqual(path, log_dir / diagnostics.LOG_FILE_NAME)
        self.assertEqual(diagnostics.configure_logging(log_dir), path)
        mine = [h for h in logger.handlers if isinstance(h, RotatingFileHandler)
                and Path(h.baseFilename) == path.resolve()]
        self.assertEqual(len(mine), 1, "configure_logging added a duplicate handler")
        self.assertEqual((mine[0].maxBytes, mine[0].backupCount), (1_000_000, 3))
        logging.getLogger("app.tests.diag").info("hello diagnostics 한글")
        for handler in mine:
            handler.flush()
        self.assertIn("hello diagnostics 한글", path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Registration session (fake EOS Utility 3 hook)
# ---------------------------------------------------------------------------
def synthetic_pf3_bytes() -> bytes:
    data = bytearray(pc.EXPECTED_PF3_SIZE)
    data[0:8] = b"\x00\x00\x30\x00PSP\x00"
    struct.pack_into(">I", data, 8, pc.EXPECTED_PF3_SIZE - 12)
    return bytes(data)


class FakeHook:
    """Stands in for EosRpInstaller: records arming, replays scripted events."""

    def __init__(self, event_callback, events=(), arm_error=None):
        self.event_callback = event_callback
        self.events = list(events)
        self.arm_error = arm_error
        self.armed_with = None
        self.prepared_existed = False
        self.closed = threading.Event()

    def prepare_and_arm(self, pf3_path, slot, style_name, output_dir, launch_eos=True):
        self.armed_with = (Path(pf3_path), slot, style_name, Path(output_dir), launch_eos)
        path = Path(pf3_path)
        self.prepared_existed = path.is_file() and path.stat().st_size == pc.EXPECTED_PF3_SIZE
        if self.arm_error is not None:
            raise self.arm_error
        for event in self.events:
            self.event_callback(event)
        return {"pf3": path, "slot": slot}

    def close(self):
        self.closed.set()


class RegistrationSessionTest(TempDirTest):
    def setUp(self):
        super().setUp()
        src = self.tmp / "source.pf3"
        self.src_bytes = synthetic_pf3_bytes()
        src.write_bytes(self.src_bytes)
        identity = identity_lut33()
        self.doc = LutDocument(path=src, kind="pf3", style_name="Orig", table_a=identity,
                               table_b=identity, raw_bytes=self.src_bytes)
        self.updates = []
        self.hooks: list[FakeHook] = []
        self.waiting_file_ok = False

    def on_update(self, update):
        self.updates.append(update)
        if update.stage is RegistrationStage.WAITING_EU3_FILE:
            path = update.prepared_path
            self.waiting_file_ok = bool(path and path.is_file()
                                        and path.read_bytes() == self.src_bytes)

    def factory(self, events=(), arm_error=None):
        def make(event_callback):
            hook = FakeHook(event_callback, events, arm_error)
            self.hooks.append(hook)
            return hook
        return make

    def session(self, events=(), slot=2, arm_error=None, **kwargs):
        return RegistrationSession(self.doc, Adjustments(), "Orig", slot, self.on_update,
                                   hook_factory=self.factory(events, arm_error), event_timeout=5.0, **kwargs)

    def stages(self):
        return [u.stage for u in self.updates]

    def assert_single_terminal(self, stage, error_code=None):
        terminal = [u for u in self.updates if u.stage in TERMINAL_STAGES]
        self.assertEqual(len(terminal), 1, f"updates: {self.stages()}")
        self.assertEqual((terminal[0].stage, terminal[0].error_code), (stage, error_code))
        self.assertIs(self.updates[-1], terminal[0])

    def assert_cleaned(self, session):
        if session.work_dir is not None:
            self.assertFalse(session.work_dir.exists(), "temp work folder not removed")
        for hook in self.hooks:
            self.assertTrue(hook.closed.is_set(), "hook not detached")

    def test_happy_path(self):
        events = [{"type": "armed"}, {"type": "compiler_validation_pass"},
                  {"type": "compiler_transport_match", "exact": True}, {"type": "install_success"}]
        session = self.session(events)
        self.assertIs(session.run_blocking(), RegistrationStage.DONE)
        self.assertEqual(self.stages(), [RegistrationStage.PREPARING, RegistrationStage.WAITING_EU3_FILE,
                                         RegistrationStage.COMPILED_WAIT_OK, RegistrationStage.REGISTERING,
                                         RegistrationStage.DONE])
        self.assert_single_terminal(RegistrationStage.DONE)
        hook = self.hooks[0]
        prepared, slot, style, _out, launch = hook.armed_with
        self.assertEqual((slot, style, launch), (2, "Orig", False))
        self.assertTrue(hook.prepared_existed)
        self.assertTrue(self.waiting_file_ok, "prepared PF3 missing while waiting for EOS Utility")
        self.assertTrue(str(prepared).isascii())
        self.assertFalse(prepared.exists(), "prepared PF3 not cleaned up")
        self.assert_cleaned(session)
        self.assertTrue(all(u.slot == 2 for u in self.updates))

    def test_cancel_while_waiting(self):
        session = self.session(events=[])
        waiting = threading.Event()
        original = self.on_update

        def on_update(update):
            original(update)
            if update.stage is RegistrationStage.WAITING_EU3_FILE:
                waiting.set()
        session.on_update = on_update
        session.event_timeout = None
        thread = session.start()
        self.assertTrue(waiting.wait(5.0), "session never reached WAITING_EU3_FILE")
        prepared = self.updates[-1].prepared_path
        self.assertTrue(prepared.is_file())
        session.cancel()
        thread.join(5.0)
        self.assertFalse(thread.is_alive(), "session thread did not stop")
        self.assert_single_terminal(RegistrationStage.CANCELLED)
        self.assertFalse(prepared.exists())
        self.assert_cleaned(session)

    def test_cancel_before_start(self):
        session = self.session()
        session.cancel()
        self.assert_single_terminal(RegistrationStage.CANCELLED)
        self.assertEqual(self.hooks, [])

    def test_error_event_mappings(self):
        cases = {
            "hook_error": ([{"type": "hook_error", "component": "parser", "error": "x"}],
                           "canon_software_unusable"),
            "validation_failed": ([{"type": "compiler_validation_failed"}], "register_verify_failed"),
            "transport_mismatch": ([{"type": "compiler_validation_pass"},
                                    {"type": "compiler_transport_match", "exact": False}],
                                   "register_verify_failed"),
            "blocked": ([{"type": "registration_blocked", "reason": "x"}], "register_verify_failed"),
            "disconnect": ([{"type": "install_error", "reason": "Camera disconnected during transfer"}],
                           "camera_disconnected"),
            "generic": ([{"type": "install_error", "reason": "unknown failure"}], "register_failed"),
        }
        for name, (events, code) in cases.items():
            with self.subTest(name):
                self.updates, self.hooks = [], []
                session = self.session(events)
                self.assertIs(session.run_blocking(), RegistrationStage.FAILED)
                self.assert_single_terminal(RegistrationStage.FAILED, code)
                self.assert_cleaned(session)

    def test_arm_failures(self):
        cases = {
            "signature": (RuntimeError("Canon EdsCFParse hook failed: signature"), "canon_software_unusable"),
            "not_ready": (RuntimeError("EOS Utility 3 with parser was not ready"), "eos_utility_not_running"),
            "other": (RuntimeError("EOS Utility hook did not arm"), "register_failed"),
        }
        for name, (error, code) in cases.items():
            with self.subTest(name):
                self.updates, self.hooks = [], []
                session = self.session(arm_error=error)
                session.run_blocking()
                self.assert_single_terminal(RegistrationStage.FAILED, code)
                self.assertNotIn(RegistrationStage.WAITING_EU3_FILE, self.stages())
                self.assert_cleaned(session)

    def test_invalid_slot_rejected(self):
        for slot in (0, 4, -1):
            with self.subTest(slot=slot):
                self.updates, self.hooks = [], []
                session = self.session(slot=slot)
                self.assertIs(session.run_blocking(), RegistrationStage.FAILED)
                self.assertEqual(self.stages(), [RegistrationStage.FAILED])
                self.assert_single_terminal(RegistrationStage.FAILED, "register_verify_failed")
                self.assertEqual(self.hooks, [], "hook must not be created for an invalid slot")

    def test_error_codes_are_catalog_keys(self):
        from app.core import strings_ko
        for event in ({"type": "hook_error"}, {"type": "compiler_validation_failed"},
                      {"type": "install_error", "reason": "device lost"}, {"type": "install_error"},
                      {"type": "detached"}):
            _stage, code = registrar.classify_registration_event(event)
            self.assertIn(code, strings_ko.ERRORS)


# ---------------------------------------------------------------------------
class NoKoreanLiteralsTest(unittest.TestCase):
    HANGUL = re.compile(r"[\uac00-\ud7a3]")

    def test_modules(self):
        for module in (diagnostics, registrar):
            with self.subTest(module=module.__name__):
                tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
                docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
                        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
                korean = [n.value for n in ast.walk(tree)
                          if isinstance(n, ast.Constant) and isinstance(n.value, str)
                          and n.value not in docs and self.HANGUL.search(n.value)]
                self.assertEqual(korean, [], "user-facing text belongs in strings_ko.py")


if __name__ == "__main__":
    unittest.main()
