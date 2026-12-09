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
from typing import TYPE_CHECKING, Callable, Mapping, Optional

from app.core import strings_ko
from app.core.compat_cache import (
    CacheKey, CompatibilityCache, CompatibilityStatus, utc_now_iso,
)
from app.core.env_detect import CanonEnvironment, discover_canon_environment

if TYPE_CHECKING:  # numpy-backed; imported lazily at runtime
    from app.core.lut_math import Adjustments, LutDocument

log = logging.getLogger(__name__)

VERIFIED_EU3_VERSIONS: tuple[str, ...] = ("3.21.11.2",)
# Camera-native registration sizes observed read-only in EOS Utility 3 -> family label (logs only).
# - 83076: Canon 17-node grid path (EOS R7 / R8 physically verified).
# - 16744: Canon legacy direct path (matched the EOS 1300D compiler references; it is NOT the
#   EOS RP transport size, which is 16752 and stays unverified in this app).
# - 431616: Canon direct 33^3 path (372-byte header + two 33^3 planar tables; EOS R50 V).
KNOWN_SAFE_CARRIER_SIZES: dict[int, str] = {
    83076: "canon-17-node",
    16744: "canon-legacy-direct",
    431616: "canon-full33-direct",
}

# Sizes that are only COMPATIBLE when the observed compiler path confirms the expected route.
# In observe-only mode the agent never writes the 33^3 tables, so the direct full33 route is
# reported as "unvalidated-direct-full33"; the armed workflow reports "canon-full33-direct".
# Any other path (17-node, 10-node, no grid conversion) or no path at all is fail-closed.
PATH_CONFIRMED_CARRIER_SIZES: dict[int, frozenset[str]] = {
    431616: frozenset({"unvalidated-direct-full33", "canon-full33-direct"}),
}

ENV_STUDIO_DIR = "BPS_STUDIO_DIR"
_EOS_HOOK_MODULE = "camera_install.eos_hook"

_DEFAULT_ERROR_BY_STATUS = {
    CompatibilityStatus.INCOMPATIBLE: "compat_incompatible",
    CompatibilityStatus.UNKNOWN: "compat_unknown",
}

# Outcomes caused by the moment (user cancelled, nothing selected in time, EU3 not running or
# its registration window not opened). They block registration now but are not cached.
TRANSIENT_REASON_CODES = frozenset({
    "compat_cancelled", "compat_observe_timeout", "eos_utility_not_running",
    "eos_utility_not_ready", "camera_not_connected",
})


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
    """Map observation failures to fail-closed outcomes.

    ``attached`` + "not ready": EU3 is running but its picture style registration window was
    never opened (the Canon compiler is loaded lazily by that window), so the hooks never
    reported ready. Not attached: EU3 itself is not running.
    """
    text = str(exc)
    lowered = text.lower()
    if isinstance(exc, ImportError) or "frida is not installed" in lowered:
        return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", f"runtime missing: {text}")
    if "hook failed" in lowered or "signature" in lowered:
        return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable",
                            f"signature mismatch: {text}")
    if "not ready" in lowered:
        code = "eos_utility_not_ready" if attached else "eos_utility_not_running"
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


class ObservePhase(str, Enum):
    """Progress of the read-only observation (drives the UI guidance text)."""
    CONNECTING = "connecting"          # attaching to the running EOS Utility 3
    OPEN_WINDOW = "open_window"        # user: open EU3's picture style file registration window
    SELECT_FILE = "select_file"        # user: pick any .pf3 in that window (no OK needed)
    SELECT_FILE_AUTO = "select_file_auto"  # user: click the folder icon; the file is filled in


# Events carrying the camera-native registration size.
# - observe-only mode (what this app uses) emits ``observe_compile_seen`` when EU3 compiles the
#   PF3 the user selected in its registration window, and ``observe_registration_seen`` if the
#   user also presses OK (that write is then blocked before reaching the camera).
# - ``native_payload_observed`` / ``carrier_family_detected`` are emitted only by the armed
#   (write) workflow and are accepted for completeness.
_SIZE_EVENTS = {
    "observe_compile_seen": "size",
    "observe_registration_seen": "size",
    "native_payload_observed": "binarySize",
    "carrier_family_detected": "size",
}


class _ObservationCollector:
    def __init__(self, on_attached: Optional[Callable[[], None]] = None,
                 on_unsafe: Optional[Callable[[], None]] = None) -> None:
        self.lock = threading.Lock()
        self.attached = False
        self.writes_blocked = False
        self.observe_failed = False
        self.hook_failed = False
        self.carrier_sizes: list[int] = []
        # outputSize -> compiler paths reported by ``observe_compile_seen`` (logs / verdict only).
        self.compiler_paths_by_size: dict[int, set[str]] = {}
        self.carrier_seen = threading.Event()
        self.pid: Optional[int] = None
        self.on_attached = on_attached
        self.on_unsafe = on_unsafe

    def __call__(self, event: dict) -> None:
        kind = event.get("type")
        notify_attached = notify_unsafe = False
        with self.lock:
            if kind == "attached":
                notify_attached = not self.attached
                self.attached = True
                pid = event.get("pid")
                if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
                    self.pid = pid
            elif kind == "observe_only_enabled":
                self.writes_blocked = bool(event.get("blockWrites"))
            elif kind == "frida_error" and "setobserveonly" in str(event.get("error", "")):
                self.observe_failed = True
                notify_unsafe = True
            elif kind == "hook_error":
                self.hook_failed = True
            elif kind in _SIZE_EVENTS:
                size = event.get(_SIZE_EVENTS[kind])
                if isinstance(size, int) and not isinstance(size, bool) and size > 0:
                    if kind == "observe_compile_seen":
                        path = event.get("compilerPath")
                        if isinstance(path, str) and path:
                            self.compiler_paths_by_size.setdefault(size, set()).add(path)
                    self.carrier_sizes.append(size)
                    self.carrier_seen.set()
        # Callbacks run outside the lock (they may close the installer).
        if notify_unsafe and self.on_unsafe is not None:
            self.on_unsafe()
        if notify_attached and self.on_attached is not None:
            self.on_attached()


