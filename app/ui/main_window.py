"""Main window for Better Picture Style (Track A).

Icon-driven, low-text neutral studio-dark layout:
- Top bar: title, 4-step progress, camera status pill + recheck/info icon buttons
- Left: reference preview canvas with floating before/after toggle & thumbnail filmstrip
- Right: file dropzone/chip, optional small .cube warning, style name, 4 simple sliders, save/register actions
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, QSize, Signal
from PySide6.QtGui import (
    QDragEnterEvent, QDropEvent, QFont, QIcon, QImage, QPainter, QPainterPath, QPixmap,
)
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPushButton, QSizePolicy, QSlider,
    QVBoxLayout, QWidget,
)

from app.core import diagnostics, lut_math, resources, strings_ko
from app.core.compat_cache import CompatibilityCache, CompatibilityStatus
from app.core.env_detect import CanonEnvironment, discover_canon_environment
from app.core.registrar import CompatibilityChecker, CompatibilityReport
from app.ui.credits_dialog import CreditsDialog
from app.ui.icons import svg_icon, svg_pixmap
from app.ui.register_dialog import RegisterDialog
from app.ui.theme import PALETTE, STYLESHEET

SAMPLES_DIR = resources.samples_dir()
PREVIEW_MAX_SIDE = 960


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

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(strings_ko.APP["title"])
        icon_file = resources.icon_path()
        if icon_file.is_file():
            self.setWindowIcon(QIcon(str(icon_file)))
        self.resize(1100, 690)
        self.setMinimumSize(940, 620)
        self.setAcceptDrops(True)

        self._env: CanonEnvironment = discover_canon_environment()
        self._cache = CompatibilityCache()
        self._checker = CompatibilityChecker(cache=self._cache, env_fn=lambda: self._env)
        self._compat_report: Optional[CompatibilityReport] = None

        self._doc: Optional[lut_math.LutDocument] = None
        self._sample_paths: list[Path] = sorted(SAMPLES_DIR.glob("sample_*.jpg"))
        self._thumb_buttons: list[QPushButton] = []
        self._source_rgb: Optional[np.ndarray] = None
        self._active_step = 3  # 1..4

        self._build_ui()
        self._load_initial_sample()
        self._refresh_env_ui()
        self._sync_controls_state()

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
        root_lay.addWidget(self._build_env_drawer())

        body = QWidget()
        body_lay = QHBoxLayout(body)
        body_lay.setContentsMargins(18, 16, 18, 18)
        body_lay.setSpacing(16)

        body_lay.addLayout(self._build_preview_column(), stretch=1)
        body_lay.addWidget(self._build_control_card(), stretch=0)

        root_lay.addWidget(body, stretch=1)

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

        # 4-step minimal stepper
        self._step_labels: list[QLabel] = []
        for idx, step_title in enumerate(strings_ko.STEPS["titles"], start=1):
            if idx > 1:
                sep = QLabel("›")
                sep.setObjectName("StepSep")
                lay.addWidget(sep)
            lbl = QLabel(step_title)
            self._step_labels.append(lbl)
            lay.addWidget(lbl)
        self._set_active_step(3)

        lay.addStretch(1)

        # Camera status pill (dot + camera icon + short model/status)
        self._status_pill = QFrame()
        self._status_pill.setObjectName("StatusPill")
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
        lay.addWidget(self._status_pill)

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
        card.setFixedWidth(332)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 18, 18, 18)
        lay.setSpacing(14)

        # 1. File dropzone (shown when no file loaded)
        self._drop_btn = QPushButton("  .pf3 / .cube 열기")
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
        warn_lay.addWidget(w_txt, stretch=1)
        lay.addWidget(self._cube_warn_chip)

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
        self._style_name_input.setMaxLength(31)
        self._style_name_input.setPlaceholderText(strings_ko.FILE["style_name_edit_label"])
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

        for row in (self._s_strength, self._s_brightness, self._s_contrast, self._s_saturation):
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
    def _set_active_step(self, step: int) -> None:
        self._active_step = step
        for idx, lbl in enumerate(self._step_labels, start=1):
            if idx < step:
                lbl.setObjectName("StepDone")
            elif idx == step:
                lbl.setObjectName("StepActive")
            else:
                lbl.setObjectName("StepIdle")
            lbl.style().unpolish(lbl)
            lbl.style().polish(lbl)

    def _toggle_env_drawer(self, checked: bool) -> None:
        self._env_drawer.setVisible(checked)

    def _refresh_env_ui(self) -> None:
        eu_ver = self._env.eu3.version if (self._env.eu3 and self._env.eu3.version) else None
        if not eu_ver and self._compat_report and self._compat_report.snapshot.eos_utility_version:
            eu_ver = self._compat_report.snapshot.eos_utility_version
        self._env_eu_val.setText(eu_ver or strings_ko.ENV_INFO["not_connected_value"])

        if self._compat_report and self._compat_report.can_register:
            snap = self._compat_report.snapshot
            self._status_dot.setStyleSheet(f"color: {PALETTE['ok']}; font-size: 9px;")
            self._status_text.setText(snap.camera_model)
            self._status_text.setStyleSheet(f"color: {PALETTE['text']}; font-size: 12px; font-weight: 600;")
            self._env_cam_val.setText(snap.camera_model)
            self._env_fw_val.setText(snap.camera_firmware or strings_ko.ENV_INFO["unknown_value"])
        elif self._compat_report and self._compat_report.status == CompatibilityStatus.INCOMPATIBLE:
            self._status_dot.setStyleSheet(f"color: {PALETTE['danger_text']}; font-size: 9px;")
            self._status_text.setText(strings_ko.COMPAT["incompatible"])
            self._status_text.setStyleSheet(f"color: {PALETTE['danger_text']}; font-size: 12px; font-weight: 600;")
        else:
            self._status_dot.setStyleSheet(f"color: {PALETTE['text_dim']}; font-size: 9px;")
            self._status_text.setText(strings_ko.ENV_INFO["not_connected_value"])
            self._status_text.setStyleSheet(f"color: {PALETTE['text_muted']}; font-size: 12px; font-weight: 500;")
            self._env_cam_val.setText(strings_ko.ENV_INFO["not_connected_value"])
            self._env_fw_val.setText(strings_ko.ENV_INFO["not_connected_value"])

    def set_compat_report(self, report: Optional[CompatibilityReport]) -> None:
        """Apply a compatibility report (used by A1 checker and visual previews)."""
        self._compat_report = report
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
        for row in (self._s_strength, self._s_brightness, self._s_contrast, self._s_saturation):
            row.setEnabled(can_adjust)
        self._style_name_input.setEnabled(has_doc)
        self._reset_btn.setEnabled(can_adjust and not self._current_adjustments().is_identity)
        self._save_btn.setEnabled(has_doc)
        self._stage.set_compare_enabled(can_adjust)

        can_reg = bool(has_doc and self._compat_report and self._compat_report.can_register)
        self._register_btn.setEnabled(can_reg)
        if not can_reg:
            reason = (
                strings_ko.FILE["no_file_selected"]
                if not has_doc
                else strings_ko.COMPAT["register_blocked_reason"]
            )
            self._register_btn.setToolTip(reason)
        else:
            self._register_btn.setToolTip("")

    def _show_error(self, error_code: Optional[str]) -> None:
        if not error_code:
            self._error_chip.setVisible(False)
            return
        self._error_lbl.setText(strings_ko.error_message(error_code))
        self._error_chip.setVisible(True)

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
        """Apply an already-loaded LutDocument (useful for tests & preview renders)."""
        self._doc = doc
        self._show_error(None)
        self._drop_btn.setVisible(False)
        self._file_chip.setVisible(True)
        self._file_name_lbl.setText(doc.path.name)

        if doc.is_cube:
            self._file_status_icon.setPixmap(svg_pixmap("warn", PALETTE["warn_text"], 15))
            self._cube_warn_chip.setVisible(True)
        else:
            self._file_status_icon.setPixmap(svg_pixmap("check", PALETTE["ok"], 15))
            self._cube_warn_chip.setVisible(False)

        self._style_name_input.setText(doc.style_name[:31])
        self._on_reset_adjustments()
        self._sync_controls_state()
        self._render_preview()

    def load_file(self, path: Path) -> None:
        try:
            doc = lut_math.load_lut_document(path)
        except Exception as exc:  # noqa: BLE001
            self._show_error(lut_math.user_error_key(exc))
            return
        self.load_document(doc)

    def _on_pick_lut_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            strings_ko.FILE["dialog_title"],
            "",
            strings_ko.FILE["dialog_filter"],
        )
        if path_str:
            self.load_file(Path(path_str))

    def _on_slider_changed(self, _value: int) -> None:
        self._sync_controls_state()
        self._render_preview()

    def _on_reset_adjustments(self) -> None:
        for row in (self._s_strength, self._s_brightness, self._s_contrast, self._s_saturation):
            row.reset()
        self._sync_controls_state()
        self._render_preview()

    def _on_recheck_clicked(self) -> None:
        self._env = discover_canon_environment()
        self._refresh_env_ui()
        self._sync_controls_state()

    def _on_save_pf3(self) -> None:
        if self._doc is None:
            return
        style_name = self._style_name_input.text().strip() or self._doc.style_name
        default_name = f"{style_name}.pf3"
        dst_str, _ = QFileDialog.getSaveFileName(
            self,
            strings_ko.ADJUST["save_dialog_title"],
            default_name,
            strings_ko.ADJUST["save_filter"],
        )
        if not dst_str:
            return
        try:
            saved = lut_math.export_adjusted_pf3(
                self._doc,
                self._current_adjustments(),
                style_name,
                Path(dst_str),
            )
            self._show_error(None)
            QMessageBox.information(
                self,
                strings_ko.APP["title"],
                strings_ko.ADJUST["saved"].format(file_name=saved.name),
            )
        except Exception as exc:  # noqa: BLE001
            self._show_error(lut_math.user_error_key(exc))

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
        if self._doc is None:
            return
        if not (self._compat_report and self._compat_report.can_register):
            self._show_error(
                self._compat_report.error_code if self._compat_report else "compat_unknown"
            )
            return
        style_name = self._style_name_input.text().strip() or self._doc.style_name
        camera_model = self._compat_report.snapshot.camera_model
        self._set_active_step(4)
        dlg = RegisterDialog(
            doc=self._doc,
            adjustments=self._current_adjustments(),
            style_name=style_name,
            camera_model=camera_model,
            parent=self,
        )
        dlg.exec()
        self._set_active_step(3)

    # ------------------------------------------------------------------
    # Drag & Drop
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in (".pf3", ".cube"):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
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
