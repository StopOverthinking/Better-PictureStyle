"""R-3 / R-5 / R-7: RegistrationSession watchdog, bounded stage waits, frida_error handling.

No camera, EOS Utility 3 or Frida needed: EU3 is replaced by a scripted fake hook and the process
check by an injected function. Timeouts are injected (fractions of a second).
Run: python -m unittest app.tests.test_registration_watchdog
"""

from __future__ import annotations

import shutil
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.core import pf3_codec as pc, registrar, strings_ko
from app.core.lut_math import Adjustments, LutDocument, identity_lut33
from app.core.registrar import RegistrationSession, RegistrationStage, TERMINAL_STAGES

S = RegistrationStage
EU3_PID = 4242
FAST = 0.02           # process poll interval used by the tests


def synthetic_pf3_bytes() -> bytes:
    data = bytearray(pc.EXPECTED_PF3_SIZE)
    data[0:8] = b"\x00\x00\x30\x00PSP\x00"
    struct.pack_into(">I", data, 8, pc.EXPECTED_PF3_SIZE - 12)
    return bytes(data)


class ScriptedHook:
    """Fake EosRpInstaller. connect_mode: 'ok' | 'block' (until close/timeout) | 'slow' (attached, then
    returns after ``slow`` seconds)."""

    def __init__(self, event_callback, events=(), connect_mode="ok", attach=True, slow=0.0):
        self.cb = event_callback
        self.events = list(events)
        self.connect_mode = connect_mode
        self.attach = attach
        self.slow = slow
        self.close_calls = 0
        self.closed = threading.Event()
        self.connecting = threading.Event()

    def connect(self, timeout=35.0, launch_if_missing=True):  # noqa: D401 - fake
        if self.attach:
            self.cb({"type": "attached", "pid": EU3_PID, "process": "EOS Utility 3.exe"})
        self.connecting.set()
        if self.connect_mode == "block":
            if self.closed.wait(timeout):
                raise RuntimeError("Camera installation was cancelled")
            raise RuntimeError("EOS Utility 3 with EdsCFParse/EDSDK was not ready")
        if self.connect_mode == "slow":
            time.sleep(self.slow)
        self.cb({"type": "ready"})

    def prepare_and_arm(self, pf3_path, slot, style_name, output_dir, launch_eos=True):
        if self.closed.is_set():
            raise RuntimeError("Camera installation was cancelled")
        for event in self.events:
            self.cb(event)
        return {"pf3": Path(pf3_path), "slot": slot}

    def emit(self, event):
        self.cb(event)

    def close(self):
        self.close_calls += 1
        self.closed.set()


class Proc:
    """Injected EU3 process check."""

    def __init__(self, running=True):
        self.running = running

    def __call__(self):
        return self.running


class WatchdogTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_regwd_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        src = self.tmp / "source.pf3"
        data = synthetic_pf3_bytes()
        src.write_bytes(data)
        identity = identity_lut33()
        self.doc = LutDocument(path=src, kind="pf3", style_name="Orig", table_a=identity,
                               table_b=identity, raw_bytes=data)
        self.updates = []
        self.hooks: list[ScriptedHook] = []
        self.reached: dict[RegistrationStage, threading.Event] = {s: threading.Event() for s in S}

    def on_update(self, update):
        self.updates.append(update)
        self.reached[update.stage].set()

    def session(self, events=(), hook_opts=None, **kwargs):
        hook_opts = hook_opts or {}

        def factory(event_callback):
            hook = ScriptedHook(event_callback, events, **hook_opts)
            self.hooks.append(hook)
            return hook
        kwargs.setdefault("event_timeout", None)
        kwargs.setdefault("process_poll_interval", FAST)
        return RegistrationSession(self.doc, Adjustments(), "Orig", 2, self.on_update,
                                   hook_factory=factory, **kwargs)

    @property
    def hook(self) -> ScriptedHook:
        return self.hooks[0]

    def wait_stage(self, stage, timeout=3.0):
        self.assertTrue(self.reached[stage].wait(timeout),
                        f"never reached {stage}: {[u.stage for u in self.updates]}")

    def wait_terminal(self, thread, timeout=3.0):
        thread.join(timeout)
        self.assertFalse(thread.is_alive(), f"session still running: {[u.stage for u in self.updates]}")

    def assert_single_terminal(self, stage, error_code=None):
        terminal = [u for u in self.updates if u.stage in TERMINAL_STAGES]
        self.assertEqual(len(terminal), 1, f"updates: {[u.stage for u in self.updates]}")
        self.assertEqual((terminal[0].stage, terminal[0].error_code), (stage, error_code))
        self.assertIs(self.updates[-1], terminal[0])

    def assert_closed_once(self):
        for hook in self.hooks:
            self.assertTrue(hook.closed.wait(2.0), "hook not detached")
            time.sleep(0.05)                      # let any stray second close show up
            self.assertEqual(hook.close_calls, 1, "installer.close() must run exactly once")