def _default_observe_installer(**kwargs):
    return _import_eos_hook().EosRpInstaller(**kwargs)


def _cancelled_outcome(detail: str = "cancelled by user") -> ProbeOutcome:
    return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_cancelled", detail)


PreloadFn = Callable[..., object]          # (pid, on_result=None) -> anything; must not block


def _default_preload_fn(pid: int, on_result=None):
    from app.core import eu3_preload
    return eu3_preload.preload_in_background(pid, on_result)


def _default_autofill_factory(**kwargs):
    from app.core import file_dialog_autofill
    return file_dialog_autofill.FileDialogAutofill(**kwargs)


def _valid_pid(pid: object) -> bool:
    return isinstance(pid, int) and not isinstance(pid, bool) and pid > 0


def _start_preload(preload_fn: Optional[PreloadFn], pid: object, on_result=None) -> None:
    """Fire-and-forget compiler preload. Any failure only means the old 'pick once' fallback."""
    if preload_fn is None or not _valid_pid(pid):
        return
    try:
        preload_fn(pid, on_result)
    except Exception:  # noqa: BLE001
        log.exception("EU3 compiler preload could not start")


def _stop_quietly(watcher) -> None:
    if watcher is None:
        return
    try:
        watcher.stop()
    except Exception:  # noqa: BLE001
        log.debug("autofill stop failed", exc_info=True)


