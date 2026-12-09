"""Resource paths that work both from source and inside the PyInstaller one-file EXE."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ENV_STUDIO_DIR = "BPS_STUDIO_DIR"
NOTICES_FILE = "THIRD_PARTY_NOTICES.md"
NOTICES_EXPORT_NAME = "BetterPictureStyle_THIRD_PARTY_NOTICES.txt"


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


def notices_path() -> Path:
    """Bundled third-party/attribution notice (repository root, or the EXE extraction root)."""
    return bundle_root() / NOTICES_FILE


def export_notices_copy(dest_dir: Path | None = None) -> Path:
    """Copy the notice to a user-readable ``.txt`` so the default text viewer can open it.

    The one-file EXE extracts into a temporary folder that disappears on exit and ``.md`` may
    have no associated program, hence a plain-text copy. Raises ``FileNotFoundError`` when the
    notice is not bundled.
    """
    src = notices_path()
    if not src.is_file():
        raise FileNotFoundError(src.name)
    target_dir = Path(dest_dir) if dest_dir is not None else Path(tempfile.gettempdir())
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / NOTICES_EXPORT_NAME
    target.write_bytes(src.read_bytes())
    return target


def camera_install_parent() -> Path:
    """Folder that contains the ``camera_install`` package (bundled at the EXE root)."""
    if is_frozen():
        return bundle_root()
    override = os.environ.get(ENV_STUDIO_DIR)
    return Path(override) if override else bundle_root() / "studio"


__all__ = ["ENV_STUDIO_DIR", "NOTICES_FILE", "NOTICES_EXPORT_NAME", "is_frozen", "bundle_root", "samples_dir",
           "icon_path", "notices_path", "export_notices_copy", "camera_install_parent"]
