"""Build and audit the standalone Track B (AI Agent PF3 Creation Kit) ZIP release.

Usage (from repository root or template/_work/scripts):
    python template/_work/scripts/build_track_b_release.py
    python template/_work/scripts/build_track_b_release.py --audit-only
    python template/_work/scripts/build_track_b_release.py --output dist/custom.zip

Guarantees (docs/product-direction.md §4.1 & §6.2 B4):
  - Bundles ONLY Track B documents (AGENTS.md is the single agent entry document), skills, template docs + Hald pair,
    scripts, tests, vendor wrappers, setup.ps1 and release_assets_sha256.json.
  - Always ships the attribution notices: THIRD_PARTY_NOTICES.md (root) and template/_work/vendor/NOTICE.md
    (vendor modules are based on LvClFER/Lut-to-Canon-Picture-Style); both are required entries.
  - Template photos: exactly the bundled baseline set (BASELINE_IDS: RAW + sidecars, DPP4Lib renders, aligned Adobe
    reference caches) plus HaldCLUT_AdobeStandard.tif. Any other RAW / sidecar / TIFF export, the large
    <ID>_AdobeStandard.tif release assets and <ID>_AdobeStandard.CR3 copies (setup.ps1 restores both), target exports,
    other renders/caches and PF3 files (bases or outputs) are never packaged; other _work output folders ship as
    .gitkeep only.
  - Excludes Track A EXE/app/, legacy studio/, camera-register/, Canon binaries/profiles (*.dll, *.icc, *.icm, *.bin),
    PF3 (*.pf3), dumps, virtual environments, caches/logs and local files.
  - Scans all packaged text files for personal absolute paths and commercial preset brand names.
  - Writes atomically (.partial -> os.replace) and saves dist/track_b_packaging_audit.json.
  - Exit code 1 if any audit violation or missing required entry is detected.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import Iterable

SCRIPT_DIR = Path(__file__).resolve().parent
WORK_DIR = SCRIPT_DIR.parent
TEMPLATE_DIR = WORK_DIR.parent
REPO_ROOT = TEMPLATE_DIR.parent

DEFAULT_DIST_DIR = REPO_ROOT / "dist"
DEFAULT_ZIP_NAME = "canon-pf3-track-b.zip"
DEFAULT_AUDIT_NAME = "track_b_packaging_audit.json"

# Exact root-level files included in Track B standalone ZIP.
ROOT_FILES = (
    "AGENTS.md",  # the single agent entry document for every coding agent
    "README.md",
    "THIRD_PARTY_NOTICES.md",  # upstream attribution + third-party licenses (required)
    "setup.ps1",
    "release_assets_sha256.json",
    ".gitignore",
    ".gitattributes",
)

DOC_FILES = (
    "docs/product-direction.md",
)

SKILL_FILES = (
    "skills/canon-pf3-lut-workflow/SKILL.md",
)

# Bundled baseline photo set: template/<ID>.CR3 + sidecars, DPP4Lib renders and aligned Adobe Standard references.
# Additional user RAWs are discovered at runtime (common.discover_images) but never packaged.
BASELINE_IDS = ("01_flowers", "02_sky_tree")
BASELINE_RENDER_STYLES = ("Standard", "Neutral", "Faithful")
BASELINE_TEMPLATE_FILES = tuple(
    f"template/{i}{suffix}" for i in BASELINE_IDS for suffix in (".CR3", ".xmp", "_AdobeStandard.xmp")
) + ("template/HaldCLUT_AdobeStandard.tif",)
BASELINE_RENDER_FILES = tuple(
    f"template/_work/renders/{i}_{style}.png" for i in BASELINE_IDS for style in BASELINE_RENDER_STYLES
)
BASELINE_ALIGNED_FILES = tuple(
    f"template/_work/cache/aligned/{i}_adobe{tail}.npy" for i in BASELINE_IDS for tail in ("", "_theta")
)
BASELINE_ENTRIES = BASELINE_TEMPLATE_FILES + BASELINE_RENDER_FILES + BASELINE_ALIGNED_FILES
_BASELINE_LOWER = frozenset(e.lower() for e in BASELINE_ENTRIES)

# Minimum contract entries that MUST exist in every Track B ZIP.
REQUIRED_ENTRIES = (
    "AGENTS.md",
    "THIRD_PARTY_NOTICES.md",
    "setup.ps1",
    "release_assets_sha256.json",
    "docs/product-direction.md",
    "skills/canon-pf3-lut-workflow/SKILL.md",
    "template/README.md",
    "template/HaldCLUT_Identity.png",
    "template/_work/requirements.txt",
    "template/_work/scripts/common.py",
    "template/_work/scripts/check_env.py",
    "template/_work/scripts/render_bases.py",
    "template/_work/scripts/build_T.py",
    "template/_work/scripts/xmp_profile.py",
    "template/_work/scripts/build_lut.py",
    "template/_work/scripts/build_pf3.py",
    "template/_work/scripts/check_pf3.py",
    "template/_work/scripts/validate_for_camera.py",
    "template/_work/vendor/canon_engine.py",
    "template/_work/vendor/NOTICE.md",
    "template/_work/ref_pf3/.gitkeep",
) + BASELINE_ENTRIES

# Non-photo files allowed directly in template/ besides the baseline set (other user inputs stay local).
TEMPLATE_ROOT_FILES = {"readme.md", "haldclut_identity.png"}
# AGENTS.md is the only agent entry document; per-agent duplicates would drift from it.
DUPLICATE_AGENT_DOCS = {"claude.md"}
# Template-root files with a specific audit reason (checked after the baseline allow-list).
RELEASE_ASSET_RE = re.compile(r".+_adobestandard\.(tif|tiff|cr2|cr3)")
TARGET_EXPORT_RE = re.compile(r".+\.(tif|tiff|acr)")

# Forbidden path / file rules inside Track B ZIP.
FORBIDDEN_TOP_DIRS = {"app", "studio", "camera-register", "dist", ".git", ".claude", ".setup_download"}
FORBIDDEN_DIR_SEGMENTS = {".venv", "venv", "__pycache__", ".pytest_cache"}
FORBIDDEN_SUFFIXES = {
    ".dll": "canon_or_native_dll",
    ".exe": "track_a_or_binary_exe",
    ".icc": "canon_color_profile",
    ".icm": "canon_color_profile",
    ".bin": "binary_blob",
    ".dmp": "crash_dump",
    ".pf3": "pf3_file",
    ".cr2": "camera_raw",
    ".cr3": "camera_raw",
    ".crw": "camera_raw",
    ".tif": "image_export",
    ".tiff": "image_export",
    ".npy": "derived_cache",
    ".pyc": "python_bytecode",
    ".pyo": "python_bytecode",
    ".lnk": "windows_shortcut",
}
FORBIDDEN_BASENAMES = {"thumbs.db", "desktop.ini", ".ds_store"}

# _work subdirs where ONLY .gitkeep is allowed inside a clean release package.
EMPTY_WORK_SUBDIRS = ("logs", "pack_src", "pf3", "ref_pf2", "ref_pf3", "renders", "reports", "studio_root")
EMPTY_CACHE_SUBDIRS = ("aligned",)

# Personal PC paths that must never leak into Track B text files (user profile paths of any account,
# placeholders such as C:\Users\<계정>\ or %USERPROFILE% are fine).
PERSONAL_PATH_PATTERNS = (
    re.compile(r"[A-Za-z]:\\Users\\(?![<%{$])[^\\\s\"'<>`|]+\\", re.IGNORECASE),
    re.compile(r"/Users/(?![<%{$])[^/\s\"'<>`|]+/"),
)
# Commercial preset-pack brand names: style names, file names, docs and reports use the user's own style name.
BRAND_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9])R[N]I(?![A-Za-z0-9])"),
    re.compile(r"R[e]ally[\s_-]*N[i]ce[\s_-]*I[m]ages", re.IGNORECASE),
)
TEXT_SCAN_SUFFIXES = {".py", ".md", ".ps1", ".json", ".txt", ".yml", ".yaml", ".bat"}


def _norm(rel: str) -> str:
    return str(rel).replace("\\", "/").lstrip("/")


def classify_track_b_entry(entry: str) -> str | None:
    """Return a violation rule name if ``entry`` must not be inside a Track B ZIP."""
    norm = _norm(entry)
    if not norm:
        return None
    lower = norm.lower()
    parts = [p for p in lower.split("/") if p]
    if not parts:
        return None
    name = parts[-1]

    if parts[0] in FORBIDDEN_TOP_DIRS:
        return f"forbidden_dir:{parts[0]}"
    if FORBIDDEN_DIR_SEGMENTS.intersection(parts):
        return "ephemeral_env_or_cache"
    if name in FORBIDDEN_BASENAMES:
        return "os_junk"
    if name in DUPLICATE_AGENT_DOCS:
        return "duplicate_agent_entry_doc"
    if any(p.search(norm) for p in BRAND_PATTERNS):
        return "brand_name_in_path"

    # Template-specific hygiene rules (checked before generic suffixes so the reason is specific)
    if len(parts) >= 2 and parts[0] == "template":
        if lower in _BASELINE_LOWER:
            return None
        if len(parts) == 2 and name not in TEMPLATE_ROOT_FILES:
            if RELEASE_ASSET_RE.fullmatch(name):
                return "release_asset_or_copy"
            if TARGET_EXPORT_RE.fullmatch(name):
                return "user_target_export"
            return "user_input_file"
        if any(seg.endswith("_pf3_pack") for seg in parts[1:]):
            return "user_pack_output"
        if len(parts) >= 4 and parts[1] == "_work":
            sub = parts[2]
            if sub in EMPTY_WORK_SUBDIRS and name != ".gitkeep":
                return f"ephemeral_work_output:{sub}"
            if sub == "cache":
                if len(parts) == 5 and parts[3] in EMPTY_CACHE_SUBDIRS and name == ".gitkeep":
                    return None
                return "ephemeral_work_cache"

    suffix = os.path.splitext(name)[1]
    if suffix in FORBIDDEN_SUFFIXES:
        return FORBIDDEN_SUFFIXES[suffix]
    return None


def audit_track_b_entries(entries: Iterable[str]) -> list[dict]:
    violations: list[dict] = []
    seen: set[str] = set()
    for entry in entries:
        norm = _norm(entry)
        rule = classify_track_b_entry(norm)
        if rule and norm not in seen:
            seen.add(norm)
            violations.append({"entry": norm, "rule": rule})
    return violations


def _scan(rel_path: str, text: str, patterns) -> list[dict]:
    hits: list[dict] = []
    norm = _norm(rel_path)
    for lineno, line in enumerate(text.splitlines(), start=1):
        for pat in patterns:
            if pat.search(line):
                hits.append({
                    "entry": norm,
                    "line": lineno,
                    "pattern": pat.pattern,
                    "snippet": line.strip()[:160],
                })
    return hits


def scan_text_for_personal_paths(rel_path: str, text: str) -> list[dict]:
    return _scan(rel_path, text, PERSONAL_PATH_PATTERNS)


def scan_text_for_brand_names(rel_path: str, text: str) -> list[dict]:
    return _scan(rel_path, text, BRAND_PATTERNS)


def collect_track_b_files(repo_root: Path = REPO_ROOT) -> list[tuple[Path, str]]:
    """Collect (abs_path, arcname) pairs belonging to the Track B standalone package."""
    collected: list[tuple[Path, str]] = []
    seen_arcs: set[str] = set()

    def add_file(path: Path, arc: str) -> None:
        norm = _norm(arc)
        if norm in seen_arcs:
            return
        if classify_track_b_entry(norm) is not None:
            return
        seen_arcs.add(norm)
        collected.append((path, norm))

    for rel in ROOT_FILES + DOC_FILES + SKILL_FILES:
        p = repo_root / rel
        if p.is_file():
            add_file(p, rel)

    tmpl_dir = repo_root / "template"
    if tmpl_dir.is_dir():
        for root, dirs, files in os.walk(tmpl_dir):
            root_path = Path(root)
            rel_dir = root_path.relative_to(repo_root)
            # Prune forbidden / ephemeral directories early
            pruned = []
            for d in sorted(dirs):
                d_lower = d.lower()
                if d_lower in FORBIDDEN_DIR_SEGMENTS or d_lower.endswith("_pf3_pack"):
                    continue
                if rel_dir.as_posix() == "template/_work/cache" and d_lower not in EMPTY_CACHE_SUBDIRS:
                    continue
                pruned.append(d)
            dirs[:] = pruned

            for fname in sorted(files):
                fpath = root_path / fname
                add_file(fpath, fpath.relative_to(repo_root).as_posix())

    collected.sort(key=lambda item: item[1])
    return collected


def audit_zip_file(zip_path: Path, repo_root: Path = REPO_ROOT) -> dict:
    """Audit an existing Track B ZIP archive for hygiene, required entries, personal paths and brand names."""
    if not zip_path.is_file():
        return {"ok": False, "error": f"ZIP 파일 없음: {zip_path}"}

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = [_norm(info.filename) for info in zf.infolist() if not info.is_dir()]
        violations = audit_track_b_entries(names)
        name_set = set(names)
        missing = [req for req in REQUIRED_ENTRIES if req not in name_set]

        personal_hits: list[dict] = []
        brand_hits: list[dict] = []
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = _norm(info.filename)
            if os.path.splitext(norm)[1].lower() in TEXT_SCAN_SUFFIXES:
                # This packager holds the pattern definitions themselves.
                if norm == "template/_work/scripts/build_track_b_release.py":
                    continue
                try:
                    content = zf.read(info.filename).decode("utf-8", errors="replace")
                except Exception:
                    continue
                personal_hits.extend(scan_text_for_personal_paths(norm, content))
                brand_hits.extend(scan_text_for_brand_names(norm, content))

    sha256 = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    # Cross-check Track A EXE audit if present in the repo.
    track_a_audit_path = repo_root / "app" / "build" / "packaging_audit.json"
    track_a_status = None
    if track_a_audit_path.is_file():
        try:
            a_data = json.loads(track_a_audit_path.read_text(encoding="utf-8"))
            track_a_status = {
                "audit_file": str(track_a_audit_path.relative_to(repo_root)).replace("\\", "/"),
                "ok": bool(a_data.get("ok")),
                "track_b_violations": [
                    v for v in a_data.get("violations", []) if v.get("rule") == "track_b"
                ],
            }
        except Exception as exc:
            track_a_status = {"ok": False, "error": str(exc)}

    ok = not violations and not missing and not personal_hits and not brand_hits
    if track_a_status is not None and not track_a_status.get("ok", False):
        ok = False

    return {
        "ok": ok,
        "zip_path": str(zip_path),
        "zip_size_bytes": zip_path.stat().st_size,
        "zip_sha256": sha256,
        "entry_count": len(names),
        "violations": violations,
        "required_entries_missing": missing,
        "personal_path_hits": personal_hits,
        "brand_name_hits": brand_hits,
        "track_a_separation": track_a_status,
    }


def build_track_b_zip(
    output_zip: Path | None = None,
    audit_json: Path | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict:
    """Build the Track B ZIP atomically and run full packaging audit."""
    out_zip = Path(output_zip) if output_zip else (repo_root / "dist" / DEFAULT_ZIP_NAME)
    out_audit = Path(audit_json) if audit_json else (out_zip.parent / DEFAULT_AUDIT_NAME)
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    files = collect_track_b_files(repo_root=repo_root)
    if not files:
        raise RuntimeError("Track B 패키지에 포함할 파일을 찾지 못했습니다.")

    partial = out_zip.with_suffix(out_zip.suffix + ".partial")
    if partial.exists():
        partial.unlink()
    try:
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for abs_path, arcname in files:
                zf.write(abs_path, arcname=arcname)
        os.replace(partial, out_zip)
    finally:
        if partial.exists():
            partial.unlink()

    report = audit_zip_file(out_zip, repo_root=repo_root)
    audit_partial = out_audit.with_suffix(out_audit.suffix + ".partial")
    audit_partial.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(audit_partial, out_audit)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and audit standalone Track B ZIP release.")
    parser.add_argument("--output", type=Path, default=DEFAULT_DIST_DIR / DEFAULT_ZIP_NAME, help="Output ZIP path")
    parser.add_argument("--audit-json", type=Path, default=None, help="Audit JSON output path")
    parser.add_argument("--audit-only", action="store_true", help="Audit an existing ZIP without rebuilding")
    args = parser.parse_args(argv)

    if args.audit_only:
        report = audit_zip_file(args.output, repo_root=REPO_ROOT)
    else:
        report = build_track_b_zip(
            output_zip=args.output,
            audit_json=args.audit_json,
            repo_root=REPO_ROOT,
        )

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
