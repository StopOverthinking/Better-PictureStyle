"""Load aligned image pairs (DPP base render x, Adobe-Standard yA, target yT), region masks and stats.
All arrays are sRGB-encoded floats at DPP render geometry (see register.py)."""
import common, numpy as np
from PIL import Image
from scipy import ndimage
from color import ADOBE2SRGB, srgb_enc, srgb_dec, srgb_to_lab

A = common.CACHE / "aligned"


def aligned_path(img, kind): return A / f"{img}_{kind}.npy"


def has_target(img): return aligned_path(img, "target").exists()


def _blur(a, s):
    return np.stack([ndimage.gaussian_filter(a[..., c], s) for c in range(3)], -1)


def load(img, base="Standard", blur=1.0, variant="", need_target=True):
    """x = DPP4Lib render, yA = Adobe Standard, yT = target (None if not aligned yet and need_target=False)."""
    dpp = np.asarray(Image.open(common.RENDERS / f"{img}_{base}{variant}.png")).astype(np.float64) / 255
    ad = np.load(aligned_path(img, "adobe")).astype(np.float64) @ ADOBE2SRGB.T
    tg = None
    if need_target or has_target(img):
        tg = np.load(aligned_path(img, "target")).astype(np.float64) @ ADOBE2SRGB.T
    oog_a = float(((ad < -1e-4) | (ad > 1 + 1e-4)).any(-1).mean())
    oog_t = None if tg is None else float(((tg < -1e-4) | (tg > 1 + 1e-4)).any(-1).mean())
    clip_hi = (dpp.max(-1) >= 1.0); clip_lo = (dpp.min(-1) <= 0.0)
    if blur:
        dpp_b = srgb_enc(_blur(srgb_dec(dpp), blur)); ad = _blur(ad, blur)
        if tg is not None: tg = _blur(tg, blur)
    else: dpp_b = dpp
    yA = srgb_enc(np.clip(ad, 0, 1)); yT = None if tg is None else srgb_enc(np.clip(tg, 0, 1))
    H, W = dpp.shape[:2]; yy, xx = np.mgrid[0:H, 0:W]; r = np.hypot((xx - W / 2), (yy - H / 2)) / np.hypot(W / 2, H / 2)
    labA = srgb_to_lab(yA)
    g = ndimage.gaussian_gradient_magnitude(labA[..., 0], 1.5)
    edge = g > np.percentile(g, 85)
    valid = ~edge & ~ndimage.binary_dilation(clip_hi | clip_lo, iterations=2) & (r < 0.98)
    # training mask for M (Canon -> AdobeStd): centre only for lens-profile-ON references (LENS_ON_ADOBE; empty by default)
    valid_M = valid & ((r < common.LENS_ON_RMAX) if img in common.LENS_ON_ADOBE else True)
    # training/eval mask for T photo pairs (AdobeStd -> target): centre only where the Adobe reference and the target
    # differ in lens profile state (default: all Adobe refs and targets lens OFF -> full frame).
    lens_mm = common.lens_mismatch(img) if tg is not None else False
    valid_T = valid & ((r < common.LENS_ON_RMAX) if lens_mm else True)
    return dict(img=img, dpp=dpp, x=dpp_b, yA=yA, yT=yT, labA=labA, valid=valid, valid_M=valid_M, valid_T=valid_T,
                lens_mismatch=lens_mm, edge=edge, r=r,
                clip_hi=clip_hi, clip_lo=clip_lo, oog_adobe=oog_a, oog_target=oog_t)


def regions(lab):
    L, a, b = lab[..., 0], lab[..., 1], lab[..., 2]; C = np.hypot(a, b); h = np.mod(np.degrees(np.arctan2(b, a)), 360)
    return {"all": np.ones(L.shape, bool),
            "skin": (L > 30) & (L < 88) & (C > 8) & (C < 40) & (h > 25) & (h < 62),
            "green": (C > 8) & (h > 95) & (h < 170) & (L > 10),
            "sky_blue": (C > 6) & (h > 200) & (h < 275) & (L > 35),
            "gray_axis": (C < 5) & (L > 8) & (L < 96),
            "highlight": (L >= 80),
            "shadow": (L < 20)}


def stats(de, mask):
    z = de[mask]
    if z.size < 50: return None
    return {"n": int(z.size), "mean": round(float(z.mean()), 3), "median": round(float(np.median(z)), 3),
            "p90": round(float(np.percentile(z, 90)), 3), "p99": round(float(np.percentile(z, 99)), 3)}
