"""Shared paths / naming for the PF3 template.

The template ships with a 2-photo baseline set (01_flowers, 02_sky_tree: RAW + sidecars, DPP4Lib renders and aligned
Adobe Standard caches, plus HaldCLUT_AdobeStandard.tif). Every Canon RAW in the template root becomes one image <ID>
(= file name without extension) through discover_images(): nothing is hard-coded, so users may add their own RAWs next to
the baseline pair or replace it (2+ images enable the leave-one-out check in build_lut.py).

Naming (template root = _work/..):
  <ID>.CR3 | <ID>.CR2               Canon RAW: bundled baseline or user-added (never modified)    -> raw()
  <ID>.xmp                          Lightroom sidecar of <ID>.<raw>: lens profile / sharpening /
                                    lateral CA / colour NR all 0 (CORR_ZERO)                      -> xmp_base()
  <ID>_AdobeStandard.tif            Adobe Standard reference export of <ID> (no preset, CORR_ZERO) -> tif_adobe()
                                    (baseline pair: release asset restored by setup.ps1)
  <ID>_AdobeStandard.xmp            optional sidecar of the reference (used when the TIFF has no develop XMP)
  <ID>.tif (+ .acr opt.)            NEW preset target export (per look), CORR_KEYS must be 0     -> tif_target()
  HaldCLUT_Identity.png             pure identity Hald (Level 8, input for Lightroom)              -> HALD_IDENTITY
  HaldCLUT_AdobeStandard.tif        identity Hald exported from Lightroom/ACR without preset (bundled) -> HALD_ADOBE
  HaldCLUT_Identity.tif             identity Hald exported with the NEW preset (per look)          -> HALD_TARGET

PF3 base template (434,511 B): ref_pf3/PSE_Standard.pf3 when the user saved one from their own Picture Style Editor,
otherwise ref_pf3/runtime_Standard.pf3, generated locally through the installed EdsCFParse.dll (resolve_base_pf3).

Scripts never write outside _work (pack.py is the only exception: ROOT/<STYLE>_PF3_Pack)."""
import os, sys, struct
sys.dont_write_bytecode = True
WORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("CANON_STYLE_STUDIO_PORTABLE_ROOT", os.path.join(WORK, "studio_root"))
sys.path.insert(0, os.path.join(WORK, "vendor"))
from functools import lru_cache as _lru_cache
from pathlib import Path

WORK = Path(WORK); ROOT = WORK.parent

# ---------------------------------------------------------------------------------------------------------------
# Image discovery: every Canon RAW in the template root (reference copies named *_AdobeStandard.* are skipped).
RAW_SUFFIXES = (".cr3", ".cr2")
REF_TAG = "_AdobeStandard"
# Bundled baseline photos (tracked RAW + sidecars, renders/<ID>_*.png, cache/aligned/<ID>_adobe*.npy; the large
# <ID>_AdobeStandard.tif references are release assets listed in release_assets_sha256.json). Informational only:
# discovery below treats them like any other RAW, so they can be complemented or replaced by the user's own photos.
BASELINE_IDS = ("01_flowers", "02_sky_tree")


def discover_images(root=None):
    """Sorted <ID> list of the Canon RAW files (*.CR3 / *.CR2) in `root` (default: template root)."""
    root = Path(root) if root is not None else ROOT
    if not root.is_dir():
        return []
    ids = []
    for p in sorted(root.iterdir(), key=lambda q: q.name.lower()):
        if not p.is_file() or p.suffix.lower() not in RAW_SUFFIXES:
            continue
        if p.stem.lower().endswith(REF_TAG.lower()) or p.stem in ids:
            continue
        ids.append(p.stem)
    return ids


IMAGES = discover_images()

