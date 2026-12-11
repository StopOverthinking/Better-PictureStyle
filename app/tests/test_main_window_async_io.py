"""Main window: .pf3 / .cube open and save run off the UI thread (U-1) + single render on load (U-3 note).

Fake loaders / exporters are gated with threading.Event so a test decides exactly when the
"slow" worker finishes; nothing sleeps for a fixed time.
Run: python -m unittest app.tests.test_main_window_async_io
"""

from __future__ import annotations

import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import lut_math, strings_ko  # noqa: E402
from app.tests.test_compat_ui import _WindowCase, pump, report  # noqa: E402
from app.tests.test_lut_math import cube_from_fn, write_cube  # noqa: E402
from app.ui import main_window  # noqa: E402

JOIN_TIMEOUT = 5.0


class GatedCall:
    """Callable that blocks its worker thread until ``release()`` (or returns at once if open)."""

    def __init__(self, result=None, error: BaseException | None = None, open_: bool = False):
        self.result = result
        self.error = error
        self.gate = threading.Event()
        if open_:
            self.gate.set()
        self.started = threading.Event()
        self.calls: list[tuple] = []
        self.threads: list[threading.Thread] = []

    def __call__(self, *args):
        self.calls.append(args)
        self.threads.append(threading.current_thread())
        self.started.set()
        if not self.gate.wait(JOIN_TIMEOUT):
            raise TimeoutError("test gate never released")
        if self.error is not None:
            raise self.error
        return self.result

    def release(self) -> None:
        self.gate.set()

    def join(self) -> None:
        for t in self.threads:
            t.join(JOIN_TIMEOUT)


class LoaderRouter:
    """Stands in for lut_math.load_lut_document: one GatedCall per path."""

    def __init__(self):
        self.by_path: dict[Path, GatedCall] = {}

    def __call__(self, path, *args):
        return self.by_path[Path(path)](path)


class _AsyncCase(_WindowCase):
    def setUp(self):
        super().setUp()
        self.finished: list[tuple[str, bool]] = []
        self.win.file_job_finished.connect(lambda kind, ok: self.finished.append((kind, ok)))

    def cube_doc(self, name: str = "look", title: str = "Look") -> lut_math.LutDocument:
        path = write_cube(self.tmp / f"{name}.cube", cube_from_fn(9, lambda r, g, b: (r, g, b)), title=title)
        return lut_math.load_lut_document(path)

    def patch_loader(self, router: LoaderRouter):
        patcher = mock.patch.object(lut_math, "load_lut_document", router)
        patcher.start()
        self.addCleanup(patcher.stop)

    def file_controls(self):
        w = self.win
        return {"drop": w._drop_btn, "change": w._change_btn, "save": w._save_btn, "register": w._register_btn}

    def assert_controls_idle(self, register_expected: bool):
        c = self.file_controls()
        self.assertTrue(c["drop"].isEnabled())
        self.assertTrue(c["change"].isEnabled())
        self.assertEqual(c["save"].isEnabled(), self.win._doc is not None)
        self.assertEqual(c["register"].isEnabled(), register_expected)

    def assert_controls_busy(self):
        self.assertTrue(self.win.is_file_busy)
        for name, btn in self.file_controls().items():
            with self.subTest(control=name):
                self.assertFalse(btn.isEnabled())

    def error_visible(self) -> bool:
        # The editor page may not be the current stack page in these tests; check the chip itself.
        return not self.win._error_chip.isHidden()


