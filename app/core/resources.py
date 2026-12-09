"""Resource paths that work both from source and inside the PyInstaller one-file EXE."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_STUDIO_DIR = "CBPS_STUDIO_DIR"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False)) and hasattr(sys, "_MEIPASS")


def bundle_root() -> Path:
    """PyInstaller extraction folder when frozen, else the repository root."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2]


def samples_dir() -> Path:
    return bundle_root() / "app" / "assets" / "samples"


def icon_path() -> Path:
    return bundle_root() / "app" / "assets" / "app_icon.ico"


def camera_install_parent() -> Path:
    """Folder that contains the ``camera_install`` package (bundled at the EXE root)."""
    if is_frozen():
        return bundle_root()
    override = os.environ.get(ENV_STUDIO_DIR)
    return Path(override) if override else bundle_root() / "studio"


__all__ = ["ENV_STUDIO_DIR", "is_frozen", "bundle_root", "samples_dir", "icon_path", "camera_install_parent"]
