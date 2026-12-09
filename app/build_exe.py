"""Build the single-file Windows EXE and audit what went into it.

Usage (from the repository root):
    python app/build_exe.py              # PyInstaller build + audit
    python app/build_exe.py --audit-only # audit an existing app/build + app/dist

The audit fails (exit 1) when any Canon DLL, picture style (.pf3/.pf2), colour
profile (.icc/.icm), camera RAW (.cr2/.cr3/.crw), commercial preset brand name,
Track B document or excluded studio module is found in the bundle, when a required
entry (the THIRD_PARTY_NOTICES.md attribution notice) is missing, or when there is
nothing to audit. Result: app/build/packaging_audit.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

APP_DIR = Path(__file__).resolve().parent
REPO_ROOT = APP_DIR.parent
EXE_NAME = "BetterPictureStyle"
DIST_DIR = APP_DIR / "dist"
BUILD_DIR = APP_DIR / "build"
AUDIT_FILE = "packaging_audit.json"

CAMERA_INSTALL_DIR = REPO_ROOT / "studio" / "camera_install"
CAMERA_INSTALL_FILES = ("__init__.py", "eos_hook.py", "rp_payload.py", "rp_assets.py",
                        "dynamic_camera_agent.js")
# Attribution / third-party notice bundled at the EXE root (read via app.core.resources.notices_path()).
NOTICES_SRC = REPO_ROOT / "THIRD_PARTY_NOTICES.md"
REQUIRED_BUNDLE_ENTRIES = ("THIRD_PARTY_NOTICES.md",)

EXCLUDED_MODULES = (
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebChannel", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtQml",
    "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtDesigner", "PySide6.QtSql",
    "PySide6.QtTest", "scipy", "matplotlib", "tkinter",
    # Track B / legacy studio modules must never be pulled in.
    "canon_style_studio", "canon_dpp_worker", "canon_engine", "canon_runtime",
    "camera_install.direct_edsdk", "camera_install.ui",
)
HIDDEN_IMPORTS = ("app.ui.main_window", "frida", "_frida", "unicodedata", "hashlib")

# ---------------------------------------------------------------------------
# Audit rules
# ---------------------------------------------------------------------------
# Python/Qt runtime DLLs are expected in the bundle; any DLL named like a Canon library or located
# under a "Canon" install folder is not.
CANON_DLL_KEYS = ("edscfparse", "edsdk", "dppcore", "dpp4lib", "edsimage")
CANON_DIR_SEGMENT = "canon"
FORBIDDEN_SUFFIXES = {".pf3": "canon_style", ".pf2": "canon_style",
                      ".icc": "color_profile", ".icm": "color_profile",
                      ".cr3": "raw_image", ".cr2": "raw_image", ".crw": "raw_image"}
# Commercial preset-pack brand names never appear in bundle entries, sources or docs.
BRAND_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])R[N]I(?![A-Za-z0-9])"),
    re.compile(r"R[e]ally[\s_-]*N[i]ce[\s_-]*I[m]ages", re.IGNORECASE),
)
TRACK_B_NAMES = {"agents.md", "claude.md", "skill.md", "setup.ps1"}
TRACK_B_DIRS = {"template", "skills"}
STUDIO_NAMES = {"canon_style_studio.py", "canon_dpp_worker.py", "canon_engine.py", "canon_runtime.py",
                "direct_edsdk.py", "canon_style_studio", "canon_dpp_worker", "canon_engine",
                "canon_runtime", "camera_install.direct_edsdk", "camera_install.ui"}
STUDIO_DIRS = {"app_data"}


def _normalize(entry: str) -> str:
    return str(entry).replace("\\\\", "/").replace("\\", "/").strip()


def classify_entry(entry: str) -> str | None:
    """Rule name when ``entry`` (bundle path, source path or module name) is forbidden."""
    norm = _normalize(entry)
    if not norm:
        return None
    lower = norm.lower()
    parts = [p for p in lower.split("/") if p]
    name = parts[-1] if parts else lower
    if any(p.search(norm) for p in BRAND_PATTERNS):
        return "brand_name"
    if name.endswith(".dll") and (any(key in name for key in CANON_DLL_KEYS)
                                  or CANON_DIR_SEGMENT in parts[:-1]):
        return "canon_dll"
    suffix = os.path.splitext(name)[1]
    if suffix in FORBIDDEN_SUFFIXES:
        return FORBIDDEN_SUFFIXES[suffix]
    if name in TRACK_B_NAMES or TRACK_B_DIRS.intersection(parts[:-1] or []) or name in TRACK_B_DIRS:
        return "track_b"
    if name in STUDIO_NAMES or "camera_install/ui.py" in lower or STUDIO_DIRS.intersection(parts):
        return "studio_module"
    return None


def audit_entries(entries: Iterable[str]) -> list[dict]:
    violations, seen = [], set()
    for entry in entries:
        rule = classify_entry(entry)
        key = _normalize(entry)
        if rule and key not in seen:
            seen.add(key)
            violations.append({"entry": key, "rule": rule})
    return violations


_TOC_STRING = re.compile(r"'((?:[^'\\]|\\.)*)'|\"((?:[^\"\\]|\\.)*)\"")


def entries_from_toc_files(build_dir: Path) -> list[str]:
    """String literals from PyInstaller TOC files that describe bundled content."""
    out: list[str] = []
    for toc in sorted(Path(build_dir).rglob("*.toc")):
        if toc.name.startswith("Analysis"):
            continue  # inputs/options, not bundle contents
        try:
            text = toc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _TOC_STRING.finditer(text):
            out.append(match.group(1) if match.group(1) is not None else match.group(2))
    return out


def entries_from_exe(exe: Path) -> list[str]:
    """Names inside the one-file archive (and its PYZ), when PyInstaller is importable."""
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except Exception:  # noqa: BLE001
        return []
    names: list[str] = []
    try:
        reader = CArchiveReader(str(exe))
        toc = reader.toc
        names.extend(toc.keys() if isinstance(toc, dict) else (item[-1] for item in toc))
        for name in list(names):
            if name.lower().endswith(".pyz") or name == "PYZ-00.pyz":
                try:
                    pyz = reader.open_embedded_archive(name)
                    names.extend(pyz.toc.keys() if isinstance(pyz.toc, dict) else [])
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001
        return names
    return [str(n) for n in names]


def missing_required_entries(entries: Iterable[str]) -> list[str]:
    """Required bundle entries (bundle-root relative) not found among ``entries``."""
    present = {_normalize(e).lower() for e in entries}
    return [req for req in REQUIRED_BUNDLE_ENTRIES if req.lower() not in present]


def audit_build(dist_dir: Path = DIST_DIR, build_dir: Path = BUILD_DIR) -> dict:
    dist_dir, build_dir = Path(dist_dir), Path(build_dir)
    entries: list[str] = []
    sources: list[str] = []
    if dist_dir.is_dir():
        for path in sorted(dist_dir.rglob("*")):
            if path.is_file():
                entries.append(str(path.relative_to(dist_dir)))
                if path.suffix.lower() == ".exe":
                    inner = entries_from_exe(path)
                    if inner:
                        sources.append(f"exe:{path.name}")
                        entries.extend(inner)
        sources.append("dist")
    toc_entries = entries_from_toc_files(build_dir) if build_dir.is_dir() else []
    if toc_entries:
        sources.append("toc")
        entries.extend(toc_entries)
    violations = audit_entries(entries)
    missing = missing_required_entries(entries)
    result = {
        "exe": str((dist_dir / f"{EXE_NAME}.exe").relative_to(REPO_ROOT))
        if (dist_dir / f"{EXE_NAME}.exe").is_file() and dist_dir.is_relative_to(REPO_ROOT) else None,
        "sources": sources,
        "entry_count": len(entries),
        "violations": violations,
        "required_entries_missing": missing,
        "ok": bool(entries) and not violations and not missing,
    }
    try:
        build_dir.mkdir(parents=True, exist_ok=True)
        (build_dir / AUDIT_FILE).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError as exc:
        print(f"warning: could not write audit file: {exc}", file=sys.stderr)
    return result


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------
def _add_data(src: Path, dest: str) -> list[str]:
    return ["--add-data", f"{src}{os.pathsep}{dest}"]


def pyinstaller_args() -> list[str]:
    args = [
        str(APP_DIR / "main.py"),
        "--onefile", "--windowed", "--noconfirm", "--clean",
        "--name", EXE_NAME,
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR),
        "--specpath", str(BUILD_DIR),
        "--paths", str(REPO_ROOT),
    ]
    icon = APP_DIR / "assets" / "app_icon.ico"
    if icon.is_file():
        args += ["--icon", str(icon)] + _add_data(icon, "app/assets")
    for sample in sorted((APP_DIR / "assets" / "samples").glob("sample_*.jpg")):
        args += _add_data(sample, "app/assets/samples")
    for name in CAMERA_INSTALL_FILES:
        src = CAMERA_INSTALL_DIR / name
        if not src.is_file():
            raise SystemExit(f"missing registration file: {src.relative_to(REPO_ROOT)}")
        args += _add_data(src, "camera_install")   # loaded from source at runtime (resources.py)
    if not NOTICES_SRC.is_file():
        raise SystemExit(f"missing attribution notice: {NOTICES_SRC.relative_to(REPO_ROOT)}")
    args += _add_data(NOTICES_SRC, ".")             # resources.notices_path() -> bundle root
    for module in HIDDEN_IMPORTS:
        args += ["--hidden-import", module]
    for module in EXCLUDED_MODULES:
        args += ["--exclude-module", module]
    return args


def build() -> int:
    command = [sys.executable, "-m", "PyInstaller", *pyinstaller_args()]
    print("running:", " ".join(command[:4]), "…")
    result = subprocess.run(command, cwd=str(REPO_ROOT))
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--audit-only", action="store_true", help="skip PyInstaller, audit existing output")
    args = parser.parse_args(argv)
    if not args.audit_only:
        code = build()
        if code != 0:
            print(f"PyInstaller failed with exit code {code}", file=sys.stderr)
            return code
    result = audit_build(DIST_DIR, BUILD_DIR)
    for item in result["violations"]:
        print(f"FORBIDDEN [{item['rule']}]: {item['entry']}", file=sys.stderr)
    for entry in result["required_entries_missing"]:
        print(f"MISSING required bundle entry: {entry}", file=sys.stderr)
    if not result["entry_count"]:
        print("nothing to audit: build output not found", file=sys.stderr)
    print(f"audit {'PASSED' if result['ok'] else 'FAILED'}: {result['entry_count']} entries, "
          f"{len(result['violations'])} violations -> {BUILD_DIR / AUDIT_FILE}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
