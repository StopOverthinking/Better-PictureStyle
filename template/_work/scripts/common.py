"""Shared paths / naming for the PF3 fix template.

Naming (template root = _work/..):
  <ID>.CR3                          original raw (never modified; apply the new preset to this)  -> raw()
  <ID>.xmp                          base Lightroom sidecar of <ID>.CR3 (user-made): lens profile / sharpening /
                                    lateral CA / colour NR all 0 (CORR_ZERO). Keep it; Lightroom rewrites it when the
                                    preset is applied - that is fine as long as the four CORR_KEYS stay 0.  -> xmp_base()
  <ID>_AdobeStandard.CR3/.tif/.xmp  Adobe Standard reference, no preset (never modified)        -> cr3_adobe()/tif_adobe()/xmp_adobe()
  <ID>.tif (+ .acr opt.)            NEW preset target export (user adds), CORR_KEYS must be 0   -> tif_target()
  HaldCLUT_Identity.png             pure identity Hald (input for Lightroom)                   -> HALD_IDENTITY
  HaldCLUT_AdobeStandard.tif        Adobe (no preset) Hald export                              -> HALD_ADOBE
  HaldCLUT_Identity.tif             NEW preset Hald export (user adds)                         -> HALD_TARGET

<ID> (scene): 01_flowers (multi-colour flowers), 02_sky_tree (sky/tree/grass, portrait),
              03_backlight (backlit pavilion silhouette, portrait), 04_portrait (seaside person, skin/sea)

Scripts never write outside _work (pack.py is the only exception: ROOT/<STYLE>_PF3_Pack)."""
import os, sys
sys.dont_write_bytecode = True
WORK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("CANON_STYLE_STUDIO_PORTABLE_ROOT", os.path.join(WORK, "studio_root"))
sys.path.insert(0, os.path.join(WORK, "vendor"))
from pathlib import Path

WORK = Path(WORK); ROOT = WORK.parent
IMAGES = ["01_flowers", "02_sky_tree", "03_backlight", "04_portrait"]
PORTRAIT = {"02_sky_tree", "03_backlight"}
# Lightroom "detail/optics" settings that must NOT differ between the target photos and the look:
#   lens profile (vignetting/distortion), sharpening, lateral CA removal, colour noise reduction.
CORR_KEYS = ("LensProfileEnable", "Sharpness", "AutoLateralCA", "ColorNoiseReduction")
CORR_ZERO = {k: "0" for k in CORR_KEYS}                       # base <ID>.xmp and every new target export
CORR_LR_DEFAULT = {"LensProfileEnable": "1", "Sharpness": "40", "AutoLateralCA": "1", "ColorNoiseReduction": "25"}

# Adobe-Standard reference TIFFs whose PIXELS were rendered with the lens profile ON.
# Since 2026-12-08 (23:21-23:22 re-export) ALL FOUR references are LensProfileEnable=0 / Sharpness=0 / AutoLateralCA=0 /
# ColorNoiseReduction=0 (CORR_ZERO, CameraProfile=Adobe Standard; verified in the embedded TIFF XMP and the sidecars) and
# cache/aligned/<ID>_adobe*.npy were regenerated from them -> empty set:
#   * build_lut.py (M fit, Canon -> AdobeStd) uses the full frame                              (data.load -> valid_M)
#   * build_T.py   (photo pairs AdobeStd -> target) masks r < LENS_ON_RMAX only if a target is
#     exported with the lens profile ON (Adobe/target lens states differ)                     (data.load -> valid_T)
# Kept explicit (not derived from metadata) because it must describe the pixels in the aligned cache. check_env.py
# compares it with adobe_lens_detected(); if a reference is ever re-exported with LensProfileEnable=1, add its <ID>
# here and run  prep_targets.py adobe --force && register.py adobe --force
LENS_ON_ADOBE = set()
LENS_ON_RMAX = 0.62

# PF3 title (ASCII, <= 31 chars). Override per run:  set PF3_STYLE_NAME=MyFilm_v1
STYLE_NAME = os.environ.get("PF3_STYLE_NAME", "NewStyle")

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
BASE_PF3 = WORK / "ref_pf3" / "PSE_Standard.pf3"      # 434,511 B Canon Standard (0x81) template
PF3_LUT_SIZE = 434_511

CACHE = WORK / "cache"; RENDERS = WORK / "renders"; REPORTS = WORK / "reports"; PF3_DIR = WORK / "pf3"; LOGS = WORK / "logs"
T_PATH = CACHE / "G_T33.npy"             # T: AdobeStd -> target (33^3, sRGB-encoded domain)   (build_T.py)
LUT_PATH = CACHE / "lut_table33.npy"     # final 33^3 12-bit monotone LUT (Canon base -> target) (build_lut.py)

HALD_IDENTITY = ROOT / "HaldCLUT_Identity.png"         # pure identity Hald (Lightroom input)
HALD_ADOBE = ROOT / "HaldCLUT_AdobeStandard.tif"       # Adobe Standard, no preset
HALD_TARGET = ROOT / "HaldCLUT_Identity.tif"           # NEW preset export (user adds)
hald_identity_png, hald_adobe_tif, hald_target_tif = HALD_IDENTITY, HALD_ADOBE, HALD_TARGET


def render_size(img):
    """(W, H) of the DPP4Lib base renders / aligned caches."""
    return (1080, 1620) if img in PORTRAIT else (1620, 1080)


def raw(i): return ROOT / f"{i}.CR3"
def tif_target(i): return ROOT / f"{i}.tif"
def xmp_base(i): return ROOT / f"{i}.xmp"          # base sidecar of <ID>.CR3 (CORR_ZERO); same file Lightroom updates
xmp_target = xmp_base                               # the target's sidecar is that same <ID>.xmp
def cr3_adobe(i): return ROOT / f"{i}_AdobeStandard.CR3"
def tif_adobe(i): return ROOT / f"{i}_AdobeStandard.tif"
def xmp_adobe(i): return ROOT / f"{i}_AdobeStandard.xmp"


TIFS = {"adobe": tif_adobe, "target": tif_target}   # cache kind -> source TIFF


# ---------------------------------------------------------------------------------------------------------------
# Read-only Lightroom/ACR (crs:*) metadata helpers. Never write to the files.
# crs values may be stored as attributes (crs:K="v") or as elements (<crs:K>v</crs:K>); both are parsed.
# Lightroom "Save Metadata to File" on an exported TIFF replaces the develop settings with only
# crs:AlreadyApplied/HasSettings/HasCrop -> fall back to the <ID>[_AdobeStandard].xmp sidecar in that case.
import re as _re
from functools import lru_cache as _lru_cache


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
    exported TIFF describes its pixels, the sidecar only the CR3's *current* develop state)."""
    tif, side = (tif_adobe(img), xmp_adobe(img)) if kind == "adobe" else (tif_target(img), xmp_target(img))
    a, b = crs(tif), crs(side)
    return {k: (a[k], "tif") if k in a else (b[k], "sidecar") if k in b else (None, None) for k in keys}


def corr_violations(d, want=CORR_ZERO):
    """List 'Key=value' of CORR_KEYS that differ from `want` in a plain {key: value} dict (missing keys are skipped)."""
    return [f"{k}={d[k]}" for k in want if d.get(k) is not None and str(d[k]) != want[k]]


def adobe_lens_detected():
    """{img: True/False/None} lens profile state of the Adobe references from metadata (tif, else sidecar)."""
    out = {}
    for i in IMAGES:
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
