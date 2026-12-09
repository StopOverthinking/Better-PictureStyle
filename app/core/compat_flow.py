"""Background camera detection + compatibility check (A1 flow, docs/product-direction.md §3.1-3.2).

One :class:`CompatibilityRun` = one pass of
  1) Canon software discovery (EOS Utility 3 install / version),
  2) connected camera identity (model + firmware, read-only, ``camera_detect``),
  3) ``CompatibilityChecker.check`` -> local cache hit, or the read-only observation probe.

It runs on its own daemon thread so the UI never freezes, reports progress through
``on_progress(CheckPhase)`` and delivers exactly one :class:`CompatibilityRunResult` through
``on_finished``. ``cancel()`` stops a pending observation (detaches from EU3) and the result
is then a fail-closed UNKNOWN report (``compat_cancelled``).

Fail-closed: only a COMPATIBLE report has ``can_register`` True; every error, timeout,
cancellation or unexpected exception ends as a non-registrable report.

The start screen ("준비") polls with :func:`probe_camera_connection` / :class:`ConnectionProbeRun`
instead: Canon software discovery + the read-only camera identity query + a process-list check.
It never attaches to EOS Utility 3, so polling every few seconds while waiting is harmless; the
observation probe only starts once a camera *and* a running EOS Utility 3 are present and the
user is moved on to the compatibility step.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional

from app.core.camera_detect import CameraDetection, CameraIdentity, detect_cameras, is_process_running
from app.core.compat_cache import CompatibilityCache, CompatibilityStatus
from app.core.env_detect import CanonEnvironment, discover_canon_environment
from app.core.registrar import (
    CameraSnapshot, CompatibilityChecker, CompatibilityReport, ObservationProbe, ObservePhase,
)

log = logging.getLogger(__name__)


class CheckPhase(str, Enum):
    DETECTING = "detecting"
    CHECKING = "checking"
    OBSERVE_CONNECTING = "observe_connecting"
    OBSERVE_OPEN_WINDOW = "observe_open_window"
    OBSERVE_SELECT_FILE = "observe_select_file"
    OBSERVE_SELECT_FILE_AUTO = "observe_select_file_auto"   # folder icon only; file filled in


_OBSERVE_TO_CHECK = {
    ObservePhase.CONNECTING: CheckPhase.OBSERVE_CONNECTING,
    ObservePhase.OPEN_WINDOW: CheckPhase.OBSERVE_OPEN_WINDOW,
    ObservePhase.SELECT_FILE: CheckPhase.OBSERVE_SELECT_FILE,
    ObservePhase.SELECT_FILE_AUTO: CheckPhase.OBSERVE_SELECT_FILE_AUTO,
}


@dataclass(frozen=True)
class CompatibilityRunResult:
    report: CompatibilityReport
    env: Optional[CanonEnvironment]
    camera: Optional[CameraIdentity]
    cancelled: bool = False
    from_record: bool = False        # INCOMPATIBLE taken from an earlier check (no new probe)


ProbeFactory = Callable[[Callable[[ObservePhase], None]], object]


AutofillSource = Callable[[], Optional[bytes]]


def default_probe_factory(on_phase: Callable[[ObservePhase], None],
                          autofill_source: Optional[AutofillSource] = None) -> ObservationProbe:
    """Real read-only probe. ``autofill_source`` returns the PF3 open in the app (or None)."""
    return ObservationProbe(on_phase=on_phase, autofill_source=autofill_source)


class CompatibilityRun:
    def __init__(self, *, cache: CompatibilityCache, force_recheck: bool = False,
                 on_progress: Optional[Callable[[CheckPhase], None]] = None,
                 on_finished: Optional[Callable[[CompatibilityRunResult], None]] = None,
                 env_fn: Callable[[], CanonEnvironment] = discover_canon_environment,
                 camera_detector: Callable[[], CameraDetection] = detect_cameras,
                 probe_factory: Optional[ProbeFactory] = None,
                 autofill_source: Optional[AutofillSource] = None,
                 reuse_incompatible_record: bool = False) -> None:
        if probe_factory is None:
            probe_factory = lambda on_phase: default_probe_factory(on_phase, autofill_source)  # noqa: E731
        self.cache = cache
        self.force_recheck = bool(force_recheck)
        self.on_progress = on_progress
        self.on_finished = on_finished
        self.env_fn = env_fn
        self.camera_detector = camera_detector
        self.probe_factory = probe_factory
        # True: an earlier INCOMPATIBLE result for the same camera/firmware/EU3 is shown again
        # without attaching to EOS Utility 3 (never a pass); ``force_recheck`` always probes.
        self.reuse_incompatible_record = bool(reuse_incompatible_record)
        self.result: Optional[CompatibilityRunResult] = None
        self._cancel = threading.Event()
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._probe = None
        self._thread: Optional[threading.Thread] = None
        self._delivered = False
        self._env_seen: Optional[CanonEnvironment] = None      # for the fail-closed error path
        self._camera_seen: Optional[CameraIdentity] = None

    # -- public ----------------------------------------------------------------
    def start(self) -> threading.Thread:
        with self._lock:
            if self._thread is not None:
                raise RuntimeError("run already started")
            self._thread = threading.Thread(target=self.run_blocking, name="cbps-compat-check", daemon=True)
        self._thread.start()
        return self._thread

    def cancel(self) -> None:
        self._cancel.set()
        with self._lock:
            probe = self._probe
        if probe is not None:
            try:
                probe.cancel()
            except Exception:  # noqa: BLE001
                log.debug("probe cancel failed", exc_info=True)

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done.wait(timeout)

    @property
    def is_running(self) -> bool:
        return self._thread is not None and not self._done.is_set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run_blocking(self) -> CompatibilityRunResult:
        try:
            result = self._run()
        except Exception as exc:  # noqa: BLE001 - fail-closed
            log.exception("compatibility run failed: %s", type(exc).__name__)
            env, camera = self._env_seen, self._camera_seen
            checker = CompatibilityChecker(cache=self.cache, probe_fn=self._never_probe,
                                           env_fn=lambda: env)
            report = checker.blocked_report(camera.model if camera else "", camera.firmware if camera else "",
                                            "compat_unknown", eu3_precedence=env is not None)
            result = CompatibilityRunResult(report, env, camera)
        self._deliver(result)
        return result

    # -- internals ---------------------------------------------------------------
    @staticmethod
    def _never_probe(snapshot):  # pragma: no cover - never called by blocked_report
        raise RuntimeError("probe not allowed here")

    def _progress(self, phase: CheckPhase) -> None:
        if self.on_progress is None or self._cancel.is_set():
            return
        try:
            self.on_progress(phase)
        except Exception:  # noqa: BLE001
            log.exception("progress callback failed")

    def _deliver(self, result: CompatibilityRunResult) -> None:
        with self._lock:
            if self._delivered:
                return
            self._delivered = True
            self.result = result
        log.info("compatibility result: status=%s code=%s cache=%s cancelled=%s",
                 result.report.status.value, result.report.error_code, result.report.from_cache,
                 result.cancelled)
        try:
            if self.on_finished is not None:
                self.on_finished(result)
        except Exception:  # noqa: BLE001
            log.exception("finished callback failed")
        finally:
            self._done.set()

    def _run(self) -> CompatibilityRunResult:
        self._progress(CheckPhase.DETECTING)
        try:
            env = self.env_fn()
        except Exception as exc:  # noqa: BLE001
            log.warning("environment detection failed: %s", type(exc).__name__)
            env = None
        self._env_seen = env
        env_fn = lambda: env  # noqa: E731 - same snapshot for the whole run

        def blocked(model: str, firmware: str, code: str) -> CompatibilityRunResult:
            checker = CompatibilityChecker(cache=self.cache, probe_fn=self._never_probe, env_fn=env_fn)
            return CompatibilityRunResult(checker.blocked_report(model, firmware, code), env, camera,
                                          cancelled=code == "compat_cancelled")

        camera: Optional[CameraIdentity] = None
        if self._cancel.is_set():
            return blocked("", "", "compat_cancelled")
        detection = self._detect()
        if self._cancel.is_set():
            return blocked("", "", "compat_cancelled")
        if detection.count > 1:
            return blocked("", "", "camera_multiple")
        if detection.failed:
            # The read-only identity query itself failed or timed out: never guess (fail-closed).
            log.info("camera detection failed: %s", detection.detail_internal)
            return blocked("", "", "camera_info_unreadable")
        camera = detection.camera
        self._camera_seen = camera
        model = camera.model if camera else ""
        firmware = camera.firmware if camera else ""
        if camera is not None and not camera.firmware:
            return blocked(model, "", "camera_info_unreadable")

        recorded = self._recorded_incompatible(env, camera)
        if recorded is not None:
            return CompatibilityRunResult(recorded, env, camera, from_record=True)

        self._progress(CheckPhase.CHECKING)
        probe = self.probe_factory(self._on_observe_phase)
        with self._lock:
            self._probe = probe
        if self._cancel.is_set():
            return blocked(model, firmware, "compat_cancelled")
        checker = CompatibilityChecker(cache=self.cache, probe_fn=probe, env_fn=env_fn)
        report = checker.check(model, firmware, force_recheck=self.force_recheck)
        if self._cancel.is_set() and report.status is not CompatibilityStatus.COMPATIBLE:
            return blocked(model, firmware, "compat_cancelled")
        return CompatibilityRunResult(report, env, camera, cancelled=report.error_code == "compat_cancelled")

    def _recorded_incompatible(self, env: Optional[CanonEnvironment],
                               camera: Optional[CameraIdentity]) -> Optional[CompatibilityReport]:
        if (not self.reuse_incompatible_record or self.force_recheck or env is None
                or not env.eos_utility_installed or camera is None or not camera.is_complete):
            return None
        snapshot = CameraSnapshot(camera.model, camera.firmware, (env.eos_utility_version or "").strip())
        try:
            entry = self.cache.get_last_entry(snapshot.cache_key())
        except Exception:  # noqa: BLE001 - unreadable record: just run the normal check
            log.debug("compat record lookup failed", exc_info=True)
            return None
        if entry is None or entry.status is not CompatibilityStatus.INCOMPATIBLE:
            return None
        return CompatibilityReport(status=CompatibilityStatus.INCOMPATIBLE, from_cache=False,
                                   can_register=False, snapshot=snapshot,
                                   error_code="compat_incompatible", checked_at=entry.checked_at)

    def _detect(self) -> CameraDetection:
        try:
            detection = self.camera_detector()
        except Exception as exc:  # noqa: BLE001
            return CameraDetection(failed=True, detail_internal=f"{type(exc).__name__}")
        if not isinstance(detection, CameraDetection):
            return CameraDetection(failed=True, detail_internal="invalid detector result")
        return detection

    def _on_observe_phase(self, phase: ObservePhase) -> None:
        mapped = _OBSERVE_TO_CHECK.get(phase)
        if mapped is not None:
            self._progress(mapped)


# ---------------------------------------------------------------------------
# Lightweight connection probe for the start screen (no attach, no observation)
# ---------------------------------------------------------------------------
class ConnectionState(str, Enum):
    WAITING = "waiting"            # no Canon camera yet (or the identity query failed)
    EU3_MISSING = "eu3_missing"    # EOS Utility 3 is not installed
    NEEDS_EU3 = "needs_eu3"        # one camera connected, EOS Utility 3 not running
    MULTIPLE = "multiple"          # more than one Canon camera
    READY = "ready"                # one camera + EOS Utility 3 running -> compatibility step


@dataclass(frozen=True)
class ConnectionStatus:
    state: ConnectionState
    env: Optional[CanonEnvironment] = None
    camera: Optional[CameraIdentity] = None
    eu3_installed: bool = False
    eu3_running: bool = False

    @property
    def ready(self) -> bool:
        return self.state is ConnectionState.READY

    @property
    def camera_connected(self) -> bool:
        return self.camera is not None


def probe_camera_connection(*, env_fn: Callable[[], Optional[CanonEnvironment]] = discover_canon_environment,
                            camera_detector: Callable[[], CameraDetection] = detect_cameras,
                            process_running_fn: Callable[[], bool] = is_process_running) -> ConnectionStatus:
    """One read-only readiness check (never raises, never attaches to EOS Utility 3)."""
    try:
        env = env_fn()
    except Exception as exc:  # noqa: BLE001
        log.warning("environment detection failed: %s", type(exc).__name__)
        env = None
    installed = bool(env is not None and env.eos_utility_installed)
    try:
        detection = camera_detector()
    except Exception as exc:  # noqa: BLE001
        detection = CameraDetection(failed=True, detail_internal=type(exc).__name__)
    if not isinstance(detection, CameraDetection):
        detection = CameraDetection(failed=True, detail_internal="invalid detector result")
    try:
        running = bool(process_running_fn())
    except Exception:  # noqa: BLE001
        running = False

    camera = None if detection.failed else detection.camera
    if not installed:
        state = ConnectionState.EU3_MISSING
    elif not detection.failed and detection.count > 1:
        state = ConnectionState.MULTIPLE
    elif camera is None:
        state = ConnectionState.WAITING
    elif not running:
        state = ConnectionState.NEEDS_EU3
    else:
        state = ConnectionState.READY
    return ConnectionStatus(state=state, env=env, camera=camera, eu3_installed=installed, eu3_running=running)


class ConnectionProbeRun:
    """One background :func:`probe_camera_connection` pass with the same start/cancel/wait API
    as :class:`CompatibilityRun`. ``on_finished`` is called once (not after ``cancel()``)."""

    def __init__(self, *, on_finished: Optional[Callable[[ConnectionStatus], None]] = None,
                 env_fn: Callable[[], Optional[CanonEnvironment]] = discover_canon_environment,
                 camera_detector: Callable[[], CameraDetection] = detect_cameras,
                 process_running_fn: Callable[[], bool] = is_process_running) -> None:
        self.on_finished = on_finished
        self.env_fn = env_fn
        self.camera_detector = camera_detector
        self.process_running_fn = process_running_fn
        self.result: Optional[ConnectionStatus] = None
        self._cancel = threading.Event()
        self._done = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def start(self) -> threading.Thread:
        with self._lock:
            if self._thread is not None:
                raise RuntimeError("probe already started")
            self._thread = threading.Thread(target=self.run_blocking, name="cbps-connection-probe", daemon=True)
        self._thread.start()
        return self._thread

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done.wait(timeout)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run_blocking(self) -> ConnectionStatus:
        try:
            status = probe_camera_connection(env_fn=self.env_fn, camera_detector=self.camera_detector,
                                             process_running_fn=self.process_running_fn)
        except Exception:  # noqa: BLE001 - defensive; the helper itself never raises
            log.exception("connection probe failed")
            status = ConnectionStatus(ConnectionState.WAITING)
        self.result = status
        try:
            if self.on_finished is not None and not self._cancel.is_set():
                self.on_finished(status)
        except Exception:  # noqa: BLE001
            log.exception("connection probe callback failed")
        finally:
            self._done.set()
        return status


__all__ = [
    "CheckPhase", "CompatibilityRun", "CompatibilityRunResult", "default_probe_factory",
    "ConnectionState", "ConnectionStatus", "ConnectionProbeRun", "probe_camera_connection",
]
