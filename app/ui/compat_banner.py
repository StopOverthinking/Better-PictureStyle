"""Compatibility-check banner + status mapping for the main window (A1 flow).

Everything shown here comes from ``strings_ko`` (plus the camera's own model / firmware text).
Internal details (``detail_internal``, error codes, exception text) are never displayed.

The mapping functions are pure so the UI states can be unit tested without a camera.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app.core import strings_ko
from app.core.compat_cache import CompatibilityStatus
from app.core.compat_flow import CheckPhase
from app.core.registrar import CompatibilityReport
from app.ui.icons import svg_pixmap
from app.ui.theme import PALETTE

# Banner kinds -> (frame objectName, icon, icon colour)
_KIND_STYLE = {
    "info": ("BannerInfo", "refresh", PALETTE["text_muted"]),
    "action": ("BannerAction", "info", PALETTE["accent"]),
    "ok": ("BannerOk", "check", PALETTE["ok"]),
    "warn": ("BannerWarn", "warn", PALETTE["warn_text"]),
    "danger": ("BannerDanger", "warn", PALETTE["danger_text"]),
}

_NOT_CONNECTED_CODES = frozenset({"camera_not_connected"})


@dataclass(frozen=True)
class BannerContent:
    kind: str                    # info | action | ok | warn | danger
    title: str
    body: str = ""
    note: str = ""
    can_cancel: bool = False
    can_retry: bool = False
    can_dismiss: bool = False
    can_connect: bool = False     # [카메라 연결하기] -> back to the '준비' screen


@dataclass(frozen=True)
class PillState:
    text: str
    color_key: str               # PALETTE key for the dot
    emphasized: bool = False
    tooltip: str = ""


def content_for_phase(phase: CheckPhase) -> BannerContent:
    """Progress -> banner. Phases that need the user's hands in EOS Utility 3 are 'action'."""
    c = strings_ko.COMPAT
    if phase is CheckPhase.OBSERVE_OPEN_WINDOW:
        return BannerContent("action", c["check_needs_action"], c["phase_open_window"],
                             c["phase_wait_note"], can_cancel=True)
    if phase is CheckPhase.OBSERVE_SELECT_FILE:
        return BannerContent("action", c["check_needs_action"], c["phase_select_file"],
                             c["phase_wait_note"], can_cancel=True)
    if phase is CheckPhase.OBSERVE_SELECT_FILE_AUTO:
        return BannerContent("action", c["check_needs_action"], c["phase_select_file_auto"],
                             c["phase_wait_note"], can_cancel=True)
    if phase is CheckPhase.OBSERVE_CONNECTING:
        return BannerContent("info", c["checking"], c["phase_connecting"], c["phase_wait_note"],
                             can_cancel=True)
    if phase is CheckPhase.CHECKING:
        return BannerContent("info", c["checking"], c["phase_checking"], can_cancel=True)
    return BannerContent("info", c["checking"], c["phase_detecting"], can_cancel=True)


def content_for_cancelling() -> BannerContent:
    return BannerContent("info", strings_ko.COMPAT["checking"], strings_ko.COMPAT["cancelling"])


_SOFTWARE_CAUSE_CODES = frozenset({"canon_software_unusable", "eos_utility_missing"})


def incompatible_title(report: CompatibilityReport) -> str:
    """Title of an INCOMPATIBLE result that names the cause when the check could tell it.

    ``compat_incompatible`` is only reached after the EOS Utility 3 hooks verified, so it is the
    camera model; the software codes are this computer's EOS Utility 3. Anything else stays generic.
    """
    c = strings_ko.COMPAT
    if report.error_code in _SOFTWARE_CAUSE_CODES:
        return c["incompatible_software"]
    if report.error_code == "compat_incompatible":
        model = (report.snapshot.camera_model or "").strip()
        return c["incompatible_camera"].format(model=model) if model else c["incompatible_camera_unnamed"]
    return c["incompatible"]


def content_for_report(report: Optional[CompatibilityReport]) -> BannerContent:
    """Final report -> banner. Only COMPATIBLE is positive; everything else blocks (fail-closed)."""
    c = strings_ko.COMPAT
    if report is None:
        return BannerContent("warn", c["unknown"], strings_ko.error_message("compat_unknown"),
                             strings_ko.ENVIRONMENT["save_only_available"], can_retry=True,
                             can_dismiss=True)
    if report.can_register and report.status is CompatibilityStatus.COMPATIBLE:
        return BannerContent("ok", c["compatible"], c["cached"] if report.from_cache else "",
                             can_dismiss=True)
    message = strings_ko.error_message(report.error_code or "compat_unknown")
    if report.status is CompatibilityStatus.INCOMPATIBLE:
        return BannerContent("danger", incompatible_title(report), message, c["incompatible_detail"],
                             can_retry=True, can_dismiss=True)
    return BannerContent("warn", c["unknown"], message, strings_ko.ENVIRONMENT["save_only_available"],
                         can_retry=True, can_dismiss=True)


def content_for_editor(report: Optional[CompatibilityReport]) -> Optional[BannerContent]:
    """Banner on the editor page. None (hidden) once the camera is verified COMPATIBLE.

    Without a camera (manual skip) or with a blocked result, a subtle notice offers
    [카메라 연결하기] so the user can return to the '준비' screen at any time.
    """
    if report is not None and report.can_register and report.status is CompatibilityStatus.COMPATIBLE:
        return None
    e = strings_ko.EDITOR_BANNER
    if report is None or report.error_code in _NOT_CONNECTED_CODES:
        return BannerContent("info", e["no_camera_title"], e["no_camera_body"],
                             can_dismiss=True, can_connect=True)
    # Compact two lines (title + what still works); the full reason stays on '호환성 확인'
    # and in the status pill tooltip.
    base = content_for_report(report)
    return BannerContent(base.kind, base.title, base.note or base.body, can_dismiss=True, can_connect=True)