class ObservationProbe:
    """Cancellable read-only probe: EU3 attached in observe-only mode, camera writes blocked.

    Real EU3 behaviour (studio/camera_install/dynamic_camera_agent.js):
    1. Attaching never changes EU3. ``ready`` arrives only after the Canon compiler is loaded,
       which EU3 does lazily when its picture style file registration window is used, so the
       user has to open that window (``ObservePhase.OPEN_WINDOW``).
    2. The camera-native size is reported when the user selects any .pf3 in that window
       (``ObservePhase.SELECT_FILE``). Pressing OK is not needed; if pressed, the camera write
       is blocked before Canon's original call.

    Two conveniences, both strictly optional (any failure falls back to the steps above):
    - Once attached *and* write blocking is confirmed, EU3's own compiler module is preloaded
      (``app.core.eu3_preload``) so the window is ready without a first "loading" pick.
    - With ``autofill_source`` returning a valid PF3 (the document open in the app), an ASCII
      temporary copy is typed into EU3's standard file dialog (``app.core.file_dialog_autofill``,
      ``ObservePhase.SELECT_FILE_AUTO``): the user only clicks the folder icon.

    Does not reject solely by version string; relies on semantic-signatures-v2 and vtable
    verification inside the hook so compatible minor builds can pass while incompatible
    builds fail closed with ``canon_software_unusable``.
    Every failure, timeout or cancellation is fail-closed (never COMPATIBLE).
    """

    def __init__(self, *, on_phase: Optional[Callable[[ObservePhase], None]] = None,
                 installer_factory: Optional[Callable[..., object]] = None,
                 process_running_fn: Optional[Callable[[], bool]] = None,
                 ready_timeout: float = 180.0, observe_window: float = 180.0,
                 poll_interval: float = 0.25, process_poll_interval: float = 1.0,
                 preload_fn: Optional[PreloadFn] = None,
                 autofill_source: Optional[Callable[[], Optional[bytes]]] = None,
                 autofill_factory: Optional[Callable[..., object]] = None) -> None:
        from app.core import camera_detect
        self.on_phase = on_phase
        real_runtime = installer_factory is None
        self.installer_factory = installer_factory or _default_observe_installer
        # The real preload / autofill only go with the real EU3 installer (fakes never reach a
        # real process); tests pass their own fakes explicitly.
        self.preload_fn = preload_fn if preload_fn is not None else (_default_preload_fn if real_runtime else None)
        self.autofill_source = autofill_source
        self.autofill_factory = autofill_factory if autofill_factory is not None else (
            _default_autofill_factory if real_runtime else None)
        self.process_running_fn = process_running_fn or camera_detect.is_process_running
        self.ready_timeout = float(ready_timeout)
        self.observe_window = float(observe_window)
        self.poll_interval = float(poll_interval)
        self.process_poll_interval = float(process_poll_interval)
        self._cancel = threading.Event()
        self._finished = threading.Event()
        self._eu3_exited = threading.Event()
        self._lock = threading.Lock()
        self._installer = None
        self._autofill = None
        self._autofill_dir: Optional[Path] = None
        self.autofill_path: Optional[Path] = None

    # -- public --------------------------------------------------------------
    def cancel(self) -> None:
        self._cancel.set()
        self._stop_autofill()
        self._close_current()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def __call__(self, snapshot: CameraSnapshot) -> ProbeOutcome:
        try:
            return self._run()
        finally:
            self._finished.set()
            self._stop_autofill()
            self._close_current()
            self._cleanup_autofill_copy()

    # -- internals -----------------------------------------------------------
    def _phase(self, phase: ObservePhase) -> None:
        if self.on_phase is None or self._cancel.is_set():
            return
        try:
            self.on_phase(phase)
        except Exception:  # noqa: BLE001 - UI callback errors must not break the probe
            log.exception("observe phase callback failed")

    def _close_current(self) -> None:
        with self._lock:
            installer, self._installer = self._installer, None
        if installer is not None:
            try:
                installer.close()           # also interrupts a pending connect()
            except Exception:  # noqa: BLE001
                log.debug("observe installer close failed", exc_info=True)

    def _eu3_running(self) -> bool:
        try:
            return bool(self.process_running_fn())
        except Exception:  # noqa: BLE001
            return False

    def _watchdog(self) -> None:
        """Detach as soon as EU3 exits, so a pending connect() does not wait out its timeout."""
        while not self._finished.wait(self.process_poll_interval):
            if not self._eu3_running():
                self._eu3_exited.set()
                self._close_current()
                return

    def _abort_unsafe(self) -> None:
        log.warning("observe-only mode could not be enabled; detaching")
        self._close_current()

    def _on_attached(self, collector: "_ObservationCollector") -> None:
        self._phase(ObservePhase.OPEN_WINDOW)
        with collector.lock:
            safe = collector.writes_blocked and not collector.observe_failed
            pid = collector.pid
        # Preload only once observe-only write blocking is confirmed.
        if safe and not self._cancel.is_set():
            _start_preload(self.preload_fn, pid)

    # -- optional file dialog autofill (observe-only, writes blocked) -------------
    def _prepare_autofill_copy(self) -> Optional[Path]:
        if self.autofill_source is None:
            return None
        from app.core import pf3_codec
        try:
            data = self.autofill_source()
            if not data:
                return None
            pf3_codec.validate_pf3_envelope_bytes(bytes(data), "observe")
            folder = Path(tempfile.mkdtemp(prefix="obs_", dir=pf3_codec.ascii_work_dir()))
            self._autofill_dir = folder
            target = folder / "observe_check.pf3"
            target.write_bytes(bytes(data))
            pf3_codec.validate_pf3_envelope(target)
        except Exception as exc:  # noqa: BLE001 - autofill is optional
            log.info("observe autofill copy unavailable: %s", type(exc).__name__)
            return None
        return target if str(target).isascii() else None

    def _start_autofill(self, collector: "_ObservationCollector") -> bool:
        if self.autofill_factory is None or self.autofill_source is None:
            return False
        with collector.lock:
            safe = collector.writes_blocked and not collector.observe_failed
            pid = collector.pid
        if not safe or not _valid_pid(pid) or self._cancel.is_set():
            return False
        path = self._prepare_autofill_copy()
        if path is None:
            return False
        try:
            watcher = self.autofill_factory(pid=pid, path=path, on_result=self._on_autofill_result)
            with self._lock:
                self._autofill = watcher
        except Exception:  # noqa: BLE001
            log.exception("observe autofill could not be created")
            self._stop_autofill()
            return False
        self.autofill_path = path
        # Announce first, so a quick failure result (-> SELECT_FILE) always arrives after it.
        self._phase(ObservePhase.SELECT_FILE_AUTO)
        try:
            watcher.start(armed=True)
        except Exception:  # noqa: BLE001
            log.exception("observe autofill could not start")
            self._stop_autofill()
            self._phase(ObservePhase.SELECT_FILE)
        return True

    def _on_autofill_result(self, result) -> None:
        if getattr(result, "ok", False) or self._finished.is_set():
            return
        self._phase(ObservePhase.SELECT_FILE)     # fall back to "pick any .pf3 once"

    def _stop_autofill(self) -> None:
        with self._lock:
            watcher, self._autofill = self._autofill, None
        _stop_quietly(watcher)

    def _cleanup_autofill_copy(self) -> None:
        folder, self._autofill_dir = self._autofill_dir, None
        if folder is not None:
            shutil.rmtree(folder, ignore_errors=True)

    def _run(self) -> ProbeOutcome:
        if self._cancel.is_set():
            return _cancelled_outcome()
        if not self._eu3_running():
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "eos_utility_not_running",
                                "EOS Utility 3 process not found")
        self._phase(ObservePhase.CONNECTING)
        collector = _ObservationCollector(on_unsafe=self._abort_unsafe)
        collector.on_attached = lambda: self._on_attached(collector)
        try:
            installer = self.installer_factory(event_callback=collector, observe_only=True,
                                               block_writes_in_observe_only=True)
        except Exception as exc:  # noqa: BLE001
            return classify_probe_exception(exc)
        with self._lock:
            self._installer = installer
        if self._cancel.is_set():
            return _cancelled_outcome()
        threading.Thread(target=self._watchdog, name="cbps-observe-watchdog", daemon=True).start()

        try:
            installer.connect(timeout=self.ready_timeout, launch_if_missing=False)
        except Exception as exc:  # noqa: BLE001 - every failure is fail-closed
            return self._connect_failure(exc, collector)
        with collector.lock:
            safe = collector.writes_blocked and not collector.observe_failed
        if not safe:
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown",
                                "observe-only write blocking was not confirmed; aborted")

        if not self._start_autofill(collector):
            self._phase(ObservePhase.SELECT_FILE)
        deadline = time.monotonic() + self.observe_window
        while not collector.carrier_seen.wait(self.poll_interval):
            if self._cancel.is_set():
                return _cancelled_outcome()
            if self._eu3_exited.is_set():
                return ProbeOutcome(CompatibilityStatus.UNKNOWN, "eos_utility_not_running",
                                    "EOS Utility 3 exited during observation")
            with collector.lock:
                hook_failed = collector.hook_failed
            if hook_failed:
                return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable",
                                    "hook error during observation")
            if time.monotonic() >= deadline:
                return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_observe_timeout",
                                    "no PF3 selection observed in EOS Utility 3")
        if self._cancel.is_set():
            return _cancelled_outcome()
        with collector.lock:
            sizes = list(collector.carrier_sizes)
            paths = {size: set(found) for size, found in collector.compiler_paths_by_size.items()}
        return evaluate_carrier_sizes(sizes, paths)

    def _connect_failure(self, exc: BaseException, collector: _ObservationCollector) -> ProbeOutcome:
        if self._cancel.is_set():
            return _cancelled_outcome()
        with collector.lock:
            attached, observe_failed = collector.attached, collector.observe_failed
        if observe_failed:
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown",
                                "observe-only write blocking was not confirmed; aborted")
        if self._eu3_exited.is_set():
            return ProbeOutcome(CompatibilityStatus.UNKNOWN, "eos_utility_not_running",
                                "EOS Utility 3 exited while waiting")
        return classify_probe_exception(exc, attached=attached)


