"""Step 4: T = AdobeStandard -> target look, 33^3 LUT in the sRGB-encoded domain  -> cache/G_T33.npy

Source: Hald pair exported from Lightroom with identical export settings
   HaldCLUT_AdobeStandard.tif (Adobe, no preset)  ->  HaldCLUT_Identity.tif (new preset)
The Hald captures every *global* colour/tone operation Lightroom applies to an RGB image. Raw-only settings
(camera profile / calibration, lens, local masks, grain) are NOT captured -> check the photo diagnostics below.

Options
  --with-photos[=w]  also fit on aligned photo pairs (AdobeStd -> target), Hald samples weighted w (default 0.2).
                     Use when the photo LOO table shows the Hald-only T missing raw-only settings.
Report: reports/T_build.json (per-image ΔE2000 of identity / Hald-T / photo+Hald LOO vs the target photos).
Photo pairs use the lens-consistent mask valid_T (data.py): r < common.LENS_ON_RMAX (0.62) wherever the Adobe reference
and the target differ in lens profile state. With the template's base <ID>.xmp (LensProfileEnable/Sharpness/
AutoLateralCA/ColorNoiseReduction = 0) nothing is masked: since 2026-12-08 all four Adobe references are also lens OFF
(common.LENS_ON_ADOBE = set()), so every image uses the full frame unless a target is exported lens ON. Sharpening / CA / colour-NR differences are suppressed by the 1-px blur + edge mask in data.load and
by the box-downsampling in prep_targets.py; the per-image settings are recorded under "photo_settings"."""
import common, sys, json, numpy as np, tifffile
from color import srgb_enc, srgb_to_lab, de2000, ADOBE2SRGB, adobe_dec
from lutfit import fit_lut, apply_lut, apply_lut_tetra, grid
import data

N = 33
opt = {a.split("=")[0]: (a.split("=")[1] if "=" in a else "") for a in sys.argv[1:]}
W_HALD = float(opt["--with-photos"] or 0.2) if "--with-photos" in opt else None


def hald_srgb(path):
    a = tifffile.imread(path).astype(float).reshape(-1, 3) / 65535
    return srgb_enc(np.clip(adobe_dec(a) @ ADOBE2SRGB.T, 0, 1))


for p in (common.HALD_ADOBE, common.HALD_TARGET):
    if not p.exists(): sys.exit(f"{p.name} 없음 -> README 의 'Hald 내보내기' 절차를 따르세요")
hin, hout = hald_srgb(common.HALD_ADOBE), hald_srgb(common.HALD_TARGET)
if hin.shape != hout.shape: sys.exit(f"Hald 크기 불일치 {hin.shape} vs {hout.shape}")
G_hald = np.clip(fit_lut(hin, hout, n=N, lam=0.3), 0, 1)
fit_rms = float(np.sqrt(((apply_lut(G_hald, hin) - hout) ** 2).mean()) * 255)
res = {"hald_fit_rms_8bit": round(fit_rms, 3), "hald_mean_shift_8bit": round(float(np.abs(hout - hin).mean() * 255), 3),
       "grid_vs_identity_meanabs_8bit": round(float(np.abs(G_hald - grid(N)).mean() * 255), 3)}
print("Hald T:", res, flush=True)

imgs = [i for i in common.IMAGES if data.has_target(i)]
G_final = G_hald; res["mode"] = "hald"
if imgs:
    D = {i: data.load(i) for i in imgs}
    rng = np.random.default_rng(5)
    def samples(d, n=60_000):
        idx = np.flatnonzero(d["valid_T"].ravel()); s = rng.choice(idx, min(n, idx.size), replace=False)
        return d["yA"].reshape(-1, 3)[s], d["yT"].reshape(-1, 3)[s]
    S = {i: samples(D[i]) for i in imgs}
    res["photo_settings"] = {}
    for i in imgs:
        a, t = common.crs_settings(i, "adobe"), common.crs_settings(i, "target")
        res["photo_settings"][i] = {"adobe": {k: v[0] for k, v in a.items()}, "target": {k: v[0] for k, v in t.items()},
                                    "target_source": sorted({v[1] for v in t.values() if v[1]}),
                                    "lens_mismatch_masked": bool(D[i]["lens_mismatch"]),
                                    "mask_frac": round(float(D[i]["valid_T"].mean()), 3)}
        bad = common.corr_violations({k: v[0] for k, v in t.items()})
        print(i, "mask", "r<%.2f (lens Adobe/target differ)" % common.LENS_ON_RMAX if D[i]["lens_mismatch"] else "full",
              "valid_frac", res["photo_settings"][i]["mask_frac"], ("WARN target " + ",".join(bad)) if bad else "", flush=True)
    def fit_joint(tr):
        X = np.concatenate([S[i][0] for i in tr] + [hin]); Y = np.concatenate([S[i][1] for i in tr] + [hout])
        w = np.r_[np.ones(sum(len(S[i][0]) for i in tr)), np.full(len(hin), W_HALD or 0.2)]
        return np.clip(fit_lut(X, Y, n=N, lam=1.0, w=w, prior=G_hald), 0, 1)
    loo = {}
    for k in imgs:
        d = D[k]; v = d["valid_T"]; labT = srgb_to_lab(d["yT"][v])
        e = lambda G: round(float(de2000(srgb_to_lab(apply_lut_tetra(G, d["yA"][v])), labT).mean()), 3) if G is not None else None
        loo[k] = {"identity": round(float(de2000(srgb_to_lab(d["yA"][v]), labT).mean()), 3), "hald_T": e(G_hald)}
        if len(imgs) > 1: loo[k]["photo+hald_LOO"] = e(fit_joint([i for i in imgs if i != k]))
        print(k, loo[k], flush=True)
    res["photo_dE2000_vs_target"] = loo
    res["mean"] = {m: round(float(np.mean([loo[k][m] for k in imgs if loo[k].get(m) is not None])), 3) for m in loo[imgs[0]] if loo[imgs[0]][m] is not None}
    print("mean:", res["mean"], flush=True)
    if W_HALD is not None:
        G_final = fit_joint(imgs); res["mode"] = f"photo+hald(w_hald={W_HALD})"
else:
    print("정합된 target 사진 없음 (prep_targets/register 미실행) -> Hald 전용 T, 사진 진단 생략", flush=True)
    if W_HALD is not None: sys.exit("--with-photos 는 정합된 target 사진이 필요합니다")
common.CACHE.mkdir(exist_ok=True); np.save(common.T_PATH, G_final.astype(np.float64))
common.REPORTS.mkdir(exist_ok=True); json.dump(res, open(common.REPORTS / "T_build.json", "w"), indent=1)
print("saved", common.T_PATH, "mode", res["mode"])
