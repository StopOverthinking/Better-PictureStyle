"""Safety behaviour of studio/camera_install/eos_hook.EosRpInstaller (review items R-1, R-2, R-6).

No Frida attach, no camera and no EOS Utility 3: the Frida device/session/script are fakes.
Run: python -m unittest app.tests.test_eos_hook_safety
"""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from app.core import registrar

eos_hook = registrar._import_eos_hook()

PID = 4321
NOT_CONFIRMED = "Observe-only write blocking could not be confirmed; detached from EOS Utility 3"


class FakeExports:
    def __init__(self, script):
        self.script = script
        self.setobserveonly_impl = lambda enabled, block: {
            "observeOnly": bool(enabled), "blockWritesInObserveOnly": bool(block)}
        self.disarm_impl = lambda: True
        self.calls = []

    def setobserveonly(self, enabled, block):
        self.calls.append(("setobserveonly", enabled, block))
        return self.setobserveonly_impl(enabled, block)

    def disarm(self):
        self.calls.append(("disarm",))
        return self.disarm_impl()


class FakeScript:
    def __init__(self, ready_on_load=False):
        self.handlers = {}
        self.exports_sync = FakeExports(self)
        self.loaded = False
        self.unload_calls = 0
        self.ready_on_load = ready_on_load

    def on(self, name, cb):
        self.handlers[name] = cb

    def load(self):
        self.loaded = True
        if self.ready_on_load:
            self.handlers["message"]({"type": "send", "payload": {"type": "ready"}}, None)

    def unload(self):
        self.unload_calls += 1


class FakeSession:
    def __init__(self, script):
        self.script = script
        self.handlers = {}
        self.detach_calls = 0

    def on(self, name, cb):
        self.handlers[name] = cb

    def create_script(self, source):
        return self.script

    def detach(self):
        self.detach_calls += 1
        cb = self.handlers.get("detached")
        if cb is not None:               # real Frida reports our own detach too
            cb("application-requested", None)


class FakeDevice:
    def __init__(self, script_factory):
        self.script_factory = script_factory
        self.sessions = []

    def enumerate_processes(self):
        return [SimpleNamespace(pid=PID, name="EOS Utility 3.exe")]

    def attach(self, pid):
        session = FakeSession(self.script_factory())
        self.sessions.append(session)
        return session


