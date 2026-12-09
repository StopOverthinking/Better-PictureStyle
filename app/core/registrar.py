"""Compatibility check (A1) and EOS Utility 3 guided registration scaffolding (A3).

Safety model (docs/product-direction.md §3.2)
- The check is a read-only observation: EOS Utility 3 is attached in
  observe-only mode with camera writes blocked. Nothing is written to the camera.
- Fail-closed: ``can_register`` is True only for ``CompatibilityStatus.COMPATIBLE``.
- UI shows only ``strings_ko`` texts selected by ``error_code``; ``detail_internal``
  goes to local logs only (§3.3).
"""

from __future__ import annotations

import importlib
import logging
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Optional

from app.core import strings_ko
from app.core.compat_cache import (
    CacheKey, CompatibilityCache, CompatibilityStatus, utc_now_iso,
)
from app.core.env_detect import CanonEnvironment, discover_canon_environment

if TYPE_CHECKING:  # numpy-backed; imported lazily at runtime
    from app.core.lut_math import Adjustments, LutDocument

log = logging.getLogger(__name__)

VERIFIED_EU3_VERSIONS: tuple[str, ...] = ("3.21.11.2",)
KNOWN_SAFE_CARRIER_SIZES: dict[int, str] = {83076: "canon-17-node", 16744: "canon-rp"}

ENV_STUDIO_DIR = "CBPS_STUDIO_DIR"
_EOS_HOOK_MODULE = "camera_install.eos_hook"

_DEFAULT_ERROR_BY_STATUS = {
    CompatibilityStatus.INCOMPATIBLE: "compat_incompatible",
    CompatibilityStatus.UNKNOWN: "compat_unknown",
}


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CameraSnapshot:
    camera_model: str
    camera_firmware: str
    eos_utility_version: str

    def cache_key(self) -> CacheKey:
        return CacheKey(self.camera_model, self.camera_firmware, self.eos_utility_version)


@dataclass(frozen=True)
class ProbeOutcome:
    status: CompatibilityStatus
    reason_code: Optional[str] = None
    detail_internal: str = ""        # local logs ONLY — never shown in the UI


@dataclass(frozen=True)
class CompatibilityReport:
    status: CompatibilityStatus
    from_cache: bool
    can_register: bool
    snapshot: CameraSnapshot
    error_code: Optional[str]
    checked_at: str

    def user_message(self) -> Optional[str]:
        """Two-sentence Korean message for the UI, or None when compatible."""
        return strings_ko.error_message(self.error_code) if self.error_code else None


ProbeFn = Callable[[CameraSnapshot], ProbeOutcome]


# ---------------------------------------------------------------------------
# Error-code mapping
# ---------------------------------------------------------------------------
CODEC_ERROR_MAP: dict[str, str] = {
    # PF3 structure problems
    "pf3_invalid": "pf3_invalid",
    "pf3_size": "pf3_invalid",
    "pf3_header": "pf3_invalid",
    "pf3_length": "pf3_invalid",
    "pf3_table": "pf3_invalid",
    "pf3_props": "pf3_invalid",
    # missing input
    "pf3_missing": "file_not_found",
    "file_missing": "file_not_found",
    # save verification
    "pf3_roundtrip": "save_failed",
    "temp_unavailable": "save_failed",
    # Canon software
    "canon_dll_missing": "eos_utility_missing",
    "canon_dll_load": "canon_software_unusable",
    "canon_dll_arch": "canon_software_unusable",
    "canon_dll_failed": "pf3_unreadable",
    "not_windows": "canon_software_unusable",
    "bridge_unavailable": "canon_software_unusable",
    "bridge_timeout": "canon_software_unusable",
    "bridge_failed": "canon_software_unusable",
}


def _valid_error_key(code: Optional[str], fallback: str = "unexpected") -> str:
    return code if code in strings_ko.ERRORS else fallback


def map_codec_error_code(codec_code: str) -> str:
    """pf3_codec error code -> strings_ko.ERRORS key (unknown -> 'unexpected')."""
    return _valid_error_key(CODEC_ERROR_MAP.get(str(codec_code or "")))


