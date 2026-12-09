"""Adobe LCP (lens profile) vignetting model: parse + interpolate over focal length / focus distance / aperture.
Read-only access to the Adobe CameraRaw LensProfiles directory (never modified).
Override path via environment variable ADOBE_LCP_DIR (default %PROGRAMDATA%/Adobe/CameraRaw/LensProfiles/1.0, searched
recursively for the profile whose stCamera:Lens / LensPrettyName matches the photo's lens).

Model (Adobe Camera Model spec): normalised radius r = |p - c| / (fx * max(W,H)), fx = FocalLength / sensor_long_mm
(no FocalLengthX/ImageXCenter in Version-2 profiles -> defaults: centre 0.5/0.5, fx from nominal focal).
Vignette gain V(r) = 1 + a1 r^2 + a2 r^4 + a3 r^6 (or the piecewise table when present); correction = 1 / V(r),
applied to RAW-linear data in ACR.
OPTIONAL / advanced: not used by the default pipeline. The Adobe references and new targets are all exported lens OFF
(common.LENS_ON_ADOBE = set(), sidecar <ID>.xmp: LensProfileEnable=0); build_lut.py (M, valid_M) / build_T.py (valid_T)
only mask r < LENS_ON_RMAX for references in LENS_ON_ADOBE or where Adobe/target lens states differ.
Per-image shooting data (lens, focal length, aperture, focus distance, sensor size) is read from the photo's own
Lightroom sidecar <ID>.xmp (exif:/aux: properties), so the model follows whatever RAWs are in template/."""
import math, os, re, xml.etree.ElementTree as ET
import numpy as np
from pathlib import Path


