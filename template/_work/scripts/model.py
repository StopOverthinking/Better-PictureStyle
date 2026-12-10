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


def snap_q12_nodes(V, n=33):
    """12-bit table codes -> lookup coordinates for an n-node LUT: the code of a grid node (q12(k/(n-1)), up to 0.5 LSB
    off the node because 4095/(n-1) is not an integer) is read back as the exact node k/(n-1); every other value is
    unchanged. Without this an identity base table samples the LUT up to 0.5 input LSB off its nodes and q12 rounding
    of the interpolated value drifts by 1 LSB wherever the local slope exceeds 1."""
    V = np.asarray(V, np.float64)
    node = np.rint(V * (n - 1)) / (n - 1)
    return np.where(q12(node) == V, node, V)


def luma(C):
    """Rec.709 luma of encoded RGB; neutral entries (R == G == B) return that value exactly (no 1-ulp drift)."""
    C = np.asarray(C, np.float64)
    return np.where((C[..., 0] == C[..., 1]) & (C[..., 1] == C[..., 2]), C[..., 0], C @ LUMA)


# ============================================================================ monochrome targets
# Own-channel projection (monotone_own) flattens only B_out along b where a black-and-white look darkens blues
# (dY/db < 0), while R_out/G_out keep following b -> purple/yellow residual colour. For monochrome targets the
# deliverable is instead Out = (f_R(Y), f_G(Y), f_B(Y)): Y = luma, projected to be non-decreasing along all three
# input axes; f_c = 1D toning curves (non-decreasing in y) taken from the gray axis. Every channel is then
# non-decreasing along every axis (mono_count == 0 by construction), equal luma -> equal colour (no subject-colour
# residual), and a neutral target (f_R = f_G = f_B) gives R == G == B exactly.
LUMA = np.array([0.2126, 0.7152, 0.0722])           # Rec.709 weights on the encoded values (sum 1)
MONO_NEUTRAL_TINT_8BIT = 1.0                         # gray-axis tint at or below this (8-bit) is treated as neutral
MONO_TONE_SAMPLES = 1025                             # 1D toning curve resolution over y in [0, 1]
MONO_DETECT_MIN_IN_CHROMA = 20.0                     # auto-detect: inputs with C*ab >= this carry the evidence
MONO_DETECT_GAIN_P90 = 0.05                          # auto-detect: off-curve output chroma / input chroma, 90th pct
MONO_DETECT_GAIN_P99 = 0.20                          # ... and 99th pct (a narrow kept-colour band fails this one)


def _iso_last(a):
    """Exact L2 isotonic (non-decreasing) regression of every line along the last axis (vectorised min-max formula
    x_i = max_{j<=i} min_{k>=i} mean(a_j..a_k))."""
    n = a.shape[-1]
    cs = np.concatenate([np.zeros(a.shape[:-1] + (1,)), np.cumsum(a, axis=-1)], axis=-1)
    j = np.arange(n)[:, None]; k = np.arange(n)[None, :]
    M = (cs[..., None, 1:] - cs[..., :-1, None]) / np.maximum(k - j + 1, 1)        # M[..., j, k] = mean(a_j..a_k)
    M = np.where(k >= j, M, np.inf)
    S = np.minimum.accumulate(M[..., ::-1], axis=-1)[..., ::-1]                    # S[..., j, i] = min_{k>=i} M[j, k]
    return np.where(j <= k, S, -np.inf).max(axis=-2)                              # max over j <= i


def _iso_axis(a, ax): return np.moveaxis(_iso_last(np.moveaxis(a, ax, -1)), -1, ax)


def _monotone_finish(a):
    """Exact all-axes non-decreasing finish: midpoint of the axis-sequential cummax chain and reverse-cummin chain.
    A cummax / reverse cummin along one axis keeps every other axis non-decreasing, and floating-point add/halving is
    monotone, so the result has no negative step along any axis (not even 1 ulp)."""
    up = a; dn = a
    for ax in range(a.ndim):
        up = np.maximum.accumulate(up, axis=ax)
        dn = np.flip(np.minimum.accumulate(np.flip(dn, ax), axis=ax), ax)
    return 0.5 * (up + dn)


def axis_violations(Y):
    """Negative steps (strictly < 0) of a scalar field along each of its axes."""
    return {ch: int((np.diff(Y, axis=i) < 0).sum()) for i, ch in enumerate("RGB"[:Y.ndim])}