def map_exception_to_error_code(exc: BaseException) -> str:
    """Any file/codec exception -> strings_ko.ERRORS key (never raw exception text)."""
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code in CODEC_ERROR_MAP:
        return map_codec_error_code(code)
    if isinstance(exc, FileNotFoundError):
        return "file_not_found"
    if isinstance(exc, PermissionError):
        return "save_location_unwritable"
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:  # ENOSPC
        return "disk_full"
    return "unexpected"


# ---------------------------------------------------------------------------
# Default read-only observation probe (studio/camera_install/eos_hook.py)
# ---------------------------------------------------------------------------
def eu3_version_outcome(version: Optional[str]) -> Optional[ProbeOutcome]:
    """INCOMPATIBLE outcome when the EU3 version is not verified, else None."""
    if (version or "").strip() in VERIFIED_EU3_VERSIONS:
        return None
    return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable",
                        f"unverified EOS Utility version: {version!r}")


def classify_probe_exception(exc: BaseException, attached: bool = False) -> ProbeOutcome:
    """Map observation failures to fail-closed outcomes."""
    text = str(exc)
    lowered = text.lower()
    if isinstance(exc, ImportError) or "frida is not installed" in lowered:
        return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", f"runtime missing: {text}")
    if "hook failed" in lowered or "signature" in lowered:
        return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable",
                            f"signature mismatch: {text}")
    if "not ready" in lowered:
        code = "camera_not_connected" if attached else "eos_utility_not_running"
        return ProbeOutcome(CompatibilityStatus.UNKNOWN, code, text)
    return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", f"{type(exc).__name__}: {text}")


def _studio_dir() -> Path:
    from app.core import resources
    return resources.camera_install_parent()


def _import_eos_hook():
    studio = str(_studio_dir())
    if studio not in sys.path:
        sys.path.insert(0, studio)
    return importlib.import_module(_EOS_HOOK_MODULE)


class _ObservationCollector:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.attached = False
        self.writes_blocked = False
        self.observe_failed = False
        self.carrier_sizes: list[int] = []
        self.carrier_seen = threading.Event()

    def __call__(self, event: dict) -> None:
        kind = event.get("type")
        with self.lock:
            if kind == "attached":
                self.attached = True
            elif kind == "observe_only_enabled":
                self.writes_blocked = bool(event.get("blockWrites"))
            elif kind == "frida_error" and "setobserveonly" in str(event.get("error", "")):
                self.observe_failed = True
            elif kind in ("native_payload_observed", "carrier_family_detected"):
                size = event.get("binarySize") if kind == "native_payload_observed" else event.get("size")
                if isinstance(size, int):
                    self.carrier_sizes.append(size)
                    self.carrier_seen.set()


def observation_probe(snapshot: CameraSnapshot, *, timeout: float = 35.0,
                      observe_window: float = 20.0) -> ProbeOutcome:
    """Real read-only probe: EU3 attached in observe-only mode, camera writes blocked.

    Does not reject solely by version string; relies on semantic-signatures-v2 and
    vtable verification inside eos_hook so compatible minor builds (e.g. 3.19.x /
    3.21.x) can pass while incompatible builds fail closed with canon_software_unusable.
    """
    collector = _ObservationCollector()
    installer = None
    try:
        module = _import_eos_hook()
        installer = module.EosRpInstaller(event_callback=collector, observe_only=True,
                                          block_writes_in_observe_only=True)
        installer.connect(timeout=timeout, launch_if_missing=False)
        with collector.lock:
            safe = collector.writes_blocked and not collector.observe_failed
        if not safe:
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown",
                                "observe-only write blocking was not confirmed; aborted")
        collector.carrier_seen.wait(observe_window)
        with collector.lock:
            sizes = list(collector.carrier_sizes)
        if not sizes:
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", "no carrier observed")
        unknown = [s for s in sizes if s not in KNOWN_SAFE_CARRIER_SIZES]
        if unknown:
            return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible",
                                f"unknown carrier sizes: {unknown}")
        families = sorted({KNOWN_SAFE_CARRIER_SIZES[s] for s in sizes})
        return ProbeOutcome(CompatibilityStatus.COMPATIBLE, None, f"carrier families: {families}")
    except Exception as exc:  # noqa: BLE001 - every failure is fail-closed
        with collector.lock:
            attached = collector.attached
        return classify_probe_exception(exc, attached=attached)
    finally:
        if installer is not None:
            try:
                installer.close()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Checker
