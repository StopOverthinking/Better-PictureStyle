"""Canon 소프트웨어 설치 환경 자동 탐색 (Track A).

- EOS Utility 3 (EU3) 폴더 · `EOS Utility 3.exe` 파일 버전 · `EU3\\EdsCFParse.dll` (보통 32-bit x86)
- Picture Style Editor 의 `EdsCFParse.dll` (최신 PSE 는 64-bit)

Canon 파일은 읽기만 하며 복사 · 수정하지 않는다. 결과의 경로 · 버전 문자열은 내부용이며
UI 에는 strings_ko 의 쉬운 문구("Canon 소프트웨어 확인됨" 등)만 표시한다.
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Optional

EU3_EXE_NAME = "EOS Utility 3.exe"
PSE_EXE_NAME = "PSEditor.exe"
EDSCFPARSE_NAME = "EdsCFParse.dll"

ENV_EU3_DIR = "CANON_EU3_DIR"
ENV_PSE_DIR = "CANON_PSE_DIR"
# Earlier A0 draft names, still honoured as fallbacks.
_LEGACY_ENV_EU3_DIR = "CANON_PF3_EU3_DIR"
_LEGACY_ENV_PSE_DIR = "CANON_PF3_PSE_DIR"

MACHINE_X86 = 0x014C
MACHINE_AMD64 = 0x8664
MACHINE_ARM64 = 0xAA64

_MAX_GLOB_DEPTH = 5


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DllInfo:
    path: Path
    arch: Optional[int]             # 32 / 64 / None (unknown), from the PE header
    file_version: Optional[str]
    machine: Optional[int] = None   # raw PE COFF machine field

    @property
    def bits(self) -> Optional[int]:
        return self.arch

    @property
    def version(self) -> Optional[str]:
        return self.file_version

    @property
    def is_x86(self) -> bool:
        return self.machine == MACHINE_X86

    @property
    def is_x64(self) -> bool:
        return self.machine == MACHINE_AMD64


@dataclass(frozen=True)
class Eu3Info:
    root: Path                      # ...\EOS Utility\EU3
    exe: Path
    version: Optional[str]
    edscfparse: Optional[DllInfo]


@dataclass(frozen=True)
class PseInfo:
    root: Path
    exe: Optional[Path]
    version: Optional[str]
    edscfparse: Optional[DllInfo]


@dataclass(frozen=True)
class CanonEnvironment:
    eu3: Optional[Eu3Info]
    pse: Optional[PseInfo]
    python_bits: int = field(default_factory=lambda: struct.calcsize("P") * 8)

    @property
    def eos_utility_installed(self) -> bool:
        return self.eu3 is not None

    @property
    def eos_utility_version(self) -> Optional[str]:
        return self.eu3.version if self.eu3 else None

    def edscfparse_candidates(self) -> list[DllInfo]:
        """PSE (보통 64-bit) 를 먼저, EU3 (보통 32-bit) 를 다음으로."""
        out = []
        if self.pse and self.pse.edscfparse:
            out.append(self.pse.edscfparse)
        if self.eu3 and self.eu3.edscfparse:
            out.append(self.eu3.edscfparse)
        return out

    def to_dict(self) -> dict:
        def conv(value):
            if isinstance(value, Path):
                return str(value)
            if isinstance(value, dict):
                return {k: conv(v) for k, v in value.items()}
            return value
        return conv(asdict(self))


# ---------------------------------------------------------------------------
# PE / version helpers
# ---------------------------------------------------------------------------
def pe_machine(path: Path) -> Optional[int]:
    """Return the PE COFF machine field without loading the file as a module."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(0x40)
            if len(head) < 0x40 or head[:2] != b"MZ":
                return None
            (e_lfanew,) = struct.unpack_from("<I", head, 0x3C)
            handle.seek(e_lfanew)
            sig = handle.read(6)
            if len(sig) < 6 or sig[:4] != b"PE\x00\x00":
                return None
            return struct.unpack_from("<H", sig, 4)[0]
    except OSError:
        return None


def machine_bits(machine: Optional[int]) -> Optional[int]:
    if machine == MACHINE_X86:
        return 32
    if machine in (MACHINE_AMD64, MACHINE_ARM64):
        return 64
    return None


def _version_via_ctypes(path: Path) -> Optional[str]:
    if os.name != "nt":
        return None
    try:
        api = ctypes.WinDLL("version")
        api.GetFileVersionInfoSizeW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p]
        api.GetFileVersionInfoSizeW.restype = ctypes.c_uint32
        api.GetFileVersionInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        api.GetFileVersionInfoW.restype = ctypes.c_int
        api.VerQueryValueW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                       ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)]
        api.VerQueryValueW.restype = ctypes.c_int
        size = api.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buffer = ctypes.create_string_buffer(size)
        if not api.GetFileVersionInfoW(str(path), 0, size, buffer):
            return None
        value = ctypes.c_void_p()
        length = ctypes.c_uint()
        if not api.VerQueryValueW(buffer, "\\", ctypes.byref(value), ctypes.byref(length)) or not value.value:
            return None
        ms, ls = struct.unpack_from("<II", ctypes.string_at(value.value, 16), 8)
        return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
    except Exception:
        return None