ONBOARDING = """template/ 에 Canon RAW 를 두고 기준 데이터를 준비하세요 (최초 1회, 룩과 무관하게 재사용).
  기본 기준 사진 2장(01_flowers, 02_sky_tree)은 RAW · 사이드카 · 렌더 · 정합 캐시까지 저장소에 함께 들어 있습니다
  (git 으로 복원 후 setup.ps1 실행). 아래는 직접 촬영한 RAW 를 추가하거나 기준 사진을 바꿀 때의 절차입니다.
  1) Canon RAW(.CR3 / .CR2)를 template/ 에 둡니다. 파일명(확장자 제외)이 <ID> 가 됩니다.
     다양한 색 · 하늘/녹지 · 명암 대비가 고루 담기도록 고르고, 파일명은 ASCII 를 권장합니다.
  2) Lightroom Classic / ACR 에서 각 RAW 를 Adobe Standard 프로필, 프리셋 없음,
     렌즈교정 · 선명하게 하기 · 색수차 제거 · 색상 노이즈 감소 = 0 으로 두고
     16-bit · Adobe RGB (1998) · 무압축 · 크롭/회전 없음 TIFF 로 내보내 <ID>_AdobeStandard.tif 로 저장합니다.
  3) (Hald 경로) HaldCLUT_AdobeStandard.tif 가 없으면 HaldCLUT_Identity.png 를 같은 조건 · 프리셋 없음으로 내보내 저장합니다.
  4) template/_work/scripts 에서:  render_bases.py  ->  prep_targets.py adobe  ->  register.py adobe
이후 룩마다 Lightroom 경로(<ID>.tif + HaldCLUT_Identity.tif) 또는 build_T.py --from-xmp=<PROFILE.xmp> 로 진행합니다."""


def require_images(purpose="", min_n=1):
    """Exit with the onboarding guide when fewer than `min_n` RAW images are available."""
    if len(IMAGES) >= min_n:
        return IMAGES
    head = f"{purpose}: " if purpose else ""
    need = f"Canon RAW {min_n}장 이상이 필요합니다 (현재 {len(IMAGES)}장)."
    sys.exit(f"{head}{need}\n\n{ONBOARDING}")


# Lightroom "detail/optics" settings that must NOT differ between the target photos and the look:
#   lens profile (vignetting/distortion), sharpening, lateral CA removal, colour noise reduction.
CORR_KEYS = ("LensProfileEnable", "Sharpness", "AutoLateralCA", "ColorNoiseReduction")
CORR_ZERO = {k: "0" for k in CORR_KEYS}                       # base <ID>.xmp, references and every target export

# Adobe-Standard references whose PIXELS were rendered with the lens profile ON. References are exported lens OFF
# (CORR_ZERO), so the set is empty and the M fit / photo pairs use the full frame:
#   * build_lut.py (M fit, Canon -> AdobeStd) masks r < LENS_ON_RMAX only for <ID>s listed here   (data.load -> valid_M)
#   * build_T.py   (photo pairs AdobeStd -> target) masks r < LENS_ON_RMAX where Adobe/target lens states differ
# Kept explicit (not derived from metadata) because it must describe the pixels in the aligned cache. check_env.py
# compares it with adobe_lens_detected(); if a reference is exported with LensProfileEnable=1, add its <ID>
# here and run  prep_targets.py adobe --force && register.py adobe --force
LENS_ON_ADOBE = set()
LENS_ON_RMAX = 0.62

# PF3 title (ASCII, <= 31 chars). Override per run:  set PF3_STYLE_NAME=MyFilm_v1
STYLE_NAME = os.environ.get("PF3_STYLE_NAME", "NewStyle")
STYLE_NAME_MAX = 31                  # PF3 title field 0x40001002 = 31 ASCII bytes + NUL
_WIN_INVALID_NAME_CHARS = set('<>:"/\\|?*')


