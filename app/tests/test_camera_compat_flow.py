"""Camera identity detection + read-only observation probe + background compatibility run.

No camera, no EOS Utility 3 and no hook runtime are needed: the observation installer is a fake
that replays the event sequence of studio/camera_install (observe-only mode).
Run: python -m unittest app.tests.test_camera_compat_flow
"""

from __future__ import annotations

import inspect
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core import camera_detect, compat_flow, registrar, strings_ko
from app.core.camera_detect import CameraDetection, CameraIdentity
from app.core.compat_cache import CacheKey, CompatibilityCache, CompatibilityStatus
from app.core.compat_flow import CheckPhase, CompatibilityRun
from app.core.registrar import (
    CompatibilityChecker, ObservationProbe, ObservePhase, ProbeOutcome, TRANSIENT_REASON_CODES,
)

VERIFIED = registrar.VERIFIED_EU3_VERSIONS[0]
MODEL, FIRMWARE = "EOS R7", "1.4.0"
SAFE_SIZE = 83076


def fake_env(version: str | None = VERIFIED, installed: bool = True):
    return SimpleNamespace(eos_utility_installed=installed,
                           eos_utility_version=version if installed else None)


def wait_until(predicate, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class FakeInstaller:
    """Replays eos_hook.EosRpInstaller in observe-only mode.

    connect(): emits observe_only_enabled + attached, then either returns (ready), raises, or
    blocks until close() when ``block_connect`` is set. ``after_ready`` events are emitted from a
    background thread once connect() returned (what EU3 does when the user selects a file).
    """

    instances: list["FakeInstaller"] = []

    def __init__(self, event_callback=None, observe_only=False, block_writes_in_observe_only=True,
                 *, block_writes_event=True, setobserveonly_fails=False, connect_error=None,
                 block_connect=False, attach=True, after_ready=(), after_delay=0.05):
        self.cb = event_callback
        self.kwargs = {"observe_only": observe_only,
                       "block_writes_in_observe_only": block_writes_in_observe_only}
        self.block_writes_event = block_writes_event
        self.setobserveonly_fails = setobserveonly_fails
        self.connect_error = connect_error
        self.block_connect = block_connect
        self.attach = attach
        self.after_ready = list(after_ready)
        self.after_delay = after_delay
        self.closed = threading.Event()
        self.connect_calls: list[dict] = []
        FakeInstaller.instances.append(self)

    def connect(self, timeout=35.0, launch_if_missing=True):
        self.connect_calls.append({"timeout": timeout, "launch_if_missing": launch_if_missing})
        if self.attach:
            if self.setobserveonly_fails:
                self.cb({"type": "frida_error", "error": "setobserveonly failed: boom"})
            else:
                self.cb({"type": "observe_only_enabled", "blockWrites": self.block_writes_event})
            self.cb({"type": "attached", "pid": 4242, "process": "EOS Utility 3.exe"})
        if self.block_connect:
            self.closed.wait(10)
            raise RuntimeError("Camera installation was cancelled")
        if self.closed.is_set():
            raise RuntimeError("Camera installation was cancelled")
        if self.connect_error is not None:
            raise self.connect_error
        if self.after_ready:
            threading.Thread(target=self._replay, daemon=True).start()

    def _replay(self):
        time.sleep(self.after_delay)
        for event in self.after_ready:
            if self.closed.is_set():
                return
            self.cb(dict(event))

    def close(self):
        self.closed.set()


def installer_factory(**options):
    def factory(**kwargs):
        return FakeInstaller(**kwargs, **options)
    return factory


def make_probe(phases=None, running=lambda: True, **options):
    probe_opts = {k: options.pop(k) for k in ("ready_timeout", "observe_window") if k in options}
    return ObservationProbe(
        on_phase=(phases.append if phases is not None else None),
        installer_factory=installer_factory(**options),
        process_running_fn=running,
        poll_interval=0.01, process_poll_interval=0.02,
        **{"ready_timeout": 5.0, "observe_window": 2.0, **probe_opts},
    )


SNAPSHOT = registrar.CameraSnapshot(MODEL, FIRMWARE, VERIFIED)


# ---------------------------------------------------------------------------
class CameraDetectTest(unittest.TestCase):
    def test_normalize_model(self):
        self.assertEqual(camera_detect.normalize_model("Canon EOS R7"), "EOS R7")
        self.assertEqual(camera_detect.normalize_model("", None, "  Canon Inc. EOS R7 "), "EOS R7")
        self.assertEqual(camera_detect.normalize_model("EOS\x00 R7\n"), "EOS R7")
        self.assertEqual(camera_detect.normalize_model("C:\\cam\\x", "\\\\?\\usb#vid_04a9", "EOS R7"), "EOS R7")
        self.assertEqual(camera_detect.normalize_model("", None), "")
        self.assertLessEqual(len(camera_detect.normalize_model("EOS " + "X" * 200)), 48)

    def test_normalize_firmware(self):
        self.assertEqual(camera_detect.normalize_firmware("3-1.4.0"), "1.4.0")
        self.assertEqual(camera_detect.normalize_firmware("1.4.0"), "1.4.0")
        self.assertEqual(camera_detect.normalize_firmware("Firmware Version 1.2.1.5"), "1.2.1.5")
        self.assertEqual(camera_detect.normalize_firmware("V7"), "V7")
        self.assertEqual(camera_detect.normalize_firmware(""), "")
        self.assertEqual(camera_detect.normalize_firmware("C:\\fw\\1.0.0"), "")

    def test_is_canon_device(self):
        self.assertTrue(camera_detect.is_canon_device("Canon Inc.", "EOS R7"))
        self.assertTrue(camera_detect.is_canon_device("", "", "\\\\?\\usb#vid_04a9&pid_3333#x"))
        self.assertFalse(camera_detect.is_canon_device("Apple Inc.", "iPhone", "\\\\?\\usb#vid_05ac"))

    def test_detection_camera_property(self):
        one = CameraIdentity(MODEL, FIRMWARE)
        self.assertIsNone(CameraDetection().camera)
        self.assertEqual(CameraDetection(cameras=(one,)).camera, one)
        self.assertIsNone(CameraDetection(cameras=(one, one)).camera)
        self.assertEqual(CameraDetection(cameras=(one, one)).count, 2)
        self.assertTrue(one.is_complete)
        self.assertFalse(CameraIdentity(MODEL).is_complete)

    def test_read_only_shared_access_and_no_serial(self):
        # GENERIC_READ only (no GENERIC_WRITE bit) and shared read/write so EU3 keeps the device.
        self.assertEqual(camera_detect._GENERIC_READ, 0x80000000)
        self.assertEqual(camera_detect._GENERIC_READ & 0x40000000, 0)
        self.assertEqual(camera_detect._FILE_SHARE_READ_WRITE, 0x3)
        requested = (camera_detect._PID_DEVICE_FIRMWARE, camera_detect._PID_DEVICE_MANUFACTURER,
                     camera_detect._PID_DEVICE_MODEL, camera_detect._PID_DEVICE_FRIENDLY)
        self.assertNotIn(9, requested)  # WPD_DEVICE_SERIAL_NUMBER is never requested
        source = inspect.getsource(camera_detect._WpdReader.device_properties).lower()
        self.assertNotIn("serial", source)
        self.assertNotIn("sendcommand", inspect.getsource(camera_detect).lower().replace(" ", ""))

    def test_identity_has_no_device_id_field(self):
        fields = set(CameraIdentity.__dataclass_fields__)
        self.assertEqual(fields, {"model", "firmware"})

    def test_detect_cameras_timeout_is_fail_closed(self):
        if os.name != "nt":
            self.assertTrue(camera_detect.detect_cameras().failed)
            return
        release = threading.Event()
        with mock.patch.object(camera_detect, "_detect_with_wpd",
                               side_effect=lambda: release.wait(5) or CameraDetection()):
            started = time.monotonic()
            result = camera_detect.detect_cameras(timeout=0.2)
            self.assertLess(time.monotonic() - started, 2.0)
        release.set()
        self.assertTrue(result.failed)
        self.assertEqual(result.cameras, ())

    def test_detect_cameras_never_raises(self):
        if os.name != "nt":
            return
        with mock.patch.object(camera_detect, "_detect_with_wpd", side_effect=OSError("boom")):
            result = camera_detect.detect_cameras(timeout=2)
        self.assertTrue(result.failed)

    def test_live_detection_smoke(self):
        """Real read-only WPD enumeration on this PC (works with or without a camera)."""
        result = camera_detect.detect_cameras(timeout=20)
        self.assertIsInstance(result, CameraDetection)
        if os.name == "nt":
            self.assertFalse(result.failed, result.detail_internal)
        for camera in result.cameras:
            self.assertTrue(camera.model)
            self.assertNotIn("\\", camera.model + camera.firmware)

    def test_process_check(self):
        self.assertIsInstance(camera_detect.is_process_running(), bool)
        self.assertFalse(camera_detect.is_process_running("no-such-process-cbps-test.exe"))
        if os.name == "nt":
            self.assertTrue(camera_detect.is_process_running(Path(os.sys.executable).name))


# ---------------------------------------------------------------------------
class ObservationProbeTest(unittest.TestCase):
    def setUp(self):
        FakeInstaller.instances.clear()

    def test_eu3_not_running_does_not_attach(self):
        probe = make_probe(running=lambda: False)
        outcome = probe(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.UNKNOWN, "eos_utility_not_running"))
        self.assertEqual(FakeInstaller.instances, [])

    def test_happy_path_is_read_only_and_reports_phases(self):
        phases = []
        probe = make_probe(phases, after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}])
        outcome = probe(SNAPSHOT)
        self.assertEqual(outcome.status, CompatibilityStatus.COMPATIBLE)
        self.assertIsNone(outcome.reason_code)
        installer = FakeInstaller.instances[0]
        self.assertEqual(installer.kwargs, {"observe_only": True, "block_writes_in_observe_only": True})
        self.assertFalse(installer.connect_calls[0]["launch_if_missing"])   # never launches EU3
        self.assertTrue(installer.closed.is_set())                         # always detaches
        self.assertEqual(phases, [ObservePhase.CONNECTING, ObservePhase.OPEN_WINDOW, ObservePhase.SELECT_FILE])

    def test_registration_seen_event_also_counts(self):
        probe = make_probe(after_ready=[{"type": "observe_registration_seen", "size": 16744}])
        self.assertEqual(probe(SNAPSHOT).status, CompatibilityStatus.COMPATIBLE)

    def test_write_blocking_not_confirmed_is_never_compatible(self):
        probe = make_probe(block_writes_event=False,
                           after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}])
        outcome = probe(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code), (CompatibilityStatus.UNKNOWN, "compat_unknown"))
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())

    def test_observe_only_failure_detaches_immediately(self):
        probe = make_probe(setobserveonly_fails=True,
                           after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}])
        outcome = probe(SNAPSHOT)
        self.assertNotEqual(outcome.status, CompatibilityStatus.COMPATIBLE)
        self.assertEqual(outcome.reason_code, "compat_unknown")
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())

    def test_unknown_size_is_incompatible(self):
        probe = make_probe(after_ready=[{"type": "observe_compile_seen", "size": 12345}])
        outcome = probe(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))

    def test_bool_or_zero_sizes_are_ignored(self):
        probe = make_probe(observe_window=0.3,
                           after_ready=[{"type": "observe_compile_seen", "size": True},
                                        {"type": "observe_compile_seen", "size": 0}])
        self.assertEqual(probe(SNAPSHOT).reason_code, "compat_observe_timeout")

    def test_no_selection_times_out(self):
        probe = make_probe(observe_window=0.2)
        outcome = probe(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.UNKNOWN, "compat_observe_timeout"))

    def test_registration_window_never_opened(self):
        probe = make_probe(connect_error=RuntimeError("EOS Utility 3 with EdsCFParse/EDSDK was not ready"))
        self.assertEqual(probe(SNAPSHOT).reason_code, "eos_utility_not_ready")

    def test_signature_failure_is_incompatible(self):
        probe = make_probe(connect_error=RuntimeError("Canon EdsCFParse hook failed: x"))
        outcome = probe(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable"))

    def test_hook_error_while_waiting_is_incompatible(self):
        probe = make_probe(after_ready=[{"type": "hook_error", "component": "EDSDK"}])
        self.assertEqual(probe(SNAPSHOT).reason_code, "canon_software_unusable")

    def test_cancel_while_connecting(self):
        probe = make_probe(block_connect=True)
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault("o", probe(SNAPSHOT)))
        worker.start()
        self.assertTrue(wait_until(lambda: FakeInstaller.instances and FakeInstaller.instances[0].connect_calls))
        probe.cancel()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result["o"].reason_code, "compat_cancelled")
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())

    def test_cancel_while_waiting_for_selection(self):
        phases = []
        probe = make_probe(phases, observe_window=10)
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault("o", probe(SNAPSHOT)))
        worker.start()
        self.assertTrue(wait_until(lambda: ObservePhase.SELECT_FILE in phases))
        probe.cancel()
        worker.join(3)
        self.assertEqual(result["o"].reason_code, "compat_cancelled")

    def test_eu3_exit_during_wait(self):
        alive = {"v": True}
        phases = []
        probe = make_probe(phases, running=lambda: alive["v"], observe_window=10)
        result = {}
        worker = threading.Thread(target=lambda: result.setdefault("o", probe(SNAPSHOT)))
        worker.start()
        self.assertTrue(wait_until(lambda: ObservePhase.SELECT_FILE in phases))
        alive["v"] = False
        worker.join(3)
        self.assertEqual(result["o"].reason_code, "eos_utility_not_running")
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())

    def test_installer_creation_failure(self):
        probe = ObservationProbe(installer_factory=mock.Mock(side_effect=ImportError("no runtime")),
                                 process_running_fn=lambda: True)
        self.assertEqual(probe(SNAPSHOT).reason_code, "compat_unknown")

    def test_phase_callback_errors_do_not_break_probe(self):
        def bad(_phase):
            raise ValueError("ui gone")
        probe = ObservationProbe(on_phase=bad, process_running_fn=lambda: True,
                                 installer_factory=installer_factory(
                                     after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}]),
                                 poll_interval=0.01, observe_window=2)
        self.assertEqual(probe(SNAPSHOT).status, CompatibilityStatus.COMPATIBLE)


