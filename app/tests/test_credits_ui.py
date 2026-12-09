"""Attribution dialog ("오픈소스 · 출처") tests: consumer-safe wording and notice opening.

Runs headless (QT_QPA_PLATFORM=offscreen).
Run: python -m unittest app.tests.test_credits_ui
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core import resources, strings_ko  # noqa: E402
from app.tests.test_ui_privacy import BANNED_REGEXES, BANNED_TERMS  # noqa: E402
from app.ui import credits_dialog  # noqa: E402
from app.ui.credits_dialog import CreditsDialog  # noqa: E402

UPSTREAM = "LvClFER/Lut-to-Canon-Picture-Style"


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


class CreditsDialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _app()

    def test_dialog_credits_upstream_without_internal_terms(self):
        dialog = CreditsDialog()
        try:
            texts = dialog.visible_texts()
            joined = "\n".join(texts)
            self.assertIn(UPSTREAM, joined)
            self.assertIn("Style Studio", joined)
            self.assertIn(strings_ko.CREDITS["project_url"], joined)
            hits = [term for term in BANNED_TERMS if term in joined]
            hits += [m.group(0) for regex in BANNED_REGEXES for m in regex.finditer(joined)]
            self.assertEqual(hits, [])
            self.assertNotIn(resources.NOTICES_FILE, joined)  # no internal file names on screen
        finally:
            dialog.deleteLater()

    def test_open_full_notices_opens_text_copy(self):
        opened = []
        with tempfile.TemporaryDirectory() as tmp:
            real_export = resources.export_notices_copy
            with mock.patch.object(resources, "export_notices_copy",
                                   side_effect=lambda: real_export(Path(tmp))):
                dialog = CreditsDialog(open_url=lambda url: opened.append(url) or True)
                try:
                    self.assertTrue(dialog.open_full_notices())
                finally:
                    dialog.deleteLater()
            self.assertEqual(len(opened), 1)
            local = Path(opened[0].toLocalFile())
            self.assertEqual(local.name, resources.NOTICES_EXPORT_NAME)
            self.assertEqual(local.read_bytes(), resources.notices_path().read_bytes())

    def test_open_full_notices_failure_shows_friendly_error(self):
        for patcher in (
            mock.patch.object(resources, "export_notices_copy", side_effect=FileNotFoundError("x")),
            mock.patch.object(resources, "export_notices_copy", return_value=Path("unused.txt")),
        ):
            with self.subTest(patcher=patcher), patcher, \
                    mock.patch.object(credits_dialog.QMessageBox, "warning") as warning:
                dialog = CreditsDialog(open_url=lambda url: False)
                try:
                    self.assertFalse(dialog.open_full_notices())
                finally:
                    dialog.deleteLater()
                warning.assert_called_once()
                self.assertEqual(warning.call_args.args[2], strings_ko.error_message("notices_unavailable"))

    def test_main_window_wires_credits_button(self):
        from app.ui import main_window
        self.assertTrue(callable(getattr(main_window.MainWindow, "_on_show_credits", None)))
        self.assertIs(main_window.CreditsDialog, CreditsDialog)


if __name__ == "__main__":
    unittest.main()
