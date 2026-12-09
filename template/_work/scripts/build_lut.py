"""Step 5: final 33^3 LUT  (Canon DPP base render -> target)  = q12(monotone(T ∘ M))  -> cache/lut_table33.npy

  M : Canon base render (sRGB) -> Adobe Standard (sRGB); 17^3 regularised LUT with linear-light affine prior.
      Trained on the user's RAWs (common.IMAGES: DPP render + aligned Adobe Standard reference, see render_bases.py /
      prep_targets.py adobe / register.py adobe) over valid_M (data.py): full frame for references exported lens OFF
      (common.LENS_ON_ADOBE = set()); r < 0.62 only for references listed in LENS_ON_ADOBE. Scores vs the target photos
      use the full valid mask: targets are exported lens OFF (common.CORR_ZERO), i.e. vignetting-consistent with the render.
  T : AdobeStd -> target (build_T.py).
lambda is chosen by leave-one-image-out ΔE2000 of T∘M against the target photos (all valid pixels, r < 0.98).
Without aligned target photos the LOO score falls back to ΔE(T∘M(x), T(yA)). With a single RAW there is nothing to
leave out: the middle lambda is used and the report says so (2+ RAWs, e.g. the bundled baseline pair).
A direct regularised M fit (no explicit vignetting model of the render) is used; it generalises best in LOO tests.

Options: --base Standard|Neutral|Faithful (default Standard; PF3 base id must match -> build_pf3.py)
         --lams 0.5,2,8   --samples 150000   --knee 0.85:233  (optional matte highlight shoulder, off by default)
Report: reports/lut_build.json"""
import common, sys, json, time, math, argparse, numpy as np

BASES = ("Standard", "Neutral", "Faithful", "Portrait", "Landscape", "Fine Detail")   # canon_engine.PICTURE_STYLE_IDS


def _finite(text, what):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{what}: 숫자가 아닙니다: {text!r}") from None
    if not math.isfinite(v):
        raise argparse.ArgumentTypeError(f"{what}: 유한한 숫자여야 합니다: {text!r}")
    return v


def parse_knee(text):
    """--knee=a:b -> (a, b): exactly two numbers, 0 < a < b/255 <= 1 (a = shoulder start 0..1, b = max 8-bit output)."""
    parts = str(text).split(":")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"--knee 는 시작점:최대8bit출력 두 숫자입니다 (예: 0.85:233): {text!r}")
    a, b = (_finite(v, "--knee") for v in parts)
    if not (0 < a < b / 255 <= 1):
        raise argparse.ArgumentTypeError(f"--knee 는 0 < 시작점 < 최대출력/255 <= 1 이어야 합니다 (예: 0.85:233): {text!r}")
    return a, b


def parse_lams(text):
    vals = [_finite(v, "--lams") for v in str(text).split(",")]
    if not vals or any(v <= 0 for v in vals):
        raise argparse.ArgumentTypeError(f"--lams 는 쉼표로 구분한 양수 목록입니다 (예: 0.5,2,8): {text!r}")
    return vals