def pill_state(report: Optional[CompatibilityReport], checking: bool, camera_model: str = "") -> PillState:
    """``camera_model``: a camera seen by the connection check but not verified (yet)."""
    if checking:
        return PillState(strings_ko.COMPAT["status_checking"], "warn_text",
                         tooltip=strings_ko.COMPAT["checking"])
    if report is None:
        if camera_model:
            return PillState(camera_model, "text_muted", tooltip=strings_ko.COMPAT["register_blocked_reason"])
        return PillState(strings_ko.ENV_INFO["not_connected_value"], "text_dim")
    if report.can_register and report.status is CompatibilityStatus.COMPATIBLE:
        model = report.snapshot.camera_model or strings_ko.ENV_INFO["unknown_value"]
        return PillState(model, "ok", emphasized=True, tooltip=strings_ko.COMPAT["compatible"])
    message = report.user_message() or ""
    if report.status is CompatibilityStatus.INCOMPATIBLE:
        return PillState(strings_ko.COMPAT["status_incompatible"], "danger_text", emphasized=True,
                         tooltip=f"{incompatible_title(report)}. {message}".strip())
    if report.error_code in _NOT_CONNECTED_CODES or not report.snapshot.camera_model:
        return PillState(strings_ko.ENV_INFO["not_connected_value"], "text_dim", tooltip=message)
    return PillState(strings_ko.COMPAT["status_unknown"], "warn_text", tooltip=message)


def register_block_reason(has_doc: bool, checking: bool, report: Optional[CompatibilityReport]) -> str:
    """Tooltip for a disabled [카메라에 등록] button ('' when registration is allowed)."""
    if not has_doc:
        return strings_ko.FILE["no_file_selected"]
    if checking:
        return strings_ko.COMPAT["register_blocked_checking"]
    if report is None or not report.can_register:
        if report is not None and report.error_code:
            return f"{strings_ko.COMPAT['register_blocked_reason']} {report.user_message()}"
        return strings_ko.COMPAT["register_blocked_reason"]
    return ""


class CompatBanner(QFrame):
    """One-line-of-sight banner under the top bar: progress, user action, result."""

    cancel_requested = Signal()
    retry_requested = Signal()
    connect_requested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("BannerInfo")
        self.content: Optional[BannerContent] = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(14, 10, 12, 10)
        outer.setSpacing(10)

        self._icon = QLabel()
        self._icon.setFixedSize(18, 18)
        outer.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignTop)

        texts = QVBoxLayout()
        texts.setSpacing(3)
        self._title = QLabel()
        self._title.setWordWrap(True)
        self._title.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px; font-weight: 700;")
        texts.addWidget(self._title)
        self._body = QLabel()
        self._body.setWordWrap(True)
        self._body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._body.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12px; line-height: 1.4;")
        texts.addWidget(self._body)
        self._note = QLabel()
        self._note.setWordWrap(True)
        self._note.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11.5px;")
        texts.addWidget(self._note)
        outer.addLayout(texts, stretch=1)

        self.cancel_btn = QPushButton(strings_ko.COMPAT["button_cancel_check"])
        self.retry_btn = QPushButton(strings_ko.COMPAT["button_recheck"])
        self.connect_btn = QPushButton(strings_ko.EDITOR_BANNER["button_connect"])
        self.dismiss_btn = QPushButton(strings_ko.COMPAT["button_dismiss"])
        for btn in (self.cancel_btn, self.retry_btn, self.connect_btn, self.dismiss_btn):
            btn.setObjectName("BannerBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            outer.addWidget(btn, alignment=Qt.AlignmentFlag.AlignTop)
        self.cancel_btn.clicked.connect(self._on_cancel)
        self.retry_btn.clicked.connect(self.retry_requested.emit)
        self.connect_btn.clicked.connect(self.connect_requested.emit)
        self.dismiss_btn.clicked.connect(self.hide)
        self.setVisible(False)

    def _on_cancel(self) -> None:
        self.cancel_btn.setEnabled(False)
        self.cancel_requested.emit()

    def show_content(self, content: BannerContent) -> None:
        self.content = content
        name, icon, color = _KIND_STYLE.get(content.kind, _KIND_STYLE["info"])
        self.setObjectName(name)
        self.style().unpolish(self)
        self.style().polish(self)
        self._icon.setPixmap(svg_pixmap(icon, color, 17))
        self._title.setText(content.title)
        self._body.setText(content.body)
        self._body.setVisible(bool(content.body))
        self._note.setText(content.note)
        self._note.setVisible(bool(content.note))
        self.cancel_btn.setVisible(content.can_cancel)
        self.cancel_btn.setEnabled(content.can_cancel)
        self.retry_btn.setVisible(content.can_retry)
        self.connect_btn.setVisible(content.can_connect)
        self.dismiss_btn.setVisible(content.can_dismiss)
        self.setVisible(True)

    def visible_texts(self) -> list[str]:
        out = [w.text() for w in (self._title, self._body, self._note) if w.text()]
        out += [b.text() for b in (self.cancel_btn, self.retry_btn, self.connect_btn, self.dismiss_btn)
                if not b.isHidden()]
        return out


__all__ = [
    "BannerContent", "PillState", "CompatBanner", "content_for_phase", "content_for_cancelling",
    "content_for_report", "content_for_editor", "pill_state", "register_block_reason",
]