def monotone3(Y, iters=2000, tol=1e-7):
    """L2 projection of a scalar 33^3 field onto {non-decreasing along r, g and b}: Dykstra's alternating projections
    over the three axis cones (each one an exact per-line isotonic regression), then an exact finish so that no
    residual violation survives regardless of the iteration count. Returns (Yp, info)."""
    Y = np.asarray(Y, np.float64)
    x = Y.copy(); p = [np.zeros_like(Y) for _ in range(3)]; it = 0; step = 0.0
    if any(axis_violations(Y).values()):
        for it in range(1, iters + 1):
            prev = x
            for ax in range(3):
                z = x + p[ax]; x = _iso_axis(z, ax); p[ax] = z - x
            step = float(np.abs(x - prev).max())
            if step < tol: break
    Yp = _monotone_finish(x)
    return Yp, {"violations_before": axis_violations(Y), "violations_after": axis_violations(Yp), "dykstra_iters": it,
                "dykstra_last_step_8bit": round(step * 255, 6), "finish_max_change_8bit": round(float(np.abs(Yp - x).max() * 255), 6),
                "y_max_change_8bit": round(float(np.abs(Yp - Y).max() * 255), 3), "y_mean_change_8bit": round(float(np.abs(Yp - Y).mean() * 255), 4)}


def _diag_tint(A):
    """Gray-axis knots of a 33^3 table: strictly increasing luma abscissa xs and the tint delta_c = out_c - luma."""
    i = np.arange(A.shape[0]); d = np.asarray(A, np.float64)[i, i, i]; y = d @ LUMA
    return np.maximum.accumulate(y) + 1e-9 * i, d - y[:, None]


def mono_tone_curve(A, neutral_tint_8bit=MONO_NEUTRAL_TINT_8BIT, n=MONO_TONE_SAMPLES):
    """1D toning curves f_c(y) = y + delta_c(y) from the gray axis of A (delta piecewise linear in luma, constant
    beyond the gray-axis ends), tabulated on u = linspace(0, 1, n), clipped to [0, 1] and made non-decreasing per
    channel by exact isotonic regression. A gray-axis tint <= neutral_tint_8bit gives f_R = f_G = f_B = y exactly."""
    xs, delta = _diag_tint(A)
    tint = float(np.abs(delta).max() * 255)
    u = np.linspace(0.0, 1.0, n); toned = tint > neutral_tint_8bit
    if toned:
        F = np.stack([_iso_last(np.clip(u + np.interp(u, xs, delta[:, c]), 0, 1)) for c in range(3)], -1)
        F = np.clip(F, 0, 1)
    else:
        F = np.repeat(u[:, None], 3, axis=1)
    return {"u": u, "F": F, "toned": bool(toned), "gray_tint_max_8bit": round(tint, 3),
            "gray_tint_8bit": {ch: [round(float(delta[i, c] * 255), 2) for i in (0, 8, 16, 24, 32)] for c, ch in enumerate("RGB")}}


def apply_tone(Y, tone):
    """Out_c = f_c(Y), every channel non-decreasing along every axis Y is non-decreasing along."""
    u, F = tone["u"], tone["F"]
    if not tone["toned"]:
        return np.repeat(np.asarray(Y, np.float64)[..., None], 3, axis=-1)
    return np.stack([_monotone_finish(np.interp(Y, u, F[:, c])) for c in range(3)], -1)


def tint_spread(G):
    """Residual colour of a table: max |R-G|, |G-B|, |R-B| in 8-bit."""
    return {k: round(float(np.abs(G[..., i] - G[..., j]).max() * 255), 3) for k, (i, j) in (("RG", (0, 1)), ("GB", (1, 2)), ("RB", (0, 2)))}


def off_curve_8bit(G, tone):
    """Colour not explained by the toning curve: max |G_c - f_c(luma(G))| over the table (8-bit)."""
    Y = luma(G)
    P =np.stack([np.interp(Y, tone["u"], tone["F"][:, c]) for c in range(3)], -1) if tone["toned"] else Y[..., None]
    return round(float(np.abs(G - P).max() * 255), 3)


def mono_project(C, tone=None):
    """Monochrome deliverable of a 33^3 table C: (f_R(Y), f_G(Y), f_B(Y)), Y = 3-axis monotone projection of luma(C).
    `tone` (mono_tone_curve) defaults to C's own gray axis. Returns (Out, info); quantise with q12 afterwards."""
    C = np.asarray(C, np.float64)
    tone = mono_tone_curve(C) if tone is None else tone
    Yp, pinfo = monotone3(luma(C))
    out = np.clip(apply_tone(Yp, tone), 0, 1)
    return out, {"toning": "toned" if tone["toned"] else "neutral", "gray_tint_max_8bit": tone["gray_tint_max_8bit"],
                 "gray_tint_8bit": tone["gray_tint_8bit"], "projection": pinfo}


