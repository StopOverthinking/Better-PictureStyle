"""Local logging and the user-initiated "problem report" ZIP (docs §3.3).

- Logs stay on this PC (rotating ``app.log``).
- ``create_diagnostic_zip`` only writes a file the user chose; nothing is ever sent.
- Everything placed in the ZIP passes through ``sanitize_text`` (user folders,
  drive paths, account / computer names, serial-like values are removed).
"""

from __future__ import annotations

import io
import json
import logging
import os
import platform
import re
import struct
import uuid
import zipfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from app.core.compat_cache import APP_DIR_NAME, ENV_APP_DATA_DIR

LOG_FILE_NAME = "app.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUPS = 3
LOG_TAIL_BYTES = 200 * 1024
ROOT_LOGGER = "app"

log = logging.getLogger(__name__)


class DiagnosticError(RuntimeError):
    def __init__(self, message: str = "diagnostics failed"):
        super().__init__(message)
        self.code = "diagnostics_failed"


def _app_version() -> str:
    try:
        from app import __version__
        return str(__version__)
    except Exception:  # noqa: BLE001
        return "unknown"


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
def default_log_dir() -> Path:
    override = os.environ.get(ENV_APP_DATA_DIR)
    if override:
        return Path(override) / "logs"
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) / APP_DIR_NAME if base else Path.home() / "AppData" / "Local" / APP_DIR_NAME
    return root / "logs"


def configure_logging(log_dir: Optional[Path] = None, level: int = logging.INFO) -> Path:
    """Attach one rotating UTF-8 file handler to the ``app`` logger. Idempotent."""
    directory = Path(log_dir) if log_dir is not None else default_log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / LOG_FILE_NAME
    logger = logging.getLogger(ROOT_LOGGER)
    logger.setLevel(level)
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            if Path(handler.baseFilename) == path.resolve():
                return path
            logger.removeHandler(handler)
            handler.close()
    handler = RotatingFileHandler(path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(handler)
    return path


# ---------------------------------------------------------------------------
# Sanitizing
# ---------------------------------------------------------------------------
_USER_DIR = re.compile(
    r"[A-Za-z]:[\\/]+(?:Users|Documents and Settings)[\\/]+[^\\/\s\"'<>|]+(?:[\\/][^\s\"'<>|]*)?",
    re.IGNORECASE,
)
_DRIVE_PATH = re.compile(r"[A-Za-z]:[\\/][^\s\"']*")
_UNC_PATH = re.compile(r"\\\\[^\s\"'\\]+\\[^\s\"']+")
_SERIAL = re.compile(r"serial(?:\s*(?:no\.?|number|num))?[=:\s]+[A-Za-z0-9_-]+", re.IGNORECASE)


def _identity_names() -> list[tuple[str, str]]:
    names: list[tuple[str, str]] = []
    try:
        names.append((os.getlogin(), "<USER>"))
    except OSError:
        pass
    for env, token in (("USERNAME", "<USER>"), ("USER", "<USER>"), ("COMPUTERNAME", "<HOST>")):
        value = os.environ.get(env)
        if value:
            names.append((value, token))
    try:
        names.append((platform.node(), "<HOST>"))
    except Exception:  # noqa: BLE001
        pass
    # Longest first so "PEN-PC" is replaced before "PEN".
    unique = {n: t for n, t in names if n and len(n.strip()) >= 2}
    return sorted(unique.items(), key=lambda item: -len(item[0]))


def sanitize_text(text: str) -> str:
    text = str(text or "")
    text = _USER_DIR.sub("<USER_DIR>", text)
    text = _UNC_PATH.sub("<PATH>", text)
    text = _DRIVE_PATH.sub("<PATH>", text)
    text = _SERIAL.sub("serial=<REDACTED>", text)
    for name, token in _identity_names():
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])", token, text, flags=re.IGNORECASE)
    return text


# ---------------------------------------------------------------------------
# Report contents
# ---------------------------------------------------------------------------
def _dll_summary(info) -> Optional[dict]:
    if info is None:
        return None
    return {"arch": getattr(info, "arch", None), "file_version": getattr(info, "file_version", None)}


def _env_summary(env) -> dict:
    if env is None:
        return {"detected": False}
    eu3, pse = getattr(env, "eu3", None), getattr(env, "pse", None)
    return {
        "detected": True,
        "python_bits": getattr(env, "python_bits", struct.calcsize("P") * 8),
        "eos_utility": None if eu3 is None else {
            "version": eu3.version, "parser": _dll_summary(eu3.edscfparse)},
        "picture_style_editor": None if pse is None else {
            "version": pse.version, "parser": _dll_summary(pse.edscfparse)},
    }


def _compat_summary(report) -> Optional[dict]:
    if report is None:
        return None
    status = getattr(report, "status", None)
    snapshot = getattr(report, "snapshot", None)
    return {
        "status": getattr(status, "value", status),
        "from_cache": getattr(report, "from_cache", None),
        "can_register": getattr(report, "can_register", None),
        "error_code": getattr(report, "error_code", None),
        "checked_at": getattr(report, "checked_at", None),
        "camera_model": getattr(snapshot, "camera_model", None),
        "camera_firmware": getattr(snapshot, "camera_firmware", None),
        "eos_utility_version": getattr(snapshot, "eos_utility_version", None),
    }


def build_summary(env=None, compat_report=None) -> dict:
    return {
        "format": "CanonBetterPictureStyle.Diagnostics",
        "app_version": _app_version(),
        "platform": {"system": platform.system(), "release": platform.release(),
                     "version": platform.version(), "machine": platform.machine()},
        "python": platform.python_version(),
        "canon_environment": _env_summary(env),
        "compatibility": _compat_summary(compat_report),
    }


def read_log_tail(log_dir: Optional[Path] = None, limit: int = LOG_TAIL_BYTES) -> str:
    path = Path(log_dir if log_dir is not None else default_log_dir()) / LOG_FILE_NAME
    try:
        with open(path, "rb") as handle:
            handle.seek(0, io.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            data = handle.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    if size > limit and "\n" in text:
        text = text.split("\n", 1)[1]          # drop the partial first line
    return sanitize_text(text)


def create_diagnostic_zip(dst_path: os.PathLike | str, env=None, compat_report=None,
                          log_dir: Optional[Path] = None) -> Path:
    """Write the sanitized problem-report ZIP to ``dst_path`` (atomic). Never transmits."""
    dst = Path(dst_path)
    tmp = dst.with_name(f".{dst.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        if env is None:
            try:
                from app.core.env_detect import detect_environment
                env = detect_environment()
            except Exception as exc:  # noqa: BLE001
                log.warning("diagnostics: environment detection failed: %s", exc)
        summary = sanitize_text(json.dumps(build_summary(env, compat_report), ensure_ascii=False, indent=2))
        tail = read_log_tail(log_dir)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("summary.json", summary)
            archive.writestr("recent_log.txt", tail)
        os.replace(tmp, dst)
        return dst
    except Exception as exc:  # noqa: BLE001
        log.warning("diagnostics zip failed: %s", exc)
        raise DiagnosticError(str(exc)) from exc
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


__all__ = [
    "DiagnosticError", "default_log_dir", "configure_logging", "sanitize_text",
    "build_summary", "read_log_tail", "create_diagnostic_zip",
]
