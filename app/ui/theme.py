"""Neutral studio-dark theme for Better Picture Style.

Low-chroma neutral charcoal keeps photo color judgment accurate, while Canon
red is reserved strictly for the primary camera-registration CTA.
"""

from __future__ import annotations

PALETTE = {
    "bg": "#141518",
    "surface": "#1B1D22",
    "surface_alt": "#22252B",
    "surface_hover": "#2A2E36",
    "border": "#2C3038",
    "border_subtle": "#23262D",
    "text": "#F2F4F8",
    "text_muted": "#98A0AE",
    "text_dim": "#68707E",
    "accent": "#D92B2B",
    "accent_hover": "#E63B3B",
    "accent_pressed": "#B82222",
    "ok": "#34C77B",
    "warn_bg": "#2B2418",
    "warn_border": "#5A4520",
    "warn_text": "#F2C66D",
    "danger_bg": "#2A191B",
    "danger_border": "#5D2A30",
    "danger_text": "#F48B92",
}


STYLESHEET = f"""
QMainWindow, QWidget#RootCanvas {{
    background-color: {PALETTE["bg"]};
    color: {PALETTE["text"]};
    font-family: "Pretendard", "Malgun Gothic", "Segoe UI", sans-serif;
    font-size: 13px;
}}

QLabel {{
    color: {PALETTE["text"]};
    background: transparent;
}}

QFrame#TopBar {{
    background-color: {PALETTE["surface"]};
    border-bottom: 1px solid {PALETTE["border_subtle"]};
}}

QLabel#AppTitle {{
    font-size: 14px;
    font-weight: 700;
    letter-spacing: -0.2px;
    color: {PALETTE["text"]};
}}

QLabel#StepActive {{
    color: {PALETTE["text"]};
    font-size: 12px;
    font-weight: 600;
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 12px;
    padding: 4px 11px;
}}

QLabel#StepDone {{
    color: {PALETTE["text_muted"]};
    font-size: 12px;
    padding: 4px 9px;
}}

QLabel#StepIdle {{
    color: {PALETTE["text_dim"]};
    font-size: 12px;
    padding: 4px 9px;
}}

/* Compatibility step verified or skipped (from an earlier check) */
QLabel#StepSkipped {{
    color: {PALETTE["ok"]};
    font-size: 12px;
    font-weight: 600;
    background-color: #16261E;
    border: 1px solid #28523C;
    border-radius: 12px;
    padding: 4px 11px;
}}

QLabel#StepVerified {{
    color: {PALETTE["ok"]};
    font-size: 12px;
    padding: 4px 9px;
}}

QLabel#StepSep {{
    color: {PALETTE["border"]};
    font-size: 11px;
}}

QFrame#StatusPill {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 15px;
}}

QPushButton#IconBtn {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px;
}}
QPushButton#IconBtn:hover {{
    background-color: {PALETTE["surface_hover"]};
    border-color: {PALETTE["border"]};
}}
QPushButton#IconBtn:disabled {{
    opacity: 0.35;
}}

QFrame#PreviewStage {{
    background-color: #0E0F12;
    border: 1px solid {PALETTE["border_subtle"]};
    border-radius: 14px;
}}

QFrame#FloatingPill {{
    background-color: rgba(20, 21, 24, 196);
    border: 1px solid rgba(255, 255, 255, 24);
    border-radius: 13px;
}}

QPushButton#CompareBtn {{
    background-color: rgba(20, 21, 24, 196);
    color: {PALETTE["text"]};
    border: 1px solid rgba(255, 255, 255, 28);
    border-radius: 13px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#CompareBtn:hover {{
    background-color: rgba(42, 46, 54, 230);
}}
QPushButton#CompareBtn:checked {{
    background-color: {PALETTE["text"]};
    color: {PALETTE["bg"]};
    border-color: {PALETTE["text"]};
    font-weight: 600;
}}

QPushButton#ThumbBtn {{
    background-color: {PALETTE["surface"]};
    border: 2px solid {PALETTE["border_subtle"]};
    border-radius: 10px;
    padding: 0px;
}}
QPushButton#ThumbBtn:hover {{
    border-color: {PALETTE["text_muted"]};
}}
QPushButton#ThumbBtn:checked {{
    border: 2px solid {PALETTE["text"]};
}}

QPushButton#AddPhotoBtn {{
    background-color: {PALETTE["surface"]};
    color: {PALETTE["text_muted"]};
    border: 1px dashed {PALETTE["border"]};
    border-radius: 10px;
    padding: 0px 14px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#AddPhotoBtn:hover {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text"]};
    border-color: {PALETTE["text_muted"]};
}}

QFrame#ControlCard {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border_subtle"]};
    border-radius: 14px;
}}

QPushButton#DropZone {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text"]};
    border: 1.5px dashed {PALETTE["border"]};
    border-radius: 11px;
    padding: 16px 12px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#DropZone:hover {{
    background-color: {PALETTE["surface_hover"]};
    border-color: {PALETTE["text_muted"]};
}}

QFrame#FileChip {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
}}

QFrame#WarnChip {{
    background-color: {PALETTE["warn_bg"]};
    border: 1px solid {PALETTE["warn_border"]};
    border-radius: 9px;
}}

QFrame#ErrorChip {{
    background-color: {PALETTE["danger_bg"]};
    border: 1px solid {PALETTE["danger_border"]};
    border-radius: 9px;
}}

QLineEdit#StyleNameInput {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 9px;
    padding: 7px 10px;
    font-size: 13px;
    selection-background-color: {PALETTE["accent"]};
}}
QLineEdit#StyleNameInput:focus {{
    border-color: {PALETTE["text_muted"]};
}}
QLineEdit#StyleNameInput:disabled {{
    color: {PALETTE["text_dim"]};
    background-color: {PALETTE["surface"]};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {PALETTE["surface_hover"]};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {PALETTE["text"]};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal:disabled {{
    background: {PALETTE["border"]};
}}
QSlider::handle:horizontal {{
    background: {PALETTE["text"]};
    border: 2px solid {PALETTE["surface"]};
    width: 14px;
    height: 14px;
    margin: -6px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{
    background: #FFFFFF;
    width: 16px;
    height: 16px;
    margin: -7px 0;
    border-radius: 9px;
}}
QSlider::handle:horizontal:disabled {{
    background: {PALETTE["text_dim"]};
}}

QPushButton#SecondaryBtn {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
    padding: 11px 14px;
    font-size: 13px;
    font-weight: 600;
}}
QPushButton#SecondaryBtn:hover {{
    background-color: {PALETTE["surface_hover"]};
    border-color: {PALETTE["text_muted"]};
}}
QPushButton#SecondaryBtn:disabled {{
    color: {PALETTE["text_dim"]};
    background-color: {PALETTE["surface"]};
    border-color: {PALETTE["border_subtle"]};
}}

QPushButton#PrimaryBtn {{
    background-color: {PALETTE["accent"]};
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 11px 16px;
    font-size: 13px;
    font-weight: 700;
}}
QPushButton#PrimaryBtn:hover {{
    background-color: {PALETTE["accent_hover"]};
}}
QPushButton#PrimaryBtn:pressed {{
    background-color: {PALETTE["accent_pressed"]};
}}
QPushButton#PrimaryBtn:disabled {{
    background-color: #2B2225;
    color: #6E5D61;
}}

QFrame#EnvDrawer {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
}}

/* Compatibility check banner (one objectName per state) */
QFrame#BannerInfo {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 10px;
}}
QFrame#BannerAction {{
    background-color: #2A191C;
    border: 1px solid {PALETTE["accent"]};
    border-radius: 10px;
}}
QFrame#BannerOk {{
    background-color: #16261E;
    border: 1px solid #28523C;
    border-radius: 10px;
}}
QFrame#BannerWarn {{
    background-color: {PALETTE["warn_bg"]};
    border: 1px solid {PALETTE["warn_border"]};
    border-radius: 10px;
}}
QFrame#BannerDanger {{
    background-color: {PALETTE["danger_bg"]};
    border: 1px solid {PALETTE["danger_border"]};
    border-radius: 10px;
}}
QPushButton#BannerBtn {{
    background-color: {PALETTE["surface_alt"]};
    color: {PALETTE["text"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 8px;
    padding: 5px 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#BannerBtn:hover {{
    background-color: {PALETTE["surface_hover"]};
}}
QPushButton#BannerBtn:disabled {{
    color: {PALETTE["text_dim"]};
}}

/* Onboarding pages: '준비' (camera wait) and '호환성 확인' */
QWidget#OnboardPage {{
    background-color: {PALETTE["bg"]};
}}
QFrame#OnboardCard {{
    background-color: {PALETTE["surface"]};
    border: 1px solid {PALETTE["border_subtle"]};
    border-radius: 18px;
}}
QFrame#IconHalo {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border"]};
    border-radius: 34px;
}}
QFrame#IconHaloOk {{
    background-color: #16261E;
    border: 1px solid #28523C;
    border-radius: 34px;
}}
QFrame#IconHaloWarn {{
    background-color: {PALETTE["warn_bg"]};
    border: 1px solid {PALETTE["warn_border"]};
    border-radius: 34px;
}}
QFrame#IconHaloDanger {{
    background-color: {PALETTE["danger_bg"]};
    border: 1px solid {PALETTE["danger_border"]};
    border-radius: 34px;
}}
QFrame#IconHaloAction {{
    background-color: #2A191C;
    border: 1px solid {PALETTE["accent"]};
    border-radius: 34px;
}}
QLabel#OnboardHeading {{
    color: {PALETTE["text"]};
    font-size: 19px;
    font-weight: 700;
}}
QLabel#OnboardBody {{
    color: {PALETTE["text_muted"]};
    font-size: 13px;
}}
QLabel#OnboardNote {{
    color: {PALETTE["text_dim"]};
    font-size: 11.5px;
}}
QLabel#CameraModel {{
    color: {PALETTE["text"]};
    font-size: 15px;
    font-weight: 700;
}}
QLabel#SkipBadge {{
    color: {PALETTE["ok"]};
    background-color: #16261E;
    border: 1px solid #28523C;
    border-radius: 11px;
    padding: 3px 12px;
    font-size: 12px;
    font-weight: 700;
}}
QFrame#CheckList, QFrame#ActionSteps {{
    background-color: {PALETTE["surface_alt"]};
    border: 1px solid {PALETTE["border_subtle"]};
    border-radius: 12px;
}}
QLabel#StepNumActive {{
    color: #FFFFFF;
    background-color: {PALETTE["accent"]};
    border-radius: 10px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#StepNumDone {{
    color: {PALETTE["bg"]};
    background-color: {PALETTE["ok"]};
    border-radius: 10px;
    font-size: 11px;
    font-weight: 700;
}}
QLabel#StepNumIdle {{
    color: {PALETTE["text_muted"]};
    background-color: {PALETTE["surface_hover"]};
    border-radius: 10px;
    font-size: 11px;
    font-weight: 700;
}}
QProgressBar#SkipProgress {{
    background-color: {PALETTE["surface_hover"]};
    border: none;
    border-radius: 3px;
}}
QProgressBar#SkipProgress::chunk {{
    background-color: {PALETTE["ok"]};
    border-radius: 3px;
}}
QPushButton#GhostBtn {{
    background-color: transparent;
    color: {PALETTE["text_muted"]};
    border: none;
    padding: 6px 10px;
    font-size: 12.5px;
    font-weight: 500;
}}
QPushButton#GhostBtn:hover {{
    color: {PALETTE["text"]};
    text-decoration: underline;
}}
QFrame#StatusPill:hover {{
    border-color: {PALETTE["text_muted"]};
}}
"""