# ---------------------------------------------------------------------------
class AsyncLoadTest(_AsyncCase):
    def test_load_success_applies_document_on_ui_thread_and_reenables(self):
        old = self.cube_doc("old", "Old")
        self.win.load_document(old)
        self.win.set_compat_report(report())
        self.assertTrue(self.win._register_btn.isEnabled())

        new = self.cube_doc("new", "New")
        router = LoaderRouter()
        router.by_path[new.path] = gated = GatedCall(result=new)
        self.patch_loader(router)

        self.assertTrue(self.win.load_file(new.path))
        self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
        self.assert_controls_busy()
        self.assertEqual(self.win._file_name_lbl.text(), strings_ko.FILE["checking"])   # busy indication
        self.assertIs(self.win._doc, old)                     # nothing applied yet

        gated.release()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertIsNot(gated.threads[0], threading.main_thread())
        self.assertIs(self.win._doc, new)
        self.assertEqual(self.win._file_name_lbl.text(), "new.cube")
        self.assertEqual(self.win._style_name_input.text(), "New")
        self.assertFalse(self.error_visible())
        self.assertEqual(self.finished, [("load", True)])
        self.assert_controls_idle(register_expected=True)

    def test_first_load_without_document_shows_busy_on_dropzone(self):
        doc = self.cube_doc()
        router = LoaderRouter()
        router.by_path[doc.path] = gated = GatedCall(result=doc)
        self.patch_loader(router)
        original = self.win._drop_btn.text()

        self.win.load_file(doc.path)
        self.assertIn(strings_ko.FILE["checking"], self.win._drop_btn.text())
        self.assert_controls_busy()
        gated.release()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertEqual(self.win._drop_btn.text(), original)
        self.assertIs(self.win._doc, doc)

    def test_load_failure_shows_error_and_reenables(self):
        prev = self.cube_doc("prev", "Prev")
        self.win.load_document(prev)
        bad = self.tmp / "broken.pf3"
        router = LoaderRouter()
        router.by_path[bad] = GatedCall(error=lut_math.LutError("broken", "pf3_unreadable"), open_=True)
        self.patch_loader(router)

        self.assertTrue(self.win.load_file(bad))
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertTrue(self.error_visible())
        self.assertEqual(self.win._error_lbl.text(), strings_ko.error_message("pf3_unreadable"))
        self.assertIs(self.win._doc, prev)                    # the earlier document stays
        self.assertEqual(self.win._file_name_lbl.text(), "prev.cube")
        self.assertEqual(self.finished, [("load", False)])
        self.assert_controls_idle(register_expected=False)

    def test_unknown_exception_goes_through_user_error_key(self):
        bad = self.tmp / "x.pf3"
        router = LoaderRouter()
        router.by_path[bad] = GatedCall(error=RuntimeError("C:\\Users\\someone\\secret"), open_=True)
        self.patch_loader(router)
        self.win.load_file(bad)
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        expected = strings_ko.error_message(lut_math.user_error_key(RuntimeError("x")))
        self.assertEqual(self.win._error_lbl.text(), expected)
        self.assertNotIn("someone", self.win._error_lbl.text())
        self.assert_controls_idle(register_expected=False)

    def test_superseded_slow_load_does_not_overwrite_newer_document(self):
        slow_doc, fast_doc = self.cube_doc("slow", "Slow"), self.cube_doc("fast", "Fast")
        router = LoaderRouter()
        router.by_path[slow_doc.path] = slow = GatedCall(result=slow_doc)
        router.by_path[fast_doc.path] = GatedCall(result=fast_doc, open_=True)
        self.patch_loader(router)

        self.assertTrue(self.win.load_file(slow_doc.path))
        self.assertTrue(slow.started.wait(JOIN_TIMEOUT))
        self.assertTrue(self.win.load_file(fast_doc.path))    # programmatic second load supersedes
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertIs(self.win._doc, fast_doc)

        slow.release()
        slow.join()
        pump(timeout=0.2)                                     # deliver the stale queued signal
        self.assertIs(self.win._doc, fast_doc)
        self.assertFalse(self.win.is_file_busy)
        self.assertEqual(self.finished, [("load", True)])

    def test_load_document_supersedes_a_load_in_flight(self):
        slow_doc, direct = self.cube_doc("slow", "Slow"), self.cube_doc("direct", "Direct")
        router = LoaderRouter()
        router.by_path[slow_doc.path] = slow = GatedCall(result=slow_doc)
        self.patch_loader(router)
        self.win.load_file(slow_doc.path)
        self.assertTrue(slow.started.wait(JOIN_TIMEOUT))
        self.win.load_document(direct)                        # synchronous API unchanged
        self.assertFalse(self.win.is_file_busy)
        self.assertIs(self.win._doc, direct)
        slow.release()
        slow.join()
        pump(timeout=0.2)
        self.assertIs(self.win._doc, direct)

    def test_open_drop_and_register_are_refused_while_busy(self):
        doc = self.cube_doc()
        self.win.load_document(doc)
        self.win.set_compat_report(report())
        other = self.cube_doc("other", "Other")
        router = LoaderRouter()
        router.by_path[other.path] = gated = GatedCall(result=other)
        self.patch_loader(router)
        self.win.load_file(other.path)
        self.assertTrue(gated.started.wait(JOIN_TIMEOUT))

        with mock.patch.object(main_window.QFileDialog, "getOpenFileName") as pick, \
                mock.patch.object(main_window.QFileDialog, "getSaveFileName") as save, \
                mock.patch.object(main_window, "RegisterDialog") as reg:
            self.win._on_pick_lut_file()
            self.win._on_save_pf3()
            self.win._on_register_clicked()
            pick.assert_not_called()
            save.assert_not_called()
            reg.assert_not_called()

        event = mock.MagicMock()
        event.mimeData.return_value.urls.return_value = []
        self.win.dropEvent(event)
        event.ignore.assert_called_once()
        self.win.dragEnterEvent(event)
        event.acceptProposedAction.assert_not_called()

        gated.release()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assert_controls_idle(register_expected=True)

    def test_drop_starts_background_load(self):
        doc = self.cube_doc()
        router = LoaderRouter()
        router.by_path[doc.path] = GatedCall(result=doc, open_=True)
        self.patch_loader(router)
        url = mock.MagicMock()
        url.isLocalFile.return_value = True
        url.toLocalFile.return_value = str(doc.path)
        event = mock.MagicMock()
        event.mimeData.return_value.urls.return_value = [url]
        self.win.dropEvent(event)
        event.acceptProposedAction.assert_called_once()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertIs(self.win._doc, doc)

    def test_worker_start_failure_never_leaves_controls_disabled(self):
        class BrokenThread:
            def __init__(self, *a, **k):
                pass

            def start(self):
                raise RuntimeError("can't start new thread")

        with mock.patch.object(main_window.threading, "Thread", BrokenThread), \
                self.assertLogs("app.ui.main_window", level="ERROR"):
            self.assertFalse(self.win.load_file(self.tmp / "a.pf3"))
        self.assertFalse(self.win.is_file_busy)
        self.assertTrue(self.error_visible())
        self.assertEqual(self.win._error_lbl.text(), strings_ko.error_message("unexpected"))
        self.assert_controls_idle(register_expected=False)

    def test_applying_a_bad_result_reenables_and_reports(self):
        router = LoaderRouter()
        router.by_path[self.tmp / "odd.pf3"] = GatedCall(result=object(), open_=True)
        self.patch_loader(router)
        self.win.load_file(self.tmp / "odd.pf3")
        with self.assertLogs("app.ui.main_window", level="ERROR"):
            self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertEqual(self.finished, [("load", False)])
        self.assertTrue(self.error_visible())
        self.assert_controls_idle(register_expected=False)