def discover_lcp_dir() -> Path:
    env_dir = os.environ.get("ADOBE_LCP_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    program_data = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    return program_data / "Adobe" / "CameraRaw" / "LensProfiles" / "1.0"


LCP_DIR = discover_lcp_dir()
NS = {"rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#", "st": "http://ns.adobe.com/photoshop/1.0/camera-profile"}
ST = "{%s}" % NS["st"]


def _num(v):
    """'102/1' | '2.8' -> float; None if absent/unparseable."""
    if v is None: return None
    try:
        if "/" in v:
            a, b = v.split("/", 1); return float(a) / float(b) if float(b) else None
        return float(v)
    except ValueError:
        return None


def xmp_props(text):
    """{'exif:FocalLength': '102/1', 'aux:Lens': ...} for simple exif/aux/exifEX/tiff properties (attribute or element form)."""
    d = {}
    for m in re.finditer(r'\b((?:exif|exifEX|aux|tiff):\w+)="([^"]*)"', text): d.setdefault(m.group(1), m.group(2))
    for m in re.finditer(r'<((?:exif|exifEX|aux|tiff):\w+)>([^<]*)</\1>', text): d.setdefault(m.group(1), m.group(2).strip())
    return d


def shot_info(img, sidecar=None):
    """Lens / focal / aperture / focus distance / sensor long side (mm) of <ID> from its sidecar XMP."""
    if sidecar is None:
        import common
        sidecar = common.xmp_base(img)
    p = xmp_props(Path(sidecar).read_text("utf8", "ignore")) if Path(sidecar).is_file() else {}
    lens = p.get("aux:Lens") or p.get("exifEX:LensModel")
    f, N = _num(p.get("exif:FocalLength")), _num(p.get("exif:FNumber"))
    dist = _num(p.get("aux:ApproximateFocusDistance"))
    if dist is None or dist > 1e6: dist = 10000.0                     # 4294967295 = infinity
    px = max(_num(p.get("exif:PixelXDimension")) or 0, _num(p.get("tiff:ImageWidth")) or 0,
             _num(p.get("exif:PixelYDimension")) or 0, _num(p.get("tiff:ImageLength")) or 0)
    res = _num(p.get("exif:FocalPlaneXResolution")); unit = {"2": 25.4, "3": 10.0, "4": 1.0}.get(p.get("exif:FocalPlaneResolutionUnit"), 25.4)
    sensor = px / res * unit if px and res else None
    missing = [k for k, v in (("lens", lens), ("focal", f), ("aperture", N), ("sensor", sensor)) if v is None]
    if missing:
        raise ValueError(f"{Path(sidecar).name}: 렌즈 메타데이터 부족 {missing}")
    return dict(lens=lens, f=f, N=N, dist=dist, sensor_long_mm=sensor)


def find_lcp(lens, root=None):
    """Raw-file LCP under `root` whose stCamera:Lens or LensPrettyName equals `lens` (first match, RAW profiles first)."""
    root = Path(root) if root is not None else LCP_DIR
    files = sorted(root.rglob("*.lcp"), key=lambda q: (" - RAW" not in q.name, q.name.lower())) if root.is_dir() else []
    pats = [re.compile(r'(?:stCamera:|<stCamera:)(?:Lens|LensPrettyName)(?:="|>)' + re.escape(lens) + r'["<]')]
    for q in files:
        try: t = q.read_text("utf8", "ignore")
        except OSError: continue
        if any(pt.search(t) for pt in pats): return q
    raise FileNotFoundError(f"LCP 없음: {lens!r} (ADOBE_LCP_DIR={root})")


def _get(el, name):
    v = el.get(ST + name)
    if v is None:
        c = el.find("st:" + name, NS)
        v = c.text if c is not None else None
    return v


def parse(path):
    root = ET.parse(path).getroot(); out = []
    for li in root.iter("{%s}li" % NS["rdf"]):
        d = li.find("rdf:Description", NS)
        if d is None or _get(d, "FocalLength") is None: continue
        pm = d.find("st:PerspectiveModel", NS)
        if pm is None: continue
        pmd = pm.find("rdf:Description", NS)
        vm = pmd.find("st:VignetteModel", NS) if pmd is not None else None
        if vm is None: continue
        vd = vm.find("rdf:Description", NS); vd = vd if vd is not None else vm
        a = [float(_get(vd, f"VignetteModelParam{k}") or 0) for k in (1, 2, 3)]
        pw = None; pp = vd.find("st:VignetteModelPiecewiseParam", NS)
        if pp is not None:
            pw = np.array([[float(t) for t in li2.text.split(",")] for li2 in pp.iter("{%s}li" % NS["rdf"])])
        fx = _get(pmd, "FocalLengthX")
        out.append(dict(f=float(_get(d, "FocalLength")), dist=float(_get(d, "FocusDistance")), av=float(_get(d, "ApertureValue")),
                        a=a, piecewise=pw, fx=None if fx is None else float(fx)))
    return out


def gain_curve(e, r):
    """Vignette (falloff) V(r) <= 1 for one profile entry."""
    r = np.asarray(r, float)
    if e["piecewise"] is not None and len(e["piecewise"]) >= 2:
        pw = e["piecewise"]; rr, vv = pw[:, 0], pw[:, 1]
        poly = 1 + e["a"][0] * r ** 2 + e["a"][1] * r ** 4 + e["a"][2] * r ** 6
        inside = np.interp(r, rr, vv)
        # beyond the last knot: continue with the polynomial, scaled to be continuous
        p_end = 1 + e["a"][0] * rr[-1] ** 2 + e["a"][1] * rr[-1] ** 4 + e["a"][2] * rr[-1] ** 6
        return np.where(r <= rr[-1], inside, poly * (vv[-1] / p_end if abs(p_end) > 1e-6 else 1.0))
    return 1 + e["a"][0] * r ** 2 + e["a"][1] * r ** 4 + e["a"][2] * r ** 6


def _interp_axis(groups, key, val, fn, transform=lambda v: v):
    """groups: dict value->list ; piecewise-linear interpolation over sorted keys of fn(list)."""
    ks = sorted(groups)
    t = transform(val); tk = [transform(k) for k in ks]
    if t <= tk[0]: return fn(groups[ks[0]]), [(ks[0], 1.0)]
    if t >= tk[-1]: return fn(groups[ks[-1]]), [(ks[-1], 1.0)]
    j = int(np.searchsorted(tk, t)) - 1; w = (t - tk[j]) / (tk[j + 1] - tk[j])
    return (1 - w) * fn(groups[ks[j]]) + w * fn(groups[ks[j + 1]]), [(ks[j], 1 - w), (ks[j + 1], w)]


def vignette(entries, f, N, dist, r):
    """Interpolated V(r): focal (in 1/f), focus distance (in 1/d), aperture (in AV = 2 log2 N)."""
    av = 2 * math.log2(N); used = []
    def by(es, k): g = {}; [g.setdefault(round(e[k], 4), []).append(e) for e in es]; return g
    def over_av(es):
        v, u = _interp_axis(by(es, "av"), "av", av, lambda L: gain_curve(L[0], r)); used.append(u); return v
    def over_dist(es):
        v, _ = _interp_axis(by(es, "dist"), "dist", dist, over_av, transform=lambda d: -1.0 / max(d, 1e-3)); return v
    v, uf = _interp_axis(by(entries, "f"), "f", f, over_dist, transform=lambda x: -1.0 / x)
    return v, uf


def profile_corner(entries, f):
    """Corner radius of the calibration frame = last piecewise knot (mean per focal), interpolated in 1/f.
    Falls back to nominal focal normalisation when no piecewise data exist."""
    g = {}
    for e in entries:
        if e["piecewise"] is not None: g.setdefault(e["f"], []).append(e["piecewise"][-1, 0])
    if not g: return None
    ks = sorted(g); vals = [float(np.mean(g[k])) for k in ks]
    return float(np.interp(-1 / f, [-1 / k for k in ks], vals))

def radius_map(H, W, f, r_corner=None, sensor_long_mm=22.3):
    """LCP-normalised radius for an (H,W) image (centre = image centre). If r_corner is given, the image corner
    is pinned to it (effective focal length of the profile), otherwise nominal f / sensor width is used."""
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float64)
    rp = np.hypot(xx - (W - 1) / 2, yy - (H - 1) / 2)
    if r_corner is not None: return rp / rp.max() * r_corner
    fx = f / sensor_long_mm
    return rp / (fx * max(W, H))