def evaluate_carrier_sizes(sizes: list[int],
                           compiler_paths_by_size: Optional[Mapping[int, set[str]]] = None,
                           ) -> ProbeOutcome:
    """Observed camera-native sizes -> outcome. Only verified sizes are COMPATIBLE.

    Sizes listed in ``PATH_CONFIRMED_CARRIER_SIZES`` additionally need at least one observed
    compiler path (``observe_compile_seen.compilerPath`` for that size) from the expected set;
    a missing or contradicting path is fail-closed (INCOMPATIBLE).
    """
    if not sizes:
        return ProbeOutcome(CompatibilityStatus.UNKNOWN, "compat_unknown", "no carrier observed")
    unknown = sorted({s for s in sizes if s not in KNOWN_SAFE_CARRIER_SIZES})
    if unknown:
        return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible",
                            f"unknown carrier sizes: {unknown}")
    paths_by_size = compiler_paths_by_size or {}
    for size in sorted(set(sizes)):
        expected = PATH_CONFIRMED_CARRIER_SIZES.get(size)
        if expected is None:
            continue
        observed = {p for p in (paths_by_size.get(size) or ()) if isinstance(p, str)}
        if not observed & expected:
            return ProbeOutcome(CompatibilityStatus.INCOMPATIBLE, "compat_incompatible",
                                f"compiler path not confirmed for carrier size {size}: "
                                f"{sorted(observed)}")
    families = sorted({KNOWN_SAFE_CARRIER_SIZES[s] for s in sizes})
    return ProbeOutcome(CompatibilityStatus.COMPATIBLE, None, f"carrier families: {families}")


def observation_probe(snapshot: CameraSnapshot, *, timeout: float = 180.0,
                      observe_window: float = 180.0) -> ProbeOutcome:
    """Non-cancellable convenience wrapper around :class:`ObservationProbe`."""
    return ObservationProbe(ready_timeout=timeout, observe_window=observe_window)(snapshot)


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

    def _env_and_snapshot(self, camera_model: str, camera_firmware: str):
        try:
            env = self.env_fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("environment detection failed: %s", exc)
            env = None
        eu3_version = (env.eos_utility_version or "") if env is not None else ""
        snapshot = CameraSnapshot(str(camera_model or "").strip(), str(camera_firmware or "").strip(),
                                  eu3_version.strip())
        return env, snapshot

    def blocked_report(self, camera_model: str, camera_firmware: str, error_code: str, *,
                       eu3_precedence: bool = True) -> CompatibilityReport:
        """Fail-closed UNKNOWN report without probing.

        A missing EOS Utility 3 takes precedence unless ``eu3_precedence`` is False (used when the
        environment could not be determined at all, so "not installed" would be a guess).
        """
        env, snapshot = self._env_and_snapshot(camera_model, camera_firmware)
        if eu3_precedence and (env is None or not env.eos_utility_installed):
            return self._report(CompatibilityStatus.INCOMPATIBLE, snapshot, "eos_utility_missing")
        return self._report(CompatibilityStatus.UNKNOWN, snapshot, error_code)

    def check(self, camera_model: str, camera_firmware: str, *,
              force_recheck: bool = False) -> CompatibilityReport:
        env, snapshot = self._env_and_snapshot(camera_model, camera_firmware)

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

        # 4) Record (incompatible/unknown are stored but never used as a pass). Transient
        #    outcomes (cancelled, timed out, EU3 not running/ready) say nothing about the
        #    environment and are not recorded, so they never overwrite an earlier result.
        checked_at = self.now_fn()
        if key.is_complete and outcome.reason_code not in TRANSIENT_REASON_CODES:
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
    """Internal stages (order kept stable). The dialog shows them as 3 user steps."""
    IDLE = "idle"
    PREPARING = "preparing"
    WAITING_EU3_READY = "waiting_eu3_ready"      # user: open EU3's picture style registration window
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
    registered_slot: Optional[int] = None   # User Def. slot EU3 actually wrote (DONE only)
    autofill: Optional[str] = None          # AUTOFILL_* status of the file dialog helper

    @property
    def slot_mismatch(self) -> bool:
        """DONE, but EU3 reported a different User Def. slot than the one requested."""
        return (self.stage is RegistrationStage.DONE and self.registered_slot in (1, 2, 3)
                and self.registered_slot != self.slot)