# ---------------------------------------------------------------------------
class DetachAndWatchdogTest(WatchdogTestBase):
    def test_detached_event_while_waiting_for_file_fails_promptly(self):
        session = self.session()
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_FILE)
        started = time.monotonic()
        self.hook.emit({"type": "detached", "reason": "process-terminated"})
        self.wait_terminal(thread, 1.0)
        self.assertLess(time.monotonic() - started, 1.0)
        self.assert_single_terminal(S.FAILED, "eos_utility_not_running")
        self.assert_closed_once()

    def test_detached_while_registering_is_unknown_outcome(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True}]
        session = self.session(events)
        thread = session.start()
        self.wait_stage(S.REGISTERING)
        self.hook.emit({"type": "detached", "reason": "process-terminated"})
        self.wait_terminal(thread)
        self.assert_single_terminal(S.FAILED, "register_outcome_unknown")

    def test_detached_during_blocking_connect_interrupts_it(self):
        session = self.session(hook_opts={"connect_mode": "block"}, ready_timeout=30.0)
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_READY)
        self.assertTrue(self.hooks[0].connecting.wait(2.0))
        self.hook.emit({"type": "detached", "reason": "application-requested"})
        self.wait_terminal(thread)
        self.assert_single_terminal(S.FAILED, "eos_utility_not_running")
        self.assert_closed_once()

    def test_watchdog_process_gone_while_waiting_for_file(self):
        proc = Proc(True)
        session = self.session(process_running_fn=proc)
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_FILE)
        proc.running = False
        self.wait_terminal(thread, 2.0)
        self.assert_single_terminal(S.FAILED, "eos_utility_not_running")
        self.assert_closed_once()

    def test_watchdog_process_gone_during_connect(self):
        proc = Proc(True)
        session = self.session(hook_opts={"connect_mode": "block"}, process_running_fn=proc,
                               ready_timeout=30.0)
        thread = session.start()
        self.assertTrue(self.reached[S.WAITING_EU3_READY].wait(3.0))
        self.assertTrue(self.hooks[0].connecting.wait(2.0))
        proc.running = False
        self.wait_terminal(thread, 2.0)
        self.assert_single_terminal(S.FAILED, "eos_utility_not_running")
        self.assert_closed_once()

    def test_watchdog_process_gone_while_registering_is_unknown_outcome(self):
        proc = Proc(True)
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True}]
        session = self.session(events, process_running_fn=proc)
        thread = session.start()
        self.wait_stage(S.REGISTERING)
        proc.running = False
        self.wait_terminal(thread, 2.0)
        self.assert_single_terminal(S.FAILED, "register_outcome_unknown")

    def test_single_failed_process_read_is_not_an_exit(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            return calls["n"] != 2                  # exactly one "not running" read
        events = [{"type": "install_success", "slot": 2}]
        session = self.session(events, hook_opts={"connect_mode": "slow", "slow": 0.15},
                               process_running_fn=flaky)
        self.assertIs(session.run_blocking(), S.DONE)
        self.assert_single_terminal(S.DONE)

    def test_attached_never_reported_fails_early(self):
        session = self.session(hook_opts={"connect_mode": "block", "attach": False},
                               process_running_fn=Proc(True), attach_timeout=0.1, ready_timeout=30.0)
        thread = session.start()
        started = time.monotonic()
        self.wait_terminal(thread, 2.0)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assert_single_terminal(S.FAILED, "eos_utility_attach_failed")
        self.assert_closed_once()

    def test_attached_but_window_not_open_is_not_an_attach_failure(self):
        events = [{"type": "install_success", "slot": 2}]
        session = self.session(events, hook_opts={"connect_mode": "slow", "slow": 0.2},
                               process_running_fn=Proc(True), attach_timeout=0.05)
        self.assertIs(session.run_blocking(), S.DONE)
        self.assert_single_terminal(S.DONE)

    def test_no_attach_check_without_process_check(self):
        # Fakes without an injected process check never get a watchdog (no real EU3 lookup).
        session = self.session(hook_opts={"connect_mode": "block", "attach": False},
                               attach_timeout=0.05, ready_timeout=0.3)
        self.assertIsNone(session._liveness_fn)
        session.run_blocking()
        terminal = self.updates[-1]
        self.assertIs(terminal.stage, S.FAILED)
        # not_ready vs not_running depends on whether a real EU3 happens to run on this PC.
        self.assertIn(terminal.error_code, {"eos_utility_not_running", "eos_utility_not_ready"})


# ---------------------------------------------------------------------------
class StageTimeoutTest(WatchdogTestBase):
    def test_user_wait_stage_timeout(self):
        session = self.session(stage_timeouts={S.WAITING_EU3_FILE: 0.1})
        started = time.monotonic()
        self.assertIs(session.run_blocking(), S.FAILED)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assert_single_terminal(S.FAILED, "register_wait_timeout")
        self.assert_closed_once()

    def test_wait_ok_stage_timeout(self):
        session = self.session([{"type": "compiler_validation_pass"}],
                               stage_timeouts={S.COMPILED_WAIT_OK: 0.1})
        session.run_blocking()
        self.assertIn(S.COMPILED_WAIT_OK, [u.stage for u in self.updates])
        self.assert_single_terminal(S.FAILED, "register_wait_timeout")

    def test_stage_limit_is_absolute_not_reset_by_noise_events(self):
        session = self.session(stage_timeouts={S.WAITING_EU3_FILE: 0.2})
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_FILE)
        for _ in range(6):                         # irrelevant events keep arriving
            self.hook.emit({"type": "stage", "message": "x"})
            time.sleep(0.05)
        self.wait_terminal(thread, 2.0)
        self.assert_single_terminal(S.FAILED, "register_wait_timeout")

    def test_registering_timeout_is_unknown_outcome(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True}]
        session = self.session(events, stage_timeouts={S.REGISTERING: 0.1})
        self.assertIs(session.run_blocking(), S.FAILED)
        self.assertIn(S.REGISTERING, [u.stage for u in self.updates])
        self.assert_single_terminal(S.FAILED, "register_outcome_unknown")
        self.assert_closed_once()

    def test_legacy_event_timeout_in_registering_is_unknown_outcome(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True}]
        session = self.session(events, event_timeout=0.1)
        session.run_blocking()
        self.assert_single_terminal(S.FAILED, "register_outcome_unknown")

    def test_legacy_event_timeout_elsewhere_unchanged(self):
        session = self.session(event_timeout=0.1)
        session.run_blocking()
        self.assert_single_terminal(S.FAILED, "register_failed")

    def test_success_before_limits(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True},
                  {"type": "install_success", "slot": 2}]
        session = self.session(events, process_running_fn=Proc(True),
                               stage_timeouts={S.WAITING_EU3_FILE: 1.0, S.COMPILED_WAIT_OK: 1.0,
                                               S.REGISTERING: 1.0})
        self.assertIs(session.run_blocking(), S.DONE)
        self.assertEqual([u.stage for u in self.updates],
                         [S.PREPARING, S.WAITING_EU3_READY, S.WAITING_EU3_FILE, S.COMPILED_WAIT_OK,
                          S.REGISTERING, S.DONE])
        self.assert_single_terminal(S.DONE)
        self.assert_closed_once()

    def test_production_defaults(self):
        real = RegistrationSession(self.doc, Adjustments(), "Orig", 1, lambda u: None)
        self.assertEqual(real.stage_timeouts[S.REGISTERING], 90.0)
        # User-wait stages have no wall-clock limit (a timeout would unhook EU3 while its window
        # may still accept OK); they opt in only explicitly.
        self.assertIsNone(real.stage_timeouts[S.WAITING_EU3_FILE])
        self.assertIsNone(real.stage_timeouts[S.COMPILED_WAIT_OK])
        self.assertEqual(real.attach_timeout, 15.0)
        from app.core import camera_detect
        self.assertIs(real._liveness_fn, camera_detect.is_process_running)
        self.assertIsNone(real.event_timeout)
        fake = RegistrationSession(self.doc, Adjustments(), "Orig", 1, lambda u: None,
                                   hook_factory=lambda event_callback: None)
        self.assertIsNone(fake._liveness_fn)
        self.assertEqual(fake.stage_timeouts[S.REGISTERING], 90.0)
        for stage in (S.WAITING_EU3_FILE, S.COMPILED_WAIT_OK):
            fake.stage = stage
            self.assertEqual(fake._next_wait(), (None, False), f"{stage} must wait without a limit")
        fake.stage = S.REGISTERING
        timeout, stage_limit = fake._next_wait()
        self.assertTrue(stage_limit)
        self.assertLessEqual(timeout, 90.0)