# ---------------------------------------------------------------------------
class AsyncSaveTest(_AsyncCase):
    def setUp(self):
        super().setUp()
        self.doc = self.cube_doc()
        self.win.load_document(self.doc)
        self.win.set_compat_report(report())
        self.dst = self.tmp / "Out.pf3"
        dialog = mock.patch.object(main_window.QFileDialog, "getSaveFileName",
                                   return_value=(str(self.dst), ""))
        self.save_dialog = dialog.start()
        self.addCleanup(dialog.stop)
        info = mock.patch.object(main_window.QMessageBox, "information")
        self.info = info.start()
        self.addCleanup(info.stop)

    def patch_export(self, gated: GatedCall):
        patcher = mock.patch.object(lut_math, "export_adjusted_pf3", gated)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_save_success(self):
        gated = GatedCall(result=self.dst)
        self.patch_export(gated)
        self.win._s_brightness.set_value(10)
        self.win._style_name_input.setText("My Look")

        self.win._on_save_pf3()
        self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
        self.assert_controls_busy()
        self.assertEqual(self.win._file_name_lbl.text(), strings_ko.ADJUST["saving"])
        self.assertEqual(self.win._register_btn.toolTip(), strings_ko.ADJUST["saving"])
        self.info.assert_not_called()

        gated.release()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        doc, adj, name, dst = gated.calls[0]
        self.assertIs(doc, self.doc)
        self.assertEqual(adj.brightness, 10)
        self.assertEqual((name, dst), ("My Look", self.dst))
        self.assertIsNot(gated.threads[0], threading.main_thread())
        self.info.assert_called_once()
        self.assertEqual(self.info.call_args.args[2], strings_ko.ADJUST["saved"].format(file_name="Out.pf3"))
        self.assertFalse(self.error_visible())
        self.assertEqual(self.win._file_name_lbl.text(), "look.cube")
        self.assertEqual(self.finished, [("save", True)])
        self.assert_controls_idle(register_expected=True)

    def test_save_failure(self):
        self.patch_export(GatedCall(error=lut_math.LutError("disk full", "pf3_invalid"), open_=True))
        self.win._on_save_pf3()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.info.assert_not_called()
        self.assertTrue(self.error_visible())
        self.assertEqual(self.win._error_lbl.text(), strings_ko.error_message("pf3_invalid"))
        self.assertEqual(self.finished, [("save", False)])
        self.assert_controls_idle(register_expected=True)

    def test_cancelled_save_dialog_starts_nothing(self):
        gated = GatedCall(result=self.dst, open_=True)
        self.patch_export(gated)
        self.save_dialog.return_value = ("", "")
        self.win._on_save_pf3()
        self.assertFalse(self.win.is_file_busy)
        self.assertEqual(gated.calls, [])

    def test_load_is_refused_while_saving(self):
        gated = GatedCall(result=self.dst)
        self.patch_export(gated)
        self.win._on_save_pf3()
        self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
        self.assertFalse(self.win.load_file(self.doc.path))
        gated.release()
        self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertEqual(self.finished, [("save", True)])