# File dialog helper status carried by RegistrationUpdate.autofill (None = waiting / not used).
AUTOFILL_FILLED = "filled"                  # the file was typed in and EU3's dialog accepted it
AUTOFILL_MANUAL = "manual"                  # automatic input unavailable / failed: pick by hand
AUTOFILL_PRELOAD_FAILED = "preload_failed"  # window not ready by itself: one manual pick needed


# Stages during which the file dialog helper status is meaningful to the user.
_AUTOFILL_STAGES = frozenset({RegistrationStage.PREPARING, RegistrationStage.WAITING_EU3_READY,
                              RegistrationStage.WAITING_EU3_FILE})


class _Cancelled(Exception):
    pass


def _default_hook_factory(event_callback):
    """Real EOS Utility 3 coordinator in registration (non-observe) mode."""
    return _import_eos_hook().EosRpInstaller(event_callback=event_callback, observe_only=False)


def registration_guide_step(stage: RegistrationStage) -> int:
    """Internal stage -> index of the 3-step user checklist (3 = all done).

    0: open EU3's registration window, pick the User Def. tab and click its folder icon
       (the prepared file is filled in automatically),
    1: the app verified the prepared file; press OK in EU3,
    2: done.
    """
    if stage in (RegistrationStage.COMPILED_WAIT_OK, RegistrationStage.REGISTERING):
        return 1
    if stage is RegistrationStage.DONE:
        return 3
    return 0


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


# Events meaning EOS Utility 3 (or our attachment to it) is gone.
_EXIT_EVENT_KINDS = frozenset({"process_terminated", "detached", "eos_exited"})

# Bounded waits per stage (seconds; None = no stage limit).
# - WAITING_EU3_FILE (user picks the file) and COMPILED_WAIT_OK (user presses OK) have NO default
#   limit on purpose: timing out closes the installer, which removes the safety hook while EU3's
#   registration window may still be open with our file chosen; a late OK would then write with
#   no guard. EU3 exit / detach / attach failure are covered by the watchdog and hook events, and
#   the user can always cancel. Callers/tests may still opt in via ``stage_timeouts``
#   (-> ``register_wait_timeout``).
# - REGISTERING starts after the compiler/transport byte match, i.e. EU3 is already sending a
#   < 0.5 MB payload over USB, which takes seconds; a much longer silence means something went
#   wrong, and the outcome on the camera is then unknown (``register_outcome_unknown``).
# WAITING_EU3_READY is bounded by ``ready_timeout`` (connect()).
DEFAULT_STAGE_TIMEOUTS: Mapping[RegistrationStage, Optional[float]] = {
    RegistrationStage.WAITING_EU3_FILE: None,
    RegistrationStage.COMPILED_WAIT_OK: None,
    RegistrationStage.REGISTERING: 90.0,
}
# EU3 visibly running but the hook never reported ``attached`` (e.g. EU3 runs elevated or an
# antivirus blocks injection): fail early instead of waiting out ``ready_timeout``.
DEFAULT_ATTACH_TIMEOUT = 15.0
DEFAULT_PROCESS_POLL_INTERVAL = 1.0
_PROCESS_MISSES_TO_FAIL = 2          # consecutive "not running" reads (one bad snapshot is not exit)
_ABORT_EVENT = "__registration_abort__"   # internal queue sentinel, never emitted by the hook
# Failure codes that, once EU3 is writing (REGISTERING), leave the camera state unknown.
_UNKNOWN_IF_REGISTERING = frozenset({"eos_utility_not_running", "register_hook_error"})


