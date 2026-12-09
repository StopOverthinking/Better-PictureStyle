"""Preload EOS Utility 3's own Canon compiler module so its registration window is ready at once.

EOS Utility 3 (EU3) loads its PF3 compiler module lazily, the first time a file is picked in its
picture style registration window. The registration / observation hooks
(studio/camera_install, read-only here) only report ``ready`` once that module is present, so
without a preload the user had to pick a file once just to load it and then pick it again.

:class:`Eu3Preloader` removes that extra pick. When the hook reports ``attached`` it runs on its
own background thread and, through an *independent* instrumentation session on the same EU3 PID
(the hook's own session is never touched), executes :data:`PRELOAD_SCRIPT`:

1. take ``Process.mainModule.path`` (the running EU3 executable) and verify it is EU3,
2. build ``<directory of that executable>\\EdsCFParse.dll`` (EU3's own copy, never a bundled one),
3. ``GetModuleHandleW(<that path>)`` -> already loaded: nothing to do,
4. otherwise ``LoadLibraryW(<that path>)`` (the module stays loaded; EU3 would load it anyway),

then unloads the script and detaches. No camera I/O happens and nothing is written anywhere.

Every failure (runtime missing, attach refused, wrong process, load failure, timeout) is logged
locally and swallowed: the flow simply falls back to the previous "pick a file once" behaviour.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Optional

log = logging.getLogger(__name__)

COMPILER_MODULE_NAME = "EdsCFParse.dll"
EU3_EXECUTABLE_NAME = "eos utility 3.exe"

# Statuses reported by the script / the preloader.
STATUS_ALREADY_LOADED = "already_loaded"
STATUS_LOADED = "loaded"
STATUS_LOAD_FAILED = "load_failed"
STATUS_WRONG_PROCESS = "wrong_process"
STATUS_ERROR = "error"
STATUS_FAILED = "failed"            # Python side: attach / script / timeout failure
SUCCESS_STATUSES = frozenset({STATUS_ALREADY_LOADED, STATUS_LOADED})

# Executed inside EU3 through an independent session. ``send`` is called exactly once.
PRELOAD_SCRIPT = r"""
'use strict';
(function () {
  var MODULE_NAME = 'EdsCFParse.dll';
  var EXPECTED_EXE = 'eos utility 3.exe';
  var result = { type: 'eu3_preload', status: 'error' };
  function exportAddress(module, name) {
    var address = null;
    try { address = module.findExportByName(name); } catch (_) { address = null; }
    if (address === null || address === undefined) {
      var hit = module.enumerateExports().find(function (e) { return e.name === name; });
      address = hit ? hit.address : null;
    }
    if (address === null || address === undefined) throw new Error('export not found: ' + name);
    return address;
  }
  try {
    var mainPath = String(Process.mainModule.path);
    var cut = Math.max(mainPath.lastIndexOf('\\'), mainPath.lastIndexOf('/'));
    if (cut <= 0) throw new Error('main module path has no directory');
    var exeName = mainPath.substring(cut + 1).toLowerCase();
    var target = mainPath.substring(0, cut) + '\\' + MODULE_NAME;
    result.mainPath = mainPath;
    result.path = target;
    if (exeName !== EXPECTED_EXE) {
      result.status = 'wrong_process';
    } else {
      var abi = Process.arch === 'ia32' ? 'stdcall' : 'default';
      var kernel = Process.getModuleByName('kernel32.dll');
      var getModuleHandleW = new NativeFunction(exportAddress(kernel, 'GetModuleHandleW'),
                                                'pointer', ['pointer'], abi);
      var wide = Memory.allocUtf16String(target);
      if (!getModuleHandleW(wide).isNull()) {
        result.status = 'already_loaded';
      } else {
        var loadLibraryW = new NativeFunction(exportAddress(kernel, 'LoadLibraryW'),
                                              'pointer', ['pointer'], abi);
        result.status = loadLibraryW(wide).isNull() ? 'load_failed' : 'loaded';
      }
    }
  } catch (error) {
    result.status = 'error';
    result.error = String(error);
  }
  send(result);
})();
"""


@dataclass(frozen=True)
class PreloadResult:
    status: str
    detail_internal: str = ""        # local logs ONLY - never shown in the UI

    @property
    def ok(self) -> bool:
        return self.status in SUCCESS_STATUSES


def _default_device_factory():
    import frida  # lazily: the runtime is optional for the rest of the app
    return frida.get_local_device()


class Eu3Preloader:
    """Attach -> run :data:`PRELOAD_SCRIPT` -> unload -> detach, never raising.

    ``device_factory`` returns an object with ``attach(pid)`` (a frida ``Device``); tests pass
    a fake. ``on_result`` receives the :class:`PreloadResult` (errors in it are swallowed).
    """

    def __init__(self, *, device_factory: Optional[Callable[[], object]] = None,
                 timeout: float = 10.0,
                 on_result: Optional[Callable[[PreloadResult], None]] = None) -> None:
        self.device_factory = device_factory or _default_device_factory
        self.timeout = float(timeout)
        self.on_result = on_result
        self.result: Optional[PreloadResult] = None
        self._done = threading.Event()

    # -- public ------------------------------------------------------------------
    def start(self, pid: int) -> threading.Thread:
        """Run :meth:`preload` on a daemon thread (the hook's own thread is never blocked)."""
        thread = threading.Thread(target=self.preload, args=(pid,), name="cbps-eu3-preload", daemon=True)
        thread.start()
        return thread

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._done.wait(timeout)

    def preload(self, pid: int) -> PreloadResult:
        try:
            result = self._preload(pid)
        except Exception as exc:  # noqa: BLE001 - never propagate; fall back to the old flow
            result = PreloadResult(STATUS_FAILED, f"{type(exc).__name__}: {exc}")
        self.result = result
        if result.ok:
            log.info("EU3 compiler preload: %s", result.status)
        else:
            log.warning("EU3 compiler preload not applied (%s): %s", result.status, result.detail_internal)
        if self.on_result is not None:
            try:
                self.on_result(result)
            except Exception:  # noqa: BLE001
                log.exception("preload result callback failed")
        self._done.set()
        return result

    # -- internals -------------------------------------------------------------
    def _preload(self, pid: int) -> PreloadResult:
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return PreloadResult(STATUS_FAILED, f"invalid pid {pid!r}")
        received: list[dict] = []
        got = threading.Event()

        def on_message(message, _data) -> None:
            if isinstance(message, dict) and message.get("type") == "send":
                payload = message.get("payload")
                if isinstance(payload, dict) and payload.get("type") == "eu3_preload":
                    received.append(dict(payload))
                    got.set()
                    return
            received.append({"status": STATUS_ERROR, "error": str(message)})
            got.set()

        session = script = None
        try:
            device = self.device_factory()
            session = device.attach(pid)
            script = session.create_script(PRELOAD_SCRIPT)
            script.on("message", on_message)
            script.load()
            if not got.wait(self.timeout):
                return PreloadResult(STATUS_FAILED, "preload script timed out")
        finally:
            if script is not None:
                try:
                    script.unload()
                except Exception:  # noqa: BLE001
                    log.debug("preload script unload failed", exc_info=True)
            if session is not None:
                try:
                    session.detach()
                except Exception:  # noqa: BLE001
                    log.debug("preload session detach failed", exc_info=True)
        payload = received[0] if received else {}
        status = str(payload.get("status") or STATUS_ERROR)
        detail = " ".join(f"{key}={payload[key]}" for key in ("path", "error") if payload.get(key))
        return PreloadResult(status, detail)


def preload_in_background(pid: int, on_result: Optional[Callable[[PreloadResult], None]] = None) -> Eu3Preloader:
    """Convenience: start a real preloader for ``pid`` and return it (never raises)."""
    preloader = Eu3Preloader(on_result=on_result)
    try:
        preloader.start(pid)
    except Exception:  # noqa: BLE001
        log.exception("could not start EU3 preload thread")
    return preloader


__all__ = [
    "COMPILER_MODULE_NAME", "PRELOAD_SCRIPT", "PreloadResult", "Eu3Preloader", "preload_in_background",
    "STATUS_ALREADY_LOADED", "STATUS_LOADED", "STATUS_LOAD_FAILED", "STATUS_WRONG_PROCESS",
    "STATUS_ERROR", "STATUS_FAILED", "SUCCESS_STATUSES",
]