# ---------------------------------------------------------------------------
class CheckerTransientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_flow_"))
        self.cache = CompatibilityCache(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_transient_outcomes_are_not_cached(self):
        for code in sorted(TRANSIENT_REASON_CODES):
            with self.subTest(code=code):
                checker = CompatibilityChecker(
                    cache=self.cache, env_fn=lambda: fake_env(),
                    probe_fn=lambda s, c=code: ProbeOutcome(CompatibilityStatus.UNKNOWN, c))
                report = checker.check(MODEL, FIRMWARE)
                self.assertFalse(report.can_register)
                self.assertEqual(report.error_code, code)
                self.assertIn(code, strings_ko.ERRORS)
        self.assertIsNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))
        self.assertFalse(self.cache.path.exists())

    def test_transient_failure_keeps_earlier_pass(self):
        ok = CompatibilityChecker(cache=self.cache, env_fn=lambda: fake_env(),
                                  probe_fn=lambda s: ProbeOutcome(CompatibilityStatus.COMPATIBLE))
        self.assertTrue(ok.check(MODEL, FIRMWARE).can_register)
        cancelled = CompatibilityChecker(
            cache=self.cache, env_fn=lambda: fake_env(),
            probe_fn=lambda s: ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_cancelled"))
        self.assertFalse(cancelled.check(MODEL, FIRMWARE, force_recheck=True).can_register)
        self.assertTrue(ok.check(MODEL, FIRMWARE).from_cache)

    def test_blocked_report(self):
        checker = CompatibilityChecker(cache=self.cache, env_fn=lambda: fake_env(installed=False),
                                       probe_fn=lambda s: self.fail("must not probe"))
        self.assertEqual(checker.blocked_report(MODEL, FIRMWARE, "camera_multiple").error_code,
                         "eos_utility_missing")
        checker.env_fn = lambda: fake_env()
        report = checker.blocked_report(MODEL, FIRMWARE, "camera_multiple")
        self.assertEqual((report.status, report.error_code, report.can_register),
                         (CompatibilityStatus.UNKNOWN, "camera_multiple", False))


# ---------------------------------------------------------------------------
class CompatibilityRunTest(unittest.TestCase):
    def setUp(self):
        FakeInstaller.instances.clear()
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_run_"))
        self.cache = CompatibilityCache(self.tmp)
        self.progress: list[CheckPhase] = []
        self.finished: list = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_flow(self, cameras=(CameraIdentity(MODEL, FIRMWARE),), env=None, probe_factory=None,
                 detector=None, force=False, start=False):
        run = CompatibilityRun(
            cache=self.cache, force_recheck=force,
            on_progress=self.progress.append, on_finished=self.finished.append,
            env_fn=(lambda: env if env is not None else fake_env()),
            camera_detector=detector or (lambda: CameraDetection(cameras=tuple(cameras))),
            probe_factory=probe_factory or (lambda on_phase: (lambda snap: self.fail("unexpected probe"))),
        )
        if start:
            run.start()
            return run
        return run.run_blocking()

    def probe_factory(self, **options):
        def factory(on_phase):
            return ObservationProbe(on_phase=on_phase, installer_factory=installer_factory(**options),
                                    process_running_fn=lambda: True, poll_interval=0.01,
                                    process_poll_interval=0.02, ready_timeout=5, observe_window=5)
        return factory

    def test_no_camera(self):
        result = self.run_flow(cameras=())
        self.assertEqual(result.report.error_code, "camera_not_connected")
        self.assertIsNone(result.camera)
        self.assertFalse(result.report.can_register)

    def test_multiple_cameras(self):
        cam = CameraIdentity(MODEL, FIRMWARE)
        self.assertEqual(self.run_flow(cameras=(cam, cam)).report.error_code, "camera_multiple")

    def test_firmware_unreadable(self):
        result = self.run_flow(cameras=(CameraIdentity(MODEL, ""),))
        self.assertEqual(result.report.error_code, "camera_info_unreadable")
        self.assertEqual(result.camera.model, MODEL)

    def test_detector_failure_and_exception(self):
        failed = self.run_flow(detector=lambda: CameraDetection(failed=True, detail_internal="x"))
        self.assertEqual(failed.report.error_code, "camera_info_unreadable")
        raised = self.run_flow(detector=mock.Mock(side_effect=OSError("boom")))
        self.assertEqual(raised.report.error_code, "camera_info_unreadable")
        bogus = self.run_flow(detector=lambda: "not a detection")
        self.assertFalse(bogus.report.can_register)

    def test_eu3_missing_takes_precedence(self):
        result = self.run_flow(env=fake_env(installed=False))
        self.assertEqual((result.report.status, result.report.error_code),
                         (CompatibilityStatus.INCOMPATIBLE, "eos_utility_missing"))

    def test_env_failure_is_fail_closed(self):
        run = CompatibilityRun(cache=self.cache, env_fn=mock.Mock(side_effect=OSError("x")),
                               camera_detector=lambda: CameraDetection(cameras=(CameraIdentity(MODEL, FIRMWARE),)),
                               probe_factory=lambda on_phase: (lambda s: self.fail("no probe")))
        self.assertEqual(run.run_blocking().report.error_code, "eos_utility_missing")

    def test_full_observation_flow(self):
        result = self.run_flow(probe_factory=self.probe_factory(
            after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}]))
        self.assertTrue(result.report.can_register)
        self.assertFalse(result.report.from_cache)
        self.assertEqual(result.camera, CameraIdentity(MODEL, FIRMWARE))
        self.assertEqual(self.progress, [CheckPhase.DETECTING, CheckPhase.CHECKING,
                                         CheckPhase.OBSERVE_CONNECTING, CheckPhase.OBSERVE_OPEN_WINDOW,
                                         CheckPhase.OBSERVE_SELECT_FILE])
        self.assertEqual(len(self.finished), 1)
        # Second run hits the cache: no observation, no EU3 interaction.
        self.progress.clear()
        FakeInstaller.instances.clear()
        cached = self.run_flow()
        self.assertTrue(cached.report.can_register and cached.report.from_cache)
        self.assertEqual(FakeInstaller.instances, [])
        self.assertEqual(self.progress, [CheckPhase.DETECTING, CheckPhase.CHECKING])

    def test_force_recheck_bypasses_cache(self):
        self.run_flow(probe_factory=self.probe_factory(
            after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}]))
        FakeInstaller.instances.clear()
        result = self.run_flow(force=True, probe_factory=self.probe_factory(
            after_ready=[{"type": "observe_compile_seen", "size": SAFE_SIZE}]))
        self.assertTrue(result.report.can_register)
        self.assertFalse(result.report.from_cache)
        self.assertEqual(len(FakeInstaller.instances), 1)

    def test_cancel_during_observation(self):
        run = self.run_flow(probe_factory=self.probe_factory(), start=True)
        self.assertTrue(wait_until(lambda: CheckPhase.OBSERVE_SELECT_FILE in self.progress))
        self.assertTrue(run.is_running)
        run.cancel()
        self.assertTrue(run.wait(3))
        self.assertFalse(run.is_running)
        self.assertEqual(len(self.finished), 1)
        result = self.finished[0]
        self.assertTrue(result.cancelled)
        self.assertEqual(result.report.error_code, "compat_cancelled")
        self.assertFalse(result.report.can_register)
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())
        self.assertIsNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))

    def test_cancel_before_detection(self):
        run = CompatibilityRun(cache=self.cache, env_fn=lambda: fake_env(),
                               camera_detector=lambda: self.fail("must not detect"),
                               on_finished=self.finished.append)
        run.cancel()
        result = run.run_blocking()
        self.assertTrue(result.cancelled)
        self.assertEqual(result.report.error_code, "compat_cancelled")

    def test_start_twice_and_single_delivery(self):
        run = self.run_flow(cameras=(), start=True)
        self.assertTrue(run.wait(3))
        with self.assertRaises(RuntimeError):
            run.start()
        self.assertEqual(len(self.finished), 1)

    def test_unexpected_exception_is_fail_closed(self):
        run = CompatibilityRun(cache=self.cache, env_fn=lambda: fake_env(),
                               on_finished=self.finished.append)
        with mock.patch.object(run, "_run", side_effect=ValueError("bad")):
            result = run.run_blocking()
        self.assertFalse(result.report.can_register)
        self.assertEqual(result.report.error_code, "compat_unknown")

    def test_callback_errors_are_contained(self):
        run = CompatibilityRun(cache=self.cache, env_fn=lambda: fake_env(),
                               camera_detector=lambda: CameraDetection(),
                               on_progress=mock.Mock(side_effect=RuntimeError("ui")),
                               on_finished=mock.Mock(side_effect=RuntimeError("ui")))
        result = run.run_blocking()
        self.assertEqual(result.report.error_code, "camera_not_connected")
        self.assertTrue(run.wait(0))

    def test_every_flow_error_code_is_in_catalog(self):
        codes = {"camera_multiple", "camera_info_unreadable", "compat_cancelled", "compat_observe_timeout",
                 "eos_utility_not_ready", "eos_utility_not_running", "camera_not_connected"}
        self.assertEqual(sorted(codes - set(strings_ko.ERRORS)), [])
        self.assertTrue(set(TRANSIENT_REASON_CODES) <= set(strings_ko.ERRORS))


class NoKoreanLiteralsInFlowModulesTest(unittest.TestCase):
    def test_modules(self):
        import ast
        import re
        hangul = re.compile(r"[\uac00-\ud7a3]")
        for module in (camera_detect, compat_flow):
            with self.subTest(module=module.__name__):
                tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
                docs = {ast.get_docstring(n, clean=False) for n in ast.walk(tree)
                        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef))}
                korean = [n.value for n in ast.walk(tree)
                          if isinstance(n, ast.Constant) and isinstance(n.value, str)
                          and n.value not in docs and hangul.search(n.value)]
                self.assertEqual(korean, [])


if __name__ == "__main__":
    unittest.main()