# ---------------------------------------------------------------------------
class CompatibilityChecker:
    def __init__(self, cache: Optional[CompatibilityCache] = None,
                 probe_fn: Optional[ProbeFn] = None,
                 env_fn: Callable[[], CanonEnvironment] = discover_canon_environment,
                 now_fn: Callable[[], str] = utc_now_iso):
        self.cache = cache if cache is not None else CompatibilityCache()
        self.probe_fn: ProbeFn = probe_fn or observation_probe
        self.env_fn = env_fn
        self.now_fn = now_fn

    def _report(self, status: CompatibilityStatus, snapshot: CameraSnapshot,
                error_code: Optional[str], from_cache: bool = False,
                checked_at: Optional[str] = None) -> CompatibilityReport:
        compatible = status is CompatibilityStatus.COMPATIBLE
        return CompatibilityReport(
            status=status,
            from_cache=from_cache and compatible,
            can_register=compatible,
            snapshot=snapshot,
            error_code=None if compatible else _valid_error_key(error_code, _DEFAULT_ERROR_BY_STATUS[status]),
            checked_at=checked_at or self.now_fn(),
        )

    @staticmethod
    def _normalize_outcome(outcome: object) -> ProbeOutcome:
        if not isinstance(outcome, ProbeOutcome):
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", "invalid probe result")
        try:
            status = CompatibilityStatus(outcome.status)
        except ValueError:
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", "invalid probe status")
        if status is CompatibilityStatus.COMPATIBLE:
            return ProbeOutcome(status, None, outcome.detail_internal)
        return ProbeOutcome(status, _valid_error_key(outcome.reason_code, _DEFAULT_ERROR_BY_STATUS[status]),
                            outcome.detail_internal)

    def check(self, camera_model: str, camera_firmware: str, *,
              force_recheck: bool = False) -> CompatibilityReport:
        try:
            env = self.env_fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("environment detection failed: %s", exc)
            env = None
        eu3_version = (env.eos_utility_version or "") if env is not None else ""
        snapshot = CameraSnapshot(str(camera_model or "").strip(), str(camera_firmware or "").strip(),
                                  eu3_version.strip())

        # 1) EOS Utility 3 must be installed.
        if env is None or not env.eos_utility_installed:
            return self._report(CompatibilityStatus.INCOMPATIBLE, snapshot, "eos_utility_missing")

        # Camera identity is required for a meaningful check.
        if not snapshot.camera_model or not snapshot.camera_firmware:
            return self._report(CompatibilityStatus.UNKNOWN, snapshot, "camera_not_connected")

        key = snapshot.cache_key()

        # 2) Cache: only a matching COMPATIBLE entry under the current rules is a pass.
        if not force_recheck:
            hit = self.cache.lookup(key)
            if hit is not None:
                return self._report(CompatibilityStatus.COMPATIBLE, snapshot, None,
                                    from_cache=True, checked_at=hit.checked_at)

        # 3) Read-only probe; any unexpected failure is UNKNOWN (fail-closed).
        try:
            outcome = self._normalize_outcome(self.probe_fn(snapshot))
        except Exception as exc:  # noqa: BLE001
            outcome = ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown",
                                   f"probe raised {type(exc).__name__}: {exc}")
        if outcome.detail_internal:
            log.info("compat probe %s (%s): %s", outcome.status.value, outcome.reason_code,
                     outcome.detail_internal)

        # 4) Record (incompatible/unknown are stored but never used as a pass).
        checked_at = self.now_fn()
        if key.is_complete:
            try:
                checked_at = self.cache.record(key, outcome.status).checked_at
            except (OSError, ValueError) as exc:
                log.warning("compat cache write failed: %s", exc)
        return self._report(outcome.status, snapshot, outcome.reason_code, checked_at=checked_at)