def _is_frida_log_message(event: dict) -> bool:
    text = str(event.get("error", ""))
    return "'type': 'log'" in text or '"type": "log"' in text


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
    if kind in _EXIT_EVENT_KINDS:
        return RegistrationStage.FAILED, "eos_utility_not_running"
    if kind == "frida_error":
        # Any non-"send" Frida message (agent script exception) or a failed RPC toggle: the
        # safety hook can no longer be trusted, so stop (fail-closed). Plain console logs are not
        # errors; the agent does not log today, but tolerate them if it ever does.
        if _is_frida_log_message(event):
            return None, None
        return RegistrationStage.FAILED, "register_hook_error"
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
                 work_dir: Optional[Path] = None, event_timeout: Optional[float] = None,
                 ready_timeout: float = 300.0, process_running_fn: Optional[Callable[[], bool]] = None,
                 preload_fn: Optional[PreloadFn] = None,
                 autofill_factory: Optional[Callable[..., object]] = None,
                 stage_timeouts: Optional[Mapping[RegistrationStage, Optional[float]]] = None,
                 attach_timeout: Optional[float] = DEFAULT_ATTACH_TIMEOUT,
                 process_poll_interval: float = DEFAULT_PROCESS_POLL_INTERVAL):
        real_runtime = hook_factory is None
        # Process watchdog: the real EU3 check accompanies the real hook only; tests inject theirs.
        if process_running_fn is not None:
            self._liveness_fn: Optional[Callable[[], bool]] = process_running_fn
        elif real_runtime:
            from app.core.camera_detect import is_process_running
            self._liveness_fn = is_process_running
        else:
            self._liveness_fn = None
        timeouts: dict[RegistrationStage, Optional[float]] = dict(DEFAULT_STAGE_TIMEOUTS)
        timeouts.update(stage_timeouts or {})
        self.stage_timeouts = timeouts
        self.attach_timeout = attach_timeout
        self.process_poll_interval = float(process_poll_interval)
        self._stage_since = time.monotonic()
        self._abort: Optional[tuple[str, str]] = None      # (error code, detail): first one wins
        self._in_event_loop = False
        self._connect_started: Optional[float] = None
        self._attached_seen = False
        self._finished = threading.Event()
        # Real preload / autofill only accompany the real EU3 hook (fakes never reach EU3).
        self.preload_fn = preload_fn if preload_fn is not None else (_default_preload_fn if real_runtime else None)
        self.autofill_factory = autofill_factory if autofill_factory is not None else (
            _default_autofill_factory if real_runtime else None)
        self.autofill_status: Optional[str] = None
        self.eu3_pid: Optional[int] = None
        self._preload_started = False
        self._autofill = None
        self.doc = doc
        self.adjustments = adjustments
        self.style_name = style_name
        self.slot = slot
        self.on_update = on_update
        self.codec = codec
        self.hook_factory = hook_factory or _default_hook_factory
        self.event_timeout = event_timeout
        self.ready_timeout = float(ready_timeout)
        self.process_running_fn = process_running_fn
        self.registered_slot: Optional[int] = None
        self._own_work_dir = work_dir is None
        self.work_dir: Optional[Path] = Path(work_dir) if work_dir is not None else None
        self.prepared_path: Optional[Path] = None
        self.stage = RegistrationStage.IDLE
        self._events: "queue.Queue[Optional[dict]]" = queue.Queue()
        self._cancel = threading.Event()
        self._lock = threading.RLock()
        self._emit_lock = threading.RLock()        # serializes every on_update delivery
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
        self._stop_autofill()
        self._events.put(None)                       # wake the event loop
        with self._lock:
            installer, self._installer = self._installer, None    # close exactly once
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
        with self._emit_lock:
            with self._lock:
                if self.stage in TERMINAL_STAGES:
                    return
                if stage is not self.stage:
                    self._stage_since = time.monotonic()
                self.stage = stage
            if detail:
                log.info("registration %s (%s): %s", stage.value, error_code, detail)
            self._deliver(RegistrationUpdate(stage, self.slot, self.prepared_path,
                                             _valid_error_key(error_code) if error_code else None, detail,
                                             registered_slot=self.registered_slot,
                                             autofill=self.autofill_status if stage in _AUTOFILL_STAGES else None))

    def _deliver(self, update: RegistrationUpdate) -> None:
        try:
            self.on_update(update)
        except Exception:  # noqa: BLE001 - UI callback errors must not break cleanup
            log.exception("registration update callback failed")

    def _notify_autofill(self, status: str, stages: frozenset) -> None:
        """Same-stage update carrying a file dialog helper status (never after a terminal one)."""
        with self._emit_lock:
            with self._lock:
                if self.stage in TERMINAL_STAGES or self.stage not in stages:
                    return
                self.autofill_status = status
                stage = self.stage
            self._deliver(RegistrationUpdate(stage, self.slot, self.prepared_path,
                                             registered_slot=self.registered_slot, autofill=status))

    def _finish(self, stage: RegistrationStage, error_code: Optional[str] = None, detail: str = "") -> None:
        self._stop_autofill()
        self._emit(stage, error_code, detail)
        self._finished.set()                         # stops the watchdog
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
        event = dict(event or {})
        kind = event.get("type")
        if kind == "attached":
            with self._lock:
                self._attached_seen = True
            self._on_attached(event.get("pid"))
        self._events.put(event)
        # Before the event loop runs, connect()/prepare_and_arm() may block for minutes: a fatal
        # hook event must interrupt them (the event loop handles the queued event itself).
        if kind in _EXIT_EVENT_KINDS or kind == "frida_error":
            stage, code = classify_registration_event(event)
            if stage is RegistrationStage.FAILED and code:
                if kind == "frida_error":
                    log.warning("registration hook reported a Frida error: %s", event.get("error"))
                self._abort_session(code, f"event {kind}: {event.get('reason') or event.get('error') or ''}",
                                    close_async=True)
            elif kind == "frida_error":
                log.info("registration hook message: %s", event.get("error"))

    # -- watchdog / abort ---------------------------------------------------------
    def _take_installer(self):
        with self._lock:
            installer, self._installer = self._installer, None
        return installer

    def _abort_session(self, error_code: str, detail: str, *, close_async: bool = False) -> None:
        """Record a fatal condition once; interrupt a blocking connect/arm; wake the event loop."""
        with self._lock:
            if self._abort is not None or self.stage in TERMINAL_STAGES:
                return
            self._abort = (error_code, detail)
            in_loop = self._in_event_loop
        log.warning("registration aborting (%s): %s", error_code, detail)
        self._events.put({"type": _ABORT_EVENT})
        if in_loop:
            return                                    # _finish closes the installer
        installer = self._take_installer()
        if installer is None:
            return
        if close_async:
            # Hook callbacks run on Frida's threads: never detach from inside them.
            threading.Thread(target=self._close_installer, args=(installer,),
                             name="cbps-registration-abort", daemon=True).start()
        else:
            self._close_installer(installer)

    def _process_running(self) -> Optional[bool]:
        fn = self._liveness_fn
        if fn is None:
            return None
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001 - unknown is not "exited"
            log.debug("EU3 process check failed", exc_info=True)
            return None

    def _watchdog(self) -> None:
        """EU3 exit -> FAILED promptly; EU3 running but never attached -> early specific failure."""
        misses = 0
        while not self._finished.wait(self.process_poll_interval):
            running = self._process_running()
            if running is False:
                misses += 1
                if misses >= _PROCESS_MISSES_TO_FAIL:
                    self._abort_session("eos_utility_not_running", "EOS Utility 3 process exited (watchdog)")
                    return
                continue
            misses = 0
            with self._lock:
                started, attached = self._connect_started, self._attached_seen
            if (running and started is not None and not attached and self.attach_timeout is not None
                    and time.monotonic() - started >= self.attach_timeout):
                self._abort_session("eos_utility_attach_failed",
                                    f"EOS Utility 3 running but not attached after {self.attach_timeout}s")
                return

    def _start_watchdog(self) -> None:
        if self._liveness_fn is None:
            return
        threading.Thread(target=self._watchdog, name="cbps-registration-watchdog", daemon=True).start()

    # -- compiler preload + file dialog autofill --------------------------------
    def _on_attached(self, pid: object) -> None:
        if not _valid_pid(pid):
            return
        with self._lock:
            self.eu3_pid = pid
            if self._preload_started or self._cancel.is_set():
                return
            self._preload_started = True
        _start_preload(self.preload_fn, pid, self._on_preload_result)

    def _on_preload_result(self, result) -> None:
        if not getattr(result, "ok", False):
            self._notify_autofill(AUTOFILL_PRELOAD_FAILED,
                                  frozenset({RegistrationStage.PREPARING, RegistrationStage.WAITING_EU3_READY}))

    def _start_autofill(self, installer) -> None:
        """Only after prepare_and_arm (WAITING_EU3_FILE): fill EU3's file dialog with our file."""
        if self.autofill_factory is None:
            return
        pid = self.eu3_pid if _valid_pid(self.eu3_pid) else getattr(installer, "pid", None)
        path = self.prepared_path
        if not _valid_pid(pid) or path is None or not str(path).isascii():
            self._notify_autofill(AUTOFILL_MANUAL, frozenset({RegistrationStage.WAITING_EU3_FILE}))
            return
        try:
            watcher = self.autofill_factory(pid=pid, path=path, on_result=self._on_autofill_result)
            with self._lock:
                if self._cancel.is_set() or self.stage is not RegistrationStage.WAITING_EU3_FILE:
                    return
                self._autofill = watcher
            watcher.start(armed=True)
        except Exception:  # noqa: BLE001
            log.exception("file dialog autofill could not start")
            self._stop_autofill()
            self._notify_autofill(AUTOFILL_MANUAL, frozenset({RegistrationStage.WAITING_EU3_FILE}))

    def _on_autofill_result(self, result) -> None:
        status = AUTOFILL_FILLED if getattr(result, "ok", False) else AUTOFILL_MANUAL
        self._notify_autofill(status, frozenset({RegistrationStage.WAITING_EU3_FILE}))

    def _stop_autofill(self) -> None:
        with self._lock:
            watcher, self._autofill = self._autofill, None
        _stop_quietly(watcher)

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
            self._start_watchdog()
            # EU3 loads the Canon compiler only when its registration window is used, so wait
            # here (cancellable, generous timeout) instead of the hook's short internal wait.
            connect = getattr(installer, "connect", None)
            if callable(connect):
                self._emit(RegistrationStage.WAITING_EU3_READY)
                with self._lock:
                    self._connect_started = time.monotonic()
                try:
                    connect(timeout=self.ready_timeout, launch_if_missing=False)
                except Exception as exc:  # noqa: BLE001
                    self._check_cancel()
                    if self._finish_if_aborted(exc, "connect"):
                        return
                    self._finish(RegistrationStage.FAILED, self._classify_connect_failure(exc),
                                 f"connect failed: {type(exc).__name__}: {exc}")
                    return
                finally:
                    with self._lock:
                        self._connect_started = None
                self._check_cancel()
            try:
                installer.prepare_and_arm(self.prepared_path, self.slot, self.style_name,
                                          self.work_dir, launch_eos=False)
            except Exception as exc:  # noqa: BLE001
                self._check_cancel()
                if self._finish_if_aborted(exc, "arm"):
                    return
                self._finish(RegistrationStage.FAILED, classify_registration_exception(exc),
                             f"arm failed: {type(exc).__name__}: {exc}")
                return
            self._check_cancel()
            with self._lock:
                self.autofill_status = None          # a preload hint no longer applies
            if self._abort is None:
                self._emit(RegistrationStage.WAITING_EU3_FILE)
                self._start_autofill(installer)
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

    def _classify_connect_failure(self, exc: BaseException) -> str:
        code = classify_registration_exception(exc)
        if code == "eos_utility_not_running":
            running = self.process_running_fn
            if running is None:
                from app.core.camera_detect import is_process_running as running
            try:
                if running():
                    return "eos_utility_not_ready"
            except Exception:  # noqa: BLE001
                pass
        return code

    def _finish_if_aborted(self, exc: BaseException, what: str) -> bool:
        with self._lock:
            abort = self._abort
        if abort is None:
            return False
        code, detail = abort
        self._finish(RegistrationStage.FAILED, code, f"{detail} ({what}: {type(exc).__name__}: {exc})")
        return True

    def _next_wait(self) -> tuple[Optional[float], bool]:
        """(seconds to wait for the next event or None = forever, True if the stage limit binds)."""
        with self._lock:
            stage, since = self.stage, self._stage_since
        limit = self.stage_timeouts.get(stage)
        stage_left = None if limit is None else max(0.0, since + float(limit) - time.monotonic())
        idle = self.event_timeout
        if stage_left is None:
            return idle, False
        if idle is None or stage_left <= idle:
            return stage_left, True
        return idle, False

    def _on_wait_timeout(self, stage_limit: bool) -> None:
        stage = self.stage
        if stage is RegistrationStage.REGISTERING:
            # EU3 passed our checks and started writing; we cannot know whether it finished.
            self._finish(RegistrationStage.FAILED, "register_outcome_unknown",
                         "timed out while EOS Utility was writing to the camera")
        elif stage_limit:
            self._finish(RegistrationStage.FAILED, "register_wait_timeout",
                         f"stage {stage.value} exceeded {self.stage_timeouts.get(stage)}s")
        else:
            self._finish(RegistrationStage.FAILED, "register_failed", "timed out waiting for EOS Utility")

    def _failure_code_for_stage(self, error_code: Optional[str]) -> Optional[str]:
        if self.stage is RegistrationStage.REGISTERING and error_code in _UNKNOWN_IF_REGISTERING:
            return "register_outcome_unknown"
        return error_code

    def _event_loop(self) -> None:
        with self._lock:
            self._in_event_loop = True
        while True:
            timeout, stage_limit = self._next_wait()
            try:
                event = self._events.get(timeout=timeout)
            except queue.Empty:
                self._on_wait_timeout(stage_limit)
                return
            self._check_cancel()
            if event is None:
                continue
            if event.get("type") == _ABORT_EVENT:
                with self._lock:
                    abort = self._abort
                if abort is not None:
                    code, detail = abort
                    self._finish(RegistrationStage.FAILED, self._failure_code_for_stage(code), detail)
                    return
                continue
            stage, error_code = classify_registration_event(event)
            if stage is None:
                continue
            if stage is RegistrationStage.FAILED and (event.get("type") in _EXIT_EVENT_KINDS
                                                      or event.get("type") == "frida_error"):
                error_code = self._failure_code_for_stage(error_code)
            self._stop_autofill()                    # EU3 has the file: the dialog step is over
            if stage is RegistrationStage.DONE:
                slot = event.get("slot")
                if isinstance(slot, int) and not isinstance(slot, bool) and slot in (1, 2, 3):
                    self.registered_slot = slot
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
    "VERIFIED_EU3_VERSIONS", "KNOWN_SAFE_CARRIER_SIZES", "PATH_CONFIRMED_CARRIER_SIZES",
    "CODEC_ERROR_MAP",
    "CameraSnapshot", "ProbeOutcome", "CompatibilityReport", "CompatibilityChecker",
    "map_codec_error_code", "map_exception_to_error_code", "eu3_version_outcome",
    "classify_probe_exception", "observation_probe", "ObservationProbe", "ObservePhase",
    "evaluate_carrier_sizes", "TRANSIENT_REASON_CODES",
    "RegistrationBlocked", "RegistrationPlan", "plan_registration",
    "RegistrationStage", "RegistrationUpdate", "RegistrationSession", "TERMINAL_STAGES",
    "classify_registration_event", "classify_registration_exception", "registration_guide_step",
    "AUTOFILL_FILLED", "AUTOFILL_MANUAL", "AUTOFILL_PRELOAD_FAILED",
]