class EosHookSafetyBase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(eos_hook, "frida", SimpleNamespace(get_local_device=lambda: None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events = []

    def make(self, script_factory, callback=None, **kwargs):
        installer = eos_hook.EosRpInstaller(event_callback=callback or self.events.append, **kwargs)
        installer.device = FakeDevice(script_factory)
        return installer

    def kinds(self):
        return [e.get("type") for e in self.events]


class ObserveOnlyFailClosedTests(EosHookSafetyBase):
    def _assert_fail_closed(self, configure):
        def factory():
            script = FakeScript()
            configure(script)
            return script
        installer = self.make(factory, observe_only=True)
        started = time.monotonic()
        with self.assertRaises(RuntimeError) as ctx:
            installer.connect(timeout=10.0, launch_if_missing=False)
        self.assertLess(time.monotonic() - started, 3.0, "connect must fail promptly, not time out")
        self.assertEqual(str(ctx.exception), NOT_CONFIRMED)
        self.assertIsNone(installer.session)
        self.assertIsNone(installer.script)
        self.assertEqual(len(installer.device.sessions), 1, "must not retry attaching")
        session = installer.device.sessions[0]
        self.assertEqual(session.script.unload_calls, 1)
        self.assertEqual(session.detach_calls, 1)
        errors = [e for e in self.events if e.get("type") == "frida_error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("setobserveonly", errors[0]["error"])
        kinds = self.kinds()
        self.assertNotIn("observe_only_enabled", kinds)
        self.assertNotIn("attached", kinds)
        # Our own detach (fake fires the callback synchronously) is not a "detached" event.
        self.assertNotIn("detached", kinds)
        self.assertFalse(installer._detached.is_set())
        self.assertTrue(installer._failed.is_set())
        return installer

    def test_setobserveonly_raises(self):
        def configure(script):
            def boom(enabled, block):
                raise RuntimeError("rpc boom")
            script.exports_sync.setobserveonly_impl = boom
        installer = self._assert_fail_closed(configure)
        self.assertIn("rpc boom", next(e for e in self.events if e["type"] == "frida_error")["error"])
        self.assertEqual(installer._hook_error, NOT_CONFIRMED)

    def test_setobserveonly_returns_false(self):
        self._assert_fail_closed(lambda s: setattr(
            s.exports_sync, "setobserveonly_impl",
            lambda e, b: {"observeOnly": False, "blockWritesInObserveOnly": True}))

    def test_setobserveonly_returns_nothing(self):
        self._assert_fail_closed(lambda s: setattr(s.exports_sync, "setobserveonly_impl", lambda e, b: None))

    def test_write_blocking_not_confirmed(self):
        self._assert_fail_closed(lambda s: setattr(
            s.exports_sync, "setobserveonly_impl",
            lambda e, b: {"observeOnly": True, "blockWritesInObserveOnly": False}))

    def test_registrar_collector_closing_installer_mid_attach(self):
        """registrar's _abort_unsafe closes the installer inside the frida_error callback."""
        holder = {}
        collector = registrar._ObservationCollector(on_unsafe=lambda: holder["installer"].close())

        def factory():
            script = FakeScript()
            script.exports_sync.setobserveonly_impl = lambda e, b: (_ for _ in ()).throw(RuntimeError("x"))
            return script
        installer = self.make(factory, callback=collector, observe_only=True)
        holder["installer"] = installer
        started = time.monotonic()
        with self.assertRaises(RuntimeError) as ctx:
            installer.connect(timeout=10.0, launch_if_missing=False)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertEqual(str(ctx.exception), NOT_CONFIRMED)
        self.assertTrue(collector.observe_failed)
        self.assertFalse(collector.attached)
        self.assertFalse(installer._detached.is_set())
        self.assertIsNone(installer.session)
        self.assertIsNone(installer.script)

    def test_observe_only_success_unchanged(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True), observe_only=True)
        script = installer.connect(timeout=5.0, launch_if_missing=False)
        self.assertIs(script, installer.script)
        self.assertEqual(script.exports_sync.calls, [("setobserveonly", True, True)])
        kinds = self.kinds()
        self.assertIn("observe_only_enabled", kinds)
        self.assertIn("attached", kinds)
        self.assertLess(kinds.index("observe_only_enabled"), kinds.index("attached"))
        self.assertNotIn("frida_error", kinds)
        self.assertFalse(installer._failed.is_set())
        self.assertEqual(installer.device.sessions[0].detach_calls, 0)
        self.assertEqual(script.unload_calls, 0)
        installer.close()
        self.assertEqual(script.unload_calls, 1)
        self.assertEqual(installer.device.sessions[0].detach_calls, 1)
        self.assertNotIn("detached", self.kinds())          # close() is our own detach
        self.assertFalse(installer._detached.is_set())

    def test_non_observe_mode_never_calls_setobserveonly(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        script = installer.connect(timeout=5.0, launch_if_missing=False)
        self.assertEqual(script.exports_sync.calls, [])
        self.assertIn("attached", self.kinds())
        installer.close()


class DisarmLockTests(EosHookSafetyBase):
    def test_disarm_rpc_runs_outside_lock(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        installer.connect(timeout=5.0, launch_if_missing=False)
        delivered = threading.Event()

        def rpc_with_concurrent_event():
            # A hook event arriving on Frida's message thread before the RPC reply.
            t = threading.Thread(target=installer._on_message,
                                 args=({"type": "send", "payload": {"type": "late_event"}}, None),
                                 daemon=True)
            t.start()
            t.join(2.0)
            if not t.is_alive():
                delivered.set()
            return True
        installer.script.exports_sync.disarm_impl = rpc_with_concurrent_event

        closer = threading.Thread(target=installer.close, daemon=True)
        closer.start()
        closer.join(5.0)
        self.assertFalse(closer.is_alive(), "close() deadlocked")
        self.assertTrue(delivered.is_set(), "message thread was blocked by the lock during the RPC")
        self.assertIn("late_event", self.kinds())
        self.assertIn("disarmed", self.kinds())
        self.assertFalse(installer.armed)

    def test_disarm_updates_report_status(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        installer.connect(timeout=5.0, launch_if_missing=False)
        installer._report = {"status": "ARMED"}
        installer.armed = True
        with mock.patch.object(installer, "_save_report"):
            installer.disarm()
        self.assertEqual(installer._report["status"], "DISARMED")
        self.assertFalse(installer.armed)
        self.assertEqual(installer.script.exports_sync.calls, [("disarm",)])


class ConnectCleanupTests(EosHookSafetyBase):
    def test_timeout_releases_session_and_allows_retry(self):
        installer = self.make(lambda: FakeScript(ready_on_load=False))
        with self.assertRaises(RuntimeError) as ctx:
            installer.connect(timeout=0.4, launch_if_missing=False)
        self.assertIn("not ready", str(ctx.exception))
        self.assertIsNone(installer.session)
        self.assertIsNone(installer.script)
        first = installer.device.sessions[0]
        self.assertEqual(first.script.unload_calls, 1)
        self.assertEqual(first.detach_calls, 1)
        self.assertFalse(installer._stop.is_set())
        # Same instance can attach again (session was not left behind).
        with self.assertRaises(RuntimeError):
            installer.connect(timeout=0.4, launch_if_missing=False)
        self.assertEqual(len(installer.device.sessions), 2)
        self.assertEqual(installer.device.sessions[1].detach_calls, 1)
        # Timeout release is our own detach: no "detached" event (would misreport
        # "EOS Utility not running" instead of the not-ready classification).
        self.assertNotIn("detached", self.kinds())
        self.assertFalse(installer._detached.is_set())

    def test_late_callback_after_release_is_ignored(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        installer.connect(timeout=5.0, launch_if_missing=False)
        session = installer.device.sessions[0]
        installer.close()
        session.handlers["detached"]("process-terminated", None)    # late, refs already cleared
        self.assertNotIn("detached", self.kinds())
        self.assertFalse(installer._detached.is_set())

    def test_late_callback_after_timeout_release_is_ignored(self):
        installer = self.make(lambda: FakeScript(ready_on_load=False))
        with self.assertRaises(RuntimeError):
            installer.connect(timeout=0.3, launch_if_missing=False)
        installer.device.sessions[0].handlers["detached"]("connection-terminated", None)
        self.assertNotIn("detached", self.kinds())
        self.assertFalse(installer._detached.is_set())

    def test_detached_handler_emits_event_and_clears_references(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        installer.connect(timeout=5.0, launch_if_missing=False)
        session = installer.device.sessions[0]
        installer.armed = True
        session.handlers["detached"]("process-terminated", None)
        detached = [e for e in self.events if e.get("type") == "detached"]
        self.assertEqual(len(detached), 1)
        self.assertEqual(detached[0]["reason"], "process-terminated")
        self.assertTrue(installer._detached.is_set())
        self.assertIsNone(installer.session)
        self.assertIsNone(installer.script)
        self.assertFalse(installer.armed)
        # registrar treats it as a terminal "EOS Utility not running" failure.
        stage, code = registrar.classify_registration_event(detached[0])
        self.assertEqual(stage, registrar.RegistrationStage.FAILED)
        self.assertEqual(code, "eos_utility_not_running")
        installer.close()                                   # nothing left to release
        self.assertEqual(session.detach_calls, 0)
        self.assertEqual(session.script.unload_calls, 0)
        self.assertEqual(self.kinds().count("detached"), 1)  # exactly one, external only

    def test_detached_handler_accepts_reason_only_signature(self):
        installer = self.make(lambda: FakeScript(ready_on_load=True))
        installer.connect(timeout=5.0, launch_if_missing=False)
        installer.device.sessions[0].handlers["detached"]("connection-terminated")
        self.assertEqual(self.events[-1], {**self.events[-1], "type": "detached",
                                           "reason": "connection-terminated"})
        self.assertEqual(self.kinds().count("detached"), 1)


if __name__ == "__main__":
    unittest.main()