# ---------------------------------------------------------------------------
class CloseWithJobInFlightTest(_AsyncCase):
    def test_close_during_load_returns_promptly_and_drops_late_result(self):
        doc = self.cube_doc()
        router = LoaderRouter()
        router.by_path[doc.path] = gated = GatedCall(result=doc)
        mock.patch.object(lut_math, "load_lut_document", router).start()
        self.addCleanup(mock.patch.stopall)
        self.win.load_file(doc.path)
        self.assertTrue(gated.started.wait(JOIN_TIMEOUT))

        t0 = time.monotonic()
        self.win.close()
        self.assertLess(time.monotonic() - t0, 1.0)           # a load is never waited on
        self.assertFalse(self.win.is_file_busy)
        gated.release()
        gated.join()
        pump(timeout=0.2)
        self.assertIsNone(self.win._doc)
        self.assertEqual(self.finished, [])

    def test_close_during_save_waits_bounded_and_drops_late_result(self):
        self.win.load_document(self.cube_doc())
        dst = self.tmp / "o.pf3"
        gated = GatedCall(result=dst)
        with mock.patch.object(main_window.QFileDialog, "getSaveFileName", return_value=(str(dst), "")), \
                mock.patch.object(lut_math, "export_adjusted_pf3", gated), \
                mock.patch.object(main_window.QMessageBox, "information") as info, \
                mock.patch.object(main_window, "SAVE_CLOSE_WAIT_SECONDS", 0.05):
            self.win._on_save_pf3()
            self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
            t0 = time.monotonic()
            self.win.close()
            self.assertLess(time.monotonic() - t0, 1.0)
            gated.release()
            gated.join()
            pump(timeout=0.2)
            info.assert_not_called()
        self.assertEqual(self.finished, [])

    def test_close_during_save_lets_a_quick_write_finish(self):
        self.win.load_document(self.cube_doc())
        dst = self.tmp / "o.pf3"
        gated = GatedCall(result=dst)
        with mock.patch.object(main_window.QFileDialog, "getSaveFileName", return_value=(str(dst), "")), \
                mock.patch.object(lut_math, "export_adjusted_pf3", gated), \
                mock.patch.object(main_window.QMessageBox, "information"):
            self.win._on_save_pf3()
            self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
            threading.Timer(0.05, gated.release).start()
            self.win.close()                                  # joins the save thread (bounded)
            self.assertFalse(gated.threads[0].is_alive())

    def test_late_signal_after_window_deleted_is_harmless(self):
        doc = self.cube_doc()
        router = LoaderRouter()
        router.by_path[doc.path] = gated = GatedCall(result=doc)
        with mock.patch.object(lut_math, "load_lut_document", router):
            win = self.make_window()
            win.load_file(doc.path)
            self.assertTrue(gated.started.wait(JOIN_TIMEOUT))
            win.close()
            win.deleteLater()
            pump(timeout=0.1)
            gated.release()
            gated.join()
            pump(timeout=0.1)


