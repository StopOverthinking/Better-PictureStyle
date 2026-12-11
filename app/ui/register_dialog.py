"""Guided camera registration dialog (Milestone A3).

Follows the approved neutral studio-dark + Canon red + icon-driven minimal-text style:
- Phase 1: Select User Def. slot (1/2/3) + 3 compact icon safety checks + start CTA
- Phase 2: Prominent target slot + 3-step EOS Utility 3 checklist (the prepared file is typed
  into EU3's file dialog automatically) + small manual helper (copy location / open folder)
- Phase 3 (Done / Error): Clear completion badge, camera menu path, slot mismatch warning,
  collapsible rollback guide
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFrame, QHBoxLayout, QLabel, QLayout, QPushButton,
    QStackedWidget, QVBoxLayout, QWidget,
)

from app.core import lut_math, strings_ko
from app.core.registrar import (
    AUTOFILL_FILLED, AUTOFILL_MANUAL, AUTOFILL_PRELOAD_FAILED, RegistrationSession, RegistrationStage,
    RegistrationUpdate, registration_guide_step,
)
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

QPushButton#SlotBtn {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text_muted"]};
    border: 1.5px solid {PALETTE["border"]};
    border-radius: 10px;
    padding: 12px 8px;
    font-size: 12.5px;
    font-weight: 600;
}}
QPushButton#SlotBtn:hover {{
    background-color: {PALETTE["surface_hover"]};
    color: {PALETTE["text"]};
}}
QPushButton#SlotBtn:checked {{
    background-color: #2A191C;
    color: {PALETTE["text"]};
    border: 1.5px solid {PALETTE["accent"]};
}}

QCheckBox#ConfirmCheck {{
    color: {PALETTE["text"]};
    font-size: 12.5px;
    font-weight: 500;
    spacing: 8px;
}}
QCheckBox#ConfirmCheck::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1.5px solid {PALETTE["border"]};
    background-color: {PALETTE["surface_alt"]};
}}
QCheckBox#ConfirmCheck::indicator:checked {{
    background-color: {PALETTE["accent"]};
    border-color: {PALETTE["accent"]};
}}

QFrame#StepRowActive {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
}}

QFrame#StepRowIdle {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 10px;
}}

QFrame#DoneBanner {{
    background-color: #16261E;
    border: 1px solid #28523C;
    border-radius: 11px;
}}

QFrame#SlotChip {{
    background-color: #2A191C;
    border: 1.5px solid {PALETTE["accent"]};
    border-radius: 11px;
}}

QFrame#MismatchBanner {{
    background-color: #2B2412;
    border: 1px solid #5C4A1E;
    border-radius: 11px;
}}

QPushButton#LinkBtn {{
    background-color: transparent;
    color: {PALETTE["text_muted"]};
    border: none;
    padding: 4px 2px;
    font-size: 12px;
    text-align: left;
}}
QPushButton#LinkBtn:hover {{
    color: {PALETTE["text"]};
}}
"""


class _StepItem(QFrame):
    def __init__(self, text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("StepRowIdle")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 9, 11, 9)
        lay.setSpacing(10)

        self._dot = QLabel()
        self._dot.setFixedSize(16, 16)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._dot)

        self._text = QLabel(text)
        self._text.setWordWrap(True)
        lay.addWidget(self._text, stretch=1)
        self.set_state("pending")

    def set_text(self, text: str) -> None:
        self._text.setText(text)

    def text(self) -> str:
        return self._text.text()

    def set_state(self, state: str) -> None:
        if state == "done":
            self.setObjectName("StepRowIdle")
            self._dot.setPixmap(svg_pixmap("check", PALETTE["ok"], 15))
            self._text.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px;")
        elif state == "active":
            self.setObjectName("StepRowActive")
            self._dot.setPixmap(QPixmap())
            self._dot.setText("●")
            self._dot.setStyleSheet(f"color: {PALETTE['accent']}; font-size: 10px;")
            self._text.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px; font-weight: 600;")
        else:
            self.setObjectName("StepRowIdle")
            self._dot.setPixmap(QPixmap())
            self._dot.setText("○")
            self._dot.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 10px;")
            self._text.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 12px;")
        self.style().unpolish(self)
        self.style().polish(self)


