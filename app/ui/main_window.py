"""Main window for Better Picture Style (Track A).

Icon-driven, low-text neutral studio-dark layout with a guided 4-step flow
(top stepper: 준비 -> 호환성 확인 -> 픽처스타일 선택 및 조정 -> 등록):

- Page 0 '준비': waits for the camera. A lightweight read-only connection check (camera identity
  + EOS Utility 3 install / running; never attaches to EOS Utility 3) is polled every
  ``poll_interval_ms`` while this page is shown (single-flight). One camera + a running
  EOS Utility 3 -> page 1. "카메라 없이 미리보기 · 저장만 하기" -> page 2 without registration.
- Page 1 '호환성 확인': the background compatibility run. A fresh COMPATIBLE result shows a short
  confirmation and advances; a camera verified earlier shows an explicit skip staging (badge +
  filling progress bar) and advances; anything else stays here, fail-closed.
- Page 2 '픽처스타일 선택 및 조정': preview canvas + file / sliders / save / register.
  A subtle banner (with [카메라 연결하기]) appears only when registration is not possible.
- Step 3 '등록': the RegisterDialog.

Only a verified COMPATIBLE report (fresh or from an earlier check) enables [카메라에 등록].
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QSize, QTimer, Signal
from PySide6.QtGui import (
    QDragEnterEvent, QDropEvent, QFont, QIcon, QImage, QPainter, QPainterPath, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QSizePolicy, QSlider, QStackedWidget,
    QVBoxLayout, QWidget,
)

from app.core import diagnostics, lut_math, resources, strings_ko
from app.core.camera_detect import CameraIdentity
from app.core.compat_cache import CompatibilityCache, CompatibilityStatus
from app.core.compat_flow import (
    CheckPhase, CompatibilityRun, CompatibilityRunResult, ConnectionProbeRun, ConnectionStatus,
)
from app.core.env_detect import CanonEnvironment, discover_canon_environment
from app.core.registrar import CompatibilityReport
from app.ui import compat_banner
from app.ui.compat_banner import CompatBanner
from app.ui.credits_dialog import CreditsDialog
from app.ui.onboarding import CompatPage, PreparePage
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.register_dialog import RegisterDialog
from app.ui.theme import PALETTE, STYLESHEET

log = logging.getLogger(__name__)

SAMPLES_DIR = resources.samples_dir()
PREVIEW_MAX_SIDE = 960
PREVIEW_DEBOUNCE_MS = 40  # slider drags coalesce into one preview render after this pause
CLOSE_WAIT_SECONDS = 3.0
PROBE_CLOSE_WAIT_SECONDS = 1.0
SAVE_CLOSE_WAIT_SECONDS = 3.0  # a save in flight gets this long to finish writing on close

# Background file jobs (.pf3 / .cube open and adjusted .pf3 save)
FILE_JOB_LOAD, FILE_JOB_SAVE = "load", "save"

# Pages of the central stack / steps of the top stepper (0-based)
PAGE_PREPARE, PAGE_COMPAT, PAGE_EDITOR = 0, 1, 2
STEP_PREPARE, STEP_COMPAT, STEP_EDIT, STEP_REGISTER = 0, 1, 2, 3

# Default timings (constructor parameters; tests use small values)
POLL_INTERVAL_MS = 2000       # '준비' connection polling
MIN_PREPARE_MS = 300          # '준비' stays visible at least this long before moving on
SKIP_ANIM_MS = 1200           # skip staging for a camera verified earlier
SUCCESS_ADVANCE_MS = 900      # beat after a fresh COMPATIBLE result

# A blocked result whose fix is "connect / start something": [다시 확인] returns to '준비'.
_RETRY_VIA_PREPARE = frozenset({
    "camera_not_connected", "camera_multiple", "eos_utility_not_running", "eos_utility_missing",
})

# factory(force_recheck, on_progress, on_finished) -> object with start() / cancel() / wait()
CompatRunFactory = Callable[..., object]
# factory(on_finished) -> object with start() / cancel() / wait()
ConnectionProbeFactory = Callable[..., object]


def _run_finished(run: object) -> bool:
    wait = getattr(run, "wait", None)
    try:
        return bool(callable(wait) and wait(0))
    except Exception:  # noqa: BLE001
        return False


class _ClickableFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.clicked.emit()
        super().mouseReleaseEvent(event)


STYLE_NAME_MAX_CHARS = 31
MIN_WINDOW_HEIGHT = 620

CONTROL_CARD_WIDTH = 332
# Text width inside a notice chip of the control card: card - card margins (2 x 18)
# - chip margins (2 x 10) - icon (15) - spacing (8) - borders, rounded down.
CHIP_TEXT_WIDTH = CONTROL_CARD_WIDTH - 36 - 20 - 15 - 8 - 5


def _pin_wrapped_height(label: QLabel) -> None:
    """Reserve the full wrapped height so a crowded card cannot squeeze the text out of view."""
    label.ensurePolished()
    label.setMinimumHeight(max(0, label.heightForWidth(CHIP_TEXT_WIDTH)))


def _ascii_style_name(text: str) -> str:
    """Keep only what a camera style name can hold: printable ASCII, 31 characters."""
    return "".join(ch for ch in str(text or "") if " " <= ch <= "~")[:STYLE_NAME_MAX_CHARS]


def _np_to_qpixmap(rgb: np.ndarray) -> QPixmap:
    h, w, _ = rgb.shape
    contiguous = np.ascontiguousarray(rgb, dtype=np.uint8)
    qimg = QImage(contiguous.data, w, h, w * 3, QImage.Format.Format_RGB888)
    return QPixmap.fromImage(qimg.copy())


def _rounded_thumbnail(path: Path, size: QSize) -> QIcon:
    im = Image.open(path).convert("RGB")
    target_w, target_h = size.width() * 2, size.height() * 2
    src_ratio = im.width / max(1, im.height)
    dst_ratio = target_w / max(1, target_h)
    if src_ratio > dst_ratio:
        new_w = int(im.height * dst_ratio)
        left = (im.width - new_w) // 2
        im = im.crop((left, 0, left + new_w, im.height))
    else:
        new_h = int(im.width / dst_ratio)
        top = (im.height - new_h) // 2
        im = im.crop((0, top, im.width, top + new_h))
    im = im.resize((target_w, target_h), Image.Resampling.LANCZOS)
    src_pix = _np_to_qpixmap(np.asarray(im, dtype=np.uint8))

    out = QPixmap(target_w, target_h)
    out.fill(Qt.GlobalColor.transparent)
    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path_clip = QPainterPath()
    path_clip.addRoundedRect(0, 0, target_w, target_h, 14, 14)
    painter.setClipPath(path_clip)
    painter.drawPixmap(0, 0, src_pix)
    painter.end()
    out.setDevicePixelRatio(2.0)
    return QIcon(out)


def _load_rgb_for_preview(path: Path) -> np.ndarray:
    im = Image.open(path).convert("RGB")
    im.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE), Image.Resampling.LANCZOS)
    return np.asarray(im, dtype=np.uint8)


class _SliderRow(QWidget):
    value_changed = Signal(int)

    def __init__(self, icon_name: str, label: str, lo: int, hi: int, default: int,
                 is_percent: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._default = default
        self._is_percent = is_percent

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(7)

        icon_lbl = QLabel()
        icon_lbl.setPixmap(svg_pixmap(icon_name, PALETTE["text_muted"], 15))
        icon_lbl.setFixedSize(16, 16)
        top.addWidget(icon_lbl)

        name_lbl = QLabel(label)
        name_lbl.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px; font-weight: 500;")
        top.addWidget(name_lbl)
        top.addStretch(1)

        self._val_lbl = QLabel()
        self._val_lbl.setStyleSheet(
            f"color: {PALETTE['text_muted']}; font-size: 12px; font-weight: 600;"
        )
        self._val_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self._val_lbl)
        outer.addLayout(top)

        self._slider = QSlider(Qt.Orientation.Horizontal)
        self._slider.setRange(lo, hi)
        self._slider.setValue(default)
        self._slider.valueChanged.connect(self._on_change)
        outer.addWidget(self._slider)

        self._update_label(default)

    def _update_label(self, val: int) -> None:
        if self._is_percent:
            self._val_lbl.setText(strings_ko.ADJUST["strength_value"].format(value=val))
        else:
            text = "0" if val == 0 else strings_ko.ADJUST["signed_value"].format(value=val)
            self._val_lbl.setText(text)

    def _on_change(self, val: int) -> None:
        self._update_label(val)
        self.value_changed.emit(val)

    def value(self) -> int:
        return int(self._slider.value())

    def set_value(self, val: int) -> None:
        self._slider.blockSignals(True)
        self._slider.setValue(val)
        self._slider.blockSignals(False)
        self._update_label(val)

    def reset(self) -> None:
        self.set_value(self._default)

    def setEnabled(self, enabled: bool) -> None:  # noqa: N802
        super().setEnabled(enabled)
        self._slider.setEnabled(enabled)


class _PreviewStage(QFrame):
    """Aspect-fit image canvas with compact floating preview badge and before/after toggle."""

    compare_toggled = Signal(bool)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("PreviewStage")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(560, 380)

        self._pixmap: Optional[QPixmap] = None

        self._img_label = QLabel(self)
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setStyleSheet("background: transparent;")

        # Top overlay bar (floating pills)
        self._notice_pill = QFrame(self)
        self._notice_pill.setObjectName("FloatingPill")
        pill_lay = QHBoxLayout(self._notice_pill)
        pill_lay.setContentsMargins(10, 5, 11, 5)
        pill_lay.setSpacing(6)
        eye = QLabel()
        eye.setPixmap(svg_pixmap("eye", PALETTE["text_muted"], 14))
        eye.setFixedSize(14, 14)
        pill_lay.addWidget(eye)
        notice_txt = QLabel(strings_ko.PREVIEW["notice"])
        notice_txt.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 11.5px; font-weight: 500;")
        pill_lay.addWidget(notice_txt)

        self._compare_btn = QPushButton(strings_ko.PREVIEW["toggle_after"], self)
        self._compare_btn.setObjectName("CompareBtn")
        self._compare_btn.setCheckable(True)
        self._compare_btn.setIcon(svg_icon("compare", PALETTE["text"], 14))
        self._compare_btn.setIconSize(QSize(14, 14))
        self._compare_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._compare_btn.toggled.connect(self._on_compare_toggled)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addWidget(self._img_label)

    def _on_compare_toggled(self, showing_before: bool) -> None:
        self._compare_btn.setText(
            strings_ko.PREVIEW["toggle_before"] if showing_before else strings_ko.PREVIEW["toggle_after"]
        )
        color = PALETTE["bg"] if showing_before else PALETTE["text"]
        self._compare_btn.setIcon(svg_icon("compare", color, 14))
        self.compare_toggled.emit(showing_before)

    def set_compare_enabled(self, enabled: bool) -> None:
        self._compare_btn.setEnabled(enabled)
        self._compare_btn.setVisible(enabled)
        if not enabled and self._compare_btn.isChecked():
            self._compare_btn.setChecked(False)

    def is_showing_before(self) -> bool:
        return self._compare_btn.isChecked()

    def set_image_rgb(self, rgb: np.ndarray) -> None:
        self._pixmap = _np_to_qpixmap(rgb)
        self._rescale()

    def _rescale(self) -> None:
        if self._pixmap is None:
            return
        avail = self._img_label.size()
        if avail.width() < 20 or avail.height() < 20:
            return
        scaled = self._pixmap.scaled(
            avail,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._img_label.setPixmap(scaled)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rescale()
        self._notice_pill.adjustSize()
        self._notice_pill.move(14, 14)
        self._compare_btn.adjustSize()
        self._compare_btn.move(self.width() - self._compare_btn.width() - 14, 14)


class MainWindow(QMainWindow):
    """Single-flow main screen for Better Picture Style."""

    # Worker thread -> UI thread (queued). Payload: (run token, CheckPhase / CompatibilityRunResult)
    _compat_progress_sig = Signal(object, object)
    _compat_finished_sig = Signal(object, object)
    # Connection probe worker -> UI thread. Payload: (probe token, ConnectionStatus)
    _probe_finished_sig = Signal(object, object)
    # File job worker -> UI thread. Payload: (job token, kind, (result, error))
    _file_job_finished_sig = Signal(object, object, object)
    # Public, UI thread: a load / save finished and its result was applied. (kind, ok)
    file_job_finished = Signal(str, bool)

    def __init__(self, parent: Optional[QWidget] = None, *,
                 compat_run_factory: Optional[CompatRunFactory] = None,
                 connection_probe_factory: Optional[ConnectionProbeFactory] = None,
                 auto_check: bool = True,
                 env: Optional[CanonEnvironment] = None,
                 poll_interval_ms: int = POLL_INTERVAL_MS,
                 min_prepare_ms: int = MIN_PREPARE_MS,
                 skip_anim_ms: int = SKIP_ANIM_MS,
                 success_advance_ms: int = SUCCESS_ADVANCE_MS) -> None:
        super().__init__(parent)
        self.setWindowTitle(strings_ko.APP["title"])
        icon_file = resources.icon_path()
        if icon_file.is_file():
            self.setWindowIcon(QIcon(str(icon_file)))
        self.resize(1100, 690)
        self.setMinimumSize(940, MIN_WINDOW_HEIGHT)
        self.setAcceptDrops(True)

        self._env: CanonEnvironment = env if env is not None else discover_canon_environment()
        self._cache = CompatibilityCache()
        self._compat_report: Optional[CompatibilityReport] = None
        self._camera: Optional[CameraIdentity] = None
        self._compat_run_factory: CompatRunFactory = compat_run_factory or self._default_run_factory
        self._compat_run = None
        self._compat_token: Optional[object] = None
        self._compat_from_record = False
        self._auto_check = bool(auto_check)
        self._auto_check_started = False
        self._closing = False
        self._compat_progress_sig.connect(self._on_compat_progress)
        self._compat_finished_sig.connect(self._on_compat_finished)

        # '준비' connection polling (single-flight; only while page 0 is shown)
        self._probe_factory: ConnectionProbeFactory = connection_probe_factory or self._default_probe_factory
        self._probe_run = None
        self._probe_token: Optional[object] = None
        self._connection: Optional[ConnectionStatus] = None
        self._min_prepare_ms = max(0, int(min_prepare_ms))
        self._prepare_entered_at = time.monotonic()
        self._probe_finished_sig.connect(self._on_probe_finished)
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(50, int(poll_interval_ms)))
        self._poll_timer.timeout.connect(self._on_poll_tick)
        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.timeout.connect(self._on_ready_timer)
        self._skip_anim_ms = skip_anim_ms
        self._success_advance_ms = success_advance_ms
        self._step_marks: dict[int, str] = {}   # step index -> "verified" | "skipped"
        self._abandoned_runs: list[object] = []  # cancelled checks still detaching (waited on close)

        self._doc: Optional[lut_math.LutDocument] = None
        self._error_code: Optional[str] = None   # code currently shown in the error chip
        # Background open / save (single slot; a newer load supersedes an older one)
        self._file_job_token: Optional[object] = None
        self._file_job_kind: Optional[str] = None
        self._file_job_thread: Optional[threading.Thread] = None
        self._file_job_finished_sig.connect(self._on_file_job_finished)
        self._sample_paths: list[Path] = sorted(SAMPLES_DIR.glob("sample_*.jpg"))
        self._thumb_buttons: list[QPushButton] = []
        self._source_rgb: Optional[np.ndarray] = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DEBOUNCE_MS)
        self._preview_timer.timeout.connect(self._render_preview)
        self._active_step = STEP_PREPARE  # 0..3 (the app always starts on '준비')

        self._build_ui()
        self._load_initial_sample()
        self._refresh_env_ui()
        self._sync_controls_state()
        self._set_active_step(STEP_PREPARE)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootCanvas")
        self.setCentralWidget(root)

        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        root_lay.addWidget(self._build_top_bar())
        self._drawer_holder = QWidget()
        drawer_lay = QVBoxLayout(self._drawer_holder)
        drawer_lay.setContentsMargins(18, 10, 18, 0)
        drawer_lay.addWidget(self._build_env_drawer())
        self._drawer_holder.setVisible(False)
        root_lay.addWidget(self._drawer_holder)

        # Page 0 '준비'
        self._prepare_page = PreparePage()
        self._prepare_page.recheck_requested.connect(self.probe_connection_now)
        self._prepare_page.skip_requested.connect(self.continue_without_camera)

        # Page 1 '호환성 확인'
        self._compat_page = CompatPage(skip_anim_ms=self._skip_anim_ms,
                                       success_advance_ms=self._success_advance_ms)
        self._compat_page.cancel_requested.connect(self.cancel_compat_check)
        self._compat_page.advance_requested.connect(self._on_compat_advance)
        self._compat_page.force_recheck_requested.connect(lambda: self.start_compat_check(force_recheck=True))
        self._compat_page.retry_requested.connect(self._on_compat_retry)
        self._compat_page.edit_only_requested.connect(self.continue_without_camera)

        # Page 2 '픽처스타일 선택 및 조정'
        editor = QWidget()
        editor_lay = QVBoxLayout(editor)
        editor_lay.setContentsMargins(0, 0, 0, 0)
        editor_lay.setSpacing(0)
        self._banner_holder = QWidget()
        holder_lay = QVBoxLayout(self._banner_holder)
        holder_lay.setContentsMargins(18, 12, 18, 0)
        holder_lay.setSpacing(8)
        self._compat_banner = CompatBanner()
        self._compat_banner.cancel_requested.connect(self.cancel_compat_check)
        self._compat_banner.retry_requested.connect(self.go_to_prepare)
        self._compat_banner.connect_requested.connect(self.go_to_prepare)
        self._compat_banner.dismiss_btn.clicked.connect(self._banner_holder.hide)
        holder_lay.addWidget(self._compat_banner)
        editor_lay.addWidget(self._banner_holder)

        body = QWidget()
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(18, 16, 18, 18)
        body_lay.setSpacing(16)

        body_lay.addLayout(self._build_preview_column(), stretch=1)
        body_lay.addWidget(self._build_control_card(), stretch=0)
        editor_lay.addWidget(body, stretch=1)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._prepare_page)   # PAGE_PREPARE
        self._stack.addWidget(self._compat_page)    # PAGE_COMPAT
        self._stack.addWidget(editor)               # PAGE_EDITOR
        self._stack.setCurrentIndex(PAGE_PREPARE)
        root_lay.addWidget(self._stack, stretch=1)

    def _build_top_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(54)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 16, 0)
        lay.setSpacing(12)

        # Brand mark + title (no subtitle)
        logo = QLabel()
        logo.setPixmap(svg_pixmap("aperture", PALETTE["accent"], 20))
        logo.setFixedSize(22, 22)
        lay.addWidget(logo)

        title = QLabel(strings_ko.APP["title"])
        title.setObjectName("AppTitle")
        lay.addWidget(title)

        lay.addStretch(1)

        # 4-step minimal stepper (0-based: 준비, 호환성 확인, 픽처스타일 선택 및 조정, 등록)
        stepper = QHBoxLayout()
        stepper.setSpacing(6)
        self._step_labels: list[QLabel] = []
        for idx, step_title in enumerate(strings_ko.STEPS["titles"]):
            if idx > 0:
                sep = QLabel("›")
                sep.setObjectName("StepSep")
                stepper.addWidget(sep, alignment=Qt.AlignmentFlag.AlignVCenter)
            lbl = QLabel(step_title)
            self._step_labels.append(lbl)
            stepper.addWidget(lbl, alignment=Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(stepper)

        lay.addStretch(1)

        # Camera status pill (dot + camera icon + short model/status); click = recheck
        self._status_pill = _ClickableFrame()
        self._status_pill.setObjectName("StatusPill")
        self._status_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._status_pill.clicked.connect(self._on_recheck_clicked)
        pill_lay = QHBoxLayout(self._status_pill)
        pill_lay.setContentsMargins(10, 5, 12, 5)
        pill_lay.setSpacing(7)

        self._status_dot = QLabel("●")
        self._status_dot.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 9px;")
        pill_lay.addWidget(self._status_dot)

        cam_icon = QLabel()
        cam_icon.setPixmap(svg_pixmap("camera", PALETTE["text_muted"], 14))
        cam_icon.setFixedSize(15, 15)
        pill_lay.addWidget(cam_icon)

        self._status_text = QLabel(strings_ko.ENV_INFO["not_connected_value"])
        self._status_text.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px; font-weight: 500;")
        pill_lay.addWidget(self._status_text)
        lay.addWidget(self._status_pill, alignment=Qt.AlignmentFlag.AlignVCenter)

        # Compact icon buttons: Recheck & Info drawer
        self._recheck_btn = QPushButton()
        self._recheck_btn.setObjectName("IconBtn")
        self._recheck_btn.setIcon(svg_icon("refresh", PALETTE["text_muted"], 16))
        self._recheck_btn.setIconSize(QSize(16, 16))
        self._recheck_btn.setFixedSize(30, 30)
        self._recheck_btn.setToolTip(strings_ko.COMPAT["button_recheck"])
        self._recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._recheck_btn.clicked.connect(self._on_recheck_clicked)
        lay.addWidget(self._recheck_btn)

        self._info_btn = QPushButton()
        self._info_btn.setObjectName("IconBtn")
        self._info_btn.setCheckable(True)
        self._info_btn.setIcon(svg_icon("info", PALETTE["text_muted"], 16))
        self._info_btn.setIconSize(QSize(16, 16))
        self._info_btn.setFixedSize(30, 30)
        self._info_btn.setToolTip(strings_ko.ENV_INFO["section_title"])
        self._info_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._info_btn.toggled.connect(self._toggle_env_drawer)
        lay.addWidget(self._info_btn)

        return bar

    def _build_env_drawer(self) -> QFrame:
        """Collapsible environment strip showing only consumer-safe 3 keys."""
        self._env_drawer = QFrame()
        self._env_drawer.setObjectName("EnvDrawer")
        self._env_drawer.setVisible(False)
        lay = QHBoxLayout(self._env_drawer)
        lay.setContentsMargins(18, 9, 18, 9)
        lay.setSpacing(24)

        self._env_cam_val = self._make_env_pair(lay, strings_ko.ENV_INFO["camera_model"])
        self._env_fw_val = self._make_env_pair(lay, strings_ko.ENV_INFO["firmware_version"])
        self._env_eu_val = self._make_env_pair(lay, strings_ko.ENV_INFO["eos_utility_version"])
        self._env_cache_lbl = QLabel(strings_ko.COMPAT["cached_short"])
        self._env_cache_lbl.setStyleSheet(f"color: {PALETTE['ok']}; font-size: 11.5px; font-weight: 600;")
        self._env_cache_lbl.setToolTip(strings_ko.COMPAT["cached"])
        self._env_cache_lbl.setVisible(False)
        lay.addWidget(self._env_cache_lbl)
        lay.addStretch(1)

        diag_btn = QPushButton(" " + strings_ko.DIAGNOSTICS["button"])
        diag_btn.setObjectName("IconBtn")
        diag_btn.setIcon(svg_icon("file_text", PALETTE["text_muted"], 14))
        diag_btn.setIconSize(QSize(14, 14))
        diag_btn.setStyleSheet(
            f"color: {PALETTE['text_muted']}; font-size: 11.5px; padding: 4px 9px;"
        )
        diag_btn.setToolTip(strings_ko.DIAGNOSTICS["description"])
        diag_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        diag_btn.clicked.connect(self._on_create_diagnostics)
        lay.addWidget(diag_btn)

        self._credits_btn = QPushButton(" " + strings_ko.CREDITS["button"])
        self._credits_btn.setObjectName("IconBtn")
        self._credits_btn.setIcon(svg_icon("info", PALETTE["text_muted"], 14))
        self._credits_btn.setIconSize(QSize(14, 14))
        self._credits_btn.setStyleSheet(
            f"color: {PALETTE['text_muted']}; font-size: 11.5px; padding: 4px 9px;"
        )
        self._credits_btn.setToolTip(strings_ko.CREDITS["tooltip"])
        self._credits_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._credits_btn.clicked.connect(self._on_show_credits)
        lay.addWidget(self._credits_btn)
        return self._env_drawer

    @staticmethod
    def _make_env_pair(parent_layout: QHBoxLayout, label: str) -> QLabel:
        pair = QHBoxLayout()
        pair.setSpacing(6)
        k = QLabel(label)
        k.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 11.5px;")
        v = QLabel(strings_ko.ENV_INFO["not_connected_value"])
        v.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12px; font-weight: 600;")
        pair.addWidget(k)
        pair.addWidget(v)
        parent_layout.addLayout(pair)
        return v

    def _build_preview_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(12)

        self._stage = _PreviewStage()
        self._stage.compare_toggled.connect(lambda _: self._render_preview())
        col.addWidget(self._stage, stretch=1)

        # Clean filmstrip dock (thumbnails only — no sample heading or text titles)
        dock = QHBoxLayout()
        dock.setContentsMargins(2, 0, 2, 0)
        dock.setSpacing(10)

        thumb_size = QSize(82, 54)
        for idx, spath in enumerate(self._sample_paths):
            btn = QPushButton()
            btn.setObjectName("ThumbBtn")
            btn.setCheckable(True)
            btn.setFixedSize(thumb_size.width() + 4, thumb_size.height() + 4)
            btn.setIcon(_rounded_thumbnail(spath, thumb_size))
            btn.setIconSize(thumb_size)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, i=idx: self._select_sample(i))
            self._thumb_buttons.append(btn)
            dock.addWidget(btn)

        open_img_btn = QPushButton(" 내 사진")
        open_img_btn.setObjectName("AddPhotoBtn")
        open_img_btn.setIcon(svg_icon("image_plus", PALETTE["text_muted"], 16))
        open_img_btn.setIconSize(QSize(16, 16))
        open_img_btn.setFixedHeight(thumb_size.height() + 4)
        open_img_btn.setToolTip(strings_ko.PREVIEW["button_open_image"])
        open_img_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_img_btn.clicked.connect(self._on_open_user_image)
        dock.addWidget(open_img_btn)

        dock.addStretch(1)
        col.addLayout(dock)
        return col

    def _build_control_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("ControlCard")
        card.setFixedWidth(CONTROL_CARD_WIDTH)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(14)

        # 1. File dropzone (shown when no file loaded)
        self._drop_btn = QPushButton("  .pf3 / .cube 열기")
        self._drop_btn_text = self._drop_btn.text()
        self._drop_btn.setObjectName("DropZone")
        self._drop_btn.setIcon(svg_icon("folder", PALETTE["text_muted"], 18))
        self._drop_btn.setIconSize(QSize(18, 18))
        self._drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._drop_btn.setToolTip(strings_ko.FILE["drop_hint"])
        self._drop_btn.clicked.connect(self._on_pick_lut_file)
        lay.addWidget(self._drop_btn)

        # Loaded file chip (replaces dropzone when file loaded)
        self._file_chip = QFrame()
        self._file_chip.setObjectName("FileChip")
        self._file_chip.setVisible(False)
        chip_lay = QHBoxLayout(self._file_chip)
        chip_lay.setContentsMargins(11, 9, 8, 9)
        chip_lay.setSpacing(8)

        self._file_status_icon = QLabel()
        self._file_status_icon.setFixedSize(16, 16)
        chip_lay.addWidget(self._file_status_icon)

        self._file_name_lbl = QLabel()
        self._file_name_lbl.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12.5px; font-weight: 600;")
        chip_lay.addWidget(self._file_name_lbl, stretch=1)

        change_btn = QPushButton()
        change_btn.setObjectName("IconBtn")
        change_btn.setIcon(svg_icon("folder", PALETTE["text_muted"], 15))
        change_btn.setIconSize(QSize(15, 15))
        change_btn.setFixedSize(26, 26)
        change_btn.setToolTip(strings_ko.FILE["button_open"])
        change_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        change_btn.clicked.connect(self._on_pick_lut_file)
        chip_lay.addWidget(change_btn)
        self._change_btn = change_btn
        lay.addWidget(self._file_chip)

        # Compact inline .cube warning chip (shown ONLY when .cube is selected)
        self._cube_warn_chip = QFrame()
        self._cube_warn_chip.setObjectName("WarnChip")
        self._cube_warn_chip.setVisible(False)
        warn_lay = QHBoxLayout(self._cube_warn_chip)
        warn_lay.setContentsMargins(10, 8, 10, 8)
        warn_lay.setSpacing(8)
        w_icon = QLabel()
        w_icon.setPixmap(svg_pixmap("warn", PALETTE["warn_text"], 15))
        w_icon.setFixedSize(15, 15)
        w_icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        warn_lay.addWidget(w_icon, alignment=Qt.AlignmentFlag.AlignTop)
        w_txt = QLabel(strings_ko.FILE["cube_warning"])
        w_txt.setWordWrap(True)
        w_txt.setStyleSheet(f"color: {PALETTE['warn_text']}; font-size: 11.5px; line-height: 1.35;")
        _pin_wrapped_height(w_txt)
        warn_lay.addWidget(w_txt, stretch=1)
        lay.addWidget(self._cube_warn_chip)

        # Same style of chip when a .pf3 is open but preview / adjustment are unavailable
        # (no usable Canon software on this computer): say why instead of looking broken.
        self._adjust_unavailable_chip = QFrame()
        self._adjust_unavailable_chip.setObjectName("WarnChip")
        self._adjust_unavailable_chip.setVisible(False)
        na_lay = QHBoxLayout(self._adjust_unavailable_chip)
        na_lay.setContentsMargins(10, 8, 10, 8)
        na_lay.setSpacing(8)
        na_icon = QLabel()
        na_icon.setPixmap(svg_pixmap("warn", PALETTE["warn_text"], 15))
        na_icon.setFixedSize(15, 15)
        na_lay.addWidget(na_icon, alignment=Qt.AlignmentFlag.AlignTop)
        na_txt = QLabel(strings_ko.FILE["adjust_unavailable"])
        na_txt.setWordWrap(True)
        na_txt.setStyleSheet(f"color: {PALETTE['warn_text']}; font-size: 11.5px; line-height: 1.35;")
        _pin_wrapped_height(na_txt)
        na_lay.addWidget(na_txt, stretch=1)
        lay.addWidget(self._adjust_unavailable_chip)

        # Compact inline error chip (hidden unless an error occurs)
        self._error_chip = QFrame()
        self._error_chip.setObjectName("ErrorChip")
        self._error_chip.setVisible(False)
        err_lay = QHBoxLayout(self._error_chip)
        err_lay.setContentsMargins(10, 8, 10, 8)
        err_lay.setSpacing(8)
        e_icon = QLabel()
        e_icon.setPixmap(svg_pixmap("warn", PALETTE["danger_text"], 15))
        e_icon.setFixedSize(15, 15)
        err_lay.addWidget(e_icon, alignment=Qt.AlignmentFlag.AlignTop)
        self._error_lbl = QLabel()
        self._error_lbl.setWordWrap(True)
        self._error_lbl.setStyleSheet(f"color: {PALETTE['danger_text']}; font-size: 11.5px; line-height: 1.35;")
        err_lay.addWidget(self._error_lbl, stretch=1)
        lay.addWidget(self._error_chip)

        # Style name input (compact icon + field)
        name_row = QHBoxLayout()
        name_row.setSpacing(8)
        tag_lbl = QLabel()
        tag_lbl.setPixmap(svg_pixmap("tag", PALETTE["text_muted"], 15))
        tag_lbl.setFixedSize(16, 16)
        name_row.addWidget(tag_lbl)

        self._style_name_input = QLineEdit()
        self._style_name_input.setObjectName("StyleNameInput")
        self._style_name_input.setMaxLength(STYLE_NAME_MAX_CHARS)
        self._style_name_input.setPlaceholderText(strings_ko.FILE["style_name_edit_label"])
        self._style_name_input.textEdited.connect(self._on_style_name_edited)
        name_row.addWidget(self._style_name_input, stretch=1)
        lay.addLayout(name_row)

        # Thin divider
        div = QFrame()
        div.setFrameShape(QFrame.Shape.HLine)
        div.setStyleSheet(f"background-color: {PALETTE['border_subtle']}; max-height: 1px; border: none;")
        lay.addWidget(div)

        # 2. Adjustment header + Reset icon button
        adj_head = QHBoxLayout()
        adj_title = QLabel(strings_ko.ADJUST["section_title"])
        adj_title.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px; font-weight: 600;")
        adj_head.addWidget(adj_title)
        adj_head.addStretch(1)

        self._reset_btn = QPushButton()
        self._reset_btn.setObjectName("IconBtn")
        self._reset_btn.setIcon(svg_icon("reset", PALETTE["text_muted"], 15))
        self._reset_btn.setIconSize(QSize(15, 15))
        self._reset_btn.setFixedSize(26, 26)
        self._reset_btn.setToolTip(strings_ko.ADJUST["reset"])
        self._reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn.clicked.connect(self._on_reset_adjustments)
        adj_head.addWidget(self._reset_btn)
        lay.addLayout(adj_head)

        # 4 simple sliders
        self._s_strength = _SliderRow("strength", strings_ko.ADJUST["strength"], 0, 100, 100, is_percent=True)
        self._s_brightness = _SliderRow("brightness", strings_ko.ADJUST["brightness"], -50, 50, 0)
        self._s_contrast = _SliderRow("contrast", strings_ko.ADJUST["contrast"], -50, 50, 0)
        self._s_saturation = _SliderRow("saturation", strings_ko.ADJUST["saturation"], -50, 50, 0)
        self._sliders = (self._s_strength, self._s_brightness, self._s_contrast, self._s_saturation)

        for row in self._sliders:
            row.value_changed.connect(self._on_slider_changed)
            lay.addWidget(row)

        lay.addStretch(1)

        # 3. Bottom action dock: Save PF3 + Primary CTA (Register to Camera)
        actions = QHBoxLayout()
        actions.setSpacing(8)

        self._save_btn = QPushButton(" PF3 저장")
        self._save_btn.setObjectName("SecondaryBtn")
        self._save_btn.setIcon(svg_icon("save", PALETTE["text"], 15))
        self._save_btn.setIconSize(QSize(15, 15))
        self._save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._save_btn.clicked.connect(self._on_save_pf3)
        actions.addWidget(self._save_btn, stretch=4)

        self._register_btn = QPushButton(" " + strings_ko.REGISTER["dialog_title"])
        self._register_btn.setObjectName("PrimaryBtn")
        self._register_btn.setIcon(svg_icon("send", "#FFFFFF", 15))
        self._register_btn.setIconSize(QSize(15, 15))
        self._register_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._register_btn.clicked.connect(self._on_register_clicked)
        actions.addWidget(self._register_btn, stretch=6)

        lay.addLayout(actions)
        return card

    # ------------------------------------------------------------------
    # State & Demo/Preview helpers
    # ------------------------------------------------------------------
    @property
    def active_step(self) -> int:
        return self._active_step

    @property
    def current_page(self) -> int:
        return self._stack.currentIndex()

    def step_label_texts(self) -> list[str]:
        return [lbl.text() for lbl in self._step_labels]

    def _set_active_step(self, step: int) -> None:
        self._active_step = step
        s = strings_ko.STEPS
        for idx, lbl in enumerate(self._step_labels):
            title = s["titles"][idx]
            mark = self._step_marks.get(idx)
            text, tooltip = title, ""
            if mark == "skipped":
                tooltip = s["skipped_tooltip"]
            elif mark == "verified":
                tooltip = s["verified_tooltip"]
            if idx == step and mark == "skipped":
                name, text = "StepSkipped", f"{title} · {s['skipped_badge']}"
            elif idx == step and mark == "verified":
                name, text = "StepSkipped", f"{s['done_mark']} {title}"
            elif idx == step:
                name = "StepActive"
            elif idx < step:
                name = "StepVerified" if mark else "StepDone"
                if mark:
                    text = f"{s['done_mark']} {title}"
            else:
                name = "StepIdle"
            lbl.setText(text)
            lbl.setToolTip(tooltip)
            lbl.setObjectName(name)
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def _show_page(self, page: int, step: int) -> None:
        if page != PAGE_PREPARE:
            self._stop_prepare_polling()
        if page != PAGE_COMPAT:
            self._compat_page.stop_all()
        self._stack.setCurrentIndex(page)
        self._set_active_step(step)

    def _toggle_env_drawer(self, checked: bool) -> None:
        self._env_drawer.setVisible(checked)
        self._drawer_holder.setVisible(checked)

    def _refresh_env_ui(self) -> None:
        not_connected = strings_ko.ENV_INFO["not_connected_value"]
        eu_ver = self._env.eu3.version if (self._env and self._env.eu3 and self._env.eu3.version) else None
        if not eu_ver and self._compat_report and self._compat_report.snapshot.eos_utility_version:
            eu_ver = self._compat_report.snapshot.eos_utility_version
        if not eu_ver and self._env is not None and self._env.eos_utility_installed:
            eu_ver = strings_ko.ENV_INFO["unknown_value"]
        self._env_eu_val.setText(eu_ver or not_connected)

        # Camera identity is shown whenever it was read, even if registration stays blocked.
        model = self._camera.model if self._camera else ""
        firmware = self._camera.firmware if self._camera else ""
        if self._compat_report and self._compat_report.snapshot.camera_model:
            model = model or self._compat_report.snapshot.camera_model
            firmware = firmware or self._compat_report.snapshot.camera_firmware
        self._env_cam_val.setText(model or not_connected)
        self._env_fw_val.setText(firmware or (strings_ko.ENV_INFO["unknown_value"] if model else not_connected))
        self._env_cache_lbl.setVisible(bool(self._compat_report and self._compat_report.can_register
                                            and self._compat_report.from_cache))

        seen_model = self._camera.model if (self._camera and self._compat_report is None) else ""
        pill = compat_banner.pill_state(self._compat_report, self.is_checking, seen_model)
        weight = 600 if pill.emphasized else 500
        text_color = PALETTE["text"] if pill.color_key == "ok" else (
            PALETTE[pill.color_key] if pill.emphasized else PALETTE["text_muted"])
        self._status_dot.setStyleSheet(f"color: {PALETTE[pill.color_key]}; font-size: 9px;")
        self._status_text.setText(pill.text)
        self._status_text.setStyleSheet(f"color: {text_color}; font-size: 12px; font-weight: {weight};")
        self._status_pill.setToolTip(pill.tooltip or strings_ko.EDITOR_BANNER["status_tooltip"])

    def set_compat_report(self, report: Optional[CompatibilityReport]) -> None:
        """Apply a compatibility report (used by A1 checker and visual previews)."""
        self._compat_report = report
        self._update_editor_banner()
        self._refresh_env_ui()
        self._sync_controls_state()

    def _current_adjustments(self) -> lut_math.Adjustments:
        return lut_math.Adjustments(
            strength=self._s_strength.value(),
            brightness=self._s_brightness.value(),
            contrast=self._s_contrast.value(),
            saturation=self._s_saturation.value(),
        )

    def _sync_controls_state(self) -> None:
        has_doc = self._doc is not None
        can_adjust = has_doc and (self._doc.is_cube or self._doc.props is not None)
        for row in self._sliders:
            row.setEnabled(can_adjust)
        self._style_name_input.setEnabled(has_doc)
        self._reset_btn.setEnabled(can_adjust and not self._current_adjustments().is_identity)
        busy = self.is_file_busy
        self._save_btn.setEnabled(has_doc and not busy)
        self._drop_btn.setEnabled(not busy)
        self._change_btn.setEnabled(not busy)
        self._stage.set_compare_enabled(can_adjust)

        checking = self.is_checking
        # Fail-closed: only a finished COMPATIBLE report (and no check in flight) enables it.
        can_reg = bool(has_doc and not checking and not busy and self._compat_report
                       and self._compat_report.can_register
                       and self._compat_report.status is CompatibilityStatus.COMPATIBLE)
        self._register_btn.setEnabled(can_reg)
        if can_reg:
            reg_tip = ""
        elif busy:
            reg_tip = self._file_job_busy_text()
        else:
            reg_tip = compat_banner.register_block_reason(has_doc, checking, self._compat_report)
        self._register_btn.setToolTip(reg_tip)
        self._recheck_btn.setEnabled(not checking)

    def _show_error(self, error_code: Optional[str]) -> None:
        self._error_code = error_code or None
        if not error_code:
            self._error_chip.setVisible(False)
            self._sync_min_height()
            return
        self._error_lbl.setText(strings_ko.error_message(error_code))
        _pin_wrapped_height(self._error_lbl)
        self._error_chip.setVisible(True)
        self._sync_min_height()

    def _sync_min_height(self) -> None:
        """Let the window grow when notices need more room than the fixed minimum height.

        The explicit minimum size stops Qt from raising it by itself, so a crowded control card
        would squeeze its notices instead. Sizes cached by nested layouts are dropped first.
        """
        root = self.centralWidget()
        if self._closing or root is None or root.layout() is None:
            return
        for widget in root.findChildren(QWidget):
            widget.updateGeometry()
        lay = root.layout()
        lay.invalidate()
        lay.activate()
        self.setMinimumHeight(max(MIN_WINDOW_HEIGHT, lay.totalMinimumSize().height()))

    def _on_style_name_edited(self, text: str) -> None:
        """Typed by the user: drop characters a camera style name cannot hold, and say so."""
        cleaned = _ascii_style_name(text)
        if cleaned != text:
            cursor = max(0, self._style_name_input.cursorPosition() - (len(text) - len(cleaned)))
            self._style_name_input.setText(cleaned)
            self._style_name_input.setCursorPosition(min(cursor, len(cleaned)))
            self._show_error("style_name_invalid")
        elif self._error_code == "style_name_invalid":
            self._show_error(None)

    def _style_name_for_output(self) -> str:
        """Name written to the file / camera: never empty, never non-ASCII."""
        typed = _ascii_style_name(self._style_name_input.text()).strip()
        if typed:
            return typed
        from_doc = _ascii_style_name(self._doc.style_name).strip() if self._doc is not None else ""
        return from_doc or strings_ko.FILE["style_name_fallback"]

    # ------------------------------------------------------------------
    # Sample & Preview
    # ------------------------------------------------------------------
    def _load_initial_sample(self) -> None:
        if self._sample_paths:
            self._select_sample(0)

    def _select_sample(self, index: int) -> None:
        if not (0 <= index < len(self._sample_paths)):
            return
        for i, btn in enumerate(self._thumb_buttons):
            btn.setChecked(i == index)
        try:
            self._source_rgb = _load_rgb_for_preview(self._sample_paths[index])
            self._render_preview()
        except Exception:  # noqa: BLE001
            self._show_error("image_unreadable")

    def _on_open_user_image(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            strings_ko.PREVIEW["button_open_image"],
            "",
            strings_ko.PREVIEW["image_filter"],
        )
        if not path_str:
            return
        try:
            self._source_rgb = _load_rgb_for_preview(Path(path_str))
            for btn in self._thumb_buttons:
                btn.setChecked(False)
            self._show_error(None)
            self._render_preview()
        except Exception:  # noqa: BLE001
            self._show_error("image_unreadable")

    def _render_preview(self) -> None:
        self._preview_timer.stop()          # a synchronous render supersedes a pending slider one
        if self._source_rgb is None:
            return
        if self._doc is None or self._stage.is_showing_before():
            self._stage.set_image_rgb(self._source_rgb)
            return
        if self._doc.is_pf3 and self._doc.props is None:
            self._stage.set_image_rgb(self._source_rgb)
            return
        lut = lut_math.apply_adjustments(self._doc.table_b, self._current_adjustments())
        out_rgb = lut_math.apply_lut33_to_image(self._source_rgb, lut)
        self._stage.set_image_rgb(out_rgb)

    # ------------------------------------------------------------------
    # LUT Loading & Actions
    # ------------------------------------------------------------------
    def load_document(self, doc: lut_math.LutDocument) -> None:
        """Apply an already-loaded LutDocument (useful for tests & preview renders).

        Synchronous. A background load still in flight is superseded (its result is dropped).
        """
        if self._file_job_kind == FILE_JOB_LOAD:
            self._end_file_job()
        self._apply_document(doc)

    def _apply_document(self, doc: lut_math.LutDocument) -> None:
        self._doc = doc
        self._show_error(None)
        self._drop_btn.setVisible(False)
        self._file_chip.setVisible(True)
        self._file_name_lbl.setText(doc.path.name)

        adjust_unavailable = doc.is_pf3 and doc.props is None
        if doc.is_cube or adjust_unavailable:
            self._file_status_icon.setPixmap(svg_pixmap("warn", PALETTE["warn_text"], 15))
        else:
            self._file_status_icon.setPixmap(svg_pixmap("check", PALETTE["ok"], 15))
        self._cube_warn_chip.setVisible(doc.is_cube)
        self._adjust_unavailable_chip.setVisible(adjust_unavailable)

        self._style_name_input.setText(_ascii_style_name(doc.style_name))
        for row in self._sliders:
            row.reset()
        self._sync_controls_state()
        self._sync_min_height()
        self._render_preview()              # once per load (U-3 note)

    def load_file(self, path: Path) -> bool:
        """Open a .pf3 / .cube in the background. Returns False if not started.

        A load still in flight is superseded; while a save is in flight nothing starts.
        Completion is applied on the UI thread and announced by ``file_job_finished``.
        """
        if self._closing or self._file_job_kind == FILE_JOB_SAVE:
            return False
        return self._start_file_job(FILE_JOB_LOAD, lut_math.load_lut_document, (Path(path),))

    # ------------------------------------------------------------------
    # Background file jobs (open / save) — same token + queued Signal pattern as the checks
    # ------------------------------------------------------------------
    @property
    def is_file_busy(self) -> bool:
        return self._file_job_token is not None

    def _file_job_busy_text(self) -> str:
        if self._file_job_kind == FILE_JOB_SAVE:
            return strings_ko.ADJUST["saving"]
        return strings_ko.FILE["checking"]

    def _start_file_job(self, kind: str, fn: Callable, args: tuple) -> bool:
        token = object()
        thread = threading.Thread(target=self._run_file_job, args=(token, kind, fn, args),
                                  name=f"file-{kind}", daemon=True)
        self._file_job_token = token
        self._file_job_kind = kind
        self._file_job_thread = thread
        self._show_file_busy()
        try:
            thread.start()
        except Exception:  # noqa: BLE001
            log.exception("file %s worker could not start", kind)
            self._end_file_job()
            self._show_error("unexpected")
            return False
        return True

    def _run_file_job(self, token: object, kind: str, fn: Callable, args: tuple) -> None:
        """Worker thread: never touches widgets; the result goes back through a queued signal."""
        result, error = None, None
        try:
            result = fn(*args)
        except BaseException as exc:  # noqa: BLE001 - reported to the UI thread, never lost
            error = exc
        self._emit_safely(self._file_job_finished_sig, token, kind, (result, error))

    def _show_file_busy(self) -> None:
        text = self._file_job_busy_text()
        if self._doc is None:                 # the dropzone is what is on screen
            self._drop_btn.setText("  " + text)
        self._file_name_lbl.setText(text)
        self._file_chip.setCursor(Qt.CursorShape.BusyCursor)
        self._drop_btn.setCursor(Qt.CursorShape.BusyCursor)
        self._sync_controls_state()

    def _end_file_job(self) -> None:
        """Leave the busy state (always re-enables the controls); a late result is ignored."""
        self._file_job_token = None
        self._file_job_kind = None
        self._file_job_thread = None
        self._drop_btn.setText(self._drop_btn_text)
        self._file_name_lbl.setText(self._doc.path.name if self._doc is not None else "")
        self._file_chip.unsetCursor()
        self._drop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sync_controls_state()

    def _on_file_job_finished(self, token: object, kind: object, payload: object) -> None:
        if token is not self._file_job_token or self._closing:
            return                           # superseded, or the window is closing
        self._end_file_job()
        try:
            result, error = payload
        except (TypeError, ValueError):
            result, error = None, RuntimeError("malformed file job payload")
        ok = error is None
        try:
            if error is not None:
                log.info("file %s failed: %s", kind, type(error).__name__)
                self._show_error(lut_math.user_error_key(error))
            elif kind == FILE_JOB_LOAD:
                if not isinstance(result, lut_math.LutDocument):
                    raise TypeError(f"loader returned {type(result).__name__}")
                self._apply_document(result)
            elif kind == FILE_JOB_SAVE:
                self._show_error(None)
                QMessageBox.information(
                    self,
                    strings_ko.APP["title"],
                    strings_ko.ADJUST["saved"].format(file_name=Path(result).name),
                )
        except Exception:  # noqa: BLE001
            ok = False
            log.exception("applying the file %s result failed", kind)
            self._show_error("unexpected")
        finally:
            self.file_job_finished.emit(str(kind), ok)

    def wait_for_file_job(self, timeout: float = 5.0) -> bool:
        """Pump Qt events until no load / save is in flight (tests). True if it finished."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            QApplication.processEvents()
            if not self.is_file_busy:
                return True
            thread = self._file_job_thread
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            if thread is not None and thread.is_alive():
                thread.join(min(0.01, remaining))   # wakes as soon as the worker is done
            else:
                QApplication.processEvents()

    def _on_pick_lut_file(self) -> None:
        if self.is_file_busy:
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            strings_ko.FILE["dialog_title"],
            "",
            strings_ko.FILE["dialog_filter"],
        )
        if path_str and not self.is_file_busy:
            self.load_file(Path(path_str))

    @property
    def is_preview_pending(self) -> bool:
        return self._preview_timer.isActive()

    def flush_preview(self) -> None:
        """Run a pending slider-driven preview render now (tests)."""
        if self._preview_timer.isActive():
            self._render_preview()

    def _on_slider_changed(self, _value: int) -> None:
        self._sync_controls_state()
        if not self._closing:
            self._preview_timer.start()      # restarts: one render with the latest values

    def _on_reset_adjustments(self) -> None:
        for row in self._sliders:
            row.reset()
        self._sync_controls_state()
        self._render_preview()

    # ------------------------------------------------------------------
    # Page 0 '준비': lightweight connection polling (no attach to EOS Utility 3)
    # ------------------------------------------------------------------
    @property
    def is_probing(self) -> bool:
        return self._probe_token is not None

    @property
    def is_polling(self) -> bool:
        return self._poll_timer.isActive()

    def _env_for_probe(self) -> Optional[CanonEnvironment]:
        """Worker thread: reuse a found EOS Utility 3 install, otherwise look again."""
        env = self._env
        if env is not None and env.eos_utility_installed:
            return env
        return discover_canon_environment()

    def _default_probe_factory(self, on_finished) -> ConnectionProbeRun:
        return ConnectionProbeRun(on_finished=on_finished, env_fn=self._env_for_probe)

    def _emit_safely(self, signal, *args) -> None:
        """Worker-thread callback -> queued signal; silently dropped once the window is gone."""
        if self._closing:
            return
        try:
            signal.emit(*args)
        except RuntimeError:          # window already destroyed
            log.debug("late worker callback dropped")

    def _start_prepare_polling(self) -> None:
        if self._closing or self.current_page != PAGE_PREPARE:
            return
        self._prepare_entered_at = time.monotonic()
        self._prepare_page.set_waiting(True)
        self._poll_timer.start()
        self.probe_connection_now()

    def _stop_prepare_polling(self) -> None:
        self._poll_timer.stop()
        self._ready_timer.stop()
        self._prepare_page.set_waiting(False)
        run, self._probe_run = self._probe_run, None
        self._probe_token = None            # a late result is ignored
        if run is not None:
            try:
                run.cancel()
            except Exception:  # noqa: BLE001
                log.debug("connection probe cancel failed", exc_info=True)

    def _on_poll_tick(self) -> None:
        if self._closing or self.current_page != PAGE_PREPARE:
            self._poll_timer.stop()
            return
        self.probe_connection_now()

    def probe_connection_now(self) -> bool:
        """One background connection check (single-flight). Returns False if not started."""
        if self._closing or self.current_page != PAGE_PREPARE or self.is_probing:
            return False
        token = object()
        try:
            run = self._probe_factory(
                on_finished=lambda status, t=token: self._emit_safely(self._probe_finished_sig, t, status))
        except Exception:  # noqa: BLE001
            log.exception("connection probe could not be created")
            return False
        self._probe_token = token
        self._probe_run = run
        try:
            run.start()
        except Exception:  # noqa: BLE001
            log.exception("connection probe could not start")
            self._probe_token = None
            self._probe_run = None
            return False
        return True

    def _on_probe_finished(self, token: object, status: object) -> None:
        if token is not self._probe_token:
            return                           # stale (page left, or superseded)
        self._probe_token = None
        self._probe_run = None
        if self._closing or self.current_page != PAGE_PREPARE or not isinstance(status, ConnectionStatus):
            return
        self._connection = status
        if status.env is not None and status.eu3_installed:
            self._env = status.env
        self._camera = status.camera
        self._prepare_page.show_status(status)
        self._refresh_env_ui()
        if status.ready:
            elapsed_ms = (time.monotonic() - self._prepare_entered_at) * 1000.0
            if not self._ready_timer.isActive():
                self._ready_timer.start(int(max(0.0, self._min_prepare_ms - elapsed_ms)))
        else:
            self._ready_timer.stop()

    def _on_ready_timer(self) -> None:
        if self._closing or self.current_page != PAGE_PREPARE:
            return
        if self._connection is not None and self._connection.ready:
            self.start_compat_check(force_recheck=False)

    def go_to_prepare(self) -> None:
        """Back to '준비' (connect camera). Registration stays blocked until a new check passes."""
        if self._closing:
            return
        self._abandon_compat_check()
        self._compat_report = None
        self._compat_from_record = False
        self._connection = None
        self._step_marks.clear()
        self._prepare_page.show_status(None)
        self._show_page(PAGE_PREPARE, STEP_PREPARE)
        self._refresh_env_ui()
        self._sync_controls_state()
        self._start_prepare_polling()

    def continue_without_camera(self) -> None:
        """'카메라 없이 미리보기 · 저장만 하기' / '카메라 없이 편집만 하기' (fail-closed)."""
        if self._closing:
            return
        self._abandon_compat_check()
        if self.current_page == PAGE_PREPARE:
            self._compat_report = None           # never checked: no registration
        self.go_to_editor()

    def go_to_editor(self) -> None:
        self._show_page(PAGE_EDITOR, STEP_EDIT)
        self._update_editor_banner()
        self._refresh_env_ui()
        self._sync_controls_state()

    def _update_editor_banner(self) -> None:
        content = compat_banner.content_for_editor(self._compat_report)
        if content is None:
            self._compat_banner.hide()
            self._banner_holder.hide()
        else:
            self._compat_banner.show_content(content)
            self._banner_holder.show()
        self._sync_min_height()

    # ------------------------------------------------------------------
    # Page 1 '호환성 확인': background compatibility run (fail-closed)
    # ------------------------------------------------------------------
    @property
    def is_checking(self) -> bool:
        return self._compat_token is not None

    def _default_run_factory(self, force_recheck: bool, on_progress, on_finished) -> CompatibilityRun:
        return CompatibilityRun(cache=self._cache, force_recheck=force_recheck,
                                on_progress=on_progress, on_finished=on_finished,
                                autofill_source=self.observe_autofill_bytes,
                                reuse_incompatible_record=True)

    def observe_autofill_bytes(self) -> Optional[bytes]:
        """PF3 bytes of the open document for the read-only check's file dialog autofill.

        Called from the check's worker thread: reads one reference, never touches widgets.
        None (a .cube or no document) -> the user picks any .pf3 once by hand.
        """
        doc = self._doc
        if doc is None or not doc.is_pf3 or not doc.raw_bytes:
            return None
        return bytes(doc.raw_bytes)

    def start_compat_check(self, force_recheck: bool = False) -> bool:
        """Show '호환성 확인' and start one background check. Returns False if not started."""
        if self._closing or self.is_checking:
            return False
        self._compat_report = None          # blocks registration until the new result arrives
        self._compat_from_record = False
        self._step_marks.pop(STEP_COMPAT, None)
        self._show_page(PAGE_COMPAT, STEP_COMPAT)
        self._compat_page.set_camera(self._camera)
        token = object()
        try:
            run = self._compat_run_factory(
                force_recheck=bool(force_recheck),
                on_progress=lambda phase, t=token: self._emit_safely(self._compat_progress_sig, t, phase),
                on_finished=lambda result, t=token: self._emit_safely(self._compat_finished_sig, t, result),
            )
        except Exception:  # noqa: BLE001 - fail-closed, nothing technical on screen
            log.exception("compatibility run could not be created")
            self._apply_compat_result(None)
            return False
        self._compat_token = token
        self._compat_run = run
        self._compat_page.show_checking(CheckPhase.DETECTING)
        self._refresh_env_ui()
        self._sync_controls_state()
        try:
            run.start()
        except Exception:  # noqa: BLE001
            log.exception("compatibility run could not start")
            self._compat_token = None
            self._compat_run = None
            self._apply_compat_result(None)
            return False
        return True

    def _abandon_compat_check(self) -> None:
        """Leave a running check: cancel it (detach) and ignore its late result."""
        run, self._compat_run = self._compat_run, None
        if self._compat_token is None:
            return
        self._compat_token = None
        if run is not None:
            try:
                run.cancel()
            except Exception:  # noqa: BLE001
                log.exception("compatibility cancel failed")
            self._abandoned_runs = [r for r in self._abandoned_runs if not _run_finished(r)]
            self._abandoned_runs.append(run)

    def cancel_compat_check(self) -> None:
        run = self._compat_run
        if run is None or not self.is_checking:
            return
        self._compat_page.show_cancelling()
        try:
            run.cancel()                     # detaches from EOS Utility 3; result arrives as cancelled
        except Exception:  # noqa: BLE001
            log.exception("compatibility cancel failed")

    def _on_compat_progress(self, token: object, phase: object) -> None:
        if token is not self._compat_token or self._closing or not isinstance(phase, CheckPhase):
            return
        if self._compat_page.mode == "cancelling":
            return
        self._compat_page.show_checking(phase)
        self._refresh_env_ui()

    def _on_compat_finished(self, token: object, result: object) -> None:
        if token is not self._compat_token:
            return                           # stale run (superseded or window closing)
        self._compat_token = None
        self._compat_run = None
        if self._closing:
            return
        self._apply_compat_result(result if isinstance(result, CompatibilityRunResult) else None)

    def _apply_compat_result(self, result: Optional[CompatibilityRunResult]) -> None:
        if result is not None and result.env is not None:
            self._env = result.env
        self._camera = result.camera if result is not None else None
        report = result.report if result is not None else None
        self._compat_report = report
        self._compat_from_record = bool(result is not None and result.from_record)
        self._compat_page.set_camera(self._camera, report)
        compatible = bool(report is not None and report.can_register
                          and report.status is CompatibilityStatus.COMPATIBLE)
        if compatible and report.from_cache:
            self._step_marks[STEP_COMPAT] = "skipped"
            self._compat_page.show_skip()
        elif compatible:
            self._step_marks[STEP_COMPAT] = "verified"
            self._compat_page.show_success()
        else:
            self._step_marks.pop(STEP_COMPAT, None)
            self._compat_page.show_failure(report, from_record=self._compat_from_record)
        self._set_active_step(STEP_COMPAT)
        self._update_editor_banner()
        self._refresh_env_ui()
        self._sync_controls_state()

    def _on_compat_advance(self) -> None:
        """Auto-advance / [바로 이동]: only from a verified COMPATIBLE result."""
        if self._closing or self.is_checking or self.current_page != PAGE_COMPAT:
            return
        if not (self._compat_report and self._compat_report.can_register):
            return
        self.go_to_editor()

    def _on_compat_retry(self) -> None:
        """[다시 확인] after a blocked result on '호환성 확인'."""
        report = self._compat_report
        if report is None or report.error_code in _RETRY_VIA_PREPARE:
            self.go_to_prepare()             # connect / start EOS Utility 3 first
            return
        self.start_compat_check(force_recheck=report.status is CompatibilityStatus.INCOMPATIBLE)

    def _on_recheck_clicked(self) -> None:
        """Top [새로고침] / status pill: re-run whatever fits the current page."""
        if self._closing or self.is_checking:
            return
        page = self.current_page
        if page == PAGE_PREPARE:
            self.probe_connection_now()
            return
        if page == PAGE_COMPAT and self._compat_page.mode == "failure":
            self._on_compat_retry()
            return
        if self._compat_report and self._compat_report.can_register:
            # Already compatible -> the user explicitly asks to verify again (bypass earlier result).
            self.start_compat_check(force_recheck=True)
            return
        self.go_to_prepare()                 # no verified camera: connect / re-detect first

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        if self._auto_check and not self._auto_check_started:
            self._auto_check_started = True
            QTimer.singleShot(0, self._start_prepare_polling)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closing = True
        self._poll_timer.stop()
        self._ready_timer.stop()
        self._preview_timer.stop()
        self._prepare_page.set_waiting(False)
        self._compat_page.stop_all()
        probe, self._probe_run = self._probe_run, None
        self._probe_token = None
        run, self._compat_run = self._compat_run, None
        self._compat_token = None
        abandoned, self._abandoned_runs = self._abandoned_runs, []
        file_thread, file_kind = self._file_job_thread, self._file_job_kind
        self._file_job_token = None          # any late load / save result is dropped
        self._file_job_kind = None
        self._file_job_thread = None
        if file_thread is not None and file_kind == FILE_JOB_SAVE:
            try:
                file_thread.join(SAVE_CLOSE_WAIT_SECONDS)   # bounded: let the write finish
            except Exception:  # noqa: BLE001
                log.exception("save cleanup on close failed")
        if probe is not None:
            try:
                probe.cancel()
                wait = getattr(probe, "wait", None)
                if callable(wait):
                    wait(PROBE_CLOSE_WAIT_SECONDS)
            except Exception:  # noqa: BLE001
                log.exception("connection probe cleanup on close failed")
        if run is not None:
            try:
                run.cancel()                 # detach from EOS Utility 3 before the app exits
                wait = getattr(run, "wait", None)
                if callable(wait):
                    wait(CLOSE_WAIT_SECONDS)
            except Exception:  # noqa: BLE001
                log.exception("compatibility cleanup on close failed")
        for old in abandoned:
            try:
                wait = getattr(old, "wait", None)
                if callable(wait):
                    wait(CLOSE_WAIT_SECONDS)
            except Exception:  # noqa: BLE001
                log.exception("abandoned check cleanup on close failed")
        super().closeEvent(event)

    def _on_save_pf3(self) -> None:
        if self._doc is None or self.is_file_busy or self._closing:
            return
        style_name = self._style_name_for_output()
        default_name = f"{style_name}.pf3"
        dst_str, _ = QFileDialog.getSaveFileName(
            self,
            strings_ko.ADJUST["save_dialog_title"],
            default_name,
            strings_ko.ADJUST["save_filter"],
        )
        if not dst_str or self._doc is None or self.is_file_busy or self._closing:
            return
        # Snapshot everything on the UI thread; the worker never reads widgets.
        self._start_file_job(
            FILE_JOB_SAVE,
            lut_math.export_adjusted_pf3,
            (self._doc, self._current_adjustments(), style_name, Path(dst_str)),
        )

    def _on_create_diagnostics(self) -> None:
        dst_str, _ = QFileDialog.getSaveFileName(
            self,
            strings_ko.DIAGNOSTICS["button"],
            "BetterPictureStyle_Report.zip",
            "ZIP (*.zip)",
        )
        if not dst_str:
            return
        try:
            saved = diagnostics.create_diagnostic_zip(
                Path(dst_str),
                env=self._env,
                compat_report=self._compat_report,
            )
            QMessageBox.information(
                self,
                strings_ko.APP["title"],
                strings_ko.DIAGNOSTICS["created"].format(file_name=saved.name),
            )
        except Exception as exc:  # noqa: BLE001
            self._show_error(lut_math.user_error_key(exc))

    def _on_show_credits(self) -> None:
        CreditsDialog(self).exec()

    def _on_register_clicked(self) -> None:
        if self._doc is None or self.is_checking or self.is_file_busy:
            return
        if not (self._compat_report and self._compat_report.can_register):
            self._show_error(
                self._compat_report.error_code if self._compat_report else "compat_unknown"
            )
            return
        style_name = self._style_name_for_output()
        camera_model = self._compat_report.snapshot.camera_model
        self._set_active_step(STEP_REGISTER)
        dlg = RegisterDialog(
            doc=self._doc,
            adjustments=self._current_adjustments(),
            style_name=style_name,
            camera_model=camera_model,
            parent=self,
        )
        dlg.exec()
        self._set_active_step(STEP_EDIT)

    # ------------------------------------------------------------------
    # Drag & Drop
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if not self.is_file_busy and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in (".pf3", ".cube"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if self.is_file_busy:                # open / drop / save are disabled while busy
            event.ignore()
            return
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in (".pf3", ".cube"):
                    self.load_file(p)
                    event.acceptProposedAction()
                    return


def run() -> int:
    diagnostics.configure_logging()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Malgun Gothic", 9))
    app.setStyleSheet(STYLESHEET)
    window = MainWindow()
    window.show()
    return int(app.exec())