# ---------------------------------------------------------------------------
class SingleRenderTest(_AsyncCase):
    def test_load_document_renders_once(self):
        doc = self.cube_doc()
        with mock.patch.object(self.win, "_render_preview", wraps=self.win._render_preview) as render:
            self.win.load_document(doc)
        self.assertEqual(render.call_count, 1)

    def test_async_load_renders_once(self):
        doc = self.cube_doc()
        router = LoaderRouter()
        router.by_path[doc.path] = GatedCall(result=doc, open_=True)
        self.patch_loader(router)
        with mock.patch.object(self.win, "_render_preview", wraps=self.win._render_preview) as render:
            self.win.load_file(doc.path)
            self.assertTrue(self.win.wait_for_file_job(JOIN_TIMEOUT))
        self.assertEqual(render.call_count, 1)

    def test_load_still_resets_adjustments(self):
        self.win.load_document(self.cube_doc("a", "A"))
        self.win._s_brightness.set_value(20)
        self.win._s_strength.set_value(40)
        self.win.load_document(self.cube_doc("b", "B"))
        self.assertTrue(self.win._current_adjustments().is_identity)
        self.assertFalse(self.win._reset_btn.isEnabled())


# ---------------------------------------------------------------------------
class PreviewDebounceTest(_AsyncCase):
    """Slider drags coalesce into one deferred render; every other render stays synchronous."""

    def setUp(self):
        super().setUp()
        self.win._source_rgb = np.full((8, 8, 3), 128, dtype=np.uint8)
        self.win.load_document(self.cube_doc())
        self.adjust = mock.patch.object(lut_math, "apply_adjustments", wraps=lut_math.apply_adjustments)
        self.renders = self.adjust.start()
        self.addCleanup(self.adjust.stop)

    def drag(self, *values):
        for v in values:
            self.win._s_brightness._slider.setValue(v)   # real QSlider signal path

    def test_rapid_changes_render_once_with_final_values(self):
        self.drag(5, 10, 15, 20)
        self.renders.assert_not_called()
        self.assertTrue(self.win.is_preview_pending)
        self.assertTrue(self.win._reset_btn.isEnabled())          # control state is immediate
        self.assertEqual(self.win._s_brightness._val_lbl.text(),
                         strings_ko.ADJUST["signed_value"].format(value=20))
        self.assertTrue(pump(lambda: not self.win.is_preview_pending, timeout=2.0))
        self.assertEqual(self.renders.call_count, 1)
        self.assertEqual(self.renders.call_args.args[1].brightness, 20)

    def test_flush_preview_renders_now_and_only_when_pending(self):
        self.win.flush_preview()
        self.renders.assert_not_called()
        self.drag(7, 12)
        self.win.flush_preview()
        self.assertEqual(self.renders.call_count, 1)
        self.assertEqual(self.renders.call_args.args[1].brightness, 12)
        self.assertFalse(self.win.is_preview_pending)
        pump(timeout=main_window.PREVIEW_DEBOUNCE_MS / 1000 * 3)
        self.assertEqual(self.renders.call_count, 1)

    def test_synchronous_render_cancels_pending_one(self):
        self.drag(10, 30)
        self.win._on_reset_adjustments()
        self.assertFalse(self.win.is_preview_pending)
        self.assertEqual(self.renders.call_count, 1)
        self.assertTrue(self.renders.call_args.args[1].is_identity)
        pump(timeout=main_window.PREVIEW_DEBOUNCE_MS / 1000 * 3)
        self.assertEqual(self.renders.call_count, 1)

    def test_load_document_cancels_pending_one(self):
        self.drag(25)
        self.win.load_document(self.cube_doc("next", "Next"))
        self.assertFalse(self.win.is_preview_pending)
        pump(timeout=main_window.PREVIEW_DEBOUNCE_MS / 1000 * 3)
        self.assertEqual(self.renders.call_count, 1)

    def test_close_cancels_pending_one(self):
        self.drag(15)
        self.win.close()
        self.assertFalse(self.win.is_preview_pending)
        self.drag(16)                                             # a late change on a closing window
        self.assertFalse(self.win.is_preview_pending)
        pump(timeout=main_window.PREVIEW_DEBOUNCE_MS / 1000 * 3)
        self.renders.assert_not_called()


