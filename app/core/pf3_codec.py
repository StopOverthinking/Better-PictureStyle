"""Canon PF3 codec (Track A).

* Pure-Python envelope validation and Canon 33^3/12-bit table helpers.
* ``EdsCFParseCodec``: reads/writes all 21 PF3 properties through Canon's own
  ``EdsCFParse.dll`` (Canon serializes and checksums; we never hand-write PF3).
    a) direct ``ctypes.WinDLL`` when the DLL bitness matches this process
       (typically 64-bit PSE DLL + 64-bit Python);
    b) 32-bit bridge when only EOS Utility 3's x86 ``EU3\\EdsCFParse.dll`` is
       available: a SysWOW64 (32-bit) Windows PowerShell compiles a small C#
       P/Invoke wrapper with ``Add-Type`` and executes a JSON job whose
       property payloads are exchanged as temporary binary blob files.

Calling convention: ``studio/canon_engine.py`` loads the DLL with
``ctypes.WinDLL`` => ``__stdcall``. The C# delegates use
``CallingConvention.StdCall`` accordingly (on x64 there is only one convention).

Constants mirror ``studio/canon_engine.py``; keep them in sync.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional, Sequence

# ---------------------------------------------------------------------------
# Constants (match studio/canon_engine.py)
# ---------------------------------------------------------------------------
EXPECTED_PF3_SIZE = 434_511
PSP_MAGIC = b"PSP"
ENVELOPE_HEADER_SIZE = 12

PROPERTY_ORDER: tuple[tuple[int, int], ...] = (
    (0x00000114, 4), (0x00000115, 32), (0x40001002, 32),
    (0x4000100A, 64), (0x40001021, 240), (0x40001029, 240),
    (0x40001019, 300), (0x40001018, 300), (0x40001065, 300),
    (0x40001061, 512), (0x40001062, 512), (0x40001023, 8),
    (0x4000102B, 8), (0x40001008, 456), (0x40001012, 4),
    (0x40001070, 215628), (0x40001071, 215628),
    (0x4000100D, 3), (0x4000100C, 2), (0x40001011, 4),
    (0x40001080, 4),
)
PROPERTY_SIZES: dict[int, int] = dict(PROPERTY_ORDER)

STYLE_IDS: dict[str, int] = {
    "Standard": 0x81,
    "Portrait": 0x82,
    "Landscape": 0x83,
    "Neutral": 0x84,
    "Faithful": 0x85,
    "Fine Detail": 0x88,
}

STYLE_ID_PROP = 0x00000114
BASIC_PROP = 0x00000115
STYLE_NAME_PROP = 0x40001002
TABLE_A = 0x40001070
TABLE_B = 0x40001071
BIG_TABLES = (TABLE_A, TABLE_B)

TABLE_SIZE = 215_628
TABLE_GRID = 33
TABLE_BITS = 12
TABLE_MAX = (1 << TABLE_BITS) - 1   # 4095
TABLE_HEADER = (12, 3, 33)
STYLE_NAME_SIZE = 32
STYLE_NAME_MAX_CHARS = 31

# EdsCFParse create-ref arguments
OPEN_EXISTING = 2
CREATE_ALWAYS = 1
ACCESS_READ = 0
ACCESS_WRITE = 1

# EdsCFParse has process-global init/terminate state: serialize sessions.
_EDS_LOCK = threading.RLock()


class Pf3Error(RuntimeError):
    """Base error for PF3 codec failures (``code`` maps to strings_ko.ERRORS)."""

    def __init__(self, message: str, code: str = "pf3_invalid"):
        super().__init__(message)
        self.code = code


class Pf3FormatError(Pf3Error):
    pass


class EdsCFParseError(Pf3Error):
    def __init__(self, message: str, rc: Optional[int] = None, code: str = "canon_dll_failed"):
        super().__init__(message, code)
        self.rc = rc


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Pf3Envelope:
    path: Path
    size: int
    declared_length: int


def validate_pf3_envelope_bytes(data: bytes, name: str = "PF3") -> Pf3Envelope:
    size = len(data)
    if size != EXPECTED_PF3_SIZE:
        raise Pf3FormatError(f"{name}: {size:,} bytes; expected {EXPECTED_PF3_SIZE:,}.", "pf3_size")
    if data[4:7] != PSP_MAGIC:
        raise Pf3FormatError(f"{name}: missing 'PSP' header at offset 4.", "pf3_header")
    (declared,) = struct.unpack_from(">I", data, 8)
    if declared != size - ENVELOPE_HEADER_SIZE:
        raise Pf3FormatError(
            f"{name}: declared length {declared:,} != file size - 12 ({size - ENVELOPE_HEADER_SIZE:,}).",
            "pf3_header",
        )
    return Pf3Envelope(path=Path(name), size=size, declared_length=declared)


def validate_pf3_envelope(path: os.PathLike | str) -> Pf3Envelope:
    """Size == 434,511, b'PSP' at [4:7], big-endian length at [8:12] == size - 12."""
    path = Path(path)
    try:
        st = path.stat()
    except OSError as exc:
        raise Pf3FormatError(f"{path.name}: cannot stat ({exc}).", "file_missing") from exc
    if st.st_size != EXPECTED_PF3_SIZE:
        raise Pf3FormatError(f"{path.name}: {st.st_size:,} bytes; expected {EXPECTED_PF3_SIZE:,}.", "pf3_size")
    env = validate_pf3_envelope_bytes(path.read_bytes(), path.name)
    return Pf3Envelope(path=path, size=env.size, declared_length=env.declared_length)


# ---------------------------------------------------------------------------
# Table / name helpers
# ---------------------------------------------------------------------------
def validate_canon_table(data: bytes) -> int:
    if len(data) != TABLE_SIZE:
        raise Pf3FormatError(f"Unexpected Canon table size: {len(data)}", "pf3_table")
    header = struct.unpack_from("<HHH", data, 0)
    if header != TABLE_HEADER:
        raise Pf3FormatError(f"Unexpected Canon table header: {header}", "pf3_table")
    return TABLE_GRID


def table_bytes_to_array(data: bytes):
    """Canon table -> uint16 ndarray [r, g, b, channel] (33,33,33,3), values 0..4095.

    Canon index = (r*n + g)*n + b, i.e. B varies fastest (see canon_engine).
    """
    import numpy as np

    n = validate_canon_table(data)
    arr = np.frombuffer(data, dtype="<u2", offset=6, count=n ** 3 * 3)
    return arr.reshape(n, n, n, 3).astype(np.uint16)


def array_to_table_bytes(array) -> bytes:
    """Inverse of :func:`table_bytes_to_array`. Floats in 0..1 are scaled to 12-bit."""
    import numpy as np

    arr = np.asarray(array)
    n = TABLE_GRID
    if arr.shape != (n, n, n, 3):
        raise Pf3FormatError(f"Table array shape {arr.shape}; expected {(n, n, n, 3)}.", "pf3_table")
    if np.issubdtype(arr.dtype, np.floating):
        arr = np.rint(np.clip(arr, 0.0, 1.0) * TABLE_MAX)
    arr = np.clip(arr, 0, TABLE_MAX).astype("<u2")
    out = struct.pack("<HHH", *TABLE_HEADER) + arr.tobytes(order="C")
    validate_canon_table(out)
    return out


def identity_table_bytes() -> bytes:
    n = TABLE_GRID
    out = bytearray(6 + n ** 3 * 6)
    struct.pack_into("<HHH", out, 0, *TABLE_HEADER)
    steps = [round(i * TABLE_MAX / (n - 1)) for i in range(n)]
    offset = 6
    for r in steps:
        for g in steps:
            for b in steps:
                struct.pack_into("<HHH", out, offset, r, g, b)
                offset += 6
    return bytes(out)


_IDENTITY_CACHE: Optional[bytes] = None


def identity_table() -> bytes:
    global _IDENTITY_CACHE
    if _IDENTITY_CACHE is None:
        _IDENTITY_CACHE = identity_table_bytes()
    return _IDENTITY_CACHE


def extract_style_name(data: bytes) -> str:
    return bytes(data[:STYLE_NAME_SIZE]).split(b"\x00", 1)[0].decode("ascii", errors="replace")


def encode_style_name(title: str) -> bytes:
    """ASCII, max 31 chars, NUL padded to 32 bytes (same rule as canon_engine)."""
    raw = str(title or "").encode("ascii", errors="replace")[:STYLE_NAME_MAX_CHARS]
    return raw + b"\x00" * (STYLE_NAME_SIZE - len(raw))


def generated_pf3_properties(style: str = "Neutral", title: Optional[str] = None) -> dict[int, bytes]:
    """Conservative PF3 property set (no Canon PF3 embedded); mirrors canon_engine."""
    style = style if style in STYLE_IDS else "Neutral"
    table = identity_table()
    props = {prop: bytes(size) for prop, size in PROPERTY_ORDER}
    props[STYLE_ID_PROP] = int(STYLE_IDS[style]).to_bytes(4, "little")
    props[BASIC_PROP] = bytes(32)
    props[STYLE_NAME_PROP] = encode_style_name(title or style)
    props[0x4000100D] = b"UD "
    props[0x4000100C] = b"\x01\x00"
    props[TABLE_A] = table
    props[TABLE_B] = table
    return props


def check_properties(props: Mapping[int, bytes]) -> None:
    for prop, size in PROPERTY_ORDER:
        data = props.get(prop)
        if data is None:
            raise Pf3FormatError(f"Missing property 0x{prop:08X}.", "pf3_props")
        if len(data) != size:
            raise Pf3FormatError(f"0x{prop:08X}: {len(data)} bytes; expected {size}.", "pf3_props")
    for prop in BIG_TABLES:
        validate_canon_table(props[prop])


# ---------------------------------------------------------------------------
# ASCII work directory (EdsCFParse takes an ANSI char* path)
# ---------------------------------------------------------------------------
def _is_ascii(text: str) -> bool:
    try:
        text.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def ascii_work_dir() -> Path:
    candidates = [Path(tempfile.gettempdir()) / "canon_pf3_studio"]
    for env in ("ProgramData", "PUBLIC"):
        if os.environ.get(env):
            candidates.append(Path(os.environ[env]) / "BetterPictureStyle" / "tmp")
    candidates.append(Path(os.environ.get("SystemDrive", "C:") + "\\") / "CanonPF3Temp")
    for candidate in candidates:
        if not _is_ascii(str(candidate)):
            continue
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / f".probe_{uuid.uuid4().hex}"
            probe.write_bytes(b"")
            probe.unlink()
            return candidate
        except OSError:
            continue
    raise Pf3Error("No writable ASCII-only temporary folder is available.", "temp_unavailable")


def _ansi_path(path: Path) -> bytes:
    s = str(path)
    try:
        return s.encode("mbcs")
    except LookupError:
        return os.fsencode(s)


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------
class _DirectBackend:
    """In-process ctypes.WinDLL (stdcall) backend; DLL bitness == process bitness."""

    mode = "direct"

    def __init__(self, dll_path: Path):
        if not hasattr(ctypes, "WinDLL"):
            raise EdsCFParseError("Canon EdsCFParse.dll requires Windows.", code="not_windows")
        self.dll_path = Path(dll_path)
        self._dll_dir = None
        if hasattr(os, "add_dll_directory"):
            try:
                self._dll_dir = os.add_dll_directory(str(self.dll_path.parent))
            except OSError:
                pass
        try:
            dll = ctypes.WinDLL(str(self.dll_path))
        except OSError as exc:
            raise EdsCFParseError(f"Cannot load {self.dll_path}: {exc}", code="canon_dll_load") from exc
        U32, VP = ctypes.c_uint32, ctypes.c_void_p
        sigs = {
            "EdsCfpInitialize": [],
            "EdsCfpTerminate": [],
            "EdsCfpCreateRef": [ctypes.c_char_p, U32, U32, ctypes.POINTER(VP)],
            "EdsCfpRelease": [VP],
            "EdsCfpGetPropertySize": [VP, U32, U32, ctypes.POINTER(U32), ctypes.POINTER(U32)],
            "EdsCfpGetPropertyData": [VP, U32, U32, U32, VP],
            "EdsCfpSetPropertyData": [VP, U32, U32, U32, VP],
            "EdsCfpReflectProperty": [VP],
        }
        for name, argtypes in sigs.items():
            fn = getattr(dll, name)
            fn.argtypes = argtypes
            fn.restype = U32
        self.dll = dll

    @staticmethod
    def _check(rc: int, what: str) -> None:
        if rc != 0:
            raise EdsCFParseError(f"{what} failed: Canon rc=0x{rc:08X}", rc=rc)

    def _session(self, path: Path, disposition: int, access: int, body):
        d = self.dll
        self._check(d.EdsCfpInitialize(), "EdsCfpInitialize")
        ref = ctypes.c_void_p()
        try:
            self._check(d.EdsCfpCreateRef(_ansi_path(path), disposition, access, ctypes.byref(ref)),
                        f"EdsCfpCreateRef({path.name})")
            if not ref.value:
                raise EdsCFParseError("Canon returned a null PF3 reference.")
            return body(ref)
        finally:
            try:
                if ref.value:
                    d.EdsCfpRelease(ref)
            finally:
                d.EdsCfpTerminate()

    def read_all(self, path: Path, wanted: Sequence[tuple[int, int]]) -> dict[int, bytes]:
        d = self.dll

        def body(ref):
            out: dict[int, bytes] = {}
            for prop, expected in wanted:
                dt, sz = ctypes.c_uint32(), ctypes.c_uint32()
                self._check(d.EdsCfpGetPropertySize(ref, prop, 0, ctypes.byref(dt), ctypes.byref(sz)),
                            f"GetPropertySize(0x{prop:08X})")
                if expected is not None and sz.value != expected:
                    raise EdsCFParseError(f"0x{prop:08X}: Canon reports {sz.value} bytes; expected {expected}.",
                                          code="pf3_props")
                buf = (ctypes.c_ubyte * sz.value)()
                self._check(d.EdsCfpGetPropertyData(ref, prop, 0, sz.value, ctypes.cast(buf, ctypes.c_void_p)),
                            f"GetPropertyData(0x{prop:08X})")
                out[prop] = bytes(buf)
            return out

        return self._session(path, OPEN_EXISTING, ACCESS_READ, body)

    def write_all(self, path: Path, props: Mapping[int, bytes]) -> None:
        d = self.dll

        def body(ref):
            for prop, _size in PROPERTY_ORDER:
                data = props[prop]
                buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
                self._check(d.EdsCfpSetPropertyData(ref, prop, 0, len(data), ctypes.cast(buf, ctypes.c_void_p)),
                            f"SetPropertyData(0x{prop:08X})")
            self._check(d.EdsCfpReflectProperty(ref), "EdsCfpReflectProperty")

        self._session(path, CREATE_ALWAYS, ACCESS_WRITE, body)


_BRIDGE_CSHARP = r"""
using System;
using System.IO;
using System.Runtime.InteropServices;