def detect_mono(T):
    """Is the look T (AdobeStd sRGB -> target sRGB, 33^3) essentially one 1D curve (black-and-white, optionally toned
    by luminance)? Model P = luma + gray-axis tint at that luma; for inputs with C*ab >= MONO_DETECT_MIN_IN_CHROMA the
    output chroma left off that curve, relative to the input chroma (gain), must stay tiny for nearly every colour:
    p90 <= MONO_DETECT_GAIN_P90 and p99 <= MONO_DETECT_GAIN_P99. Any colour film keeps a gain of about its saturation
    over most of the cube (a 15 % saturation vintage look -> ~0.15), so it never qualifies; extrapolated corners
    of a black-and-white fit only touch the top percent. Returns (bool, metrics)."""
    T = np.asarray(T, np.float64)
    if T.shape != (33, 33, 33, 3) or not np.isfinite(T).all():
        return False, {"error": f"T shape {T.shape} / non-finite"}
    T = np.clip(T, 0, 1)
    xs, delta = _diag_tint(T); Y = T @ LUMA
    P = np.clip(Y[..., None] + np.stack([np.interp(Y, xs, delta[:, c]) for c in range(3)], -1), 0, 1)
    labT, labP, labX = srgb_to_lab(T), srgb_to_lab(P), srgb_to_lab(grid(33))
    off = np.hypot(labT[..., 1] - labP[..., 1], labT[..., 2] - labP[..., 2])
    cin = np.hypot(labX[..., 1], labX[..., 2]); m = cin >= MONO_DETECT_MIN_IN_CHROMA
    gain = off[m] / cin[m]
    p90, p99 = (float(v) for v in np.percentile(gain, [90, 99]))
    ok = p90 <= MONO_DETECT_GAIN_P90 and p99 <= MONO_DETECT_GAIN_P99
    return bool(ok), {"gain_p50": round(float(np.median(gain)), 4), "gain_p90": round(p90, 4), "gain_p99": round(p99, 4),
                      "off_curve_dC_p99": round(float(np.percentile(off, 99)), 2), "off_curve_dC_max": round(float(off.max()), 2),
                      "gray_tint_max_8bit": round(float(np.abs(delta).max() * 255), 3),
                      "thresholds": {"gain_p90": MONO_DETECT_GAIN_P90, "gain_p99": MONO_DETECT_GAIN_P99, "min_in_chroma": MONO_DETECT_MIN_IN_CHROMA}}


def resolve_mono(mode, T):
    """--mono=auto|on|off -> (apply, detected, detect_metrics). auto applies only when detect_mono(T) is True."""
    if mode not in ("auto", "on", "off"):
        raise ValueError(f"mono mode {mode!r}")
    if mode == "off":
        return False, None, None
    det, metrics = detect_mono(T)
    return (det if mode == "auto" else True), det, metrics


def compose33(M, T=None, mono=False, info=None):
    """Deliverable table on the 33^3 grid: q12(monotone(T∘M)); mono=True -> q12(mono_project(T∘M)).
    `info` (dict, optional) receives the mono projection diagnostics."""
    T = load_T() if T is None else T
    g = grid(33).reshape(-1, 3)
    C = np.clip(apply_lut_tetra(T, np.clip(apply_lut(M, g), 0, 1)), 0, 1).reshape(33, 33, 33, 3)
    if not mono:
        return q12(monotone_own(C))
    out, mi = mono_project(C)
    G = q12(out)
    if info is not None:
        info.update(mi)
        info["own_channel_would_give_tint_8bit"] = tint_spread(q12(monotone_own(C)))
    return G


def highlight_knee(G, k, ceiling):
    """Optional smooth per-channel shoulder above k (0..1) towards `ceiling` (0..1); monotone, C1."""
    v = np.where(G <= k, G, k + (ceiling - k) * np.tanh((G - k) / (ceiling - k)))
    return q12(monotone_own(v))


def predict(G33, X): return apply_lut_tetra(G33, X)


def region_eval(pred, y, labA):
    de = de2000(srgb_to_lab(pred), srgb_to_lab(y))
    return {k: stats(de, m) for k, m in regions(labA).items()}, de
