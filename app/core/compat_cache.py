"""Local compatibility cache (docs/product-direction.md §3.2).

Rules
- Key = (camera model, camera firmware, EOS Utility version); ALL three must match.
- Only a COMPATIBLE entry with the current RULE_VERSION is ever a pass.
  INCOMPATIBLE / UNKNOWN are recorded for display but never skip a re-check.
- Missing / unreadable / corrupted file => treated as "no cache" (re-check).
- Bumping RULE_VERSION invalidates every prior entry.
- Stored fields are exactly: the three keys, status, checked_at, rule_version.
  No serial numbers, hostnames, user names or file paths.
- Stored only under the local app-data folder; never transmitted.
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, Optional

# 2: EOS R50 V direct 33^3 registration size accepted (with compiler-path confirmation);
#    every rule-1 entry (including the earlier R50 V "incompatible" record) is discarded.
RULE_VERSION = 2

APP_DIR_NAME = "BetterPictureStyle"
ENV_APP_DATA_DIR = "BPS_APP_DATA_DIR"
CACHE_FILE_NAME = "compat_cache.json"
MAX_ENTRIES = 64
MAX_KEY_CHARS = 64

ENTRY_FIELDS = ("camera_model", "camera_firmware", "eos_utility_version",
                "status", "checked_at", "rule_version")


class CompatibilityStatus(str, Enum):
    COMPATIBLE = "compatible"
    INCOMPATIBLE = "incompatible"
    UNKNOWN = "unknown"


_WS = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _normalize(value: object) -> str:
    text = _CONTROL.sub("", str(value or ""))
    text = _WS.sub(" ", text).strip()
    return text[:MAX_KEY_CHARS]


@dataclass(frozen=True)
class CacheKey:
    camera_model: str
    camera_firmware: str
    eos_utility_version: str

    def __post_init__(self) -> None:
        for name in ("camera_model", "camera_firmware", "eos_utility_version"):
            object.__setattr__(self, name, _normalize(getattr(self, name)))

    @property
    def is_complete(self) -> bool:
        """All three values present and none looks like a path (privacy guard)."""
        values = (self.camera_model, self.camera_firmware, self.eos_utility_version)
        return all(values) and not any("\\" in v or "/" in v for v in values)

    def matches(self, other: "CacheKey") -> bool:
        # Model names are compared case-insensitively ("EOS R7" == "eos r7").
        return (self.camera_model.casefold() == other.camera_model.casefold()
                and self.camera_firmware == other.camera_firmware
                and self.eos_utility_version == other.eos_utility_version)


@dataclass(frozen=True)
class CacheEntry:
    key: CacheKey
    status: CompatibilityStatus
    checked_at: str
    rule_version: int

    def to_json(self) -> dict:
        return {
            "camera_model": self.key.camera_model,
            "camera_firmware": self.key.camera_firmware,
            "eos_utility_version": self.key.eos_utility_version,
            "status": self.status.value,
            "checked_at": self.checked_at,
            "rule_version": self.rule_version,
        }

    @classmethod
    def from_json(cls, item: object) -> Optional["CacheEntry"]:
        if not isinstance(item, dict):
            return None
        try:
            key = CacheKey(str(item["camera_model"]), str(item["camera_firmware"]),
                           str(item["eos_utility_version"]))
            status = CompatibilityStatus(item["status"])
            rule_version = item["rule_version"]
            checked_at = item["checked_at"]
        except (KeyError, ValueError, TypeError):
            return None
        if not key.is_complete or not isinstance(rule_version, int) or isinstance(rule_version, bool):
            return None
        if not isinstance(checked_at, str):
            return None
        return cls(key=key, status=status, checked_at=checked_at, rule_version=rule_version)


def default_cache_dir() -> Path:
    override = os.environ.get(ENV_APP_DATA_DIR)
    if override:
        return Path(override)
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / APP_DIR_NAME
    return Path.home() / "AppData" / "Local" / APP_DIR_NAME


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class CompatibilityCache:
    def __init__(self, directory: Optional[os.PathLike | str] = None,
                 now_fn: Callable[[], str] = utc_now_iso):
        self.directory = Path(directory) if directory is not None else default_cache_dir()
        self.path = self.directory / CACHE_FILE_NAME
        self._now = now_fn
        self._lock = threading.RLock()

    @staticmethod
    def rule_version() -> int:
        # Read the module global at call time so a bump is always honoured.
        return RULE_VERSION

    # -- file I/O ------------------------------------------------------------
    def _load_entries(self) -> list[CacheEntry]:
        """Valid current-rule entries; anything unreadable yields []."""
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return []
        if not isinstance(raw, dict) or raw.get("rule_version") != self.rule_version():
            return []
        items = raw.get("entries")
        if not isinstance(items, list):
            return []
        current = self.rule_version()
        entries = []
        for item in items:
            entry = CacheEntry.from_json(item)
            if entry is not None and entry.rule_version == current:
                entries.append(entry)
        return entries

    def _write_entries(self, entries: list[CacheEntry]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"rule_version": self.rule_version(),
                   "entries": [e.to_json() for e in entries[-MAX_ENTRIES:]]}
        tmp = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    # -- public API ------------------------------------------------------------
    def lookup(self, key: CacheKey) -> Optional[CacheEntry]:
        """A COMPATIBLE, current-rule entry matching all three keys, else None."""
        if not key.is_complete:
            return None
        with self._lock:
            for entry in reversed(self._load_entries()):
                if entry.key.matches(key):
                    return entry if entry.status is CompatibilityStatus.COMPATIBLE else None
        return None

    def get_last_entry(self, key: CacheKey) -> Optional[CacheEntry]:
        """Most recent current-rule entry of ANY status (display only; never a pass)."""
        if not key.is_complete:
            return None
        with self._lock:
            for entry in reversed(self._load_entries()):
                if entry.key.matches(key):
                    return entry
        return None

    def record(self, key: CacheKey, status: CompatibilityStatus) -> CacheEntry:
        if not key.is_complete:
            raise ValueError("All three cache key values are required.")
        entry = CacheEntry(key=key, status=CompatibilityStatus(status),
                           checked_at=self._now(), rule_version=self.rule_version())
        with self._lock:
            entries = [e for e in self._load_entries() if not e.key.matches(key)]
            entries.append(entry)
            self._write_entries(entries)
        return entry

    def invalidate_all(self) -> None:
        with self._lock:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass


__all__ = [
    "RULE_VERSION", "ENV_APP_DATA_DIR", "CACHE_FILE_NAME", "ENTRY_FIELDS",
    "CompatibilityStatus", "CacheKey", "CacheEntry", "CompatibilityCache",
    "default_cache_dir", "utc_now_iso",
]
