"""Main window camera detection / compatibility UI states (headless, no camera needed).

Covers the guided flow: '준비' (camera wait, single-flight polling, no attach), '호환성 확인'
(EOS Utility 3 guidance, success auto-advance, skip staging for a verified camera, recorded
INCOMPATIBLE stays fail-closed, cancel / retry / edit-only), '픽처스타일 선택 및 조정' (register
button fail-closed, editor banner, refresh), step 3 '등록', closeEvent cleanup of timers /
animations / workers, register dialog stages and on-screen privacy.
Run: python -m unittest app.tests.test_compat_ui
"""

from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel  # noqa: E402

from app.core import lut_math, strings_ko  # noqa: E402
from app.core.camera_detect import CameraDetection, CameraIdentity  # noqa: E402
from app.core.compat_cache import CacheKey, CompatibilityCache, CompatibilityStatus  # noqa: E402
from app.core.compat_flow import (  # noqa: E402
    CheckPhase, CompatibilityRun, CompatibilityRunResult, ConnectionProbeRun, ConnectionState, ConnectionStatus,
)
from app.core.registrar import (  # noqa: E402
    AUTOFILL_FILLED, AUTOFILL_MANUAL, AUTOFILL_PRELOAD_FAILED, VERIFIED_EU3_VERSIONS, CameraSnapshot,
    CompatibilityReport, ObservationProbe, RegistrationStage, RegistrationUpdate, registration_guide_step,
)
from app.tests.test_camera_compat_flow import FakeInstaller, installer_factory  # noqa: E402
from app.tests.test_lut_math import cube_from_fn, write_cube  # noqa: E402
from app.tests.test_ui_privacy import BANNED_REGEXES, BANNED_TERMS  # noqa: E402
from app.ui import compat_banner, main_window, onboarding  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.register_dialog import RegisterDialog  # noqa: E402