public static class CanonPf3Bridge32
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    static extern IntPtr LoadLibraryExW(string path, IntPtr reserved, uint flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Ansi, SetLastError = true, ExactSpelling = true)]
    static extern IntPtr GetProcAddress(IntPtr module, string name);

    // EdsCFParse exports are __stdcall (canon_engine.py uses ctypes.WinDLL).
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint FnVoid();
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint FnCreateRef(
        [MarshalAs(UnmanagedType.LPStr)] string path, uint disposition, uint access, out IntPtr reference);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint FnRef(IntPtr reference);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint FnGetSize(
        IntPtr reference, uint prop, uint param, out uint dataType, out uint size);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate uint FnData(
        IntPtr reference, uint prop, uint param, uint size, [In, Out] byte[] data);

    static T Bind<T>(IntPtr module, string name, int argBytes) where T : class
    {
        IntPtr p = GetProcAddress(module, name);
        if (p == IntPtr.Zero) p = GetProcAddress(module, "_" + name + "@" + argBytes);
        if (p == IntPtr.Zero) throw new Exception("Export not found: " + name);
        return (T)(object)Marshal.GetDelegateForFunctionPointer(p, typeof(T));
    }

    static void Check(uint rc, string what)
    {
        if (rc != 0) throw new Exception(what + " failed: Canon rc=0x" + rc.ToString("X8"));
    }

    public static void Run(string dll, string op, string pf3, uint[] ids, uint[] sizes, string[] files)
    {
        if (IntPtr.Size != 4) throw new Exception("Bridge must run in a 32-bit process.");
        IntPtr module = LoadLibraryExW(dll, IntPtr.Zero, 0x00000008); // LOAD_WITH_ALTERED_SEARCH_PATH
        if (module == IntPtr.Zero) throw new Exception("LoadLibrary failed: " + Marshal.GetLastWin32Error());
        FnVoid init = Bind<FnVoid>(module, "EdsCfpInitialize", 0);
        FnVoid term = Bind<FnVoid>(module, "EdsCfpTerminate", 0);
        FnCreateRef create = Bind<FnCreateRef>(module, "EdsCfpCreateRef", 16);
        FnRef release = Bind<FnRef>(module, "EdsCfpRelease", 4);
        FnGetSize getSize = Bind<FnGetSize>(module, "EdsCfpGetPropertySize", 20);
        FnData getData = Bind<FnData>(module, "EdsCfpGetPropertyData", 20);
        FnData setData = Bind<FnData>(module, "EdsCfpSetPropertyData", 20);
        FnRef reflect = Bind<FnRef>(module, "EdsCfpReflectProperty", 4);

        bool write = op == "write";
        Check(init(), "EdsCfpInitialize");
        IntPtr reference = IntPtr.Zero;
        try
        {
            Check(create(pf3, write ? 1u : 2u, write ? 1u : 0u, out reference), "EdsCfpCreateRef");
            if (reference == IntPtr.Zero) throw new Exception("Canon returned a null PF3 reference.");
            for (int i = 0; i < ids.Length; i++)
            {
                string tag = "0x" + ids[i].ToString("X8");
                if (write)
                {
                    byte[] data = File.ReadAllBytes(files[i]);
                    if (data.Length != sizes[i]) throw new Exception(tag + ": blob size mismatch");
                    Check(setData(reference, ids[i], 0, (uint)data.Length, data), "SetPropertyData(" + tag + ")");
                }
                else
                {
                    uint dt, sz;
                    Check(getSize(reference, ids[i], 0, out dt, out sz), "GetPropertySize(" + tag + ")");
                    if (sizes[i] != 0 && sz != sizes[i])
                        throw new Exception(tag + ": Canon reports " + sz + " bytes; expected " + sizes[i]);
                    byte[] data = new byte[sz];
                    Check(getData(reference, ids[i], 0, sz, data), "GetPropertyData(" + tag + ")");
                    File.WriteAllBytes(files[i], data);
                }
            }
            if (write) Check(reflect(reference), "EdsCfpReflectProperty");
        }
        finally
        {
            if (reference != IntPtr.Zero) release(reference);
            term();
        }
    }
}
"""

_BRIDGE_PS_TEMPLATE = r"""
$ErrorActionPreference = 'Stop'
try {
    if ([IntPtr]::Size -ne 4) { throw 'Not a 32-bit PowerShell host.' }
    if (-not ('CanonPf3Bridge32' -as [type])) {
        Add-Type -Language CSharp -TypeDefinition @'
__CSHARP__
'@
    }
    $job = [System.IO.File]::ReadAllText('__JOB__', [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    $props = @($job.props)
    $ids = [uint32[]]@($props | ForEach-Object { [uint32]$_.id })
    $sizes = [uint32[]]@($props | ForEach-Object { [uint32]$_.size })
    $files = [string[]]@($props | ForEach-Object { [string]$_.file })
    [CanonPf3Bridge32]::Run([string]$job.dll, [string]$job.op, [string]$job.pf3, $ids, $sizes, $files)
    [Console]::Out.WriteLine('PF3BRIDGE_OK')
    exit 0
} catch {
    [Console]::Error.WriteLine('PF3BRIDGE_ERROR: ' + $_.Exception.ToString())
    exit 1
}
"""


def syswow64_powershell() -> Optional[Path]:
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or r"C:\Windows"
    path = Path(windir) / "SysWOW64" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return path if path.is_file() else None


class _Bridge32Backend:
    """Out-of-process x86 bridge for EOS Utility 3's 32-bit EdsCFParse.dll."""

    mode = "bridge32"

    def __init__(self, dll_path: Path, timeout: float = 120.0):
        self.dll_path = Path(dll_path)
        self.timeout = timeout
        ps = syswow64_powershell()
        if ps is None:
            raise EdsCFParseError("32-bit Windows PowerShell (SysWOW64) was not found.", code="bridge_unavailable")
        self.powershell = ps  # DLL path travels via UTF-8 JSON -> LoadLibraryExW (Unicode)

    def _run(self, job: dict, workdir: Path) -> None:
        job_path = workdir / "job.json"
        job_path.write_text(json.dumps(job), encoding="utf-8")
        script = _BRIDGE_PS_TEMPLATE.replace("__CSHARP__", _BRIDGE_CSHARP.strip("\n")).replace(
            "__JOB__", str(job_path).replace("'", "''"))
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.run(
                [str(self.powershell), "-NoLogo", "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
                capture_output=True, text=True, timeout=self.timeout, creationflags=flags,
                encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            raise EdsCFParseError("32-bit Canon bridge timed out.", code="bridge_timeout") from exc
        if proc.returncode != 0 or "PF3BRIDGE_OK" not in (proc.stdout or ""):
            detail = (proc.stderr or proc.stdout or "").strip()[-2000:]
            raise EdsCFParseError(f"32-bit Canon bridge failed (exit {proc.returncode}): {detail}",
                                  code="bridge_failed")

    def read_all(self, path: Path, wanted: Sequence[tuple[int, int]]) -> dict[int, bytes]:
        workdir = Path(tempfile.mkdtemp(prefix="br_", dir=ascii_work_dir()))
        try:
            entries = [{"id": prop, "size": size or 0, "file": str(workdir / f"p_{prop:08X}.bin")}
                       for prop, size in wanted]
            self._run({"dll": str(self.dll_path), "op": "read", "pf3": str(path), "props": entries}, workdir)
            return {e["id"]: Path(e["file"]).read_bytes() for e in entries}
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def write_all(self, path: Path, props: Mapping[int, bytes]) -> None:
        workdir = Path(tempfile.mkdtemp(prefix="bw_", dir=ascii_work_dir()))
        try:
            entries = []
            for prop, size in PROPERTY_ORDER:
                blob = workdir / f"p_{prop:08X}.bin"
                blob.write_bytes(props[prop])
                entries.append({"id": prop, "size": size, "file": str(blob)})
            self._run({"dll": str(self.dll_path), "op": "write", "pf3": str(path), "props": entries}, workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Public codec
# ---------------------------------------------------------------------------
def _process_bits() -> int:
    return struct.calcsize("P") * 8


def _dll_bits(path: Path) -> Optional[int]:
    try:
        from .env_detect import machine_bits, pe_machine
    except ImportError:  # pragma: no cover - direct script use
        from env_detect import machine_bits, pe_machine  # type: ignore
    return machine_bits(pe_machine(path))


class EdsCFParseCodec:
    """Read/write all 21 PF3 properties through Canon's EdsCFParse.dll.

    ``mode``: "auto" (default), "direct" or "bridge32".
    """

    def __init__(self, dll_path: os.PathLike | str, mode: str = "auto", bridge_timeout: float = 120.0):
        self.dll_path = Path(dll_path)
        if not self.dll_path.is_file():
            raise EdsCFParseError(f"EdsCFParse.dll not found: {self.dll_path}", code="canon_dll_missing")
        self.dll_bits = _dll_bits(self.dll_path)
        if mode == "auto":
            if self.dll_bits == _process_bits():
                mode = "direct"
            elif self.dll_bits == 32:
                mode = "bridge32"
            else:
                raise EdsCFParseError(
                    f"EdsCFParse.dll is {self.dll_bits or 'unknown'}-bit; this process is "
                    f"{_process_bits()}-bit and no bridge applies.", code="canon_dll_arch")
        if mode == "direct":
            self._backend = _DirectBackend(self.dll_path)
        elif mode == "bridge32":
            self._backend = _Bridge32Backend(self.dll_path, timeout=bridge_timeout)
        else:
            raise ValueError(f"Unknown codec mode: {mode}")
        self.mode = mode

    @classmethod
    def from_environment(cls, env=None, **kwargs) -> "EdsCFParseCodec":
        """Prefer a bitness-matched DLL (PSE 64-bit), else the EU3 32-bit bridge."""
        if env is None:
            try:
                from .env_detect import detect_environment
            except ImportError:  # pragma: no cover
                from env_detect import detect_environment  # type: ignore
            env = detect_environment()
        candidates = list(env.edscfparse_candidates())
        bits = _process_bits()
        ordered = [c for c in candidates if c.arch == bits] + [c for c in candidates if c.arch == 32 and bits != 32]
        errors = []
        for info in ordered:
            try:
                return cls(info.path, **kwargs)
            except EdsCFParseError as exc:
                errors.append(str(exc))
        raise EdsCFParseError("No usable Canon EdsCFParse.dll found. " + " | ".join(errors),
                              code="canon_dll_missing")

    # -- reading -----------------------------------------------------------
    def read_all(self, path: os.PathLike | str,
                 wanted: Optional[Iterable[tuple[int, int]]] = None) -> dict[int, bytes]:
        path = Path(path)
        validate_pf3_envelope(path)
        wanted = list(PROPERTY_ORDER if wanted is None else wanted)
        with _EDS_LOCK:
            if _is_ascii(str(path)):
                return self._backend.read_all(path, wanted)
            # Non-ASCII source path: read from an ASCII temp copy.
            tmp = ascii_work_dir() / f"rd_{uuid.uuid4().hex}.pf3"
            try:
                shutil.copyfile(path, tmp)
                return self._backend.read_all(tmp, wanted)
            finally:
                try:
                    tmp.unlink()
                except OSError:
                    pass

    # -- writing -----------------------------------------------------------
    def write_all(self, output_path: os.PathLike | str, props: Mapping[int, bytes]) -> Path:
        """Atomic save: ASCII temp -> envelope check -> full 21-prop readback -> os.replace."""
        output_path = Path(output_path)
        props = {prop: bytes(props[prop]) for prop, _ in PROPERTY_ORDER if prop in props}
        check_properties(props)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = ascii_work_dir() / f"wr_{uuid.uuid4().hex}.pf3"
        staged: Optional[Path] = None
        try:
            with _EDS_LOCK:
                self._backend.write_all(tmp, props)
                validate_pf3_envelope(tmp)
                readback = self._backend.read_all(tmp, PROPERTY_ORDER)
            mismatched = [p for p, _ in PROPERTY_ORDER if readback.get(p) != props[p]]
            if mismatched:
                names = ", ".join(f"0x{p:08X}" for p in mismatched[:4])
                raise Pf3Error(f"PF3 roundtrip verification failed: {names}", "pf3_roundtrip")
            # Stage beside the target so os.replace stays on one volume (atomic).
            staged = output_path.with_name(f".{output_path.name}.{uuid.uuid4().hex[:8]}.tmp")
            shutil.copyfile(tmp, staged)
            validate_pf3_envelope(staged)
            os.replace(staged, output_path)
            staged = None
            return output_path
        finally:
            for leftover in (tmp, staged):
                if leftover is not None:
                    try:
                        leftover.unlink()
                    except OSError:
                        pass


__all__ = [
    "EXPECTED_PF3_SIZE", "PROPERTY_ORDER", "PROPERTY_SIZES", "STYLE_IDS", "TABLE_A", "TABLE_B",
    "STYLE_NAME_PROP", "STYLE_ID_PROP", "BASIC_PROP", "BIG_TABLES",
    "Pf3Error", "Pf3FormatError", "EdsCFParseError", "Pf3Envelope",
    "validate_pf3_envelope", "validate_pf3_envelope_bytes", "validate_canon_table",
    "table_bytes_to_array", "array_to_table_bytes", "identity_table",
    "extract_style_name", "encode_style_name", "generated_pf3_properties", "check_properties",
    "ascii_work_dir", "syswow64_powershell", "EdsCFParseCodec",
]