def parse_samples(text):
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"--samples 는 정수입니다: {text!r}") from None
    if n <= 0:
        raise argparse.ArgumentTypeError(f"--samples 는 1 이상이어야 합니다: {text!r}")
    return n


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="build_lut.py", allow_abbrev=False,
                                 description="final 33^3 LUT (Canon base render -> target) -> cache/lut_table33.npy")
    ap.add_argument("--base", choices=BASES, default="Standard", help="Canon base style (default Standard)")
    ap.add_argument("--lams", type=parse_lams, default=[0.5, 2.0, 8.0], help="regularisation candidates (default 0.5,2,8)")
    ap.add_argument("--samples", type=parse_samples, default=150_000, help="samples per image (default 150000)")
    ap.add_argument("--knee", type=parse_knee, default=None, metavar="A:B", help="matte highlight shoulder, e.g. 0.85:233")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    import data, model as PM
    from color import srgb_to_lab, de2000
    BASE, LAMS, NS, KNEE = a.base, a.lams, a.samples, a.knee
    rng = np.random.default_rng(1234); t0 = time.time()
    def tick(*a): print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)

    IMGS = common.require_baseline("build_lut.py", BASE)
    T = PM.load_T()
    D = {i: data.load(i, BASE, need_target=False) for i in IMGS}
    HAS_T = all(D[i]["yT"] is not None for i in IMGS)
    for i, d in D.items():
        idx = np.flatnonzero(d["valid_M"].ravel()); s = rng.choice(idx, min(NS, idx.size), replace=False)
        d["Xs"], d["Ys"] = d["x"].reshape(-1, 3)[s], d["yA"].reshape(-1, 3)[s]
        v = d["valid"]; d["Xv"] = d["x"][v]; d["labAv"] = d["labA"][v]
        d["Yref"] = d["yT"][v] if HAS_T else PM.predict(T, d["yA"][v])
    tick("loaded", BASE, "targets" if HAS_T else "NO target photos (fallback score)")

    def fitM(tr, lam): return PM.fit_map(np.concatenate([D[i]["Xs"] for i in tr]), np.concatenate([D[i]["Ys"] for i in tr]), lam)

    res = {"config": {"base": BASE, "lams": LAMS, "samples_per_img": NS, "knee": KNEE, "score": "dE2000 vs target photos" if HAS_T else "dE2000 vs T(AdobeStd)",
                      "T": str(common.T_PATH.relative_to(common.WORK))}, "loo": {}}
    res["config"]["images"] = IMGS
    res["canon_original"] = {i: PM.region_eval(D[i]["Xv"], D[i]["Yref"], D[i]["labAv"])[0] for i in IMGS}
    if len(IMGS) >= 2:
        for lam in LAMS:
            r = {}
            for k in IMGS:
                G = PM.compose33(fitM([i for i in IMGS if i != k], lam), T)
                r[k] = PM.region_eval(PM.predict(G, D[k]["Xv"]), D[k]["Yref"], D[k]["labAv"])[0]
            res["loo"][str(lam)] = {"per_image": r, "mean_all": round(float(np.mean([r[k]["all"]["mean"] for k in r])), 3)}
            tick("lambda", lam, "LOO mean dE", res["loo"][str(lam)]["mean_all"], {k: r[k]["all"]["mean"] for k in r})
        best = min(LAMS, key=lambda l: res["loo"][str(l)]["mean_all"])
    else:
        best = sorted(LAMS)[len(LAMS) // 2]
        res["loo"] = {"skipped": "RAW 1장: leave-one-out 불가 (2장 이상 필요)"}
        tick("RAW 1장 -> LOO 생략, lambda", best)
    res["lambda"] = best
    G = PM.compose33(fitM(IMGS, best), T)
    if KNEE: G = PM.highlight_knee(G, KNEE[0], KNEE[1] / 255)
    res["mono"] = PM.mono_count(G); res["max_out_8bit"] = round(float(G.max() * 255), 1)
    res["in_sample"] = {i: PM.region_eval(PM.predict(G, D[i]["Xv"]), D[i]["Yref"], D[i]["labAv"])[0]["all"] for i in IMGS}
    res["summary"] = {"canon_original_mean": round(float(np.mean([res["canon_original"][i]["all"]["mean"] for i in IMGS])), 3),
                      "loo_mean": res["loo"][str(best)]["mean_all"] if str(best) in res["loo"] else None,
                      "in_sample_mean": round(float(np.mean([res["in_sample"][i]["mean"] for i in IMGS])), 3)}
    common.CACHE.mkdir(exist_ok=True); common.REPORTS.mkdir(exist_ok=True)
    np.save(common.LUT_PATH, G)
    json.dump(res, open(common.REPORTS / "lut_build.json", "w"), indent=1)
    tick("lambda", best, json.dumps(res["summary"]), "mono", res["mono"], "->", common.LUT_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