# ---------------------------------------------------------------------------
class StyleNameInputTest(_AsyncCase):
    def type_name(self, text: str) -> None:
        self.win._style_name_input.setText(text)
        self.win._style_name_input.textEdited.emit(text)

    def test_non_ascii_typing_is_removed_and_explained(self):
        self.win.load_document(self.cube_doc())
        self.type_name("필름A")
        self.assertEqual(self.win._style_name_input.text(), "A")
        self.assertTrue(self.error_visible())
        self.assertEqual(self.win._error_lbl.text(), strings_ko.error_message("style_name_invalid"))
        self.type_name("AB")                       # a valid edit clears that message again
        self.assertFalse(self.error_visible())

    def test_valid_typing_keeps_another_error_on_screen(self):
        self.win.load_document(self.cube_doc())
        self.win._show_error("save_failed")
        self.type_name("Look 2")
        self.assertTrue(self.error_visible())
        self.assertEqual(self.win._error_lbl.text(), strings_ko.error_message("save_failed"))

    def test_output_name_is_never_empty_or_non_ascii(self):
        doc = self.cube_doc()
        doc.style_name = "필름 룩"                   # e.g. a style named after a Korean file name
        self.win.load_document(doc)
        self.assertEqual(self.win._style_name_input.text().strip(), "")
        self.assertEqual(self.win._style_name_for_output(), strings_ko.FILE["style_name_fallback"])
        doc.style_name = "필름 Look"
        self.win.load_document(doc)
        self.assertEqual(self.win._style_name_for_output(), "Look")
        self.type_name("  Mine  ")
        self.assertEqual(self.win._style_name_for_output(), "Mine")


class AdjustUnavailableNoticeTest(_AsyncCase):
    def test_pf3_without_canon_software_says_why_controls_are_off(self):
        cube = self.cube_doc()
        self.win.load_document(cube)
        self.assertTrue(self.win._adjust_unavailable_chip.isHidden())
        no_canon = lut_math.LutDocument(path=self.tmp / "style.pf3", kind="pf3", style_name="Style",
                                        table_a=cube.table_a, table_b=cube.table_b, props=None,
                                        raw_bytes=b"x", unavailable_code="canon_dll_missing")
        self.win.load_document(no_canon)
        self.assertFalse(self.win._adjust_unavailable_chip.isHidden())
        self.assertTrue(self.win._cube_warn_chip.isHidden())
        self.assertFalse(self.win._s_strength.isEnabled())
        self.win.load_document(cube)                # the notice goes away with a usable file
        self.assertTrue(self.win._adjust_unavailable_chip.isHidden())


if __name__ == "__main__":
    unittest.main()
