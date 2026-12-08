"""Step 5: final 33^3 LUT  (Canon DPP base render -> target)  = q12(monotone(T ∘ M))  -> cache/lut_table33.npy

  M : Canon base render (sRGB) -> Adobe Standard (sRGB); 17^3 regularised LUT with linear-light affine prior.
      Trained on valid_M (data.py): full frame, because all four Adobe references are lens OFF (common.LENS_ON_ADOBE
      = set(), 2026-12-08); r < 0.62 would only apply to references listed in LENS_ON_ADOBE. Scores vs the target photos use the full valid mask: targets are exported lens OFF
      (common.CORR_ZERO), i.e. vignetting-consistent with the DPP render.
  T : AdobeStd -> target (build_T.py).
lambda is chosen by leave-one-image-out ΔE2000 of T∘M against the target photos (all valid pixels, r < 0.98).
Without aligned target photos the LOO score falls back to ΔE(T∘M(x), T(yA)).
This is the Portra project's 'v1 method', which generalised best (LOO 2.66 vs 3.65 for the vignetting-model v2).

Options: --base Standard|Neutral|Faithful (default Standard; PF3 base id must match -> build_pf3.py)
         --lams 0.5,2,8   --samples 150000   --knee 0.85:233  (optional matte highlight shoulder, off by default)
Report: reports/lut_build.json"""
import common, sys, json, time, numpy as np
import data, model as PM
from color import srgb_to_lab, de2000

opt = {a.split("=")[0]: (a.split("=")[1] if "=" in a else "") for a in sys.argv[1:]}
BASE = opt.get("--base") or "Standard"
LAMS = [float(v) for v in (opt.get("--lams") or "0.5,2,8").split(",")]
NS = int(opt.get("--samples") or 150_000)
KNEE = tuple(float(v) for v in opt["--knee"].split(":")) if opt.get("--knee") else None
rng = np.random.default_rng(1234); t0 = time.time()
def tick(*a): print(f"[{time.time() - t0:6.1f}s]", *a, flush=True)

T = PM.load_T()
D = {i: data.load(i, BASE, need_target=False) for i in common.IMAGES}
HAS_T = all(D[i]["yT"] is not None for i in common.IMAGES)
for i, d in D.items():
    idx = np.flatnonzero(d["valid_M"].ravel()); s = rng.choice(idx, min(NS, idx.size), replace=False)
    d["Xs"], d["Ys"] = d["x"].reshape(-1, 3)[s], d["yA"].reshape(-1, 3)[s]
    v = d["valid"]; d["Xv"] = d["x"][v]; d["labAv"] = d["labA"][v]
    d["Yref"] = d["yT"][v] if HAS_T else PM.predict(T, d["yA"][v])
tick("loaded", BASE, "targets" if HAS_T else "NO target photos (fallback score)")

def fitM(tr, lam): return PM.fit_map(np.concatenate([D[i]["Xs"] for i in tr]), np.concatenate([D[i]["Ys"] for i in tr]), lam)

res = {"config": {"base": BASE, "lams": LAMS, "samples_per_img": NS, "knee": KNEE, "score": "dE2000 vs target photos" if HAS_T else "dE2000 vs T(AdobeStd)",
                  "T": str(common.T_PATH.relative_to(common.WORK))}, "loo": {}}
res["canon_original"] = {i: PM.region_eval(D[i]["Xv"], D[i]["Yref"], D[i]["labAv"])[0] for i in common.IMAGES}
for lam in LAMS:
    r = {}
    for k in common.IMAGES:
        G = PM.compose33(fitM([i for i in common.IMAGES if i != k], lam), T)
        r[k] = PM.region_eval(PM.predict(G, D[k]["Xv"]), D[k]["Yref"], D[k]["labAv"])[0]
    res["loo"][str(lam)] = {"per_image": r, "mean_all": round(float(np.mean([r[k]["all"]["mean"] for k in r])), 3)}
    tick("lambda", lam, "LOO mean dE", res["loo"][str(lam)]["mean_all"], {k: r[k]["all"]["mean"] for k in r})
best = min(LAMS, key=lambda l: res["loo"][str(l)]["mean_all"]); res["lambda"] = best
G = PM.compose33(fitM(common.IMAGES, best), T)
if KNEE: G = PM.highlight_knee(G, KNEE[0], KNEE[1] / 255)
res["mono"] = PM.mono_count(G); res["max_out_8bit"] = round(float(G.max() * 255), 1)
res["in_sample"] = {i: PM.region_eval(PM.predict(G, D[i]["Xv"]), D[i]["Yref"], D[i]["labAv"])[0]["all"] for i in common.IMAGES}
res["summary"] = {"canon_original_mean": round(float(np.mean([res["canon_original"][i]["all"]["mean"] for i in common.IMAGES])), 3),
                  "loo_mean": res["loo"][str(best)]["mean_all"],
                  "in_sample_mean": round(float(np.mean([res["in_sample"][i]["mean"] for i in common.IMAGES])), 3)}
np.save(common.LUT_PATH, G)
json.dump(res, open(common.REPORTS / "lut_build.json", "w"), indent=1)
tick("lambda", best, json.dumps(res["summary"]), "mono", res["mono"], "->", common.LUT_PATH)