def style_name_error(name):
    """None if `name` is a valid style name, else a Korean error message.
    Rules (AGENTS.md §1/§5): printable ASCII, 1..31 chars; it becomes a file and folder name
    (<NAME>_LUT.pf3, <NAME>_PF3_Pack), so path separators, Windows-invalid file name characters,
    leading/trailing spaces, a trailing dot and dot-only names are rejected."""
    if not isinstance(name, str) or not name:
        return "스타일 이름이 비어 있습니다 (--name=<STYLE> 또는 PF3_STYLE_NAME)"
    if not name.isascii() or any(not (0x20 <= ord(c) < 0x7F) for c in name):
        return f"스타일 이름은 출력 가능한 ASCII 문자만 쓸 수 있습니다: {name!r}"
    if len(name) > STYLE_NAME_MAX:
        return f"스타일 이름은 최대 {STYLE_NAME_MAX}자입니다 (현재 {len(name)}자): {name!r}"
    bad = sorted(set(name) & _WIN_INVALID_NAME_CHARS)
    if bad:
        return f"스타일 이름에 경로 구분자 · 파일 이름에 쓸 수 없는 문자 {''.join(bad)!r} 가 있습니다: {name!r}"
    if name != name.strip() or name.endswith(".") or not name.strip("."):
        return f"스타일 이름은 공백으로 시작 · 끝나거나 마침표로 끝날 수 없습니다: {name!r}"
    return None


def validate_style_name(name):
    """Return `name` if valid (style_name_error), else raise ValueError with the reason."""
    err = style_name_error(name)
    if err:
        raise ValueError(err)
    return name


def pf3_title(name, suffix=""):
    """(title, warning) for the internal PF3 title (31-byte field, never truncated).
    title = <name><suffix> (e.g. MyFilm_v1_LUT) when it fits, else the bare <name> with a WARN text; warning is None
    when the suffixed title fits. Invalid names (style_name_error, > 31 chars) raise ValueError."""
    validate_style_name(name)
    full = f"{name}{suffix}"
    if len(full) <= STYLE_NAME_MAX:
        return full, None
    return name, (f"WARN: PF3 내부 제목을 {name!r} 로 기록합니다: {full!r} 가 {len(full)}자로 "
                  f"{STYLE_NAME_MAX}바이트 제목 한도를 넘음 (잘라서 기록하지 않음; 파일명은 {full}.pf3 그대로)")