class RegisterDialog(QDialog):
    """EOS Utility 3 guided camera slot registration modal."""

    _update_signal = Signal(object)

    def __init__(
        self,
        doc: lut_math.LutDocument,
        adjustments: lut_math.Adjustments,
        style_name: str,
        camera_model: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._doc = doc
        self._adjustments = adjustments
        self._style_name = style_name
        self._camera_model = camera_model
        self._selected_slot = 1
        self._session: Optional[RegistrationSession] = None
        self._prepared_path: Optional[Path] = None
        self._finished_view = False

        self.setWindowTitle(strings_ko.REGISTER["dialog_title"])
        self.setFixedWidth(496)
        self.setModal(True)
        self.setStyleSheet(self.styleSheet() + DIALOG_STYLE)
        self._update_signal.connect(self._apply_session_update)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(14)

        # Compact header: camera icon + title + style name chip
        head = QHBoxLayout()
        head.setSpacing(9)
        cam_ic = QLabel()
        cam_ic.setPixmap(svg_pixmap("camera", PALETTE["accent"], 19))
        cam_ic.setFixedSize(20, 20)
        head.addWidget(cam_ic)

        title = QLabel(strings_ko.REGISTER["dialog_title"])
        title.setStyleSheet(f"color: {PALETTE['text']}; font-size: 15px; font-weight: 700;")
        head.addWidget(title)
        head.addStretch(1)

        pill_txt = self._style_name
        if self._camera_model:
            pill_txt = f"{self._camera_model} · {self._style_name}"
        badge = QLabel(pill_txt)
        badge.setStyleSheet(
            f"background-color: {PALETTE['surface_alt']}; color: {PALETTE['text_muted']}; "
            f"border: 1px solid {PALETTE['border']}; border-radius: 10px; "
            f"padding: 3px 9px; font-size: 11.5px; font-weight: 600;"
        )
        head.addWidget(badge)
        root.addLayout(head)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_precheck_page())  # index 0
        self._stack.addWidget(self._build_progress_page())  # index 1
        root.addWidget(self._stack)

    def _build_precheck_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # Slot selector card (3 clean pill buttons)
        slot_card = QFrame()
        slot_card.setObjectName("DialogCard")
        s_lay = QVBoxLayout(slot_card)
        s_lay.setContentsMargins(14, 13, 14, 14)
        s_lay.setSpacing(10)

        s_lbl = QLabel(strings_ko.REGISTER["slot_prompt"])
        s_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px; font-weight: 600;")
        s_lay.addWidget(s_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._slot_btns: list[QPushButton] = []
        for idx, name in enumerate(strings_ko.REGISTER["slot_names"], start=1):
            btn = QPushButton(name)
            btn.setObjectName("SlotBtn")
            btn.setCheckable(True)
            btn.setChecked(idx == self._selected_slot)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, slot=idx: self._select_slot(slot))
            self._slot_btns.append(btn)
            btn_row.addWidget(btn, stretch=1)
        s_lay.addLayout(btn_row)
        lay.addWidget(slot_card)

        # Compact icon-prefixed safety items (minimal text)
        check_card = QFrame()
        check_card.setObjectName("DialogCard")
        c_lay = QVBoxLayout(check_card)
        c_lay.setContentsMargins(14, 13, 14, 14)
        c_lay.setSpacing(10)

        items = (
            ("camera", PALETTE["text_muted"], strings_ko.REGISTER["precheck_standard"]),
            ("refresh", PALETTE["text_muted"], strings_ko.REGISTER["precheck_overwrite"]),
            ("usb", PALETTE["warn_text"], strings_ko.REGISTER["precheck_do_not_unplug"]),
        )
        for icon_name, color, text in items:
            row = QHBoxLayout()
            row.setSpacing(9)
            ic = QLabel()
            ic.setPixmap(svg_pixmap(icon_name, color, 15))
            ic.setFixedSize(16, 16)
            row.addWidget(ic, alignment=Qt.AlignmentFlag.AlignTop)
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12px; line-height: 1.35;")
            row.addWidget(lbl, stretch=1)
            c_lay.addLayout(row)

        self._confirm_cb = QCheckBox(strings_ko.REGISTER["precheck_confirm"])
        self._confirm_cb.setObjectName("ConfirmCheck")
        self._confirm_cb.setCursor(Qt.CursorShape.PointingHandCursor)
        self._confirm_cb.toggled.connect(lambda checked: self._start_btn.setEnabled(checked))
        c_lay.addSpacing(4)
        c_lay.addWidget(self._confirm_cb)
        lay.addWidget(check_card)

        # Short PC software note (single muted icon line)
        note_row = QHBoxLayout()
        note_row.setContentsMargins(4, 0, 4, 0)
        note_row.setSpacing(7)
        ni = QLabel()
        ni.setPixmap(svg_pixmap("info", PALETTE["text_dim"], 13))
        ni.setFixedSize(14, 14)
        note_row.addWidget(ni, alignment=Qt.AlignmentFlag.AlignTop)
        nt = QLabel(strings_ko.REGISTER["pc_software_note"])
        nt.setWordWrap(True)
        nt.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 11px;")
        note_row.addWidget(nt, stretch=1)
        lay.addLayout(note_row)

        # Bottom buttons
        btns = QHBoxLayout()
        btns.setSpacing(8)
        cancel_btn = QPushButton(strings_ko.APP["button_cancel"])
        cancel_btn.setObjectName("SecondaryBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn, stretch=3)

        self._start_btn = QPushButton(" " + strings_ko.REGISTER["dialog_title"])
        self._start_btn.setObjectName("PrimaryBtn")
        self._start_btn.setIcon(svg_icon("send", "#FFFFFF", 15))
        self._start_btn.setIconSize(QSize(15, 15))
        self._start_btn.setEnabled(False)
        self._start_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._start_btn.clicked.connect(self._start_registration)
        btns.addWidget(self._start_btn, stretch=5)
        lay.addLayout(btns)
        return page

    def _build_progress_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Prominent target slot ("사용자 정의 N 에 등록합니다" + matching EU3 tab hint)
        self._slot_chip = QFrame()
        self._slot_chip.setObjectName("SlotChip")
        sc_outer = QVBoxLayout(self._slot_chip)
        sc_outer.setContentsMargins(13, 10, 13, 10)
        sc_outer.setSpacing(3)
        self._slot_lbl = QLabel()
        self._slot_lbl.setStyleSheet(f"color: {PALETTE['text']}; font-size: 15px; font-weight: 700;")
        sc_outer.addWidget(self._slot_lbl)
        self._slot_hint_lbl = QLabel()
        self._slot_hint_lbl.setWordWrap(True)
        self._slot_hint_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11.5px;")
        sc_outer.addWidget(self._slot_hint_lbl)
        lay.addWidget(self._slot_chip)

        # 3-step visual checklist card
        steps_card = QFrame()
        steps_card.setObjectName("DialogCard")
        sc_lay = QVBoxLayout(steps_card)
        sc_lay.setContentsMargins(10, 10, 10, 10)
        sc_lay.setSpacing(4)

        self._step_items: list[_StepItem] = []
        for text in strings_ko.REGISTER["guide_steps"]:
            item = _StepItem(text)
            self._step_items.append(item)
            sc_lay.addWidget(item)

        # Automatic file input status (under the steps)
        self._autofill_lbl = QLabel(strings_ko.REGISTER["autofill_waiting"])
        self._autofill_lbl.setWordWrap(True)
        self._autofill_lbl.setContentsMargins(11, 2, 11, 2)
        sc_lay.addWidget(self._autofill_lbl)
        lay.addWidget(steps_card)
        self._set_autofill_text(None)

        # Done banner (hidden until DONE)
        self._done_banner = QFrame()
        self._done_banner.setObjectName("DoneBanner")
        self._done_banner.setVisible(False)
        d_lay = QHBoxLayout(self._done_banner)
        d_lay.setContentsMargins(12, 10, 12, 10)
        d_lay.setSpacing(9)
        d_ic = QLabel()
        d_ic.setPixmap(svg_pixmap("check", PALETTE["ok"], 17))
        d_ic.setFixedSize(18, 18)
        d_lay.addWidget(d_ic)
        self._done_lbl = QLabel()
        self._done_lbl.setWordWrap(True)
        self._done_lbl.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px; font-weight: 600;")
        d_lay.addWidget(self._done_lbl, stretch=1)
        lay.addWidget(self._done_banner)

        # Slot mismatch warning (DONE, but EU3 wrote a different User Def. slot)
        self._mismatch_banner = QFrame()
        self._mismatch_banner.setObjectName("MismatchBanner")
        self._mismatch_banner.setVisible(False)
        m_lay = QHBoxLayout(self._mismatch_banner)
        m_lay.setContentsMargins(12, 10, 12, 10)
        m_lay.setSpacing(9)
        m_ic = QLabel()
        m_ic.setPixmap(svg_pixmap("warn", PALETTE["warn_text"], 16))
        m_ic.setFixedSize(16, 16)
        m_lay.addWidget(m_ic, alignment=Qt.AlignmentFlag.AlignTop)
        self._mismatch_lbl = QLabel()
        self._mismatch_lbl.setWordWrap(True)
        self._mismatch_lbl.setStyleSheet(f"color: {PALETTE['warn_text']}; font-size: 12px; line-height: 1.35;")
        m_lay.addWidget(self._mismatch_lbl, stretch=1)
        lay.addWidget(self._mismatch_banner)

        # Error banner (hidden unless FAILED)
        self._err_banner = QFrame()
        self._err_banner.setObjectName("ErrorChip")
        self._err_banner.setVisible(False)
        e_lay = QHBoxLayout(self._err_banner)
        e_lay.setContentsMargins(12, 10, 12, 10)
        e_lay.setSpacing(9)
        e_ic = QLabel()
        e_ic.setPixmap(svg_pixmap("warn", PALETTE["danger_text"], 16))
        e_ic.setFixedSize(16, 16)
        e_lay.addWidget(e_ic, alignment=Qt.AlignmentFlag.AlignTop)
        self._err_lbl = QLabel()
        self._err_lbl.setWordWrap(True)
        self._err_lbl.setStyleSheet(f"color: {PALETTE['danger_text']}; font-size: 12px; line-height: 1.35;")
        e_lay.addWidget(self._err_lbl, stretch=1)
        lay.addWidget(self._err_banner)

        # Collapsible rollback guide
        self._rollback_toggle = QPushButton("▸ " + strings_ko.REGISTER["rollback_title"])
        self._rollback_toggle.setObjectName("LinkBtn")
        self._rollback_toggle.setCheckable(True)
        self._rollback_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rollback_toggle.toggled.connect(self._toggle_rollback)
        lay.addWidget(self._rollback_toggle)

        self._rollback_box = QFrame()
        self._rollback_box.setObjectName("DialogCard")
        self._rollback_box.setVisible(False)
        rb_lay = QVBoxLayout(self._rollback_box)
        rb_lay.setContentsMargins(12, 10, 12, 10)
        rb_lay.setSpacing(5)
        for line in strings_ko.REGISTER["rollback_guide"]:
            rl = QLabel(f"• {line}")
            rl.setWordWrap(True)
            rl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11.5px; line-height: 1.35;")
            rb_lay.addWidget(rl)
        lay.addWidget(self._rollback_box)

        # Small bottom helper for picking the prepared file by hand (copy location / open folder)
        self._file_bar = QFrame()
        self._file_bar.setObjectName("FileChip")
        self._file_bar.setVisible(False)
        fb_outer = QVBoxLayout(self._file_bar)
        fb_outer.setContentsMargins(10, 6, 6, 6)
        fb_outer.setSpacing(3)
        self._file_hint_lbl = QLabel(strings_ko.REGISTER["prepared_file_hint"])
        self._file_hint_lbl.setWordWrap(True)
        self._file_hint_lbl.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 11px;")
        fb_outer.addWidget(self._file_hint_lbl)
        fb_lay = QHBoxLayout()
        fb_lay.setSpacing(6)
        fb_outer.addLayout(fb_lay)
        f_ic = QLabel()
        f_ic.setPixmap(svg_pixmap("folder", PALETTE["text_dim"], 13))
        f_ic.setFixedSize(14, 14)
        fb_lay.addWidget(f_ic)

        self._prepared_lbl = QLabel()
        self._prepared_lbl.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11px; font-weight: 600;")
        fb_lay.addWidget(self._prepared_lbl, stretch=1)

        self._copy_btn = QPushButton(strings_ko.REGISTER["button_copy_location"])
        self._copy_btn.setObjectName("LinkBtn")
        self._copy_btn.setIcon(svg_icon("file_text", PALETTE["text_muted"], 13))
        self._copy_btn.setIconSize(QSize(13, 13))
        self._copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._copy_btn.clicked.connect(self._copy_prepared_location)
        fb_lay.addWidget(self._copy_btn)

        self._open_dir_btn = QPushButton(strings_ko.REGISTER["button_open_folder"])
        self._open_dir_btn.setObjectName("LinkBtn")
        self._open_dir_btn.setIcon(svg_icon("external", PALETTE["text_muted"], 13))
        self._open_dir_btn.setIconSize(QSize(13, 13))
        self._open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._open_dir_btn.clicked.connect(self._reveal_prepared_file)
        fb_lay.addWidget(self._open_dir_btn)
        lay.addWidget(self._file_bar)

        # Bottom action button (Cancel during progress -> OK when finished)
        self._progress_close_btn = QPushButton(strings_ko.APP["button_cancel"])
        self._progress_close_btn.setObjectName("SecondaryBtn")
        self._progress_close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._progress_close_btn.clicked.connect(self._on_progress_close)
        lay.addWidget(self._progress_close_btn)
        return page

    # ------------------------------------------------------------------
    # State transitions
    # ------------------------------------------------------------------
    def _select_slot(self, slot: int) -> None:
        self._selected_slot = slot
        for idx, btn in enumerate(self._slot_btns, start=1):
            btn.setChecked(idx == slot)

    def _toggle_rollback(self, checked: bool) -> None:
        self._rollback_box.setVisible(checked)
        prefix = "▾ " if checked else "▸ "
        self._rollback_toggle.setText(prefix + strings_ko.REGISTER["rollback_title"])
        self._fit_height()

    def _fit_height(self) -> None:
        """Grow/shrink to the wrapped text height (adjustSize() ignores height-for-width)."""
        lay = self.layout()
        if lay is None:
            return
        # A changed label only invalidates its own layout right away; the layouts above it catch
        # up one event-loop pass per nesting level. Measuring before that keeps the old height
        # and clips the wrapped step text, so drop every cached size in the dialog first.
        for widget in self.findChildren(QWidget):
            widget.updateGeometry()
        for child in self.findChildren(QLayout):
            child.invalidate()
        lay.invalidate()
        lay.activate()
        width = self.width()
        height = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else -1
        if height <= 0:
            height = lay.totalSizeHint().height()
        self.setMinimumHeight(height)
        self.resize(width, height)

    def _set_step_progress(self, active_index: int, all_done: bool = False) -> None:
        for idx, item in enumerate(self._step_items):
            if all_done or idx < active_index:
                item.set_state("done")
            elif idx == active_index:
                item.set_state("active")
            else:
                item.set_state("pending")

    @staticmethod
    def _slot_name(slot: int) -> str:
        return strings_ko.REGISTER["slot_names"][slot - 1]

    def _show_target_slot(self, slot: int) -> None:
        if slot not in (1, 2, 3):
            return
        self._slot_lbl.setText(strings_ko.REGISTER["slot_target"].format(slot=self._slot_name(slot)))
        self._slot_hint_lbl.setText(strings_ko.REGISTER["slot_target_hint"].format(number=slot))
        for item, template in zip(self._step_items, strings_ko.REGISTER["guide_steps"]):
            item.set_text(template.format(number=slot))

    def _set_autofill_text(self, status: Optional[str]) -> None:
        texts = {
            AUTOFILL_FILLED: ("autofill_done", PALETTE["ok"]),
            AUTOFILL_MANUAL: ("autofill_manual", PALETTE["warn_text"]),
            AUTOFILL_PRELOAD_FAILED: ("autofill_preload_failed", PALETTE["warn_text"]),
        }
        key, color = texts.get(status, ("autofill_waiting", PALETTE["text_muted"]))
        self._autofill_lbl.setText(strings_ko.REGISTER[key])
        self._autofill_lbl.setStyleSheet(f"color: {color}; font-size: 11.5px;")

    def _start_registration(self) -> None:
        self._stack.setCurrentIndex(1)
        self._err_banner.setVisible(False)
        self._done_banner.setVisible(False)
        self._mismatch_banner.setVisible(False)
        self._show_target_slot(self._selected_slot)
        self._set_autofill_text(None)
        self._set_step_progress(0)
        self._fit_height()

        self._session = RegistrationSession(
            doc=self._doc,
            adjustments=self._adjustments,
            style_name=self._style_name,
            slot=self._selected_slot,
            on_update=lambda upd: self._update_signal.emit(upd),
        )
        self._session.start()

    def preview_stage(self, update: RegistrationUpdate) -> None:
        """Drive progress page directly (useful for UI tests & visual inspection)."""
        self._stack.setCurrentIndex(1)
        self._apply_session_update(update)

    def visible_step_index(self) -> int:
        """Index of the highlighted user step (len(steps) when all are done)."""
        for idx, item in enumerate(self._step_items):
            if item.objectName() == "StepRowActive":
                return idx
        return len(self._step_items)

    def _apply_session_update(self, upd: RegistrationUpdate) -> None:
        if self._finished_view:
            return                                   # the result view never changes again
        if upd.slot in (1, 2, 3):
            self._show_target_slot(upd.slot)
        if upd.prepared_path is not None:
            self._prepared_path = upd.prepared_path
            self._prepared_lbl.setText(upd.prepared_path.name)
            self._file_bar.setVisible(True)

        stage = upd.stage
        if stage not in (RegistrationStage.DONE, RegistrationStage.FAILED, RegistrationStage.CANCELLED):
            step = registration_guide_step(stage)
            self._set_step_progress(step)
            self._autofill_lbl.setVisible(step == 0)
            self._set_autofill_text(upd.autofill)
        elif stage == RegistrationStage.DONE:
            self._finished_view = True
            self._file_bar.setVisible(False)
            self._autofill_lbl.setVisible(False)
            self._set_step_progress(len(self._step_items), all_done=True)
            slot = upd.registered_slot if upd.registered_slot in (1, 2, 3) else upd.slot
            if slot not in (1, 2, 3):
                slot = self._selected_slot
            self._done_lbl.setText(strings_ko.REGISTER["done"].format(slot=self._slot_name(slot)))
            self._done_banner.setVisible(True)
            if upd.slot_mismatch:
                self._mismatch_lbl.setText(strings_ko.REGISTER["slot_mismatch"].format(
                    requested=self._slot_name(upd.slot), actual=self._slot_name(upd.registered_slot)))
                self._mismatch_banner.setVisible(True)
                self._rollback_toggle.setChecked(True)
            self._progress_close_btn.setText(strings_ko.APP["button_ok"])
            self._progress_close_btn.setObjectName("PrimaryBtn")
            self._progress_close_btn.style().unpolish(self._progress_close_btn)
            self._progress_close_btn.style().polish(self._progress_close_btn)
        elif stage == RegistrationStage.FAILED:
            self._finished_view = True
            self._autofill_lbl.setVisible(False)
            self._err_lbl.setText(strings_ko.error_message(upd.error_code or "register_failed"))
            self._err_banner.setVisible(True)
            self._rollback_toggle.setChecked(True)
            self._progress_close_btn.setText(strings_ko.APP["button_close"])
        elif stage == RegistrationStage.CANCELLED:
            self.reject()
            return
        self._fit_height()

    def _copy_prepared_location(self) -> None:
        """Copy the prepared file's location for EOS Utility 3's file dialog (not shown on screen)."""
        if not (self._prepared_path and self._prepared_path.exists()):
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(self._prepared_path))
            self._file_hint_lbl.setText(strings_ko.REGISTER["copy_location_done"])

    def _reveal_prepared_file(self) -> None:
        if self._prepared_path and self._prepared_path.exists():
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", str(self._prepared_path)])

    def _on_progress_close(self) -> None:
        if self._session and not self._session.is_finished:
            self._session.cancel()
        if self._done_banner.isVisible():
            self.accept()
        else:
            self.reject()

    def reject(self) -> None:
        if self._session and not self._session.is_finished:
            self._session.cancel()
        super().reject()
