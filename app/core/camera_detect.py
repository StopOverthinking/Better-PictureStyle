"""Connected Canon camera identity (model + firmware) without touching EOS Utility 3.

Why Windows Portable Devices (WPD)
- EOS Utility 3 (EU3) owns the camera's EDSDK session. Opening a second EDSDK session
  (``studio/camera_install/direct_edsdk.py``) would compete with EU3 for the camera, and
  injecting EDSDK calls into the EU3 process is intrusive. Neither is used here.
- A Canon body on USB is enumerated by Windows as a WPD/MTP device. The WPD driver caches
  the camera's own device info (model, firmware version) and serves it to any number of
  clients at the same time - this is exactly what Explorer shows while EU3 is connected.
- The device is opened **read-only and shared** (GENERIC_READ, FILE_SHARE_READ|WRITE) and only
  the ``DEVICE`` object's model / firmware / manufacturer / friendly-name properties are
  requested. No command is sent, nothing is written, no picture is taken.

Privacy (docs/product-direction.md §3.2)
- The serial number property is never requested. PnP device IDs (which embed the serial)
  are used only in memory to open the device and are never logged, returned or stored.

Also provides :func:`is_process_running` (Toolhelp snapshot, read-only) so callers can tell
"EU3 not running" apart from other states without attaching to anything.
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

log = logging.getLogger(__name__)

EU3_PROCESS_NAME = "EOS Utility 3.exe"
CANON_USB_VENDOR = "vid_04a9"
DEFAULT_DETECT_TIMEOUT = 15.0

_FIRMWARE_RE = re.compile(r"(\d+\.\d+\.\d+(?:\.\d+)?)")
_MAX_FIELD = 48


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class CameraIdentity:
    """Consumer-safe identity: display model + firmware only (no serial, no device id)."""
    model: str
    firmware: str = ""

    @property
    def is_complete(self) -> bool:
        return bool(self.model and self.firmware)


@dataclass(frozen=True)
class CameraDetection:
    cameras: tuple[CameraIdentity, ...] = ()
    detail_internal: str = ""        # local logs ONLY - never shown in the UI
    failed: bool = False             # the detector itself could not run

    @property
    def camera(self) -> Optional[CameraIdentity]:
        return self.cameras[0] if len(self.cameras) == 1 else None

    @property
    def count(self) -> int:
        return len(self.cameras)


CameraDetector = Callable[[], CameraDetection]


# ---------------------------------------------------------------------------
# Normalisation helpers (pure; unit tested)
# ---------------------------------------------------------------------------
def _clean(value: object) -> str:
    text = re.sub(r"[\x00-\x1f\x7f]", "", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def normalize_model(*candidates: object) -> str:
    """'Canon EOS R7' -> 'EOS R7'. First non-empty candidate wins; path-like values are rejected."""
    for raw in candidates:
        text = _clean(raw)
        if not text or "\\" in text or "/" in text:
            continue
        text = re.sub(r"^canon(\s+inc\.?)?\s+", "", text, flags=re.IGNORECASE).strip()
        if text:
            return text[:_MAX_FIELD]
    return ""


def normalize_firmware(raw: object) -> str:
    """Camera firmware as 'x.y.z' ('3-1.4.0' -> '1.4.0'); unknown formats are kept verbatim."""
    text = _clean(raw)
    if not text or "\\" in text or "/" in text:
        return ""
    matches = _FIRMWARE_RE.findall(text)
    if matches:
        return matches[-1][:_MAX_FIELD]
    return text[:_MAX_FIELD]


def is_canon_device(manufacturer: object, friendly_name: object, pnp_id: object = "") -> bool:
    joined = f"{_clean(manufacturer)} {_clean(friendly_name)}".casefold()
    return "canon" in joined or CANON_USB_VENDOR in str(pnp_id or "").casefold()


# ---------------------------------------------------------------------------
# Process check (read-only Toolhelp snapshot)
# ---------------------------------------------------------------------------
def is_process_running(image_name: str = EU3_PROCESS_NAME) -> bool:
    """True when a process with this executable name exists. Never opens the process."""
    if os.name != "nt":
        return False
    try:
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        snapshot = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        if not snapshot or snapshot == wintypes.HANDLE(-1).value:
            return False
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            wanted = image_name.casefold()
            ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                if entry.szExeFile.casefold() == wanted:
                    return True
                ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
    except Exception:  # noqa: BLE001 - best effort
        log.debug("process enumeration failed", exc_info=True)
    return False


# ---------------------------------------------------------------------------
# Minimal raw-COM WPD client (ctypes only; no comtypes dependency)
# ---------------------------------------------------------------------------
class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_ulong)]


CLSID_PORTABLE_DEVICE_MANAGER = "{0af10cec-2ecd-4b92-9581-34f6ae0637f3}"
IID_PORTABLE_DEVICE_MANAGER = "{a1567595-4c2f-4574-a6fa-ecef917b9a40}"
CLSID_PORTABLE_DEVICE_FTM = "{f7c0039a-4762-488a-b4b3-760ef9a1ba9b}"
IID_PORTABLE_DEVICE = "{625e2df8-6392-4cf0-9ad1-3cfa5f17775c}"
CLSID_PORTABLE_DEVICE_VALUES = "{0c15d503-d017-47ce-9016-7b3f978721cc}"
IID_PORTABLE_DEVICE_VALUES = "{6848f6f2-3155-4f86-b6f5-263eeeab3143}"
CLSID_PORTABLE_DEVICE_KEY_COLLECTION = "{de2d022d-2480-43be-97f0-d1fa2cf98f4f}"
IID_PORTABLE_DEVICE_KEY_COLLECTION = "{dada2357-e0ad-492e-98db-dd61c53ba353}"

_FMT_CLIENT_INFO = "{204D9F0C-2292-4080-9F42-40664E70F859}"
_FMT_DEVICE = "{26D4979A-E643-4626-9E2B-736DC0C92FDC}"
# WPD_CLIENT_* pids
_PID_CLIENT_NAME, _PID_CLIENT_MAJOR, _PID_CLIENT_MINOR, _PID_CLIENT_REVISION = 2, 3, 4, 5
_PID_CLIENT_QOS, _PID_CLIENT_DESIRED_ACCESS, _PID_CLIENT_SHARE_MODE = 8, 9, 10
# WPD_DEVICE_* pids (serial number pid 9 is deliberately never requested)
_PID_DEVICE_FIRMWARE, _PID_DEVICE_MANUFACTURER, _PID_DEVICE_MODEL, _PID_DEVICE_FRIENDLY = 3, 7, 8, 12

_GENERIC_READ = 0x80000000
_FILE_SHARE_READ_WRITE = 0x00000003
_SECURITY_IMPERSONATION = 0x00020000
_CLSCTX_INPROC_SERVER = 0x1
_COINIT_MULTITHREADED = 0x0
_RPC_E_CHANGED_MODE = -2147417850  # 0x80010106

# vtable slots (IUnknown = 0..2)
_RELEASE = 2
_MGR_GET_DEVICES, _MGR_GET_FRIENDLY_NAME, _MGR_GET_MANUFACTURER = 3, 5, 7
_VAL_SET_STRING, _VAL_GET_STRING, _VAL_SET_UINT = 7, 8, 9
_KEYS_ADD = 5
_DEV_OPEN, _DEV_CONTENT, _DEV_CLOSE = 3, 5, 8
_CONTENT_PROPERTIES = 4
_PROPS_GET_VALUES = 5

_HRESULT = ctypes.c_long


class _ComError(OSError):
    pass


class _Com:
    def __init__(self) -> None:
        self.ole32 = ctypes.WinDLL("ole32")
        self.ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.ole32.CoInitializeEx.restype = _HRESULT
        self.ole32.CoUninitialize.argtypes = []
        self.ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p, ctypes.c_ulong,
                                                ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)]
        self.ole32.CoCreateInstance.restype = _HRESULT
        self.ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_GUID)]
        self.ole32.CLSIDFromString.restype = _HRESULT
        self.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        self.ole32.CoTaskMemFree.restype = None

    def guid(self, text: str) -> _GUID:
        value = _GUID()
        self.check(self.ole32.CLSIDFromString(text, ctypes.byref(value)), "guid")
        return value

    def key(self, fmtid: str, pid: int) -> _PROPERTYKEY:
        return _PROPERTYKEY(self.guid(fmtid), pid)

    @staticmethod
    def check(hr: int, what: str) -> None:
        if hr < 0:
            raise _ComError(f"{what} failed (hr={hr & 0xFFFFFFFF:#010x})")

    @staticmethod
    def method(obj: ctypes.c_void_p, index: int, restype, *argtypes):
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p))[0]
        address = ctypes.cast(vtable, ctypes.POINTER(ctypes.c_void_p))[index]
        return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(address)

    def call(self, obj: ctypes.c_void_p, index: int, what: str, argtypes: tuple, *args) -> None:
        self.check(self.method(obj, index, _HRESULT, *argtypes)(obj, *args), what)

    def release(self, obj: Optional[ctypes.c_void_p]) -> None:
        if obj is not None and obj.value:
            try:
                self.method(obj, _RELEASE, ctypes.c_ulong)(obj)
            except Exception:  # noqa: BLE001
                pass

    def create(self, clsid: str, iid: str) -> ctypes.c_void_p:
        out = ctypes.c_void_p()
        self.check(self.ole32.CoCreateInstance(ctypes.byref(self.guid(clsid)), None, _CLSCTX_INPROC_SERVER,
                                               ctypes.byref(self.guid(iid)), ctypes.byref(out)),
                   "CoCreateInstance")
        return out

    def take_string(self, pointer: ctypes.c_void_p) -> str:
        if not pointer.value:
            return ""
        try:
            return ctypes.wstring_at(pointer.value)
        finally:
            self.ole32.CoTaskMemFree(pointer)


_KEY_ARG = ctypes.POINTER(_PROPERTYKEY)


class _WpdReader:
    """Enumerate WPD devices and read DEVICE-object identity properties (read-only)."""

    def __init__(self, com: _Com) -> None:
        self.com = com

    # -- device manager ------------------------------------------------------
    def device_ids(self, manager: ctypes.c_void_p) -> list[str]:
        count = ctypes.c_ulong(0)
        argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        self.com.call(manager, _MGR_GET_DEVICES, "GetDevices(count)", argtypes, None, ctypes.byref(count))
        if count.value == 0:
            return []
        array = (ctypes.c_void_p * count.value)()
        self.com.call(manager, _MGR_GET_DEVICES, "GetDevices", argtypes, array, ctypes.byref(count))
        ids = []
        for index in range(count.value):
            ids.append(self.com.take_string(ctypes.c_void_p(array[index])))
        return [i for i in ids if i]

    def manager_string(self, manager: ctypes.c_void_p, index: int, device_id: str) -> str:
        argtypes = (ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
        size = ctypes.c_ulong(0)
        try:
            self.com.call(manager, index, "manager string size", argtypes, device_id, None, ctypes.byref(size))
            if size.value == 0:
                return ""
            buffer = ctypes.create_unicode_buffer(size.value + 1)
            self.com.call(manager, index, "manager string", argtypes, device_id, buffer, ctypes.byref(size))
            return buffer.value
        except _ComError:
            return ""

    # -- per-device read-only properties -------------------------------------
    def _client_info(self) -> ctypes.c_void_p:
        com = self.com
        values = com.create(CLSID_PORTABLE_DEVICE_VALUES, IID_PORTABLE_DEVICE_VALUES)
        set_str = (_KEY_ARG, ctypes.c_wchar_p)
        set_uint = (_KEY_ARG, ctypes.c_ulong)
        try:
            com.call(values, _VAL_SET_STRING, "client name", set_str,
                     ctypes.byref(com.key(_FMT_CLIENT_INFO, _PID_CLIENT_NAME)), "BetterPictureStyle")
            for pid, number in ((_PID_CLIENT_MAJOR, 1), (_PID_CLIENT_MINOR, 0), (_PID_CLIENT_REVISION, 0),
                                (_PID_CLIENT_QOS, _SECURITY_IMPERSONATION),
                                (_PID_CLIENT_DESIRED_ACCESS, _GENERIC_READ),
                                (_PID_CLIENT_SHARE_MODE, _FILE_SHARE_READ_WRITE)):
                com.call(values, _VAL_SET_UINT, "client info", set_uint,
                         ctypes.byref(com.key(_FMT_CLIENT_INFO, pid)), number)
        except Exception:
            com.release(values)
            raise
        return values

    def _key_collection(self, pids: tuple[int, ...]) -> ctypes.c_void_p:
        com = self.com
        keys = com.create(CLSID_PORTABLE_DEVICE_KEY_COLLECTION, IID_PORTABLE_DEVICE_KEY_COLLECTION)
        try:
            for pid in pids:
                com.call(keys, _KEYS_ADD, "keys add", (_KEY_ARG,), ctypes.byref(com.key(_FMT_DEVICE, pid)))
        except Exception:
            com.release(keys)
            raise
        return keys

    def get_string(self, values: ctypes.c_void_p, pid: int) -> str:
        out = ctypes.c_void_p()
        try:
            self.com.call(values, _VAL_GET_STRING, "get string", (_KEY_ARG, ctypes.POINTER(ctypes.c_void_p)),
                          ctypes.byref(self.com.key(_FMT_DEVICE, pid)), ctypes.byref(out))
        except _ComError:
            return ""
        return self.com.take_string(out)

    def device_properties(self, device_id: str) -> dict[str, str]:
        com = self.com
        device = client = content = props = keys = values = None
        opened = False
        try:
            device = com.create(CLSID_PORTABLE_DEVICE_FTM, IID_PORTABLE_DEVICE)
            client = self._client_info()
            com.call(device, _DEV_OPEN, "Open", (ctypes.c_wchar_p, ctypes.c_void_p), device_id, client)
            opened = True
            content = ctypes.c_void_p()
            com.call(device, _DEV_CONTENT, "Content", (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(content))
            props = ctypes.c_void_p()
            com.call(content, _CONTENT_PROPERTIES, "Properties", (ctypes.POINTER(ctypes.c_void_p),),
                     ctypes.byref(props))
            keys = self._key_collection((_PID_DEVICE_FIRMWARE, _PID_DEVICE_MANUFACTURER,
                                         _PID_DEVICE_MODEL, _PID_DEVICE_FRIENDLY))
            values = ctypes.c_void_p()
            com.call(props, _PROPS_GET_VALUES, "GetValues",
                     (ctypes.c_wchar_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),
                     "DEVICE", keys, ctypes.byref(values))
            return {
                "firmware": self.get_string(values, _PID_DEVICE_FIRMWARE),
                "manufacturer": self.get_string(values, _PID_DEVICE_MANUFACTURER),
                "model": self.get_string(values, _PID_DEVICE_MODEL),
                "friendly": self.get_string(values, _PID_DEVICE_FRIENDLY),
            }
        finally:
            for obj in (values, keys, props, content):
                com.release(obj)
            if opened:
                try:
                    com.method(device, _DEV_CLOSE, _HRESULT)(device)
                except Exception:  # noqa: BLE001
                    pass
            com.release(client)
            com.release(device)


def _detect_with_wpd() -> CameraDetection:
    com = _Com()
    hr = com.ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    must_uninit = hr >= 0
    if hr < 0 and hr != _RPC_E_CHANGED_MODE:
        return CameraDetection(failed=True, detail_internal=f"CoInitializeEx hr={hr & 0xFFFFFFFF:#010x}")
    manager = None
    notes: list[str] = []
    try:
        reader = _WpdReader(com)
        manager = com.create(CLSID_PORTABLE_DEVICE_MANAGER, IID_PORTABLE_DEVICE_MANAGER)
        cameras: list[CameraIdentity] = []
        for device_id in reader.device_ids(manager):
            friendly = reader.manager_string(manager, _MGR_GET_FRIENDLY_NAME, device_id)
            maker = reader.manager_string(manager, _MGR_GET_MANUFACTURER, device_id)
            if not is_canon_device(maker, friendly, device_id):
                continue
            props: dict[str, str] = {}
            try:
                props = reader.device_properties(device_id)
            except Exception as exc:  # noqa: BLE001 - firmware stays unknown (fail-closed later)
                notes.append(f"device properties unreadable: {type(exc).__name__}: {exc}")
            model = normalize_model(props.get("model"), props.get("friendly"), friendly)
            if not model:
                continue
            cameras.append(CameraIdentity(model=model, firmware=normalize_firmware(props.get("firmware"))))
        detail = f"wpd canon devices={len(cameras)}" + (f"; {'; '.join(notes)}" if notes else "")
        return CameraDetection(cameras=tuple(cameras), detail_internal=detail)
    except Exception as exc:  # noqa: BLE001
        return CameraDetection(failed=True, detail_internal=f"wpd failed: {type(exc).__name__}: {exc}")
    finally:
        com.release(manager)
        if must_uninit:
            com.ole32.CoUninitialize()


def detect_cameras(timeout: float = DEFAULT_DETECT_TIMEOUT) -> CameraDetection:
    """Connected Canon camera(s) via WPD, bounded by ``timeout`` seconds (never raises)."""
    if os.name != "nt":
        return CameraDetection(failed=True, detail_internal="not windows")
    box: dict[str, CameraDetection] = {}

    def worker() -> None:
        try:
            box["result"] = _detect_with_wpd()
        except Exception as exc:  # noqa: BLE001
            box["result"] = CameraDetection(failed=True, detail_internal=f"{type(exc).__name__}: {exc}")

    thread = threading.Thread(target=worker, name="cbps-camera-detect", daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return CameraDetection(failed=True, detail_internal="camera detection timed out")
    result = box.get("result") or CameraDetection(failed=True, detail_internal="no result")
    log.info("camera detection: %s", result.detail_internal)
    return result


__all__ = [
    "EU3_PROCESS_NAME", "CameraIdentity", "CameraDetection", "CameraDetector",
    "normalize_model", "normalize_firmware", "is_canon_device", "is_process_running", "detect_cameras",
]