# ---------------------------------------------------------------------------
# A3 scaffolding: EOS Utility 3 guided registration
# ---------------------------------------------------------------------------
class RegistrationBlocked(RuntimeError):
    def __init__(self, error_code: str):
        super().__init__(error_code)
        self.error_code = _valid_error_key(error_code)


@dataclass(frozen=True)
class RegistrationPlan:
    """Inputs for the A3 guided flow (EOS Utility 3 remains the transaction owner)."""
    report: CompatibilityReport
    slot_index: int            # 1..3 (사용자 정의 1~3)
    pf3_path: Path


def plan_registration(report: CompatibilityReport, slot_index: int, pf3_path: os.PathLike | str) -> RegistrationPlan:
    """Fail-closed gate for A3. Raises RegistrationBlocked with a strings_ko.ERRORS key."""
    if not report.can_register or report.status is not CompatibilityStatus.COMPATIBLE:
        raise RegistrationBlocked(report.error_code or "compat_unknown")
    if slot_index not in (1, 2, 3):
        raise RegistrationBlocked("register_verify_failed")
    path = Path(pf3_path)
    if not path.is_file():
        raise RegistrationBlocked("file_not_found")
    return RegistrationPlan(report=report, slot_index=slot_index, pf3_path=path)


# ---------------------------------------------------------------------------
# A3: guided registration session (EOS Utility 3 owns the camera transaction)
# ---------------------------------------------------------------------------
class RegistrationStage(str, Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    WAITING_EU3_FILE = "waiting_eu3_file"
    COMPILED_WAIT_OK = "compiled_wait_ok"
    REGISTERING = "registering"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_STAGES = frozenset({RegistrationStage.DONE, RegistrationStage.FAILED, RegistrationStage.CANCELLED})
_STAGE_ORDER = list(RegistrationStage)


@dataclass(frozen=True)
class RegistrationUpdate:
    stage: RegistrationStage
    slot: int
    prepared_path: Optional[Path] = None
    error_code: Optional[str] = None
    detail_internal: str = ""          # local logs ONLY — never shown in the UI


class _Cancelled(Exception):
    pass


def _default_hook_factory(event_callback):
    """Real EOS Utility 3 coordinator in registration (non-observe) mode."""
    return _import_eos_hook().EosRpInstaller(event_callback=event_callback, observe_only=False)


def classify_registration_exception(exc: BaseException) -> str:
    """Arm/connect failures -> strings_ko.ERRORS key."""
    lowered = str(exc).lower()
    if "hook failed" in lowered or "signature" in lowered:
        return "canon_software_unusable"
    if "not ready" in lowered:
        return "eos_utility_not_running"
    if "434,511" in lowered or "pf3 header" in lowered:
        return "register_verify_failed"
    return "register_failed"


def classify_registration_event(event: dict) -> tuple[Optional[RegistrationStage], Optional[str]]:
    """Hook event -> (next stage, error code). (None, None) = not relevant."""
    kind = event.get("type")
    if kind == "compiler_validation_pass":
        return RegistrationStage.COMPILED_WAIT_OK, None
    if kind == "compiler_transport_match":
        if event.get("exact"):
            return RegistrationStage.REGISTERING, None
        return RegistrationStage.FAILED, "register_verify_failed"
    if kind == "install_success":
        return RegistrationStage.DONE, None
    if kind in ("compiler_validation_failed", "registration_blocked"):
        return RegistrationStage.FAILED, "register_verify_failed"
    if kind == "hook_error":
        return RegistrationStage.FAILED, "canon_software_unusable"
    if kind in ("process_terminated", "detached", "eos_exited"):
        return RegistrationStage.FAILED, "eos_utility_not_running"
    if kind == "install_error":
        reason = str(event.get("reason") or event.get("error") or "").lower()
        if any(word in reason for word in ("disconnect", "device", "not connected", "session")):
            return RegistrationStage.FAILED, "camera_disconnected"
        return RegistrationStage.FAILED, "register_failed"
    return None, None


def _ascii_file_stem(name: str) -> str:
    stem = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in name).strip("_")
    return (stem or "style")[:40]