# ---------------------------------------------------------------------------
class FridaErrorTest(WatchdogTestBase):
    SCRIPT_ERROR = {"type": "frida_error",
                    "error": "{'type': 'error', 'description': 'TypeError: x is null', 'stack': '...'}"}

    def test_script_error_while_waiting_is_fatal(self):
        session = self.session()
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_FILE)
        with self.assertLogs("app.core.registrar", "WARNING"):
            self.hook.emit(self.SCRIPT_ERROR)
            self.wait_terminal(thread)
        self.assert_single_terminal(S.FAILED, "register_hook_error")
        self.assert_closed_once()

    def test_setobserveonly_failure_is_fatal(self):
        session = self.session([{"type": "frida_error", "error": "setobserveonly failed: boom"}])
        with self.assertLogs("app.core.registrar", "WARNING"):
            session.run_blocking()
        self.assert_single_terminal(S.FAILED, "register_hook_error")
        self.assertNotIn(S.WAITING_EU3_FILE, [u.stage for u in self.updates])
        self.assert_closed_once()

    def test_script_error_during_connect_interrupts_it(self):
        session = self.session(hook_opts={"connect_mode": "block"}, ready_timeout=30.0)
        thread = session.start()
        self.assertTrue(self.reached[S.WAITING_EU3_READY].wait(3.0))
        self.assertTrue(self.hooks[0].connecting.wait(2.0))
        with self.assertLogs("app.core.registrar", "WARNING"):
            self.hook.emit(self.SCRIPT_ERROR)
            self.wait_terminal(thread)
        self.assert_single_terminal(S.FAILED, "register_hook_error")
        self.assert_closed_once()

    def test_script_error_while_registering_is_unknown_outcome(self):
        events = [{"type": "compiler_validation_pass"}, {"type": "compiler_transport_match", "exact": True}]
        session = self.session(events)
        thread = session.start()
        self.wait_stage(S.REGISTERING)
        with self.assertLogs("app.core.registrar", "WARNING"):
            self.hook.emit(self.SCRIPT_ERROR)
            self.wait_terminal(thread)
        self.assert_single_terminal(S.FAILED, "register_outcome_unknown")

    def test_console_log_message_is_not_fatal(self):
        events = [{"type": "frida_error", "error": "{'type': 'log', 'level': 'info', 'payload': 'hi'}"},
                  {"type": "install_success", "slot": 2}]
        session = self.session(events)
        self.assertIs(session.run_blocking(), S.DONE)
        self.assert_single_terminal(S.DONE)

    def test_classification(self):
        stage, code = registrar.classify_registration_event(self.SCRIPT_ERROR)
        self.assertEqual((stage, code), (S.FAILED, "register_hook_error"))
        self.assertEqual(registrar.classify_registration_event({"type": "detached", "reason": "x"}),
                         (S.FAILED, "eos_utility_not_running"))