VERIFIED = VERIFIED_EU3_VERSIONS[0]
MODEL, FIRMWARE = "EOS R7", "1.4.0"
SECRET_DETAIL = "hr=0x80070005 EdsCFParse.dll frida hook vtable C:\\Users\\someone\\x"


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def pump(predicate=lambda: False, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    QApplication.processEvents()
    return predicate()


def fake_env(installed: bool = True):
    eu3 = SimpleNamespace(version=VERIFIED) if installed else None
    return SimpleNamespace(eu3=eu3, eos_utility_installed=installed,
                           eos_utility_version=VERIFIED if installed else None)


def report(status=CompatibilityStatus.COMPATIBLE, code=None, from_cache=False, model=MODEL, fw=FIRMWARE):
    ok = status is CompatibilityStatus.COMPATIBLE
    return CompatibilityReport(status=status, from_cache=from_cache and ok, can_register=ok,
                               snapshot=CameraSnapshot(model, fw, VERIFIED),
                               error_code=None if ok else code, checked_at="2026-12-09T00:00:00+00:00")


def run_result(rep, camera=CameraIdentity(MODEL, FIRMWARE), cancelled=False):
    return CompatibilityRunResult(rep, fake_env(), camera, cancelled=cancelled)


class FakeRun:
    def __init__(self, force_recheck, on_progress, on_finished):
        self.force_recheck = force_recheck
        self.on_progress = on_progress
        self.on_finished = on_finished
        self.started = self.cancelled = False
        self.wait_calls = []

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        return True

    # helpers: deliver from a worker thread like the real run does
    def emit_progress(self, phase):
        t = threading.Thread(target=self.on_progress, args=(phase,))
        t.start()
        t.join()

    def finish(self, result):
        t = threading.Thread(target=self.on_finished, args=(result,))
        t.start()
        t.join()


class FakeFactory:
    def __init__(self):
        self.runs: list[FakeRun] = []

    def __call__(self, force_recheck, on_progress, on_finished):
        run = FakeRun(force_recheck, on_progress, on_finished)
        self.runs.append(run)
        return run

    @property
    def last(self) -> FakeRun:
        return self.runs[-1]


def screen_texts(widget) -> list[str]:
    """Every text a user can see or hover on visible labels/buttons (and the widget tooltips)."""
    out = []
    for w in [widget, *widget.findChildren(QLabel), *widget.findChildren(QAbstractButton)]:
        if w is not widget and not w.isVisibleTo(widget):
            continue
        text = w.text() if hasattr(w, "text") else ""
        if text:
            out.append(text)
        if w.toolTip():
            out.append(w.toolTip())
    return out


def privacy_hits(texts) -> list[str]:
    joined = "\n".join(texts)
    hits = [term for term in BANNED_TERMS if term in joined]
    hits += [m.group(0) for regex in BANNED_REGEXES for m in regex.finditer(joined)]
    for code in strings_ko.ERRORS:          # raw error codes must never reach the screen
        if code in joined and "_" in code:
            hits.append(code)
    if SECRET_DETAIL in joined or "detail_internal" in joined:
        hits.append("detail")
    return hits


class TempDirMixin:
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cbps_ui_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_doc(self) -> lut_math.LutDocument:
        path = write_cube(self.tmp / "look.cube", cube_from_fn(9, lambda r, g, b: (r, g, b)), title="Look")
        return lut_math.load_lut_document(path)


# ---------------------------------------------------------------------------
class BannerMappingTest(unittest.TestCase):
    def test_phase_content(self):
        for phase in CheckPhase:
            content = compat_banner.content_for_phase(phase)
            self.assertTrue(content.can_cancel)
            self.assertFalse(content.can_retry)
        self.assertEqual(compat_banner.content_for_phase(CheckPhase.OBSERVE_OPEN_WINDOW).kind, "action")
        self.assertEqual(compat_banner.content_for_phase(CheckPhase.OBSERVE_OPEN_WINDOW).body,
                         strings_ko.COMPAT["phase_open_window"])
        self.assertEqual(compat_banner.content_for_phase(CheckPhase.OBSERVE_SELECT_FILE).body,
                         strings_ko.COMPAT["phase_select_file"])
        auto = compat_banner.content_for_phase(CheckPhase.OBSERVE_SELECT_FILE_AUTO)
        self.assertEqual((auto.kind, auto.body), ("action", strings_ko.COMPAT["phase_select_file_auto"]))
        self.assertEqual(compat_banner.content_for_phase(CheckPhase.DETECTING).kind, "info")

    def test_guidance_names_the_eu3_actions(self):
        open_window = strings_ko.COMPAT["phase_open_window"]
        self.assertIn("[픽처 스타일 파일 등록]", open_window)
        self.assertIn("[카메라 설정]", open_window)
        select = strings_ko.COMPAT["phase_select_file"]
        self.assertIn("아무 .pf3 파일을 한 번 선택", select)
        self.assertIn("아무것도 기록되지 않", select)
        auto = strings_ko.COMPAT["phase_select_file_auto"]
        self.assertIn("폴더 아이콘", auto)
        self.assertIn("자동으로 확인", auto)
        self.assertIn("아무것도 기록되지 않", auto)
        # The compiler preload removed the "pick the same file twice" step from every guidance.
        for text in (open_window, select, auto, *strings_ko.REGISTER["guide_steps"]):
            self.assertNotIn("한 번 더", text)
            self.assertNotIn("두 번", text)

    def test_report_content(self):
        ok = compat_banner.content_for_report(report())
        self.assertEqual((ok.kind, ok.body, ok.can_retry), ("ok", "", False))
        cached = compat_banner.content_for_report(report(from_cache=True))
        self.assertEqual(cached.body, strings_ko.COMPAT["cached"])
        bad = compat_banner.content_for_report(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))
        self.assertEqual(bad.kind, "danger")
        self.assertTrue(bad.can_retry)
        unknown = compat_banner.content_for_report(report(CompatibilityStatus.UNKNOWN, "compat_observe_timeout"))
        self.assertEqual((unknown.kind, unknown.body),
                         ("warn", strings_ko.error_message("compat_observe_timeout")))
        self.assertEqual(compat_banner.content_for_report(None).kind, "warn")

    def test_incompatible_title_names_the_cause(self):
        c = strings_ko.COMPAT
        bad = CompatibilityStatus.INCOMPATIBLE
        camera = compat_banner.content_for_report(report(bad, "compat_incompatible"))
        self.assertEqual(camera.title, c["incompatible_camera"].format(model=MODEL))
        self.assertIn(MODEL, camera.title)
        self.assertNotIn(camera.title, camera.body)        # the body explains, it does not repeat
        unnamed = compat_banner.content_for_report(report(bad, "compat_incompatible", model=""))
        self.assertEqual(unnamed.title, c["incompatible_camera_unnamed"])
        for code in ("canon_software_unusable", "eos_utility_missing"):
            with self.subTest(code=code):
                software = compat_banner.content_for_report(report(bad, code))
                self.assertEqual(software.title, c["incompatible_software"])
                self.assertNotIn(MODEL, software.title)
        other = compat_banner.content_for_report(report(bad, "unexpected"))
        self.assertEqual(other.title, c["incompatible"])   # cause not known: stays generic
        pill = compat_banner.pill_state(report(bad, "compat_incompatible"), False)
        self.assertTrue(pill.tooltip.startswith(camera.title))

    def test_pill_state(self):
        self.assertEqual(compat_banner.pill_state(None, True).text, strings_ko.COMPAT["status_checking"])
        self.assertEqual(compat_banner.pill_state(report(), False).text, MODEL)
        self.assertEqual(compat_banner.pill_state(report(), False).color_key, "ok")
        self.assertEqual(compat_banner.pill_state(
            report(CompatibilityStatus.UNKNOWN, "camera_not_connected", model="", fw=""), False).text,
            strings_ko.ENV_INFO["not_connected_value"])
        self.assertEqual(compat_banner.pill_state(
            report(CompatibilityStatus.UNKNOWN, "compat_cancelled"), False).text,
            strings_ko.COMPAT["status_unknown"])
        self.assertEqual(compat_banner.pill_state(
            report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"), False).color_key, "danger_text")

    def test_register_block_reason(self):
        self.assertEqual(compat_banner.register_block_reason(False, False, report()),
                         strings_ko.FILE["no_file_selected"])
        self.assertEqual(compat_banner.register_block_reason(True, True, report()),
                         strings_ko.COMPAT["register_blocked_checking"])
        self.assertEqual(compat_banner.register_block_reason(True, False, report()), "")
        reason = compat_banner.register_block_reason(
            True, False, report(CompatibilityStatus.UNKNOWN, "eos_utility_not_running"))
        self.assertIn(strings_ko.error_message("eos_utility_not_running"), reason)

    def test_all_banner_contents_are_private(self):
        contents = [compat_banner.content_for_phase(p) for p in CheckPhase]
        contents.append(compat_banner.content_for_cancelling())
        for status in CompatibilityStatus:
            for code in strings_ko.ERRORS:
                contents.append(compat_banner.content_for_report(report(status, code)))
        texts = [t for c in contents for t in (c.title, c.body, c.note)]
        self.assertEqual(privacy_hits(texts), [])


# ---------------------------------------------------------------------------
class FakeProbe:
    """Connection probe double: the test decides when (and with what) it finishes."""

    def __init__(self, on_finished):
        self.on_finished = on_finished
        self.started = self.cancelled = False
        self.wait_calls = []

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def wait(self, timeout=None):
        self.wait_calls.append(timeout)
        return True

    def finish(self, status):
        t = threading.Thread(target=self.on_finished, args=(status,))
        t.start()
        t.join()


class FakeProbeFactory:
    def __init__(self):
        self.runs: list[FakeProbe] = []

    def __call__(self, on_finished):
        probe = FakeProbe(on_finished)
        self.runs.append(probe)
        return probe

    @property
    def last(self) -> FakeProbe:
        return self.runs[-1]


CAM = CameraIdentity(MODEL, FIRMWARE)


def conn(state, camera=CAM, installed=True, running=None) -> ConnectionStatus:
    if running is None:
        running = state is ConnectionState.READY
    return ConnectionStatus(state, env=fake_env(installed), camera=camera, eu3_installed=installed,
                            eu3_running=running)


READY = conn(ConnectionState.READY)


class _WindowCase(TempDirMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def setUp(self):
        super().setUp()
        self.factory = FakeFactory()
        self.probes = FakeProbeFactory()
        self._wins = []
        self.win = self.make_window()

    def tearDown(self):
        for win in self._wins:
            win.close()
            win.deleteLater()
        pump(timeout=0.05)
        super().tearDown()

    def make_window(self, **overrides) -> MainWindow:
        options = dict(compat_run_factory=self.factory, connection_probe_factory=self.probes, env=fake_env(),
                       poll_interval_ms=60, min_prepare_ms=0, skip_anim_ms=150, success_advance_ms=80)
        options.update(overrides)
        win = MainWindow(**options)
        self._wins.append(win)
        return win

    def show_and_probe(self) -> FakeProbe:
        self.win.show()
        self.assertTrue(pump(lambda: bool(self.probes.runs)))
        return self.probes.last

    def reach_compat(self) -> FakeRun:
        """Page 0 -> camera + EOS Utility 3 ready -> page 1 with a running check."""
        self.show_and_probe().finish(READY)
        self.assertTrue(pump(lambda: bool(self.factory.runs)))
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)
        return self.factory.last

    def finish_check(self, rep, **kwargs) -> None:
        self.factory.last.finish(run_result(rep, **kwargs))
        self.assertTrue(pump(lambda: not self.win.is_checking))


# ---------------------------------------------------------------------------
class PreparePageFlowTest(_WindowCase):
    def test_app_starts_on_prepare_step(self):
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(self.win.active_step, 0)
        self.assertEqual(self.win._step_labels[0].objectName(), "StepActive")
        self.assertEqual([lbl.objectName() for lbl in self.win._step_labels[1:]], ["StepIdle"] * 3)
        self.assertEqual(self.win.step_label_texts(), list(strings_ko.STEPS["titles"]))
        texts = self.win._prepare_page.visible_texts()
        self.assertIn(strings_ko.PREPARE["heading"], texts)
        self.assertIn(strings_ko.PREPARE["instruction"], texts)
        self.assertIn(strings_ko.PREPARE["button_skip"], texts)
        self.win.load_document(self.make_doc())
        self.assertFalse(self.win._register_btn.isEnabled())

    def test_polling_is_single_flight_and_only_on_prepare(self):
        probe = self.show_and_probe()
        self.assertTrue(probe.started)
        self.assertTrue(self.win.is_polling)
        self.assertTrue(self.win._prepare_page.dots.is_active())
        pump(timeout=0.3)                                   # several poll ticks while in flight
        self.assertEqual(len(self.probes.runs), 1)
        self.assertEqual(self.factory.runs, [])             # no compatibility run (no attach) yet
        probe.finish(conn(ConnectionState.WAITING, camera=None))
        self.assertTrue(pump(lambda: len(self.probes.runs) == 2))   # next tick starts a new one
        self.assertEqual(self.win._prepare_page.hint.text(), strings_ko.PREPARE["hint_waiting"])
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)

    def test_camera_without_running_eu3_shows_guidance(self):
        self.show_and_probe().finish(conn(ConnectionState.NEEDS_EU3))
        self.assertTrue(pump(lambda: self.win._prepare_page.hint.text() == strings_ko.PREPARE["hint_needs_eu3"]))
        self.assertEqual(self.win._prepare_page.row_camera.value.text(), MODEL)
        self.assertEqual(self.win._prepare_page.row_running.kind, "wait")
        self.assertEqual(self.win._status_text.text(), MODEL)        # seen, not verified
        pump(timeout=0.2)
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(self.factory.runs, [])
        self.win.load_document(self.make_doc())
        self.assertFalse(self.win._register_btn.isEnabled())

    def test_eu3_missing_and_multiple_cameras(self):
        probe = self.show_and_probe()
        probe.finish(conn(ConnectionState.EU3_MISSING, camera=None, installed=False))
        self.assertTrue(pump(lambda: self.win._prepare_page.hint.text() == strings_ko.PREPARE["hint_eu3_missing"]))
        self.assertEqual(self.win._prepare_page.row_installed.kind, "warn")
        self.assertTrue(pump(lambda: len(self.probes.runs) == 2))
        self.probes.last.finish(conn(ConnectionState.MULTIPLE, camera=None))
        self.assertTrue(pump(lambda: self.win._prepare_page.hint.text() == strings_ko.PREPARE["hint_multiple"]))
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(privacy_hits(screen_texts(self.win)), [])

    def test_ready_moves_to_compat_check(self):
        run = self.reach_compat()
        self.assertTrue(run.started)
        self.assertFalse(run.force_recheck)
        self.assertEqual(self.win.active_step, 1)
        self.assertFalse(self.win.is_polling)
        self.assertFalse(self.win._prepare_page.dots.is_active())
        self.assertEqual(self.win._compat_page.mode, "checking")
        self.assertEqual(self.win._compat_page.model_lbl.text(), MODEL)
        self.assertEqual(self.win._status_text.text(), strings_ko.COMPAT["status_checking"])
        self.assertFalse(self.win._recheck_btn.isEnabled())
        pump(timeout=0.2)
        self.assertEqual(len(self.probes.runs), 1)          # polling stopped on page leave

    def test_ready_at_startup_keeps_prepare_visible_briefly(self):
        win = self.win = self.make_window(min_prepare_ms=250)
        self.show_and_probe().finish(READY)
        pump(timeout=0.05)
        self.assertEqual(win.current_page, main_window.PAGE_PREPARE)
        self.assertIn(MODEL, win._prepare_page.hint.text())
        self.assertTrue(pump(lambda: win.current_page == main_window.PAGE_COMPAT, timeout=2))

    def test_ready_then_disconnected_does_not_advance(self):
        win = self.win = self.make_window(min_prepare_ms=400)
        self.show_and_probe().finish(READY)
        self.assertTrue(pump(lambda: len(self.probes.runs) == 2))
        self.probes.last.finish(conn(ConnectionState.WAITING, camera=None))
        pump(timeout=0.6)
        self.assertEqual(win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(self.factory.runs, [])

    def test_manual_recheck_button_probes_now(self):
        self.show_and_probe()
        self.win._prepare_page.recheck_btn.click()          # in flight -> no overlap
        self.assertEqual(len(self.probes.runs), 1)
        self.win._poll_timer.stop()
        self.probes.last.finish(conn(ConnectionState.WAITING, camera=None))
        self.assertTrue(pump(lambda: not self.win.is_probing))
        self.win._prepare_page.recheck_btn.click()
        self.assertEqual(len(self.probes.runs), 2)
        self.win._recheck_btn.click()                       # top refresh on page 0 = same (in flight)
        self.assertEqual(len(self.probes.runs), 2)

    def test_skip_without_camera_is_fail_closed_and_can_return(self):
        probe = self.show_and_probe()
        self.win.load_document(self.make_doc())
        self.win._prepare_page.skip_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_EDITOR)
        self.assertEqual(self.win.active_step, 2)
        self.assertFalse(self.win.is_polling)
        self.assertTrue(probe.cancelled)
        self.assertIsNone(self.win._compat_report)
        self.assertFalse(self.win._register_btn.isEnabled())
        self.assertTrue(self.win._save_btn.isEnabled())
        banner = self.win._compat_banner
        self.assertTrue(banner.isVisible())
        self.assertEqual(banner.content.title, strings_ko.EDITOR_BANNER["no_camera_title"])
        self.assertTrue(banner.connect_btn.isVisible())
        self.assertEqual(self.factory.runs, [])
        self.assertEqual(privacy_hits(screen_texts(self.win)), [])
        # A late probe result must not pull the user back.
        probe.finish(READY)
        pump(timeout=0.1)
        self.assertEqual(self.win.current_page, main_window.PAGE_EDITOR)
        banner.connect_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(self.win.active_step, 0)
        self.assertTrue(self.win.is_polling)
        self.assertEqual(len(self.probes.runs), 2)

    def test_no_auto_polling_when_disabled(self):
        probes = FakeProbeFactory()
        win = self.make_window(auto_check=False, connection_probe_factory=probes)
        win.show()
        pump(timeout=0.15)
        self.assertEqual(probes.runs, [])
        self.assertFalse(win.is_polling)
        self.assertEqual(win.current_page, main_window.PAGE_PREPARE)


# ---------------------------------------------------------------------------
class CompatPageFlowTest(_WindowCase):
    def test_first_time_check_guides_eu3_then_advances(self):
        run = self.reach_compat()
        self.win.load_document(self.make_doc())
        page = self.win._compat_page
        run.emit_progress(CheckPhase.OBSERVE_OPEN_WINDOW)
        self.assertTrue(pump(lambda: page.steps_box.isVisible()))
        self.assertEqual(page.content.kind, "action")
        self.assertEqual([n.objectName() for n in page.step_nums],
                         ["StepNumActive", "StepNumActive", "StepNumIdle"])
        self.assertTrue(page.cancel_btn.isVisible())
        run.emit_progress(CheckPhase.OBSERVE_SELECT_FILE_AUTO)
        self.assertTrue(pump(lambda: page.step_nums[2].objectName() == "StepNumActive"))
        self.assertEqual(page.step_texts[2].text(), strings_ko.COMPAT_PAGE["action_step_auto"])
        self.assertFalse(self.win._register_btn.isEnabled())
        self.assertEqual(privacy_hits(screen_texts(self.win)), [])

        self.finish_check(report())
        self.assertEqual(page.mode, "success")
        self.assertIn(strings_ko.COMPAT_PAGE["success_title"], page.visible_texts())
        self.assertTrue(page.go_now_btn.isVisible())
        self.assertEqual(self.win._step_labels[1].text(),
                         f"{strings_ko.STEPS['done_mark']} {strings_ko.STEPS['titles'][1]}")
        self.assertTrue(pump(lambda: self.win.current_page == main_window.PAGE_EDITOR, timeout=2))
        self.assertEqual(self.win.active_step, 2)
        self.assertTrue(self.win._register_btn.isEnabled())
        self.assertFalse(self.win._compat_banner.isVisible())          # clean editor when verified
        self.assertEqual(self.win._step_labels[1].objectName(), "StepVerified")
        self.assertEqual(self.win._status_text.text(), MODEL)

    def test_go_now_skips_the_success_beat(self):
        self.win = self.make_window(success_advance_ms=60_000)
        self.reach_compat()
        self.finish_check(report())
        self.win._compat_page.go_now_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_EDITOR)

    def test_cached_compatible_shows_skip_staging_then_advances(self):
        self.win = self.make_window(skip_anim_ms=400)
        self.reach_compat()
        self.win.load_document(self.make_doc())
        self.finish_check(report(from_cache=True))
        page = self.win._compat_page
        self.assertEqual(page.mode, "skip")
        self.assertTrue(page.badge.isVisible())
        self.assertTrue(page.progress.isVisible())
        self.assertIn(strings_ko.COMPAT_PAGE["skip_body"], page.visible_texts())
        self.assertIn(strings_ko.COMPAT_PAGE["skip_badge"], page.visible_texts())
        self.assertTrue(page.recheck_btn.isVisible())
        self.assertTrue(page.go_now_btn.isVisible())
        label = self.win._step_labels[1]
        self.assertEqual(label.objectName(), "StepSkipped")
        self.assertIn(strings_ko.STEPS["skipped_badge"], label.text())
        self.assertTrue(page.is_animating)
        self.assertTrue(pump(lambda: 0 < page.skip_progress() < onboarding.SKIP_PROGRESS_MAX, timeout=1))
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)
        self.assertTrue(pump(lambda: self.win.current_page == main_window.PAGE_EDITOR, timeout=3))
        self.assertEqual(page.skip_progress(), onboarding.SKIP_PROGRESS_MAX)
        self.assertTrue(self.win._register_btn.isEnabled())
        self.assertFalse(self.win._compat_banner.isVisible())
        self.assertEqual(self.win._step_labels[1].text(),
                         f"{strings_ko.STEPS['done_mark']} {strings_ko.STEPS['titles'][1]}")
        self.assertEqual(self.win._step_labels[1].toolTip(), strings_ko.STEPS["skipped_tooltip"])
        self.assertFalse(self.win._env_cache_lbl.isHidden())
        self.assertEqual(privacy_hits(screen_texts(self.win)), [])

    def test_recheck_during_skip_cancels_advance_and_forces(self):
        self.win = self.make_window(skip_anim_ms=60_000)
        self.reach_compat()
        self.win.load_document(self.make_doc())
        self.finish_check(report(from_cache=True))
        page = self.win._compat_page
        self.assertTrue(page.is_animating)
        page.recheck_btn.click()
        self.assertFalse(page.is_animating)
        self.assertEqual(len(self.factory.runs), 2)
        self.assertTrue(self.factory.last.force_recheck)
        self.assertEqual(page.mode, "checking")
        self.assertIsNone(self.win._compat_report)
        self.assertFalse(self.win._register_btn.isEnabled())
        self.assertEqual(self.win._step_labels[1].objectName(), "StepActive")
        pump(timeout=0.2)
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)

    def test_cached_incompatible_is_not_skipped(self):
        self.reach_compat()
        self.win.load_document(self.make_doc())
        rep = report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible")
        self.factory.last.finish(CompatibilityRunResult(rep, fake_env(), CAM, from_record=True))
        self.assertTrue(pump(lambda: not self.win.is_checking))
        page = self.win._compat_page
        self.assertEqual(page.mode, "failure")
        self.assertFalse(page.is_animating)
        self.assertTrue(page.badge.isHidden())
        self.assertEqual(page.note.text(), strings_ko.COMPAT_PAGE["record_note"])
        pump(timeout=0.3)
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)
        self.assertFalse(self.win._register_btn.isEnabled())
        self.assertEqual(self.win._status_text.text(), strings_ko.COMPAT["status_incompatible"])
        self.assertTrue(page.retry_btn.isVisible())
        self.assertTrue(page.edit_only_btn.isVisible())
        page.retry_btn.click()                                   # explicit recheck bypasses the record
        self.assertEqual(len(self.factory.runs), 2)
        self.assertTrue(self.factory.last.force_recheck)

    def test_fail_closed_results_stay_on_compat_page(self):
        cases = [
            (report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"), "danger"),
            (report(CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable"), "danger"),
            (report(CompatibilityStatus.UNKNOWN, "eos_utility_not_running"), "warn"),
            (report(CompatibilityStatus.UNKNOWN, "compat_observe_timeout"), "warn"),
            (report(CompatibilityStatus.UNKNOWN, "camera_info_unreadable"), "warn"),
            (report(CompatibilityStatus.UNKNOWN, "camera_not_connected", model="", fw=""), "warn"),
        ]
        self.win.load_document(self.make_doc())
        for rep, kind in cases:
            with self.subTest(code=rep.error_code):
                self.assertTrue(self.win.start_compat_check())
                self.finish_check(rep, camera=None if not rep.snapshot.camera_model else CAM)
                pump(timeout=0.12)
                page = self.win._compat_page
                self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)
                self.assertEqual(page.mode, "failure")
                self.assertEqual(page.content.kind, kind)
                self.assertEqual(page.content.body, strings_ko.error_message(rep.error_code))
                self.assertFalse(self.win._register_btn.isEnabled())
                self.assertFalse(page.retry_btn.isHidden() or page.edit_only_btn.isHidden())
                self.assertEqual(privacy_hits(screen_texts(self.win)), [])

    def test_retry_routes_connection_problems_back_to_prepare(self):
        self.reach_compat()
        self.finish_check(report(CompatibilityStatus.UNKNOWN, "eos_utility_not_running"))
        self.win._compat_page.retry_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertEqual(self.win.active_step, 0)
        self.assertTrue(self.win.is_polling)
        self.assertEqual(len(self.factory.runs), 1)

    def test_cancel_then_retry(self):
        run = self.reach_compat()
        run.emit_progress(CheckPhase.OBSERVE_SELECT_FILE)
        self.assertTrue(pump(lambda: self.win._compat_page.content.kind == "action"))
        self.win._compat_page.cancel_btn.click()
        self.assertTrue(run.cancelled)
        self.assertEqual(self.win._compat_page.mode, "cancelling")
        self.assertEqual(self.win._compat_page.content.body, strings_ko.COMPAT["cancelling"])
        self.finish_check(report(CompatibilityStatus.UNKNOWN, "compat_cancelled"), cancelled=True)
        self.assertEqual(self.win._compat_page.mode, "failure")
        self.assertEqual(self.win._compat_page.content.body, strings_ko.error_message("compat_cancelled"))
        self.win._compat_page.retry_btn.click()
        self.assertEqual(len(self.factory.runs), 2)
        self.assertFalse(self.factory.last.force_recheck)

    def test_edit_only_after_failure(self):
        self.reach_compat()
        self.win.load_document(self.make_doc())
        self.finish_check(report(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible"))
        self.win._compat_page.edit_only_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_EDITOR)
        self.assertEqual(self.win.active_step, 2)
        self.assertFalse(self.win._register_btn.isEnabled())
        banner = self.win._compat_banner
        self.assertTrue(banner.isVisible())
        self.assertEqual(banner.content.title, strings_ko.COMPAT["incompatible_camera"].format(model=MODEL))
        self.assertTrue(banner.connect_btn.isVisible())
        self.assertEqual(privacy_hits(screen_texts(self.win)), [])
        self.win._recheck_btn.click()                              # not verified -> back to '준비'
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertIsNone(self.win._compat_report)

    def test_refresh_on_editor_forces_recheck_when_verified(self):
        self.reach_compat()
        self.finish_check(report())
        self.win._compat_page.go_now_btn.click()
        self.assertEqual(self.win.current_page, main_window.PAGE_EDITOR)
        self.win._status_pill.clicked.emit()                       # pill = refresh
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)
        self.assertEqual(self.win.active_step, 1)
        self.assertTrue(self.factory.last.force_recheck)
        self.assertIsNone(self.win._compat_report)
        self.assertFalse(self.win._register_btn.isEnabled())

    def test_unexpected_result_payload_is_fail_closed(self):
        run = self.reach_compat()
        self.win.load_document(self.make_doc())
        run.finish("garbage")
        self.assertTrue(pump(lambda: not self.win.is_checking))
        self.assertEqual(self.win._compat_page.mode, "failure")
        self.assertFalse(self.win._register_btn.isEnabled())

    def test_factory_failure_is_fail_closed(self):
        def broken(**_kwargs):
            raise RuntimeError(SECRET_DETAIL)
        win = self.make_window(compat_run_factory=broken, auto_check=False)
        self.assertFalse(win.start_compat_check())
        self.assertFalse(win.is_checking)
        self.assertEqual(win.current_page, main_window.PAGE_COMPAT)
        self.assertEqual(win._compat_page.mode, "failure")
        self.assertFalse(win._register_btn.isEnabled())
        self.assertEqual(privacy_hits(screen_texts(win)), [])

    def test_no_second_run_while_checking(self):
        self.reach_compat()
        self.assertFalse(self.win.start_compat_check(force_recheck=True))
        self.win._on_recheck_clicked()
        self.assertEqual(len(self.factory.runs), 1)

    def test_stale_results_are_ignored(self):
        run = self.reach_compat()
        old_progress, old_finish = run.on_progress, run.on_finished
        self.finish_check(report(CompatibilityStatus.UNKNOWN, "compat_cancelled"))
        self.win.start_compat_check()
        threading.Thread(target=old_finish, args=(run_result(report()),)).start()
        threading.Thread(target=old_progress, args=(CheckPhase.OBSERVE_OPEN_WINDOW,)).start()
        pump(timeout=0.2)
        self.assertTrue(self.win.is_checking)
        self.assertIsNone(self.win._compat_report)
        self.assertNotEqual(self.win._compat_page.content.kind, "action")

    def test_register_click_ignored_while_checking(self):
        self.reach_compat()
        self.win.load_document(self.make_doc())
        self.win._compat_report = report()
        self.win._on_register_clicked()        # must return before opening any dialog
        self.assertTrue(self.win.is_checking)

    def test_register_dialog_sets_step_three(self):
        self.reach_compat()
        self.win.load_document(self.make_doc())
        self.finish_check(report())
        self.win._compat_page.go_now_btn.click()
        seen = []
        win = self.win

        class FakeDialog:
            def __init__(self, **kwargs):
                seen.append(kwargs["camera_model"])

            def exec(self):
                seen.append(win.active_step)

        original = main_window.RegisterDialog
        main_window.RegisterDialog = FakeDialog
        try:
            self.win._register_btn.click()
        finally:
            main_window.RegisterDialog = original
        self.assertEqual(seen, [MODEL, 3])
        self.assertEqual(self.win.active_step, 2)


# ---------------------------------------------------------------------------
class CloseCleanupTest(_WindowCase):
    def test_close_while_polling_stops_timers_and_probe(self):
        probe = self.show_and_probe()
        self.win.close()
        self.assertFalse(self.win.is_polling)
        self.assertFalse(self.win._ready_timer.isActive())
        self.assertFalse(self.win._prepare_page.dots.is_active())
        self.assertTrue(probe.cancelled)
        self.assertEqual(probe.wait_calls, [main_window.PROBE_CLOSE_WAIT_SECONDS])
        probe.finish(READY)                                         # late callback is dropped
        pump(timeout=0.1)
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertFalse(self.win.probe_connection_now())
        self.assertEqual(self.factory.runs, [])

    def test_close_during_check_cancels_and_waits(self):
        run = self.reach_compat()
        self.win.close()
        self.assertTrue(run.cancelled)
        self.assertEqual(run.wait_calls, [main_window.CLOSE_WAIT_SECONDS])
        run.finish(run_result(report()))
        pump(timeout=0.1)
        self.assertIsNone(self.win._compat_report)
        self.assertFalse(self.win.start_compat_check())

    def test_close_during_skip_animation(self):
        self.win = self.make_window(skip_anim_ms=60_000)
        self.reach_compat()
        self.finish_check(report(from_cache=True))
        self.assertTrue(self.win._compat_page.is_animating)
        self.win.close()
        self.assertFalse(self.win._compat_page.is_animating)
        pump(timeout=0.1)
        self.assertEqual(self.win.current_page, main_window.PAGE_COMPAT)

    def test_abandoned_check_is_waited_on_close(self):
        run = self.reach_compat()
        self.win.go_to_prepare()                                    # leaves the running check
        self.assertTrue(run.cancelled)
        self.assertFalse(self.win.is_checking)
        run.finish(run_result(report()))                            # late result is ignored
        pump(timeout=0.1)
        self.assertEqual(self.win.current_page, main_window.PAGE_PREPARE)
        self.assertIsNone(self.win._compat_report)
        self.win.close()
        self.assertIn(main_window.CLOSE_WAIT_SECONDS, run.wait_calls)


class MainWindowRealRunTest(TempDirMixin, unittest.TestCase):
    """End-to-end with the real ConnectionProbeRun + CompatibilityRun + ObservationProbe (fake EU3)."""

    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    @staticmethod
    def probe_factory(on_finished):
        return ConnectionProbeRun(on_finished=on_finished, env_fn=fake_env,
                                  camera_detector=lambda: CameraDetection(cameras=(CAM,)),
                                  process_running_fn=lambda: True)

    def make_factory(self, cache, after_ready):
        def factory(force_recheck, on_progress, on_finished):
            return CompatibilityRun(
                cache=cache, force_recheck=force_recheck, on_progress=on_progress, on_finished=on_finished,
                env_fn=fake_env, reuse_incompatible_record=True,
                camera_detector=lambda: CameraDetection(cameras=(CameraIdentity(MODEL, FIRMWARE),),
                                                        detail_internal=SECRET_DETAIL),
                probe_factory=lambda on_phase: ObservationProbe(
                    on_phase=on_phase, installer_factory=installer_factory(after_ready=after_ready, after_delay=0.2),
                    process_running_fn=lambda: True, poll_interval=0.01, process_poll_interval=0.02,
                    ready_timeout=5, observe_window=5),
            )
        return factory

    def make_window(self, cache, after_ready):
        return MainWindow(compat_run_factory=self.make_factory(cache, after_ready),
                          connection_probe_factory=self.probe_factory, env=fake_env(),
                          min_prepare_ms=0, skip_anim_ms=50, success_advance_ms=30)

    def test_observation_flow_end_to_end(self):
        FakeInstaller.instances.clear()
        cache = CompatibilityCache(self.tmp)
        win = self.make_window(cache, [{"type": "observe_compile_seen", "size": 83076}])
        try:
            win.load_document(self.make_doc())
            win.show()
            self.assertTrue(pump(lambda: win._compat_page.content is not None
                                 and win._compat_page.content.kind == "action", timeout=5))
            self.assertTrue(pump(lambda: win.current_page == main_window.PAGE_EDITOR, timeout=5))
            self.assertTrue(win._register_btn.isEnabled())
            self.assertEqual(win._status_text.text(), MODEL)
            self.assertFalse(win._compat_report.from_cache)
            self.assertTrue(FakeInstaller.instances[0].closed.is_set())
            self.assertEqual(privacy_hits(screen_texts(win)), [])
        finally:
            win.close()
            win.deleteLater()
        # Next launch: the same camera is skipped with the staging, without a new attach.
        FakeInstaller.instances.clear()
        win = self.make_window(cache, [])
        try:
            win.load_document(self.make_doc())
            win.show()
            self.assertTrue(pump(lambda: win._compat_page.mode == "skip", timeout=5))
            self.assertTrue(pump(lambda: win.current_page == main_window.PAGE_EDITOR, timeout=5))
            self.assertTrue(win._register_btn.isEnabled())
            self.assertTrue(win._compat_report.from_cache)
            self.assertEqual(FakeInstaller.instances, [])
        finally:
            win.close()
            win.deleteLater()

    def test_recorded_incompatible_is_shown_without_attach(self):
        FakeInstaller.instances.clear()
        cache = CompatibilityCache(self.tmp)
        cache.record(CacheKey(MODEL, FIRMWARE, VERIFIED), CompatibilityStatus.INCOMPATIBLE)
        win = self.make_window(cache, [])
        try:
            win.load_document(self.make_doc())
            win.show()
            self.assertTrue(pump(lambda: win._compat_page.mode == "failure", timeout=5))
            self.assertEqual(win._compat_page.note.text(), strings_ko.COMPAT_PAGE["record_note"])
            self.assertEqual(FakeInstaller.instances, [])
            self.assertFalse(win._register_btn.isEnabled())
            pump(timeout=0.2)
            self.assertEqual(win.current_page, main_window.PAGE_COMPAT)
        finally:
            win.close()
            win.deleteLater()

    def test_observe_autofill_source_is_open_pf3_only(self):
        from app.tests.test_diagnostics_and_register import synthetic_pf3_bytes
        win = MainWindow(compat_run_factory=FakeFactory(), connection_probe_factory=FakeProbeFactory(),
                         auto_check=False, env=fake_env())
        try:
            self.assertIsNone(win.observe_autofill_bytes())             # nothing open
            win.load_document(self.make_doc())
            self.assertIsNone(win.observe_autofill_bytes())             # .cube: manual pick
            data = synthetic_pf3_bytes()
            identity = lut_math.identity_lut33()
            win._doc = lut_math.LutDocument(path=self.tmp / "a.pf3", kind="pf3", style_name="A",
                                            table_a=identity, table_b=identity, raw_bytes=data)
            self.assertEqual(win.observe_autofill_bytes(), data)
            run = win._default_run_factory(False, None, None)
            self.assertTrue(run.reuse_incompatible_record)
            probe = run.probe_factory(lambda phase: None)
            self.assertIsInstance(probe, ObservationProbe)
            self.assertEqual(probe.autofill_source(), data)
            self.assertIsInstance(win._default_probe_factory(lambda status: None), ConnectionProbeRun)
        finally:
            win.close()
            win.deleteLater()

    def test_close_during_observation_detaches(self):
        FakeInstaller.instances.clear()
        cache = CompatibilityCache(self.tmp)
        win = self.make_window(cache, [])
        win.show()
        try:
            self.assertTrue(pump(lambda: win._compat_page.content is not None
                                 and win._compat_page.content.body == strings_ko.COMPAT["phase_select_file"],
                                 timeout=5))
        finally:
            win.close()
            win.deleteLater()
        self.assertTrue(FakeInstaller.instances[0].closed.is_set())
        self.assertFalse(cache.path.exists())


# ---------------------------------------------------------------------------
class RegisterDialogStagesTest(TempDirMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def make_dialog(self):
        doc = self.make_doc()
        return RegisterDialog(doc=doc, adjustments=lut_math.Adjustments(), style_name="Look_v1",
                              camera_model=MODEL)

    def states(self, dialog):
        return [item.objectName() for item in dialog._step_items]

    def test_dialog_grows_at_once_when_the_helper_text_wraps(self):
        """A longer file-input message must not leave the step text clipped in the old height."""
        dialog = self.make_dialog()
        try:
            prepared = self.tmp / "Look_v1.pf3"
            prepared.write_bytes(b"x")
            dialog.show()
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.WAITING_EU3_FILE, 1, prepared))
            pump(timeout=0.2)
            before = dialog.height()
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.WAITING_EU3_FILE, 1, prepared,
                                                    autofill=AUTOFILL_MANUAL))
            at_once = dialog.height()                # before any further event-loop pass
            pump(timeout=0.2)
            needed = dialog.layout().totalHeightForWidth(dialog.width())
            self.assertGreater(needed, before)       # the message really takes more room
            self.assertGreaterEqual(at_once, needed)
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_waiting_for_eu3_window_highlights_first_step(self):
        dialog = self.make_dialog()
        try:
            prepared = self.tmp / "Look_v1.pf3"
            prepared.write_bytes(b"x")
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.WAITING_EU3_READY, 1, prepared))
            self.assertEqual(self.states(dialog)[0], "StepRowActive")
            self.assertFalse(dialog._file_bar.isHidden())
            self.assertEqual(dialog._prepared_lbl.text(), "Look_v1.pf3")
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.WAITING_EU3_FILE, 1, prepared))
            self.assertEqual(self.states(dialog)[0], "StepRowActive")   # same user step: folder icon
            self.assertIn("[사용자 설정 1]", dialog._step_items[0].text())
            dialog._copy_prepared_location()
            self.assertEqual(QApplication.clipboard().text(), str(prepared))
            self.assertEqual(dialog._file_hint_lbl.text(), strings_ko.REGISTER["copy_location_done"])
            texts = screen_texts(dialog)
            self.assertNotIn(str(prepared), "\n".join(texts))    # full location only on the clipboard
            self.assertEqual(privacy_hits(texts), [])
        finally:
            dialog.deleteLater()

    def test_done_uses_slot_actually_registered(self):
        dialog = self.make_dialog()
        try:
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.DONE, 1, registered_slot=2))
            self.assertIn(strings_ko.REGISTER["slot_names"][1], dialog._done_lbl.text())
            dialog2 = self.make_dialog()
            dialog2.preview_stage(RegistrationUpdate(RegistrationStage.DONE, 1))
            self.assertIn(strings_ko.REGISTER["slot_names"][0], dialog2._done_lbl.text())
            dialog2.deleteLater()
        finally:
            dialog.deleteLater()

    def test_three_user_steps_mapping(self):
        dialog = self.make_dialog()
        try:
            self.assertEqual(len(dialog._step_items), 3)
            expected = {
                RegistrationStage.PREPARING: 0, RegistrationStage.WAITING_EU3_READY: 0,
                RegistrationStage.WAITING_EU3_FILE: 0, RegistrationStage.COMPILED_WAIT_OK: 1,
                RegistrationStage.REGISTERING: 1,
            }
            for stage, index in expected.items():
                with self.subTest(stage=stage):
                    self.assertEqual(registration_guide_step(stage), index)
                    dialog.preview_stage(RegistrationUpdate(stage, 1))
                    self.assertEqual(dialog.visible_step_index(), index)
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.DONE, 1))
            self.assertEqual(dialog.visible_step_index(), 3)
            self.assertEqual(self.states(dialog), ["StepRowIdle"] * 3)
            self.assertFalse(dialog._done_banner.isHidden())
        finally:
            dialog.deleteLater()

    def test_requested_slot_is_prominent(self):
        dialog = self.make_dialog()
        try:
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.WAITING_EU3_FILE, 2))
            self.assertFalse(dialog._slot_chip.isHidden())
            self.assertEqual(dialog._slot_lbl.text(),
                             strings_ko.REGISTER["slot_target"].format(slot=strings_ko.REGISTER["slot_names"][1]))
            self.assertIn("[사용자 설정 2]", dialog._slot_hint_lbl.text())
            self.assertIn("[사용자 설정 2]", dialog._step_items[0].text())
            self.assertIn("자동으로 입력", dialog._step_items[0].text())
            self.assertIn("[확인]", dialog._step_items[1].text())
            self.assertEqual(privacy_hits(screen_texts(dialog)), [])
        finally:
            dialog.deleteLater()

    def test_slot_mismatch_warns_and_opens_rollback(self):
        dialog = self.make_dialog()
        try:
            update = RegistrationUpdate(RegistrationStage.DONE, 1, registered_slot=3)
            self.assertTrue(update.slot_mismatch)
            dialog.preview_stage(update)
            names = strings_ko.REGISTER["slot_names"]
            self.assertFalse(dialog._mismatch_banner.isHidden())
            self.assertEqual(dialog._mismatch_lbl.text(),
                             strings_ko.REGISTER["slot_mismatch"].format(requested=names[0], actual=names[2]))
            self.assertIn(names[2], dialog._done_lbl.text())
            self.assertFalse(dialog._rollback_box.isHidden())
            texts = screen_texts(dialog)
            self.assertIn(dialog._mismatch_lbl.text(), texts)
            self.assertEqual(privacy_hits(texts), [])
        finally:
            dialog.deleteLater()

    def test_matching_slot_has_no_warning(self):
        for registered in (2, None):
            with self.subTest(registered=registered):
                dialog = self.make_dialog()
                try:
                    update = RegistrationUpdate(RegistrationStage.DONE, 2, registered_slot=registered)
                    self.assertFalse(update.slot_mismatch)
                    dialog.preview_stage(update)
                    self.assertTrue(dialog._mismatch_banner.isHidden())
                    self.assertIn(strings_ko.REGISTER["slot_names"][1], dialog._done_lbl.text())
                finally:
                    dialog.deleteLater()

    def test_autofill_status_texts(self):
        dialog = self.make_dialog()
        try:
            prepared = self.tmp / "Look_v1.pf3"
            prepared.write_bytes(b"x")
            cases = (
                (RegistrationStage.WAITING_EU3_READY, None, "autofill_waiting"),
                (RegistrationStage.WAITING_EU3_READY, AUTOFILL_PRELOAD_FAILED, "autofill_preload_failed"),
                (RegistrationStage.WAITING_EU3_FILE, None, "autofill_waiting"),
                (RegistrationStage.WAITING_EU3_FILE, AUTOFILL_FILLED, "autofill_done"),
                (RegistrationStage.WAITING_EU3_FILE, AUTOFILL_MANUAL, "autofill_manual"),
            )
            for stage, status, key in cases:
                with self.subTest(stage=stage, status=status):
                    dialog.preview_stage(RegistrationUpdate(stage, 1, prepared, autofill=status))
                    self.assertFalse(dialog._autofill_lbl.isHidden())
                    self.assertEqual(dialog._autofill_lbl.text(), strings_ko.REGISTER[key])
                    self.assertFalse(dialog._file_bar.isHidden(), "manual helper must stay available")
                    self.assertEqual(privacy_hits(screen_texts(dialog)), [])
            # The manual helper buttons are labelled so the manual hint can refer to them.
            self.assertEqual(dialog._copy_btn.text(), strings_ko.REGISTER["button_copy_location"])
            self.assertIn(strings_ko.REGISTER["button_copy_location"], strings_ko.REGISTER["autofill_manual"])
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.COMPILED_WAIT_OK, 1, prepared))
            self.assertTrue(dialog._autofill_lbl.isHidden())
        finally:
            dialog.deleteLater()

    def test_result_view_is_final(self):
        dialog = self.make_dialog()
        try:
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.DONE, 1))
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.FAILED, 1, error_code="register_failed"))
            self.assertTrue(dialog._err_banner.isHidden())
            self.assertFalse(dialog._done_banner.isHidden())
        finally:
            dialog.deleteLater()

    def test_dialog_never_shows_paths_or_technical_terms(self):
        dialog = self.make_dialog()
        try:
            prepared = self.tmp / "Look_v1.pf3"
            prepared.write_bytes(b"x")
            for stage in (RegistrationStage.PREPARING, RegistrationStage.WAITING_EU3_READY,
                          RegistrationStage.WAITING_EU3_FILE, RegistrationStage.COMPILED_WAIT_OK,
                          RegistrationStage.REGISTERING):
                dialog.preview_stage(RegistrationUpdate(stage, 2, prepared, detail_internal=SECRET_DETAIL,
                                                        autofill=AUTOFILL_MANUAL))
                texts = screen_texts(dialog)
                self.assertEqual(privacy_hits(texts), [])
                joined = "\n".join(texts)
                self.assertNotIn(str(prepared), joined)
                self.assertNotIn(str(self.tmp), joined)
                for term in ("#32770", "LoadLibrary", "WM_SETTEXT", "WM_GETTEXT", "Frida", "DLL", "0x"):
                    self.assertNotIn(term, joined)
        finally:
            dialog.deleteLater()

    def test_failure_shows_catalog_text_only(self):
        dialog = self.make_dialog()
        try:
            dialog.preview_stage(RegistrationUpdate(RegistrationStage.FAILED, 1, error_code="eos_utility_not_ready",
                                                    detail_internal=SECRET_DETAIL))
            self.assertEqual(dialog._err_lbl.text(), strings_ko.error_message("eos_utility_not_ready"))
            self.assertEqual(privacy_hits(screen_texts(dialog)), [])
        finally:
            dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