class RegistrationSession:
    """Prepare a verified PF3, arm EOS Utility 3, and follow its events to a terminal stage.

    Updates are delivered from the session thread, in order, exactly one terminal update.
    No camera shooting/capture commands exist anywhere in this flow.
    """

    def __init__(self, doc: "LutDocument", adjustments: "Adjustments", style_name: str, slot: int,
                 on_update: Callable[[RegistrationUpdate], None], codec=None,
                 hook_factory: Optional[Callable[..., object]] = None,
                 work_dir: Optional[Path] = None, event_timeout: Optional[float] = None):
        self.doc = doc
        self.adjustments = adjustments
        self.style_name = style_name
        self.slot = slot
        self.on_update = on_update
        self.codec = codec
        self.hook_factory = hook_factory or _default_hook_factory
        self.event_timeout = event_timeout
        self._own_work_dir = work_dir is None
        self.work_dir: Optional[Path] = Path(work_dir) if work_dir is not None else None
        self.prepared_path: Optional[Path] = None
        self.stage = RegistrationStage.IDLE
        self._events: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._cancel = threading.Event()
        self._lock = threading.RLock()
        self._installer = None
        self._thread: Optional[threading.Thread] = None
        self._started = False

    # -- public ------------------------------------------------------------
    def start(self) -> threading.Thread:
        with self._lock:
            if self._started:
                raise RuntimeError("session already started")
            self._started = True
            self._thread = threading.Thread(target=self._run, name="cbps-registration", daemon=True)
        self._thread.start()
        return self._thread

    def run_blocking(self) -> RegistrationStage:
        with self._lock:
            if self._started:
                raise RuntimeError("session already started")
            self._started = True
        self._run()
        return self.stage

    def cancel(self) -> None:
        self._cancel.set()
        self._events.put(None)                       # wake the event loop
        with self._lock:
            installer = self._installer
            started = self._started
        if installer is not None:
            self._close_installer(installer)         # interrupts a pending connect()
        if not started:
            self._finish(RegistrationStage.CANCELLED)

    @property
    def is_finished(self) -> bool:
        return self.stage in TERMINAL_STAGES

    # -- internals ---------------------------------------------------------
    def _emit(self, stage: RegistrationStage, error_code: Optional[str] = None, detail: str = "") -> None:
        with self._lock:
            if self.stage in TERMINAL_STAGES:
                return
            self.stage = stage
        if detail:
            log.info("registration %s (%s): %s", stage.value, error_code, detail)
        try:
            self.on_update(RegistrationUpdate(stage, self.slot, self.prepared_path,
                                              _valid_error_key(error_code) if error_code else None, detail))
        except Exception:  # noqa: BLE001 - UI callback errors must not break cleanup
            log.exception("registration update callback failed")

    def _finish(self, stage: RegistrationStage, error_code: Optional[str] = None, detail: str = "") -> None:
        self._emit(stage, error_code, detail)
        with self._lock:
            installer, self._installer = self._installer, None
        if installer is not None:
            self._close_installer(installer)
        self._cleanup_files()

    @staticmethod
    def _close_installer(installer) -> None:
        try:
            installer.close()
        except Exception:  # noqa: BLE001
            log.debug("installer close failed", exc_info=True)

    def _cleanup_files(self) -> None:
        if self.work_dir is None:
            return
        if self._own_work_dir:
            shutil.rmtree(self.work_dir, ignore_errors=True)
            return
        for path in (self.prepared_path, self.work_dir / "CANON_CAMERA_INSTALL_REPORT.json"):
            if path is not None:
                try:
                    path.unlink()
                except OSError:
                    pass

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled()

    def _on_hook_event(self, event: dict) -> None:
        # Called from the hook's thread: hand over to the session thread.
        self._events.put(dict(event or {}))

    def _prepare(self) -> Path:
        from app.core import lut_math, pf3_codec
        if self.work_dir is None:
            self.work_dir = Path(tempfile.mkdtemp(prefix="reg_", dir=pf3_codec.ascii_work_dir()))
        else:
            self.work_dir.mkdir(parents=True, exist_ok=True)
        target = self.work_dir / f"{_ascii_file_stem(self.style_name)}.pf3"
        try:
            lut_math.export_adjusted_pf3(self.doc, self.adjustments, self.style_name, target, self.codec)
            pf3_codec.validate_pf3_envelope(target)
        except Exception as exc:  # noqa: BLE001
            raise _PrepareFailed(lut_math.user_error_key(exc), f"{type(exc).__name__}: {exc}") from exc
        return target

    def _run(self) -> None:
        try:
            if self.slot not in (1, 2, 3):
                self._finish(RegistrationStage.FAILED, "register_verify_failed", f"invalid slot {self.slot!r}")
                return
            self._check_cancel()
            self._emit(RegistrationStage.PREPARING)
            self.prepared_path = self._prepare()
            self._check_cancel()

            installer = self.hook_factory(event_callback=self._on_hook_event)
            with self._lock:
                self._installer = installer
            self._check_cancel()
            try:
                installer.prepare_and_arm(self.prepared_path, self.slot, self.style_name,
                                          self.work_dir, launch_eos=False)
            except Exception as exc:  # noqa: BLE001
                self._check_cancel()
                self._finish(RegistrationStage.FAILED, classify_registration_exception(exc),
                             f"arm failed: {type(exc).__name__}: {exc}")
                return
            self._check_cancel()
            self._emit(RegistrationStage.WAITING_EU3_FILE)
            self._event_loop()
        except _Cancelled:
            self._finish(RegistrationStage.CANCELLED)
        except _PrepareFailed as exc:
            self._finish(RegistrationStage.FAILED, exc.error_code, exc.detail)
        except Exception as exc:  # noqa: BLE001
            self._finish(RegistrationStage.FAILED, "register_failed", f"{type(exc).__name__}: {exc}")
        finally:
            if not self.is_finished:
                self._finish(RegistrationStage.FAILED, "register_failed", "session ended unexpectedly")

    def _event_loop(self) -> None:
        while True:
            try:
                event = self._events.get(timeout=self.event_timeout)
            except queue.Empty:
                self._finish(RegistrationStage.FAILED, "register_failed", "timed out waiting for EOS Utility")
                return
            self._check_cancel()
            if event is None:
                continue
            stage, error_code = classify_registration_event(event)
            if stage is None:
                continue
            if stage in TERMINAL_STAGES:
                detail = "" if stage is RegistrationStage.DONE else f"event {event.get('type')}: " \
                    f"{event.get('reason') or event.get('error') or ''}"
                self._finish(stage, error_code, detail)
                return
            if _STAGE_ORDER.index(stage) > _STAGE_ORDER.index(self.stage):   # forward only
                self._emit(stage)


class _PrepareFailed(Exception):
    def __init__(self, error_code: str, detail: str):
        super().__init__(error_code)
        self.error_code = error_code
        self.detail = detail


__all__ = [
    "VERIFIED_EU3_VERSIONS", "KNOWN_SAFE_CARRIER_SIZES", "CODEC_ERROR_MAP",
    "CameraSnapshot", "ProbeOutcome", "CompatibilityReport", "CompatibilityChecker",
    "map_codec_error_code", "map_exception_to_error_code", "eu3_version_outcome",
    "classify_probe_exception", "observation_probe",
    "RegistrationBlocked", "RegistrationPlan", "plan_registration",
    "RegistrationStage", "RegistrationUpdate", "RegistrationSession", "TERMINAL_STAGES",
    "classify_registration_event", "classify_registration_exception",
]
