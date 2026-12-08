"""Emulator of PSE native edits (tone curve 0x40001065, six-axis 0x40001061/62, specific colours 0x40001023/2B)
operating on the 33^3 sRGB-encoded table domain, plus record (de)serialisers incl. 0x40001008 (BE 16.16).
Record layouts reverse-engineered from PSE-saved files (compare_0/profile_*/FilmicBase) and the Studio
probe script build_native_warm.py. Colour-op maths are an approximation calibrated in g1_native_calib.py."""
import struct, numpy as np
from scipy.interpolate import CubicSpline

AXIS_CENTERS = [0, 60, 120, 180, 240, 300]

# ---------------------------------------------------------------- colour space helpers (vectorised HSL/HSV)
def rgb_to_hsl(x):
    mx = x.max(-1); mn = x.min(-1); L = (mx + mn) / 2; d = mx - mn
    S = np.where(d < 1e-9, 0, d / np.maximum(1e-9, 1 - np.abs(2 * L - 1)))
    H = _hue(x, mx, d); return H, np.clip(S, 0, 1) * 100, L * 100

def hsl_to_rgb(H, S, L):
    S = np.clip(S, 0, 100) / 100; L = np.clip(L, 0, 100) / 100
    C = (1 - np.abs(2 * L - 1)) * S; return _from_hcm(H, C, L - C / 2)

def rgb_to_hsv(x):
    mx = x.max(-1); mn = x.min(-1); d = mx - mn
    S = np.where(mx < 1e-9, 0, d / np.maximum(mx, 1e-9)); return _hue(x, mx, d), S * 100, mx * 100

def hsv_to_rgb(H, S, V):
    S = np.clip(S, 0, 100) / 100; V = np.clip(V, 0, 100) / 100; C = V * S; return _from_hcm(H, C, V - C)

def _hue(x, mx, d):
    r, g, b = np.moveaxis(x, -1, 0); dd = np.maximum(d, 1e-12)
    h = np.where(mx == r, ((g - b) / dd) % 6, np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4))
    return np.where(d < 1e-9, 0, h * 60) % 360

def _from_hcm(H, C, m):
    hp = (H % 360) / 60; X = C * (1 - np.abs(hp % 2 - 1)); z = np.zeros_like(C)
    sec = np.floor(hp).astype(int) % 6
    r = np.choose(sec, [C, X, z, z, X, C]); g = np.choose(sec, [X, C, C, X, z, z]); b = np.choose(sec, [z, z, X, C, C, X])
    return np.stack([r + m, g + m, b + m], -1)

SPACES = {"hsl": (rgb_to_hsl, hsl_to_rgb), "hsv": (rgb_to_hsv, hsv_to_rgb)}

# ---------------------------------------------------------------- operations
def curve_fn(points):
    p = np.asarray(points, float)
    if len(p) == 2: return lambda v: np.interp(v * 255, p[:, 0], p[:, 1]) / 255
    cs = CubicSpline(p[:, 0], p[:, 1], bc_type="natural")
    return lambda v: np.clip(cs(np.clip(v, 0, 1) * 255), 0, 255) / 255

def hue_dist(H, c):
    return (H - c + 180) % 360 - 180

def entry_weight(H, S, L, e, cfg):
    """e: dict(center=(h,s,l), lo=(h,s,l), hi=(h,s,l), axis=bool)."""
    c = e["center"][0]; lo, hi = e["lo"][0], e["hi"][0]
    half = max(1e-3, ((hi - lo) % 360 or 360) / 2)
    dh = np.abs(hue_dist(H, c))
    if cfg.get("weight", "tri") == "tri":
        w = np.clip(1 - dh / (2 * half), 0, 1)          # zero at center +- 2*half (axes: partition of unity)
    else:
        f = cfg.get("feather", 20); w = np.clip((half + f / 2 - dh) / max(f, 1e-3), 0, 1)
    for k, V in ((1, S), (2, L)):
        r = 4.0
        w = w * np.clip((V - e["lo"][k] + r) / (2 * r), 0, 1) * np.clip((e["hi"][k] - V + r) / (2 * r), 0, 1)
    if e.get("axis", False):
        w = w * np.clip(S / cfg.get("sat_knee", 25.0), 0, 1)
    return w

def apply_colour(x, entries, cfg):
    to, back = SPACES[cfg.get("space", "hsl")]
    H, S, L = to(np.clip(x, 0, 1)); dH = np.zeros_like(H); dS = np.zeros_like(H); dL = np.zeros_like(H)
    for e in entries:
        w = entry_weight(H, S, L, e, cfg); a = e["adj"]
        dH += w * a[0]; dS += w * a[1]; dL += w * a[2]
    kH, kS, kL = cfg.get("k", (1.0, 1.0, 1.0))
    H2 = H + kH * dH
    S2 = S * (1 + kS * dS / 100) if cfg.get("smode", "mul") == "mul" else S + kS * dS
    L2 = L + kL * dL
    return np.clip(back(H2, S2, L2), 0, 1)