def devignette_gain(img, H, W, shot=None):
    """Multiplicative correction map 1/V(r) at target geometry (H,W) for image `img` + metadata."""
    s = shot or shot_info(img); ents = parse(find_lcp(s["lens"]))
    rc_nom = 0.5 * math.hypot(1, 2 / 3) * s["sensor_long_mm"] / s["f"]
    rc = profile_corner(ents, s["f"])
    rmap = radius_map(H, W, s["f"], rc, s["sensor_long_mm"]); rr = np.linspace(0, rmap.max() * 1.001, 512)
    V, uf = vignette(ents, s["f"], s["N"], s["dist"], rr)
    V = np.clip(V, 0.05, 1.5)
    g = np.interp(rmap, rr, 1.0 / V)
    meta = dict(r_corner_nominal=rc_nom, r_corner_profile=rc, lens=s["lens"], f=s["f"], N=s["N"], dist=s["dist"], n_entries=len(ents), focal_brackets=uf,
                r_corner=float(rmap.max()), V_corner=float(V[-1]), corr_corner_EV=float(np.log2(1 / V[-1])),
                V_at_r=[(round(float(x), 3), round(float(y), 4)) for x, y in zip(rr[::64], V[::64])])
    return g, meta


if __name__ == "__main__":
    import json, common
    for img in common.require_images("lcp.py"):
        W, H = common.render_size(img)
        try:
            g, m = devignette_gain(img, H, W)
        except (OSError, ValueError) as ex:
            print(img, "skip:", ex); continue
        print(img, json.dumps({k: v for k, v in m.items() if k != "V_at_r"}), "\n   V(r):", m["V_at_r"])