# ---------------------------------------------------------------------------
class CancelCloseOnceTest(WatchdogTestBase):
    def test_cancel_while_waiting_closes_once(self):
        session = self.session(process_running_fn=Proc(True))
        thread = session.start()
        self.wait_stage(S.WAITING_EU3_FILE)
        session.cancel()
        self.wait_terminal(thread)
        self.assert_single_terminal(S.CANCELLED)
        self.assert_closed_once()

    def test_cancel_during_connect_closes_once(self):
        session = self.session(hook_opts={"connect_mode": "block"}, ready_timeout=30.0)
        thread = session.start()
        self.assertTrue(self.reached[S.WAITING_EU3_READY].wait(3.0))
        self.assertTrue(self.hooks[0].connecting.wait(2.0))
        session.cancel()
        self.wait_terminal(thread)
        self.assert_single_terminal(S.CANCELLED)
        self.assert_closed_once()


class NewErrorCodesTest(unittest.TestCase):
    def test_new_codes_have_messages(self):
        for code in ("register_outcome_unknown", "register_wait_timeout", "register_hook_error",
                     "eos_utility_attach_failed"):
            with self.subTest(code=code):
                self.assertIn(code, strings_ko.ERRORS)
                what, todo = strings_ko.ERRORS[code]
                self.assertTrue(what and todo)
        self.assertIn("User Def.", strings_ko.error_message("register_outcome_unknown"))


if __name__ == "__main__":
    unittest.main()
