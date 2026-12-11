"""Onboarding building blocks (headless, no camera needed).

- ``probe_camera_connection`` / ``ConnectionProbeRun``: the '준비' readiness check never attaches
  to EOS Utility 3 and never raises.
- ``CompatibilityRun(reuse_incompatible_record=True)``: an earlier INCOMPATIBLE result is shown
  again without a probe (never a pass); ``force_recheck`` always probes.
- Pure view mapping (``prepare_view``, ``action_step_states``, ``content_for_editor``, pill).
- ``CompatPage`` timers: success beat, skip staging, ``stop_all`` prevents any advance.
Run: python -m unittest app.tests.test_onboarding_flow
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import strings_ko  # noqa: E402
from app.core.camera_detect import CameraDetection, CameraIdentity  # noqa: E402
from app.core.compat_cache import CacheKey, CompatibilityCache, CompatibilityStatus  # noqa: E402
from app.core.compat_flow import (  # noqa: E402
    CheckPhase, CompatibilityRun, ConnectionProbeRun, ConnectionState, ConnectionStatus, probe_camera_connection,
)
from app.core.registrar import ProbeOutcome  # noqa: E402
from app.tests.test_compat_ui import MODEL, FIRMWARE, VERIFIED, fake_env, privacy_hits, pump, report  # noqa: E402
from app.ui import compat_banner, onboarding  # noqa: E402
from app.ui.onboarding import CompatPage, PreparePage, action_step_states, prepare_view  # noqa: E402

CAM = CameraIdentity(MODEL, FIRMWARE)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def detection(*cameras, failed=False):
    return lambda: CameraDetection(cameras=tuple(cameras), failed=failed, detail_internal="x")


# ---------------------------------------------------------------------------
class ConnectionProbeTest(unittest.TestCase):
    def probe(self, *, env=None, cameras=(CAM,), failed=False, running=True):
        return probe_camera_connection(env_fn=lambda: env if env is not None else fake_env(),
                                       camera_detector=detection(*cameras, failed=failed),
                                       process_running_fn=lambda: running)

    def test_states(self):
        self.assertEqual(self.probe().state, ConnectionState.READY)
        self.assertTrue(self.probe().ready)
        self.assertEqual(self.probe().camera, CAM)
        self.assertEqual(self.probe(running=False).state, ConnectionState.NEEDS_EU3)
        self.assertEqual(self.probe(cameras=()).state, ConnectionState.WAITING)
        self.assertEqual(self.probe(failed=True).state, ConnectionState.WAITING)
        self.assertIsNone(self.probe(failed=True).camera)
        self.assertEqual(self.probe(cameras=(CAM, CAM)).state, ConnectionState.MULTIPLE)
        missing = self.probe(env=fake_env(installed=False))
        self.assertEqual(missing.state, ConnectionState.EU3_MISSING)
        self.assertFalse(missing.eu3_installed)
        self.assertEqual(missing.camera, CAM)          # still shown in the checklist

    def test_never_raises(self):
        def boom():
            raise OSError("hr=0x80070005")
        status = probe_camera_connection(env_fn=boom, camera_detector=boom, process_running_fn=boom)
        self.assertEqual(status.state, ConnectionState.EU3_MISSING)
        status = probe_camera_connection(env_fn=fake_env, camera_detector=lambda: "garbage",
                                         process_running_fn=boom)
        self.assertEqual(status.state, ConnectionState.WAITING)
        self.assertFalse(status.eu3_running)

    def test_background_run_delivers_once(self):
        got = []
        done = threading.Event()

        def on_finished(status):
            got.append(status)
            done.set()

        run = ConnectionProbeRun(on_finished=on_finished, env_fn=fake_env, camera_detector=detection(CAM),
                                 process_running_fn=lambda: True)
        run.start()
        self.assertTrue(done.wait(3))
        self.assertTrue(run.wait(1))
        self.assertEqual([s.state for s in got], [ConnectionState.READY])
        with self.assertRaises(RuntimeError):
            run.start()

    def test_cancelled_run_does_not_call_back(self):
        gate = threading.Event()
        got = []

        def slow_detector():
            gate.wait(3)
            return CameraDetection(cameras=(CAM,))

        run = ConnectionProbeRun(on_finished=got.append, env_fn=fake_env, camera_detector=slow_detector,
                                 process_running_fn=lambda: True)
        run.start()
        run.cancel()
        gate.set()
        self.assertTrue(run.wait(3))
        self.assertEqual(got, [])
        self.assertTrue(run.cancelled)
        self.assertEqual(run.result.state, ConnectionState.READY)


# ---------------------------------------------------------------------------
class IncompatibleRecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_onb_"))
        self.cache = CompatibilityCache(self.tmp)
        self.probe_calls = []

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_check(self, *, reuse=True, force=False, outcome=CompatibilityStatus.COMPATIBLE):
        def probe_factory(on_phase):
            def probe(snapshot):
                self.probe_calls.append(snapshot)
                return ProbeOutcome(outcome, None if outcome is CompatibilityStatus.COMPATIBLE
                                    else "compat_incompatible")
            return probe
        return CompatibilityRun(cache=self.cache, force_recheck=force, env_fn=fake_env,
                                camera_detector=detection(CAM), probe_factory=probe_factory,
                                reuse_incompatible_record=reuse).run_blocking()

    def record(self, status):
        self.cache.record(CacheKey(MODEL, FIRMWARE, VERIFIED), status)

    def test_recorded_incompatible_is_reused_without_probe(self):
        self.record(CompatibilityStatus.INCOMPATIBLE)
        result = self.run_check()
        self.assertTrue(result.from_record)
        self.assertEqual(result.report.status, CompatibilityStatus.INCOMPATIBLE)
        self.assertEqual(result.report.error_code, "compat_incompatible")
        self.assertFalse(result.report.can_register)
        self.assertFalse(result.report.from_cache)
        self.assertEqual(result.camera, CAM)
        self.assertEqual(self.probe_calls, [])

    def test_force_recheck_probes_and_can_pass(self):
        self.record(CompatibilityStatus.INCOMPATIBLE)
        result = self.run_check(force=True)
        self.assertFalse(result.from_record)
        self.assertEqual(len(self.probe_calls), 1)
        self.assertTrue(result.report.can_register)

    def test_default_keeps_previous_behaviour(self):
        self.record(CompatibilityStatus.INCOMPATIBLE)
        result = self.run_check(reuse=False)
        self.assertFalse(result.from_record)
        self.assertEqual(len(self.probe_calls), 1)

    def test_compatible_record_is_a_cached_pass(self):
        self.record(CompatibilityStatus.COMPATIBLE)
        result = self.run_check()
        self.assertFalse(result.from_record)
        self.assertTrue(result.report.from_cache)
        self.assertTrue(result.report.can_register)
        self.assertEqual(self.probe_calls, [])

    def test_unknown_record_runs_the_check(self):
        self.record(CompatibilityStatus.UNKNOWN)
        result = self.run_check()
        self.assertEqual(len(self.probe_calls), 1)
        self.assertTrue(result.report.can_register)


# ---------------------------------------------------------------------------
class ViewMappingTest(unittest.TestCase):
    def test_prepare_view(self):
        p = strings_ko.PREPARE
        initial = prepare_view(None)
        self.assertEqual((initial.hint, initial.camera.kind), (p["hint_checking"], "checking"))
        waiting = prepare_view(ConnectionStatus(ConnectionState.WAITING, eu3_installed=True))
        self.assertEqual(waiting.hint, p["hint_waiting"])
        self.assertEqual((waiting.installed.kind, waiting.camera.kind, waiting.running.kind), ("ok", "wait", "wait"))
        needs = prepare_view(ConnectionStatus(ConnectionState.NEEDS_EU3, camera=CAM, eu3_installed=True))
        self.assertEqual(needs.hint, p["hint_needs_eu3"])
        self.assertEqual(needs.camera.value, MODEL)
        ready = prepare_view(ConnectionStatus(ConnectionState.READY, camera=CAM, eu3_installed=True,
                                              eu3_running=True))
        self.assertEqual(ready.hint_kind, "ok")
        self.assertEqual(ready.hint, p["hint_ready"].format(model=MODEL))
        missing = prepare_view(ConnectionStatus(ConnectionState.EU3_MISSING))
        self.assertEqual((missing.hint, missing.installed.kind), (p["hint_eu3_missing"], "warn"))
        multiple = prepare_view(ConnectionStatus(ConnectionState.MULTIPLE, eu3_installed=True))
        self.assertEqual((multiple.hint, multiple.camera.value), (p["hint_multiple"], p["value_multiple"]))

    def test_action_steps(self):
        self.assertEqual(action_step_states(CheckPhase.OBSERVE_OPEN_WINDOW), ("active", "active", "idle"))
        self.assertEqual(action_step_states(CheckPhase.OBSERVE_SELECT_FILE), ("done", "done", "active"))
        self.assertEqual(action_step_states(CheckPhase.OBSERVE_SELECT_FILE_AUTO), ("done", "done", "active"))
        for phase in (CheckPhase.DETECTING, CheckPhase.CHECKING, CheckPhase.OBSERVE_CONNECTING):
            self.assertIsNone(action_step_states(phase))

    def test_editor_banner(self):
        self.assertIsNone(compat_banner.content_for_editor(report()))
        self.assertIsNone(compat_banner.content_for_editor(report(from_cache=True)))
        none = compat_banner.content_for_editor(None)
        self.assertEqual(none.title, strings_ko.EDITOR_BANNER["no_camera_title"])
        self.assertTrue(none.can_connect and none.can_dismiss)
        self.assertFalse(none.can_retry)
        bad = compat_banner.content_for_editor(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))
        self.assertEqual((bad.kind, bad.title), ("danger", compat_banner.incompatible_title(
            report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))))
        self.assertTrue(bad.can_connect)
        texts = []
        for status in CompatibilityStatus:
            for code in strings_ko.ERRORS:
                content = compat_banner.content_for_editor(report(status, code))
                if content is not None:
                    texts += [content.title, content.body, content.note]
        self.assertEqual(privacy_hits(texts), [])

    def test_pill_for_seen_camera(self):
        pill = compat_banner.pill_state(None, False, MODEL)
        self.assertEqual((pill.text, pill.color_key), (MODEL, "text_muted"))
        self.assertEqual(compat_banner.pill_state(None, False).text, strings_ko.ENV_INFO["not_connected_value"])
        bad = compat_banner.pill_state(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"), False)
        self.assertEqual(bad.text, strings_ko.COMPAT["status_incompatible"])

    def test_no_cache_jargon_on_screen_strings(self):
        for section in (strings_ko.PREPARE, strings_ko.COMPAT_PAGE, strings_ko.EDITOR_BANNER, strings_ko.STEPS):
            for value in section.values():
                for text in (value if isinstance(value, tuple) else (value,)):
                    if isinstance(text, str):
                        for term in ("캐시", "cache", "WPD", "Frida", "hook", "0x"):
                            self.assertNotIn(term, text)


# ---------------------------------------------------------------------------
class CompatPageTimingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        self.pages = []
        self.advanced = []

    def tearDown(self):
        for page in self.pages:
            page.stop_all()
            page.deleteLater()
        pump(timeout=0.02)

    def page(self, **kw) -> CompatPage:
        page = CompatPage(**kw)
        page.advance_requested.connect(lambda: self.advanced.append(page.mode))
        self.pages.append(page)
        return page

    def test_skip_with_zero_duration_advances_once(self):
        page = self.page(skip_anim_ms=0)
        page.show_skip()
        self.assertEqual(page.skip_progress(), onboarding.SKIP_PROGRESS_MAX)
        self.assertTrue(pump(lambda: self.advanced == ["skip"]))
        pump(timeout=0.1)
        self.assertEqual(self.advanced, ["skip"])

    def test_skip_animation_fills_then_advances(self):
        page = self.page(skip_anim_ms=200)
        page.show_skip()
        self.assertTrue(page.is_animating)
        self.assertTrue(pump(lambda: self.advanced == ["skip"], timeout=2))
        self.assertEqual(page.skip_progress(), onboarding.SKIP_PROGRESS_MAX)
        self.assertFalse(page.is_animating)

    def test_stop_all_prevents_advance(self):
        for show in ("show_skip", "show_success"):
            with self.subTest(show=show):
                page = self.page(skip_anim_ms=80, success_advance_ms=40)
                getattr(page, show)()
                page.stop_all()
                pump(timeout=0.25)
                self.assertEqual(self.advanced, [])
                self.assertFalse(page.is_animating)

    def test_new_state_replaces_pending_advance(self):
        page = self.page(success_advance_ms=60)
        page.show_success()
        page.show_failure(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))
        pump(timeout=0.2)
        self.assertEqual(self.advanced, [])
        self.assertEqual(page.mode, "failure")

    def test_success_beat_and_go_now(self):
        page = self.page(success_advance_ms=60_000)
        page.show_success()
        self.assertFalse(page.go_now_btn.isHidden())
        page.go_now_btn.click()
        self.assertEqual(self.advanced, ["success"])
        self.assertFalse(page.is_animating)

    def test_failure_buttons_and_dedup(self):
        page = self.page()
        page.show_failure(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))
        self.assertFalse(page.retry_btn.isHidden())
        self.assertFalse(page.edit_only_btn.isHidden())
        self.assertTrue(page.go_now_btn.isHidden())
        self.assertTrue(page.cancel_btn.isHidden())
        self.assertFalse(page.body.text().startswith(page.title.text()))
        page.show_failure(None)
        self.assertEqual(page.content.kind, "warn")
        self.assertEqual(privacy_hits(page.visible_texts()), [])

    def test_prepare_page_texts_are_private(self):
        page = PreparePage()
        try:
            for state in ConnectionState:
                page.show_status(ConnectionStatus(state, camera=CAM, eu3_installed=state is not
                                                  ConnectionState.EU3_MISSING, eu3_running=True))
                self.assertEqual(privacy_hits(page.visible_texts()), [])
            page.set_waiting(True)
            self.assertTrue(page.dots.is_active())
            page.set_waiting(False)
            self.assertFalse(page.dots.is_active())
        finally:
            page.deleteLater()


if __name__ == "__main__":
    unittest.main()
