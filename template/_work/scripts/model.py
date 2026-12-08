"""Shared model code: M fit (Canon base -> AdobeStd, 17^3 regularised LUT with linear-light affine prior),
T∘M composition to the deliverable 33^3 12-bit monotone table, evaluation helpers."""
import common, numpy as np
from lutfit import fit_lut, apply_lut, apply_lut_tetra, grid
from color import srgb_to_lab, srgb_dec, srgb_enc, de2000
from data import regions, stats

NFIT = 17
REG = ["all", "skin", "green", "sky_blue", "gray_axis", "highlight", "shadow"]
_T = None


def load_T():
    global _T
    if _T is None:
        if not common.T_PATH.exists():
            raise FileNotFoundError(f"{common.T_PATH} 없음 -> 먼저 build_T.py 를 실행하세요")
        _T = np.load(common.T_PATH)
    return _T


def affine_prior(X, Y, n, w=None):
    Xl = np.c_[srgb_dec(X), np.ones(len(X))]; Yl = srgb_dec(Y)
    if w is not None: s = np.sqrt(w)[:, None]; A = np.linalg.lstsq(Xl * s, Yl * s, rcond=None)[0]
    else: A = np.linalg.lstsq(Xl, Yl, rcond=None)[0]
    g = grid(n).reshape(-1, 3); P = srgb_enc(np.clip(np.c_[srgb_dec(g), np.ones(len(g))] @ A, 0, 1))
    return P.reshape(n, n, n, 3)


def fit_map(X, Y, lam, w=None, n=NFIT):
    """Regularised scattered-data LUT X -> Y (sRGB-encoded), affine prior, clipped to [0,1]."""
    P = affine_prior(X, Y, n, w)
    return np.clip(fit_lut(X, Y, n=n, lam=lam, prior=P, mu=3e-2, w=w), 0, 1)


def q12(G): return np.rint(np.clip(G, 0, 1) * 4095) / 4095


def monotone_own(G):
    """Each output channel c made non-decreasing along input axis c (mean of left cummax / right cummin)."""
    G = G.copy()
    for c in range(3):
        a = np.moveaxis(G[..., c], c, -1)
        up = np.maximum.accumulate(a, axis=-1); dn = np.minimum.accumulate(a[..., ::-1], axis=-1)[..., ::-1]
        G[..., c] = np.moveaxis(0.5 * (up + dn), -1, c)
    return G


def mono_count(G): return {ch: int((np.diff(G[..., i], axis=i) < -0.5 / 4095).sum()) for i, ch in enumerate("RGB")}


def compose33(M, T=None):
    """Deliverable table: q12(monotone(T∘M)) on the 33^3 grid."""
    T = load_T() if T is None else T
    g = grid(33).reshape(-1, 3)
    C = np.clip(apply_lut_tetra(T, np.clip(apply_lut(M, g), 0, 1)), 0, 1).reshape(33, 33, 33, 3)
    return q12(monotone_own(C))


def highlight_knee(G, k, ceiling):
    """Optional smooth per-channel shoulder above k (0..1) towards `ceiling` (0..1); monotone, C1."""
    v = np.where(G <= k, G, k + (ceiling - k) * np.tanh((G - k) / (ceiling - k)))
    return q12(monotone_own(v))


def predict(G33, X): return apply_lut_tetra(G33, X)


def region_eval(pred, y, labA):
    de = de2000(srgb_to_lab(pred), srgb_to_lab(y))
    return {k: stats(de, m) for k, m in regions(labA).items()}, de