def _version_via_pefile(path: Path) -> Optional[str]:
    try:
        import pefile  # optional
    except Exception:
        return None
    try:
        pe = pefile.PE(str(path), fast_load=True)
        try:
            pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
            for info in getattr(pe, "VS_FIXEDFILEINFO", None) or []:
                ms, ls = info.FileVersionMS, info.FileVersionLS
                return f"{ms >> 16}.{ms & 0xFFFF}.{ls >> 16}.{ls & 0xFFFF}"
        finally:
            pe.close()
    except Exception:
        return None
    return None


def file_version(path: Path) -> Optional[str]:
    """Windows FileVersion (a.b.c.d) via version.dll, falling back to pefile."""
    path = Path(path)
    if not path.is_file():
        return None
    return _version_via_ctypes(path) or _version_via_pefile(path)


def dll_info(path: Path) -> Optional[DllInfo]:
    path = Path(path)
    if not path.is_file():
        return None
    machine = pe_machine(path)
    return DllInfo(path=path, arch=machine_bits(machine), file_version=file_version(path), machine=machine)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
def _canon_roots() -> list[Path]:
    roots: list[Path] = []
    for env_name, fallback in (("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                               ("ProgramFiles", r"C:\Program Files"),
                               ("ProgramW6432", r"C:\Program Files")):
        base = Path(os.environ.get(env_name) or fallback) / "Canon"
        if base not in roots and base.is_dir():
            roots.append(base)
    return roots


def _registry_install_locations(keyword: str) -> list[Path]:
    """Uninstall-key InstallLocation values whose DisplayName contains keyword (best effort)."""
    if os.name != "nt":
        return []
    try:
        import winreg
    except Exception:
        return []
    found: list[Path] = []
    subkeys = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
               r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for sub in subkeys:
            try:
                key = winreg.OpenKey(hive, sub)
            except OSError:
                continue
            with key:
                index = 0
                while True:
                    try:
                        name = winreg.EnumKey(key, index)
                    except OSError:
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(key, name) as item:
                            display = str(winreg.QueryValueEx(item, "DisplayName")[0])
                            if keyword.lower() not in display.lower():
                                continue
                            location = str(winreg.QueryValueEx(item, "InstallLocation")[0]).strip().strip('"')
                            if location:
                                path = Path(location)
                                if path not in found:
                                    found.append(path)
                    except OSError:
                        continue
    return found


def _bounded_glob(root: Path, name: str) -> Iterable[Path]:
    try:
        for hit in root.glob(f"**/{name}"):
            try:
                if len(hit.parent.relative_to(root).parts) <= _MAX_GLOB_DEPTH:
                    yield hit
            except ValueError:
                continue
    except OSError:
        return


def _eu3_from_dir(candidate: Path) -> Optional[Eu3Info]:
    candidate = Path(candidate)
    for root in (candidate, candidate / "EU3"):
        exe = root / EU3_EXE_NAME
        if exe.is_file():
            return Eu3Info(root=root, exe=exe, version=file_version(exe),
                           edscfparse=dll_info(root / EDSCFPARSE_NAME))
    return None


def discover_eu3(manual: Optional[os.PathLike] = None) -> Optional[Eu3Info]:
    candidates: list[Path] = []
    for value in (manual, os.environ.get(ENV_EU3_DIR), os.environ.get(_LEGACY_ENV_EU3_DIR)):
        if value:
            candidates.append(Path(value))
    for root in _canon_roots():
        candidates.append(root / "EOS Utility" / "EU3")
    candidates.extend(_registry_install_locations("EOS Utility"))
    for candidate in candidates:
        found = _eu3_from_dir(candidate)
        if found:
            return found
    for root in _canon_roots():
        for exe in _bounded_glob(root, EU3_EXE_NAME):
            found = _eu3_from_dir(exe.parent)
            if found:
                return found
    return None


def _pse_from_dir(candidate: Path) -> Optional[PseInfo]:
    candidate = Path(candidate)
    exe = candidate / PSE_EXE_NAME
    if not exe.is_file():
        return None
    dll_path = candidate / EDSCFPARSE_NAME
    if not dll_path.is_file():
        alt = candidate / "DPP4Lib" / EDSCFPARSE_NAME
        dll_path = alt if alt.is_file() else dll_path
    return PseInfo(root=candidate, exe=exe, version=file_version(exe), edscfparse=dll_info(dll_path))


def discover_pse(manual: Optional[os.PathLike] = None) -> Optional[PseInfo]:
    candidates: list[Path] = []
    for value in (manual, os.environ.get(ENV_PSE_DIR), os.environ.get(_LEGACY_ENV_PSE_DIR)):
        if value:
            candidates.append(Path(value))
    for root in _canon_roots():
        candidates.append(root / "Picture Style Editor")
    candidates.extend(_registry_install_locations("Picture Style Editor"))
    for candidate in candidates:
        found = _pse_from_dir(candidate)
        if found:
            return found
    for root in _canon_roots():
        for exe in _bounded_glob(root, PSE_EXE_NAME):
            found = _pse_from_dir(exe.parent)
            if found:
                return found
    return None


def detect_environment() -> CanonEnvironment:
    return CanonEnvironment(eu3=discover_eu3(), pse=discover_pse())


discover_canon_environment = detect_environment


def process_bits() -> int:
    return struct.calcsize("P") * 8


if __name__ == "__main__":  # developer probe only
    import json
    print(json.dumps(detect_environment().to_dict(), indent=2, ensure_ascii=False))
    print("python", sys.version.split()[0], process_bits(), "bit")
