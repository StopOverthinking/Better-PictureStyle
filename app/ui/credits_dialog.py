"""Small consumer-friendly attribution dialog ("오픈소스 · 출처").

Shows only the plain-Korean credit for the upstream project and a short open-source notice.
The full notice document is opened in the system text viewer on request; no internal module,
library or file names are rendered in this dialog (docs/product-direction.md §3.3).
"""

from __future__ import annotations

from html import escape
from typing import Callable, Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from app.core import resources, strings_ko
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.theme import PALETTE

DIALOG_STYLE = f"""
QDialog {{
    background-color: {PALETTE["bg"]};
    color: {PALETTE["text"]};
}}
QFrame#DialogCard {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border_subtle"]};
    border-radius: 12px;
}}
"""


def _default_open_url(url: QUrl) -> bool:
    return QDesktopServices.openUrl(url)


class CreditsDialog(QDialog):
    """Attribution + open-source notice dialog opened from the environment drawer."""

    def __init__(self, parent: Optional[QWidget] = None,
                 open_url: Callable[[QUrl], bool] = _default_open_url) -> None:
        super().__init__(parent)
        self._open_url = open_url
        self.setWindowTitle(strings_ko.CREDITS["dialog_title"])
        self.setModal(True)
        self.setMinimumWidth(460)
        self.setStyleSheet(DIALOG_STYLE)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 16)
        root.setSpacing(14)

        card = QFrame()
        card.setObjectName("DialogCard")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(18, 16, 18, 16)
        card_lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(svg_pixmap("info", PALETTE["text_muted"], 16))
        icon.setFixedSize(18, 18)
        head.addWidget(icon)
        title = QLabel(strings_ko.CREDITS["heading"])
        title.setStyleSheet(f"color: {PALETTE['text']}; font-size: 14px; font-weight: 700;")
        head.addWidget(title)
        head.addStretch(1)
        card_lay.addLayout(head)

        body_style = f"color: {PALETTE['text_muted']}; font-size: 12.5px; line-height: 140%;"
        for key in ("based_on", "open_source", "author_request"):
            label = QLabel(strings_ko.CREDITS[key])
            label.setObjectName(f"Credits_{key}")
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setStyleSheet(body_style)
            card_lay.addWidget(label)

        url = strings_ko.CREDITS["project_url"]
        link = QLabel(f'<a href="{escape(url, quote=True)}" style="color: {PALETTE["text"]};">'
                      f'{escape(strings_ko.CREDITS["project_link_label"])}</a>')
        link.setObjectName("Credits_project_link")
        link.setTextFormat(Qt.TextFormat.RichText)
        link.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        link.setOpenExternalLinks(True)
        link.setToolTip(url)
        link.setStyleSheet("font-size: 12.5px;")
        card_lay.addWidget(link)
        root.addWidget(card)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.notices_btn = QPushButton(" " + strings_ko.CREDITS["button_open_notices"])
        self.notices_btn.setObjectName("SecondaryBtn")
        self.notices_btn.setIcon(svg_icon("file_text", PALETTE["text_muted"], 14))
        self.notices_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.notices_btn.clicked.connect(self.open_full_notices)
        buttons.addWidget(self.notices_btn)
        close_btn = QPushButton(strings_ko.APP["button_close"])
        close_btn.setObjectName("SecondaryBtn")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.accept)
        buttons.addWidget(close_btn)
        root.addLayout(buttons)

    def visible_texts(self) -> list[str]:
        """Every user-visible string in this dialog (used by the UI privacy tests)."""
        texts = [self.windowTitle()]
        for widget in self.findChildren(QLabel):
            if widget.text():
                texts.append(widget.text())
        for widget in self.findChildren(QPushButton):
            texts.append(widget.text())
            if widget.toolTip():
                texts.append(widget.toolTip())
        return texts

    def open_full_notices(self) -> bool:
        """Open a plain-text copy of the bundled notice; show a two-sentence error on failure."""
        try:
            copy = resources.export_notices_copy()
            opened = bool(self._open_url(QUrl.fromLocalFile(str(copy))))
        except OSError:
            opened = False
        if not opened:
            QMessageBox.warning(self, strings_ko.CREDITS["dialog_title"],
                                strings_ko.error_message("notices_unavailable"))
        return opened


__all__ = ["CreditsDialog"]
