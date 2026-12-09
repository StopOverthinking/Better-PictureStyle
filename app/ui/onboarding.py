"""Onboarding pages of the main window: '준비' (camera wait) and '호환성 확인'.

Both pages only *display* state; the main window owns the flow (polling, checks, page switches).
Every visible text comes from ``strings_ko`` (plus the camera's own model / firmware text).
The view mapping functions are pure so the screens can be unit tested without a camera.

Timing (all configurable so tests run fast and deterministically):
- ``CompatPage(skip_anim_ms=...)``: the skip progress bar for an already verified camera,
- ``CompatPage(success_advance_ms=...)``: the short beat after a fresh COMPATIBLE result.
Both end in ``advance_requested`` unless :meth:`CompatPage.stop_all` was called first.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from app.core import strings_ko
from app.core.camera_detect import CameraIdentity
from app.core.compat_cache import CompatibilityStatus
from app.core.compat_flow import CheckPhase, ConnectionState, ConnectionStatus
from app.core.registrar import CompatibilityReport
from app.ui import compat_banner
from app.ui.icons import svg_pixmap
from app.ui.theme import PALETTE

CARD_WIDTH = 540
SKIP_PROGRESS_MAX = 1000

# Row kinds -> (icon, colour)
_ROW_STYLE = {
    "ok": ("check", PALETTE["ok"]),
    "wait": ("info", PALETTE["text_dim"]),
    "checking": ("refresh", PALETTE["text_muted"]),
    "warn": ("warn", PALETTE["warn_text"]),
}

# Halo kinds -> frame objectName
_HALO_NAMES = {
    "neutral": "IconHalo",
    "ok": "IconHaloOk",
    "warn": "IconHaloWarn",
    "danger": "IconHaloDanger",
    "action": "IconHaloAction",
}


# ---------------------------------------------------------------------------
# Pure view mapping
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RowView:
    kind: str        # ok | wait | checking | warn
    value: str


@dataclass(frozen=True)
class PrepareView:
    installed: RowView
    camera: RowView
    running: RowView
    hint: str
    hint_kind: str = "info"   # info | ok | warn


def prepare_view(status: Optional[ConnectionStatus]) -> PrepareView:
    """Connection probe result -> '준비' checklist + one plain-Korean hint."""
    p = strings_ko.PREPARE
    if status is None:
        checking = RowView("checking", p["value_checking"])
        return PrepareView(checking, checking, checking, p["hint_checking"])
    ok, waiting = RowView("ok", p["value_ok"]), RowView("wait", p["value_waiting"])
    installed = ok if status.eu3_installed else RowView("warn", p["value_missing"])
    if status.state is ConnectionState.MULTIPLE:
        camera = RowView("warn", p["value_multiple"])
    elif status.camera is not None:
        camera = RowView("ok", status.camera.model)
    else:
        camera = waiting
    running = ok if status.eu3_running else waiting
    state = status.state
    if state is ConnectionState.EU3_MISSING:
        return PrepareView(installed, camera, running, p["hint_eu3_missing"], "warn")
    if state is ConnectionState.MULTIPLE:
        return PrepareView(installed, camera, running, p["hint_multiple"], "warn")
    if state is ConnectionState.NEEDS_EU3:
        return PrepareView(installed, camera, running, p["hint_needs_eu3"], "info")
    if state is ConnectionState.READY and status.camera is not None:
        return PrepareView(installed, camera, running, p["hint_ready"].format(model=status.camera.model), "ok")
    return PrepareView(installed, camera, running, p["hint_waiting"], "info")


def action_step_states(phase: CheckPhase) -> Optional[tuple[str, str, str]]:
    """EU3 hand-off phases -> state of the 3 numbered steps (done | active | idle), else None."""
    if phase is CheckPhase.OBSERVE_OPEN_WINDOW:
        return ("active", "active", "idle")
    if phase in (CheckPhase.OBSERVE_SELECT_FILE, CheckPhase.OBSERVE_SELECT_FILE_AUTO):
        return ("done", "done", "active")
    return None


# ---------------------------------------------------------------------------
# Small widgets
# ---------------------------------------------------------------------------
class PulseDots(QWidget):
    """Three softly cycling dots: an unobtrusive 'waiting' indicator."""

    def __init__(self, count: int = 3, interval_ms: int = 380, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._count = max(1, count)
        self._index = 0
        self._timer = QTimer(self)
        self._timer.setInterval(max(16, interval_ms))
        self._timer.timeout.connect(self._tick)
        self.setFixedSize(14 * self._count + 6, 14)

    def _tick(self) -> None:
        self._index = (self._index + 1) % self._count
        self.update()

    def set_active(self, active: bool) -> None:
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()
        self.update()

    def is_active(self) -> bool:
        return self._timer.isActive()

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(self._count):
            lit = self._timer.isActive() and i == self._index
            color = QColor(PALETTE["text"] if lit else PALETTE["text_dim"])
            if not lit:
                color.setAlpha(150)
            painter.setBrush(color)
            r = 4.0 if lit else 3.2
            cx = 7 + i * 14 + 3
            painter.drawEllipse(QRectF(cx - r, 7 - r, 2 * r, 2 * r))
        painter.end()


class _IconHalo(QFrame):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("IconHalo")
        self.setFixedSize(68, 68)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.icon)

    def set_icon(self, name: str, color: str, kind: str = "neutral") -> None:
        self.setObjectName(_HALO_NAMES.get(kind, "IconHalo"))
        self.style().unpolish(self)
        self.style().polish(self)
        self.icon.setPixmap(svg_pixmap(name, color, 30))


class _CheckRow(QWidget):
    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(9)
        self.icon = QLabel()
        self.icon.setFixedSize(16, 16)
        lay.addWidget(self.icon)
        self.title = QLabel(title)
        self.title.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px;")
        lay.addWidget(self.title)
        lay.addStretch(1)
        self.value = QLabel()
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.value)
        self.kind = ""

    def apply(self, row: RowView) -> None:
        self.kind = row.kind
        icon, color = _ROW_STYLE.get(row.kind, _ROW_STYLE["wait"])
        self.icon.setPixmap(svg_pixmap(icon, color, 15))
        weight = 600 if row.kind in ("ok", "warn") else 500
        text_color = PALETTE["text"] if row.kind == "ok" else (
            PALETTE["warn_text"] if row.kind == "warn" else PALETTE["text_muted"])
        self.value.setStyleSheet(f"color: {text_color}; font-size: 12px; font-weight: {weight};")
        self.value.setText(row.value)


def _card() -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("OnboardCard")
    card.setFixedWidth(CARD_WIDTH)
    card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Maximum)
    lay = QVBoxLayout(card)
    lay.setContentsMargins(32, 26, 32, 24)
    lay.setSpacing(12)
    return card, lay


def _centered_page(page: QWidget, card: QFrame) -> None:
    page.setObjectName("OnboardPage")
    outer = QVBoxLayout(page)
    outer.setContentsMargins(18, 14, 18, 14)
    outer.addStretch(1)
    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(card)
    row.addStretch(1)
    outer.addLayout(row)
    outer.addStretch(1)


def _label(object_name: str, text: str = "", *, wrap: bool = True,
           align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignCenter) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName(object_name)
    lbl.setWordWrap(wrap)
    lbl.setAlignment(align)
    return lbl


def _visible_texts(root: QWidget) -> list[str]:
    out = []
    for w in [*root.findChildren(QLabel), *root.findChildren(QAbstractButton)]:
        if not w.isVisibleTo(root):
            continue
        if w.text():
            out.append(w.text())
    return out


# ---------------------------------------------------------------------------
# Page 0: '준비'
# ---------------------------------------------------------------------------
class PreparePage(QWidget):
    recheck_requested = Signal()
    skip_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        p = strings_ko.PREPARE
        card, lay = _card()
        _centered_page(self, card)

        self.halo = _IconHalo()
        self.halo.set_icon("camera", PALETTE["text"])
        lay.addWidget(self.halo, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.dots = PulseDots()
        lay.addWidget(self.dots, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.heading = _label("OnboardHeading", p["heading"])
        lay.addWidget(self.heading)
        self.instruction = _label("OnboardBody", p["instruction"])
        lay.addWidget(self.instruction)

        checklist = QFrame()
        checklist.setObjectName("CheckList")
        cl = QVBoxLayout(checklist)
        cl.setContentsMargins(16, 12, 16, 12)
        cl.setSpacing(9)
        self.row_installed = _CheckRow(p["item_eu3_installed"])
        self.row_camera = _CheckRow(p["item_camera"])
        self.row_running = _CheckRow(p["item_eu3_running"])
        for row in (self.row_installed, self.row_camera, self.row_running):
            cl.addWidget(row)
        lay.addWidget(checklist)

        self.hint = _label("OnboardBody", "")
        lay.addWidget(self.hint)

        self.recheck_btn = QPushButton(p["button_recheck"])
        self.recheck_btn.setObjectName("SecondaryBtn")
        self.recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recheck_btn.clicked.connect(self.recheck_requested.emit)
        lay.addWidget(self.recheck_btn, alignment=Qt.AlignmentFlag.AlignHCenter)

        lay.addSpacing(4)
        self.skip_btn = QPushButton(p["button_skip"])
        self.skip_btn.setObjectName("GhostBtn")
        self.skip_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.skip_btn.clicked.connect(self.skip_requested.emit)
        lay.addWidget(self.skip_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.skip_note = _label("OnboardNote", p["skip_note"])
        lay.addWidget(self.skip_note)

        self.view: Optional[PrepareView] = None
        self.show_status(None)

    def set_waiting(self, active: bool) -> None:
        """Animated indicator on/off (on only while the screen is polling)."""
        self.dots.set_active(active)

    def show_status(self, status: Optional[ConnectionStatus]) -> PrepareView:
        view = prepare_view(status)
        self.view = view
        self.row_installed.apply(view.installed)
        self.row_camera.apply(view.camera)
        self.row_running.apply(view.running)
        color = {"ok": PALETTE["ok"], "warn": PALETTE["warn_text"]}.get(view.hint_kind, PALETTE["text_muted"])
        self.hint.setStyleSheet(f"color: {color}; font-size: 12.5px; font-weight: 600;")
        self.hint.setText(view.hint)
        if view.hint_kind == "ok":
            self.halo.set_icon("camera", PALETTE["ok"], "ok")
        elif view.hint_kind == "warn":
            self.halo.set_icon("camera", PALETTE["warn_text"], "warn")
        else:
            self.halo.set_icon("camera", PALETTE["text"])
        return view

    def visible_texts(self) -> list[str]:
        return _visible_texts(self)


# ---------------------------------------------------------------------------
# Page 1: '호환성 확인'
# ---------------------------------------------------------------------------
class CompatPage(QWidget):
    cancel_requested = Signal()
    advance_requested = Signal()          # go to '픽처스타일 선택 및 조정'
    force_recheck_requested = Signal()    # [다시 확인하기] during the skip staging
    retry_requested = Signal()            # [다시 확인] after a blocked result
    edit_only_requested = Signal()        # [카메라 없이 편집만 하기]

    MODES = ("idle", "checking", "cancelling", "success", "skip", "failure")

    def __init__(self, parent: Optional[QWidget] = None, *, skip_anim_ms: int = 1200,
                 success_advance_ms: int = 900) -> None:
        super().__init__(parent)
        self.skip_anim_ms = max(0, int(skip_anim_ms))
        self.success_advance_ms = max(0, int(success_advance_ms))
        self.mode = "idle"
        self.content: Optional[compat_banner.BannerContent] = None
        c = strings_ko.COMPAT_PAGE
        card, lay = _card()
        _centered_page(self, card)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addStretch(1)
        cam_icon = QLabel()
        cam_icon.setPixmap(svg_pixmap("camera", PALETTE["text_muted"], 17))
        cam_icon.setFixedSize(18, 18)
        head.addWidget(cam_icon)
        self.model_lbl = _label("CameraModel", c["camera_unknown"], wrap=False)
        head.addWidget(self.model_lbl)
        self.fw_lbl = _label("OnboardNote", "", wrap=False)
        head.addWidget(self.fw_lbl)
        head.addStretch(1)
        lay.addLayout(head)

        self.halo = _IconHalo()
        lay.addWidget(self.halo, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.dots = PulseDots()
        lay.addWidget(self.dots, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.badge = _label("SkipBadge", c["skip_badge"], wrap=False)
        lay.addWidget(self.badge, alignment=Qt.AlignmentFlag.AlignHCenter)

        self.title = _label("OnboardHeading", "")
        lay.addWidget(self.title)
        self.body = _label("OnboardBody", "")
        lay.addWidget(self.body)

        # Numbered EU3 hand-off steps
        self.steps_box = QFrame()
        self.steps_box.setObjectName("ActionSteps")
        sl = QVBoxLayout(self.steps_box)
        sl.setContentsMargins(16, 12, 16, 12)
        sl.setSpacing(8)
        steps_title = _label("OnboardNote", c["steps_title"], align=Qt.AlignmentFlag.AlignLeft)
        sl.addWidget(steps_title)
        self.step_nums: list[QLabel] = []
        self.step_texts: list[QLabel] = []
        for idx, text in enumerate(c["action_steps"], start=1):
            row = QHBoxLayout()
            row.setSpacing(10)
            num = QLabel(str(idx))
            num.setObjectName("StepNumIdle")
            num.setFixedSize(20, 20)
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(num, alignment=Qt.AlignmentFlag.AlignTop)
            txt = _label("OnboardBody", text, align=Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(txt, stretch=1)
            sl.addLayout(row)
            self.step_nums.append(num)
            self.step_texts.append(txt)
        lay.addWidget(self.steps_box)

        self.progress = QProgressBar()
        self.progress.setObjectName("SkipProgress")
        self.progress.setRange(0, SKIP_PROGRESS_MAX)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        lay.addWidget(self.progress)

        self.note = _label("OnboardNote", "")
        lay.addWidget(self.note)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_btn = self._button(strings_ko.COMPAT["button_cancel_check"], "SecondaryBtn", self._on_cancel)
        self.recheck_btn = self._button(c["button_recheck_force"], "SecondaryBtn", self._on_force_recheck)
        self.retry_btn = self._button(c["button_retry"], "SecondaryBtn", self.retry_requested.emit)
        self.edit_only_btn = self._button(c["button_edit_only"], "SecondaryBtn", self.edit_only_requested.emit)
        self.go_now_btn = self._button(c["button_go_now"], "PrimaryBtn", self._on_go_now)
        for btn in (self.cancel_btn, self.recheck_btn, self.retry_btn, self.edit_only_btn, self.go_now_btn):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        lay.addLayout(buttons)

        # Auto-advance: success beat (timer) / skip staging (animation, or timer when 0 ms)
        self._advance_timer = QTimer(self)
        self._advance_timer.setSingleShot(True)
        self._advance_timer.timeout.connect(self._auto_advance)
        self._anim = QVariantAnimation(self)
        self._anim.setStartValue(0)
        self._anim.setEndValue(SKIP_PROGRESS_MAX)
        self._anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._anim.valueChanged.connect(lambda v: self.progress.setValue(int(v)))
        self._anim.finished.connect(self._auto_advance)
        self._advance_armed = False

        self._apply_layout(halo=None, dots=False, badge=False, steps=None, progress=False, buttons=())

    # -- helpers ---------------------------------------------------------------
    def _button(self, text: str, name: str, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.setObjectName(name)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(slot)
        return btn

    def _apply_layout(self, *, halo: Optional[tuple[str, str, str]], dots: bool, badge: bool,
                      steps: Optional[tuple[str, str, str]], progress: bool,
                      buttons: tuple[QPushButton, ...]) -> None:
        self.halo.setVisible(halo is not None)
        if halo is not None:
            self.halo.set_icon(*halo)
        self.dots.setVisible(dots)
        self.dots.set_active(dots)
        self.badge.setVisible(badge)
        self.steps_box.setVisible(steps is not None)
        if steps is not None:
            names = {"done": "StepNumDone", "active": "StepNumActive", "idle": "StepNumIdle"}
            for num, txt, state in zip(self.step_nums, self.step_texts, steps):
                num.setObjectName(names[state])
                num.style().unpolish(num)
                num.style().polish(num)
                color = PALETTE["text"] if state == "active" else PALETTE["text_muted"]
                weight = 600 if state == "active" else 400
                txt.setStyleSheet(f"color: {color}; font-size: 12.5px; font-weight: {weight};")
        self.progress.setVisible(progress)
        for btn in (self.cancel_btn, self.recheck_btn, self.retry_btn, self.edit_only_btn, self.go_now_btn):
            btn.setVisible(btn in buttons)
            btn.setEnabled(True)

    def _set_texts(self, title: str, body: str = "", note: str = "") -> None:
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))
        self.note.setText(note)
        self.note.setVisible(bool(note))

    # -- public state API --------------------------------------------------------
    def set_camera(self, camera: Optional[CameraIdentity], report: Optional[CompatibilityReport] = None) -> None:
        model = camera.model if camera else ""
        firmware = camera.firmware if camera else ""
        if report is not None and report.snapshot.camera_model:
            model = model or report.snapshot.camera_model
            firmware = firmware or report.snapshot.camera_firmware
        self.model_lbl.setText(model or strings_ko.COMPAT_PAGE["camera_unknown"])
        self.fw_lbl.setText(strings_ko.COMPAT_PAGE["firmware"].format(firmware=firmware) if firmware else "")
        self.fw_lbl.setVisible(bool(firmware))

    def show_checking(self, phase: CheckPhase = CheckPhase.DETECTING) -> None:
        self.stop_all()
        self.mode = "checking"
        content = compat_banner.content_for_phase(phase)
        self.content = content
        steps = action_step_states(phase)
        c = strings_ko.COMPAT_PAGE
        if steps is not None:
            if phase is CheckPhase.OBSERVE_SELECT_FILE_AUTO:
                self.step_texts[2].setText(c["action_step_auto"])
            else:
                self.step_texts[2].setText(c["action_steps"][2])
            self._apply_layout(halo=("info", PALETTE["accent"], "action"), dots=False, badge=False,
                               steps=steps, progress=False, buttons=(self.cancel_btn,))
            self._set_texts(content.title, "", f"{c['no_write_note']} {content.note}".strip())
        else:
            self._apply_layout(halo=None, dots=True, badge=False, steps=None, progress=False,
                               buttons=(self.cancel_btn,))
            self._set_texts(c["checking_title"], content.body, content.note)

    def show_cancelling(self) -> None:
        self.stop_all()
        self.mode = "cancelling"
        self.content = compat_banner.content_for_cancelling()
        self._apply_layout(halo=None, dots=True, badge=False, steps=None, progress=False, buttons=())
        self._set_texts(strings_ko.COMPAT_PAGE["checking_title"], self.content.body)

    def show_success(self) -> None:
        self.stop_all()
        self.mode = "success"
        c = strings_ko.COMPAT_PAGE
        self.content = compat_banner.BannerContent("ok", c["success_title"], c["success_body"])
        self._apply_layout(halo=("check", PALETTE["ok"], "ok"), dots=False, badge=False, steps=None,
                           progress=False, buttons=(self.go_now_btn,))
        self._set_texts(c["success_title"], c["success_body"])
        self._advance_armed = True
        self._advance_timer.start(self.success_advance_ms)

    def show_skip(self) -> None:
        """Explicit 'skip' staging for a camera verified earlier: badge + filling progress bar."""
        self.stop_all()
        self.mode = "skip"
        c = strings_ko.COMPAT_PAGE
        self.content = compat_banner.BannerContent("ok", c["skip_title"], c["skip_body"])
        self._apply_layout(halo=("skip", PALETTE["ok"], "ok"), dots=False, badge=True, steps=None,
                           progress=True, buttons=(self.recheck_btn, self.go_now_btn))
        self._set_texts(c["skip_title"], c["skip_body"])
        self.progress.setValue(0)
        self._advance_armed = True
        if self.skip_anim_ms > 0:
            self._anim.setDuration(self.skip_anim_ms)
            self._anim.start()
        else:
            self.progress.setValue(SKIP_PROGRESS_MAX)
            self._advance_timer.start(0)

    def show_failure(self, report: Optional[CompatibilityReport], from_record: bool = False) -> None:
        """Blocked result (fail-closed): explain, offer [다시 확인] / [카메라 없이 편집만 하기]."""
        self.stop_all()
        self.mode = "failure"
        content = compat_banner.content_for_report(report)
        self.content = content
        incompatible = report is not None and report.status is CompatibilityStatus.INCOMPATIBLE
        halo = ("warn", PALETTE["danger_text"], "danger") if incompatible else ("warn", PALETTE["warn_text"], "warn")
        note = strings_ko.COMPAT_PAGE["record_note"] if from_record else content.note
        body = content.body
        if body.startswith(content.title):      # the heading already says the first sentence
            body = body[len(content.title):].lstrip(". ") or body
        self._apply_layout(halo=halo, dots=False, badge=False, steps=None, progress=False,
                           buttons=(self.retry_btn, self.edit_only_btn))
        self._set_texts(content.title, body, note)

    def stop_all(self) -> None:
        """Stop every timer / animation (no advance afterwards)."""
        self._advance_armed = False
        self._advance_timer.stop()
        if self._anim.state() != QVariantAnimation.State.Stopped:
            self._anim.stop()
        self.dots.set_active(False)

    @property
    def is_animating(self) -> bool:
        return (self._anim.state() == QVariantAnimation.State.Running) or self._advance_timer.isActive()

    def skip_progress(self) -> int:
        return int(self.progress.value())

    def visible_texts(self) -> list[str]:
        return _visible_texts(self)

    # -- slots -----------------------------------------------------------------
    def _auto_advance(self) -> None:
        if not self._advance_armed or self.mode not in ("success", "skip"):
            return
        self._advance_armed = False
        self.advance_requested.emit()

    def _on_go_now(self) -> None:
        self.stop_all()
        self.advance_requested.emit()

    def _on_force_recheck(self) -> None:
        self.stop_all()
        self.force_recheck_requested.emit()

    def _on_cancel(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.cancel_requested.emit()


__all__ = [
    "CARD_WIDTH", "PrepareView", "RowView", "prepare_view", "action_step_states",
    "PulseDots", "PreparePage", "CompatPage",
]