def discover_pse_dir() -> Path:
    """Resolve Canon Picture Style Editor directory via env var -> canon_runtime -> Program Files default."""
    for env_key in ("CANON_PSE_DIR", "CANON_STYLE_STUDIO_PSE_DIR"):
        raw_val = os.environ.get(env_key, "").strip()
        if raw_val:
            return Path(raw_val).expanduser()
    try:
        import canon_runtime
        found = canon_runtime.discover_pse()
        if found is not None:
            return found.pse_dir
    except Exception:
        pass
    for env_name, fallback in (("ProgramFiles", r"C:\Program Files"), ("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        cand = Path(os.environ.get(env_name, fallback)) / "Canon" / "Picture Style Editor"
        if cand.is_dir():
            return cand
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Canon" / "Picture Style Editor"


def discover_eds_dll(pse_dir: Path | None = None) -> Path:
    """Resolve EdsCFParse.dll inside the PSE directory (root or DPP4Lib fallback)."""
    base = Path(pse_dir) if pse_dir is not None else discover_pse_dir()
    primary = base / "EdsCFParse.dll"
    if primary.is_file():
        return primary
    alt = base / "DPP4Lib" / "EdsCFParse.dll"
    if alt.is_file():
        return alt
    return primary


def discover_register_cli() -> Path | None:
    """Resolve camera-register CLI script via CANON_REGISTER_CLI env var or repo-relative path."""
    raw_val = os.environ.get("CANON_REGISTER_CLI", "").strip()
    if raw_val:
        return Path(raw_val).expanduser()
    repo_rel = ROOT.parent / "camera-register" / "_scripts" / "register_pf3_cli.py"
    return repo_rel if repo_rel.is_file() else None


PSE_DIR = discover_pse_dir()
EDS_DLL = discover_eds_dll(PSE_DIR)
PF3_LUT_SIZE = 434_511

# ---------------------------------------------------------------------------------------------------------------
# PF3 base template. A Standard base saved from the user's own Picture Style Editor is used as-is when present;
# otherwise a Standard base with identity 33^3 tables is serialised locally by the installed EdsCFParse.dll
# (canon_engine.create_generated_base_pf3) and re-validated on every use.
REF_PF3_DIR = WORK / "ref_pf3"
USER_BASE_PF3 = REF_PF3_DIR / "PSE_Standard.pf3"
RUNTIME_BASE_PF3 = REF_PF3_DIR / "runtime_Standard.pf3"
BASE_STYLE = "Standard"


def resolve_base_pf3(create=True, dll=None):
    """Path of the 434,511 B base template: user base if present, else the locally generated runtime base.
    create=False only reports the path that would be used (no DLL call, nothing written)."""
    if USER_BASE_PF3.is_file():
        return USER_BASE_PF3
    if not create:
        return RUNTIME_BASE_PF3
    import canon_engine as E
    dll = Path(dll) if dll is not None else EDS_DLL
    if not dll.is_file():
        raise FileNotFoundError(f"EdsCFParse.dll 없음: {dll}  (Canon Picture Style Editor 설치 또는 CANON_PSE_DIR 지정)")
    if RUNTIME_BASE_PF3.is_file() and RUNTIME_BASE_PF3.stat().st_size == PF3_LUT_SIZE:
        try:
            E.validate_generated_base_pf3(dll, RUNTIME_BASE_PF3, BASE_STYLE)
            return RUNTIME_BASE_PF3
        except Exception:
            pass
    E.create_generated_base_pf3(dll, RUNTIME_BASE_PF3, BASE_STYLE)
    E.validate_generated_base_pf3(dll, RUNTIME_BASE_PF3, BASE_STYLE)
    return RUNTIME_BASE_PF3


CACHE = WORK / "cache"; RENDERS = WORK / "renders"; REPORTS = WORK / "reports"; PF3_DIR = WORK / "pf3"
ALIGNED = CACHE / "aligned"
T_PATH = CACHE / "G_T33.npy"             # T: AdobeStd -> target (33^3, sRGB-encoded domain)   (build_T.py)
LUT_PATH = CACHE / "lut_table33.npy"     # final 33^3 12-bit monotone LUT (Canon base -> target) (build_lut.py)

HALD_IDENTITY = ROOT / "HaldCLUT_Identity.png"         # pure identity Hald (Lightroom input)
HALD_ADOBE = ROOT / "HaldCLUT_AdobeStandard.tif"       # identity Hald, user's Lightroom export without preset
HALD_TARGET = ROOT / "HaldCLUT_Identity.tif"           # identity Hald, NEW preset export (per look)


def raw(i):
    """Existing RAW file of <ID> (.CR3 preferred, then .CR2); <ID>.CR3 if none exists yet."""
    for suf in (".CR3", ".CR2", ".cr3", ".cr2"):
        p = ROOT / f"{i}{suf}"
        if p.is_file():
            return p
    return ROOT / f"{i}.CR3"
def tif_target(i): return ROOT / f"{i}.tif"
def xmp_base(i): return ROOT / f"{i}.xmp"          # sidecar of <ID>.<raw> (CORR_ZERO); same file Lightroom updates
xmp_target = xmp_base                               # the target's sidecar is that same <ID>.xmp
def tif_adobe(i): return ROOT / f"{i}{REF_TAG}.tif"
def xmp_adobe(i): return ROOT / f"{i}{REF_TAG}.xmp"
def render_png(i, style="Standard"): return RENDERS / f"{i}_{style}.png"
def aligned_adobe(i): return ALIGNED / f"{i}_adobe.npy"
def target_cache(i, kind): return CACHE / "targets" / f"{i}_{kind}_linAdobe.npy"   # prep_targets.py output


TIFS = {"adobe": tif_adobe, "target": tif_target}   # cache kind -> source TIFF


def parse_kinds_args(prog, description, argv=None):
    """[adobe|target ...] [--force] of prep_targets.py / register.py; an unknown kind -> exit 2."""
    import argparse
    ap = argparse.ArgumentParser(prog=prog, allow_abbrev=False, description=description)
    ap.add_argument("kinds", nargs="*", metavar="KIND", help="adobe | target (default: target, + adobe if missing)")
    ap.add_argument("--force", action="store_true", help="rebuild even if up to date")
    a = ap.parse_args(argv)
    bad = [k for k in a.kinds if k not in TIFS]
    if bad:
        ap.error(f"알 수 없는 종류 {bad} (허용: {', '.join(TIFS)})")
    return a


# ---------------------------------------------------------------------------------------------------------------
# Source manifest (cache invalidation): cache/source_manifest.json records, for every derived output written by
# render_bases.py / prep_targets.py / register.py, the size + mtime_ns of each source it was derived from:
#   {"version": 1, "outputs": {"<output>": {"sources": {"<source>": {"size": int, "mtime_ns": int} | null}}}}
# Paths are relative to the template root (posix), absolute when outside it. An entry may instead carry
# "stale": "<reason>" when an upstream step regenerated its input.
#   strict=False (baseline / adobe outputs, renders): no entry or a missing source -> up to date (the repo ships
#                 renders/ and cache/aligned/<ID>_adobe.npy without entries, and their sources may be absent).
#   strict=True  (target outputs from the user's look export): no entry, a missing source or any difference -> stale.
SOURCE_MANIFEST_NAME = "source_manifest.json"


def source_manifest_path():
    return CACHE / SOURCE_MANIFEST_NAME


def _manifest_key(p):
    p = Path(p).resolve()
    try:
        return p.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def source_stamp(path):
    """{"size", "mtime_ns"} of an existing file, else None."""
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return {"size": int(st.st_size), "mtime_ns": int(st.st_mtime_ns)}


def load_source_manifest():
    import json
    try:
        with open(source_manifest_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("outputs"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"version": 1, "outputs": {}}


def _save_source_manifest(data):
    import json
    path = source_manifest_path(); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def cache_status(output, sources, strict):
    """(up_to_date: bool, reason: str) of `output` against its `sources` (see the manifest notes above)."""
    if not Path(output).exists():
        return False, "missing"
    entry = load_source_manifest()["outputs"].get(_manifest_key(output))
    if entry is None:
        return (False, "no source record") if strict else (True, "no source record (baseline)")
    if entry.get("stale"):
        return False, f"stale ({entry['stale']})"
    rec = entry.get("sources") or {}
    for src in sources:
        key = _manifest_key(src); cur = source_stamp(src); old = rec.get(key)
        if cur is None:
            if strict: return False, f"source missing: {Path(src).name}"
            continue
        if old is None:
            if strict: return False, f"source not recorded: {Path(src).name}"
            continue
        if old != cur:
            return False, f"source changed: {Path(src).name}"
    return True, "up to date"


def record_sources(output, sources):
    """Record the current stamps of `sources` for `output` (call right after writing `output`)."""
    data = load_source_manifest()
    data["outputs"][_manifest_key(output)] = {"sources": {_manifest_key(s): source_stamp(s) for s in sources}}
    _save_source_manifest(data)


def invalidate_outputs(outputs, reason):
    """Mark downstream `outputs` stale (an upstream input was regenerated) so the next step rebuilds them."""
    data = load_source_manifest()
    for o in outputs:
        data["outputs"][_manifest_key(o)] = {"stale": str(reason)}
    _save_source_manifest(data)


def baseline_missing(imgs=None, base="Standard"):
    """{<ID>: [missing preset-independent baseline items]} for the DPP render and the aligned Adobe reference."""
    out = {}
    for i in (IMAGES if imgs is None else imgs):
        miss = []
        if not render_png(i, base).exists(): miss.append(f"renders/{i}_{base}.png -> render_bases.py {i}")
        if not aligned_adobe(i).exists():
            miss.append(f"cache/aligned/{i}_adobe.npy -> prep_targets.py adobe && register.py adobe"
                        + ("" if tif_adobe(i).exists() else f" (먼저 {tif_adobe(i).name} 내보내기)"))
        if miss: out[i] = miss
    return out


def require_baseline(purpose="", base="Standard", min_n=1):
    """require_images() + exit with the list of missing renders / aligned references."""
    imgs = require_images(purpose, min_n)
    miss = baseline_missing(imgs, base)
    if miss:
        lines = "\n".join(f"  {i}: " + "; ".join(m) for i, m in miss.items())
        sys.exit(f"{purpose + ': ' if purpose else ''}기준 데이터가 아직 준비되지 않았습니다.\n{lines}")
    return imgs


# ---------------------------------------------------------------------------------------------------------------
# Render geometry. Long side RENDER_LONG inside a 1620x1080 (landscape) / 1080x1620 (portrait) box. Resolution order:
# existing render PNG -> aligned cache -> Adobe reference TIFF aspect -> RAW orientation tag -> 3:2 landscape.
RENDER_LONG, RENDER_SHORT = 1620, 1080


def _tiff_ifd0_orientation(buf):
    """EXIF Orientation (0x0112) from IFD0 of a TIFF byte buffer; None if absent/unreadable."""
    try:
        e = {b"II": "<", b"MM": ">"}.get(bytes(buf[:2]))
        if e is None: return None
        off = struct.unpack_from(e + "I", buf, 4)[0]
        n = struct.unpack_from(e + "H", buf, off)[0]
        for k in range(n):
            ent = off + 2 + 12 * k
            if struct.unpack_from(e + "H", buf, ent)[0] == 0x0112:
                return struct.unpack_from(e + "H", buf, ent + 8)[0]
    except struct.error:
        return None
    return None


def raw_orientation(path):
    """EXIF orientation of a Canon RAW: CR2 = TIFF IFD0, CR3 = TIFF block inside the CMT1 box. None if unknown."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(1 << 20)
    except OSError:
        return None
    if head[:2] in (b"II", b"MM"):
        return _tiff_ifd0_orientation(head)
    k = head.find(b"CMT1")
    return _tiff_ifd0_orientation(head[k + 4:]) if k >= 4 else None


def _fit_box(w, h):
    if w >= h:
        W = RENDER_LONG; H = round(RENDER_LONG * h / w)
        if H > RENDER_SHORT: H = RENDER_SHORT; W = round(RENDER_SHORT * w / h)
    else:
        H = RENDER_LONG; W = round(RENDER_LONG * w / h)
        if W > RENDER_SHORT: W = RENDER_SHORT; H = round(RENDER_SHORT * h / w)
    return int(W), int(H)


@_lru_cache(maxsize=None)
def render_size(img):
    """(W, H) of the DPP4Lib base renders / aligned caches of <ID>."""
    png = render_png(img)
    if png.exists():
        from PIL import Image
        with Image.open(png) as im:
            return tuple(im.size)
    al = aligned_adobe(img)
    if al.exists():
        import numpy as np
        h, w = np.load(al, mmap_mode="r").shape[:2]
        return int(w), int(h)
    tif = tif_adobe(img)
    if tif.exists():
        try:
            import tifffile
            with tifffile.TiffFile(tif) as t:
                h, w = t.pages[0].shape[:2]
            return _fit_box(w, h)
        except Exception:
            pass
    portrait = raw_orientation(raw(img)) in (5, 6, 7, 8)
    return (RENDER_SHORT, RENDER_LONG) if portrait else (RENDER_LONG, RENDER_SHORT)


# ---------------------------------------------------------------------------------------------------------------
# Read-only Lightroom/ACR (crs:*) metadata helpers. Never write to the files.
# crs values may be stored as attributes (crs:K="v") or as elements (<crs:K>v</crs:K>); both are parsed.
# Lightroom "Save Metadata to File" on an exported TIFF replaces the develop settings with only
# crs:AlreadyApplied/HasSettings/HasCrop -> fall back to the <ID>[_AdobeStandard].xmp sidecar in that case.
import re as _re


def parse_crs(text):
    """{key: value} for every simple crs:* property (attribute or element form). First occurrence wins."""
    d = {}
    for m in _re.finditer(r'\bcrs:(\w+)="([^"]*)"', text): d.setdefault(m.group(1), m.group(2))
    for m in _re.finditer(r'<crs:(\w+)>([^<]*)</crs:\1>', text): d.setdefault(m.group(1), m.group(2).strip())
    return d


def xmp_text(path):
    """XMP packet of a .xmp sidecar / TIFF (tag 700) / PNG (iTXt) as str; '' if absent. Pixels are not read."""
    path = Path(path)
    if not path.exists(): return ""
    suf = path.suffix.lower()
    try:
        if suf == ".xmp": return path.read_text("utf8", "ignore")
        if suf in (".tif", ".tiff"):
            import tifffile
            with tifffile.TiffFile(path) as t:
                tg = t.pages[0].tags.get("XMP")
                return bytes(tg.value).decode("utf8", "ignore") if tg is not None else ""
        if suf == ".png":
            from PIL import Image
            with Image.open(path) as im:
                v = im.info.get("XML:com.adobe.xmp") or im.info.get("xmp") or ""
                return v.decode("utf8", "ignore") if isinstance(v, bytes) else v
    except Exception:
        return ""
    return ""


@_lru_cache(maxsize=None)
def crs(path): return parse_crs(xmp_text(path))


def crs_settings(img, kind, keys=CORR_KEYS + ("CameraProfile",)):
    """Develop settings of an image: {key: (value|None, source)}; source = 'tif' | 'sidecar' | None.
    kind 'adobe' -> <ID>_AdobeStandard.tif then .xmp ; 'target' -> <ID>.tif then <ID>.xmp (the embedded XMP of the
    exported TIFF describes its pixels, the sidecar only the RAW's *current* develop state)."""
    tif, side = (tif_adobe(img), xmp_adobe(img)) if kind == "adobe" else (tif_target(img), xmp_target(img))
    a, b = crs(tif), crs(side)
    return {k: (a[k], "tif") if k in a else (b[k], "sidecar") if k in b else (None, None) for k in keys}


def corr_violations(d, want=CORR_ZERO):
    """List 'Key=value' of CORR_KEYS that differ from `want` in a plain {key: value} dict (missing keys are skipped)."""
    return [f"{k}={d[k]}" for k in want if d.get(k) is not None and str(d[k]) != want[k]]


def adobe_lens_detected(imgs=None):
    """{img: True/False/None} lens profile state of the Adobe references from metadata (tif, else sidecar)."""
    out = {}
    for i in (IMAGES if imgs is None else imgs):
        v = crs_settings(i, "adobe", ("LensProfileEnable",))["LensProfileEnable"][0]
        out[i] = None if v is None else v == "1"
    return out


def target_lens_on(img):
    """Lens profile state of the target <ID>.tif (tif XMP, else sidecar). Unknown -> False (template default = 0)."""
    v = crs_settings(img, "target", ("LensProfileEnable",))["LensProfileEnable"][0]
    return v == "1"


def lens_mismatch(img):
    """True if the Adobe reference and the target differ in lens profile state (-> vignetting differs at r >= RMAX)."""
    return (img in LENS_ON_ADOBE) != target_lens_on(img)