def apply_native(x, params, cfg):
    """params: dict(curve=[(x,y)..], axes=[(dH,dS,dL)*6], specific=[entry dicts])."""
    entries = axis_entries(params.get("axes")) + list(params.get("specific", []))
    f = curve_fn(params.get("curve", [(0, 0), (255, 255)]))
    if cfg.get("order", "curve_first") == "curve_first":
        y = f(x); return apply_colour(y, entries, cfg) if entries else y
    y = apply_colour(x, entries, cfg) if entries else x
    return f(y)

def axis_entries(axes):
    if not axes: return []
    return [dict(center=(c, 50, 50), lo=(c - 30, 0, 0), hi=(c + 30, 100, 100), adj=tuple(a), axis=True, feather=20)
            for c, a in zip(AXIS_CENTERS, axes)]

# ---------------------------------------------------------------- records
def parse_curve(b):
    v = np.frombuffer(b, "<i4")[:25]; return [tuple(map(int, p)) for p in v[1:1 + 2 * v[0]].reshape(-1, 2)]

def build_curve(points):
    pts = [(int(round(a)), int(round(b))) for a, b in points]; assert 2 <= len(pts) <= 12
    vals = [len(pts)] + [v for p in pts for v in p]; vals += [0] * (25 - len(vals))
    return struct.pack("<75i", *(vals * 3))

def parse_list(b):
    v = np.frombuffer(b, "<i4"); out = []
    for e in range(v[1]):
        r = v[4 + 21 * e: 4 + 21 * e + 21]
        out.append(dict(center=tuple(map(int, r[0:3])), lo=tuple(map(int, r[4:7])), hi=tuple(map(int, r[8:11])), adj=tuple(map(int, r[12:15])), feather=int(r[16]) if len(r) > 16 else 0))
    return out

def build_axes(base_bytes, axes):
    vals = list(struct.unpack("<128i", base_bytes))
    for n, trip in enumerate(axes): vals[16 + 21 * n:19 + 21 * n] = [int(round(t)) for t in trip]
    return struct.pack("<128i", *vals)

def build_specific(entries):
    """Same 21-int stride as PSE (last entry truncated to 19 ints, exactly like PSE-saved files)."""
    if not entries: return struct.pack("<2i", 1, 0)
    body = []
    for e in entries:
        c, lo, hi, a = e["center"], e["lo"], e["hi"], e["adj"]
        body += [int(c[0]), int(c[1]), int(c[2]), 1, int(lo[0]), int(lo[1]), int(lo[2]), 2, int(hi[0]), int(hi[1]), int(hi[2]), 3,
                 int(a[0]), int(a[1]), int(a[2]), 5, 0, 0, 0, 5, 0]
    body = body[:-2]
    return struct.pack(f"<{4 + len(body)}i", 1, len(entries), 5, 0, *body)

def build_1008(axes, specific):
    recs = []
    def q(v): return int(round(v * 65536)) & 0xFFFFFFFF
    for c, trip in zip(AXIS_CENTERS, axes):
        vals = [1, 1, 2, q(c), q(50), q(50), q(c - 30), 0, 0, q(c + 30), q(100), q(100), *[q(t) for t in trip], 20, 0, 0]
        recs.append(struct.pack(">18I", *vals))
    for e in specific:
        c, lo, hi, a = e["center"], e["lo"], e["hi"], e["adj"]
        # PSE files contain both signed (e.g. lo=-19) and wrapped (lo=342) hue bounds; we generate centres in
        # [0,360) and store the very same numbers as in 0x40001023 (the signed form observed in profile_2 rec 7).
        assert 0 <= c[0] < 360
        vals = [1, 1, 1, q(c[0]), q(c[1]), q(c[2]), q(lo[0]), q(lo[1]), q(lo[2]), q(hi[0]), q(hi[1]), q(hi[2]), *[q(t) for t in a], 0, 0, 0]
        recs.append(struct.pack(">18I", *vals))
    payload = b"".join(recs) + struct.pack(">2I", 0xFFFFFFFF, 0)
    return struct.pack(">4I", 0x00100004, len(payload), len(recs), 6) + payload

def parse_1008(b):
    hdr = struct.unpack(">4I", b[:16]); n = hdr[2]; recs = []
    for r in range(n):
        v = struct.unpack(">18I", b[16 + 72 * r:16 + 72 * r + 72])
        s = lambda x: (x - 2 ** 32 if x >= 2 ** 31 else x) / 65536
        recs.append(dict(enabled=v[0], type=v[2], center=tuple(s(x) for x in v[3:6]), lo=tuple(s(x) for x in v[6:9]), hi=tuple(s(x) for x in v[9:12]), adj=tuple(s(x) for x in v[12:15]), feather=v[15]))
    return hdr, recs
