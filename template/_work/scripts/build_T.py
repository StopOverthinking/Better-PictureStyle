"""Step 4: T = AdobeStandard -> target look, 33^3 LUT in the sRGB-encoded domain  -> cache/G_T33.npy

Sources (two mutually exclusive modes):
  1) Default (Hald pair exported from the user's Lightroom/ACR with identical export settings):
       HaldCLUT_AdobeStandard.tif (identity Hald, no preset; exported once)  ->  HaldCLUT_Identity.tif (new preset)
     The reference must be a real Lightroom export: Lightroom's no-preset rendering of HaldCLUT_Identity.png is not the
     identity (saturated colours move by tens of 8-bit levels), so the pair isolates the preset from that baseline.
     The Hald captures every *global* colour/tone operation Lightroom applies to an RGB image. Raw-only settings
     (camera profile / calibration, lens, local masks, grain) are NOT captured -> check the photo diagnostics below.
  2) Direct Adobe Creative Profile XMP import (--from-xmp=<PROFILE.xmp>):
       Decodes crs:RGBTable losslessly via xmp_profile.py and converts the declared color space to display-sRGB 33^3.
       Hald export is not needed. Slider-only develop presets without crs:RGBTable are rejected (use mode 1).

Options
  --from-xmp=<FILE>  import an Adobe Creative Profile .xmp containing crs:RGBTable directly as T (skips Hald).
  --with-photos[=w]  also fit on aligned photo pairs (AdobeStd -> target), base samples weighted w (default 0.2).
                     Use when the photo LOO table shows the Hald-only T missing raw-only settings.
Report: reports/T_build.json (per-image ΔE2000 of identity / Hald-T or xmp_T / photo+Hald LOO vs the target photos).
Photo pairs use the lens-consistent mask valid_T (data.py): r < common.LENS_ON_RMAX (0.62) wherever the Adobe reference
and the target differ in lens profile state. With references and targets exported with LensProfileEnable/Sharpness/
AutoLateralCA/ColorNoiseReduction = 0 (common.CORR_ZERO, common.LENS_ON_ADOBE = set()) nothing is masked and every
image uses the full frame. Sharpening / CA / colour-NR differences are suppressed by the 1-px blur + edge mask in data.load and
by the box-downsampling in prep_targets.py; the per-image settings are recorded under "photo_settings"."""
import common, sys, json, math, argparse, numpy as np
from color import srgb_enc, srgb_to_lab, de2000, ADOBE2SRGB, adobe_dec
import xmp_profile

N = 33


DEFAULT_W_HALD = 0.2


def _weight(text):
    """--with-photos weight: finite number >= 0 (0 = Hald samples off, photos + Hald-T prior only)."""
    try:
        w = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"숫자가 아닙니다: {text!r}") from None
    if not math.isfinite(w) or w < 0:
        raise argparse.ArgumentTypeError(f"0 이상의 유한한 숫자여야 합니다: {text!r}")
    return w


def _parse_args(argv):
    """--from-xmp=<FILE> | --from-xmp <FILE>; --with-photos (= 0.2) | --with-photos=w | --with-photos w.
    Unknown options / positional arguments -> exit 2."""
    ap = argparse.ArgumentParser(prog="build_T.py", allow_abbrev=False,
                                 description="T = AdobeStandard -> target look (33^3) -> cache/G_T33.npy")
    ap.add_argument("--from-xmp", metavar="PROFILE.xmp", help="Adobe Creative Profile .xmp with crs:RGBTable")
    ap.add_argument("--with-photos", nargs="?", const=DEFAULT_W_HALD, default=None, type=_weight, metavar="W",
                    help=f"also fit on aligned photo pairs; Hald sample weight W (default {DEFAULT_W_HALD})")
    a = ap.parse_args(argv)
    if a.from_xmp is not None and not a.from_xmp.strip():
        ap.error("--from-xmp 에 크리에이티브 프로필 .xmp 경로를 지정하세요")
    if a.from_xmp is not None and a.with_photos is not None:
        ap.error("--from-xmp 와 --with-photos 는 함께 사용할 수 없습니다")
    return a


def _grid(n):
    g = np.linspace(0.0, 1.0, n)
    return np.stack(np.meshgrid(g, g, g, indexing="ij"), -1)


def main(argv=None):
    opt = _parse_args(sys.argv[1:] if argv is None else argv)
    W_HALD = opt.with_photos                  # None = Hald-only T; an explicit 0 really means weight 0
    XMP_PATH = opt.from_xmp

    if XMP_PATH is not None:
        try:
            G_base, xmp_meta = xmp_profile.load_xmp_profile_as_srgb33(XMP_PATH, target_n=N)
        except (OSError, ValueError) as exc:
            sys.exit(f"XMP 임포트 거부: {exc}")
        res = {
            "mode": "xmp_rgbtable",
            "grid_vs_identity_meanabs_8bit": xmp_meta["grid_vs_identity_meanabs_8bit"],
            "xmp_profile": xmp_meta,
        }
        print("XMP T:", {k: v for k, v in xmp_meta.items() if k != "warnings"}, flush=True)
        for w in xmp_meta.get("warnings", []):
            print("WARN:", w, flush=True)
        apply_tetra = xmp_profile.apply_lut_tetra
        hin = hout = None
        fit_lut = None
    else:
        import tifffile
        from lutfit import fit_lut, apply_lut, apply_lut_tetra

        def hald_srgb(path):
            a = tifffile.imread(path).astype(float).reshape(-1, 3) / 65535
            return srgb_enc(np.clip(adobe_dec(a) @ ADOBE2SRGB.T, 0, 1))

        if not common.HALD_ADOBE.exists():
            sys.exit(f"{common.HALD_ADOBE.name} 없음 -> Lightroom/ACR 에서 {common.HALD_IDENTITY.name} 를 프리셋 없이 "
                     "16-bit Adobe RGB TIFF 로 한 번 내보내 template/ 에 두세요 (template/README.md 'Hald 내보내기'). "
                     "crs:RGBTable 크리에이티브 프로필이라면 build_T.py --from-xmp=<PROFILE.xmp> 를 쓰면 Hald 가 필요 없습니다.")
        if not common.HALD_TARGET.exists():
            sys.exit(f"{common.HALD_TARGET.name} 없음 -> {common.HALD_IDENTITY.name} 에 새 프리셋을 적용해 같은 조건으로 내보내세요")
        hin, hout = hald_srgb(common.HALD_ADOBE), hald_srgb(common.HALD_TARGET)
        if hin.shape != hout.shape:
            sys.exit(f"Hald 크기 불일치 {hin.shape} vs {hout.shape}")
        G_base = np.clip(fit_lut(hin, hout, n=N, lam=0.3), 0, 1)
        fit_rms = float(np.sqrt(((apply_lut(G_base, hin) - hout) ** 2).mean()) * 255)
        res = {
            "mode": "hald",
            "hald_fit_rms_8bit": round(fit_rms, 3),
            "hald_mean_shift_8bit": round(float(np.abs(hout - hin).mean() * 255), 3),
            "grid_vs_identity_meanabs_8bit": round(float(np.abs(G_base - _grid(N)).mean() * 255), 3),
        }
        print("Hald T:", res, flush=True)
        apply_tetra = apply_lut_tetra

    imgs = [i for i in common.IMAGES if (common.CACHE / "aligned" / f"{i}_target.npy").exists()]
    G_final = G_base
    if imgs and XMP_PATH is not None:
        print(f"WARN: --from-xmp 모드는 prep_targets/register 를 실행하지 않습니다. 이전 Lightroom 경로 실행에서 남은 "
              f"cache/aligned/<ID>_target.npy ({', '.join(imgs)}) 를 사진 진단(xmp_T 진단 · build_lut 점수 · 미리보기)에 "
              "그대로 사용합니다 -> 다른 룩의 보정본이면 수치가 이 프로필과 무관합니다(stale-risk). "
              "필요하면 해당 target 캐시를 지우거나 이 룩의 <ID>.tif 로 prep_targets/register 를 다시 실행하세요.", flush=True)
    elif imgs:
        stale = [f"{i} ({why})" for i in imgs
                 for ok, why in [common.cache_status(common.CACHE / "aligned" / f"{i}_target.npy",
                                                     [common.CACHE / "targets" / f"{i}_target_linAdobe.npy",
                                                      common.render_png(i)], strict=True)] if not ok]
        if stale:
            print("WARN: 정합 target 캐시가 최신이 아닐 수 있습니다: " + ", ".join(stale)
                  + " -> prep_targets.py && register.py 를 먼저 실행하세요", flush=True)
    if imgs:
        import data
        D = {i: data.load(i) for i in imgs}
        rng = np.random.default_rng(5)

        def samples(d, n=60_000):
            idx = np.flatnonzero(d["valid_T"].ravel())
            s = rng.choice(idx, min(n, idx.size), replace=False)
            return d["yA"].reshape(-1, 3)[s], d["yT"].reshape(-1, 3)[s]

        S = {i: samples(D[i]) for i in imgs}
        res["photo_settings"] = {}
        for i in imgs:
            a, t = common.crs_settings(i, "adobe"), common.crs_settings(i, "target")
            res["photo_settings"][i] = {
                "adobe": {k: v[0] for k, v in a.items()},
                "target": {k: v[0] for k, v in t.items()},
                "target_source": sorted({v[1] for v in t.values() if v[1]}),
                "lens_mismatch_masked": bool(D[i]["lens_mismatch"]),
                "mask_frac": round(float(D[i]["valid_T"].mean()), 3),
            }
            bad = common.corr_violations({k: v[0] for k, v in t.items()})
            print(
                i,
                "mask",
                "r<%.2f (lens Adobe/target differ)" % common.LENS_ON_RMAX if D[i]["lens_mismatch"] else "full",
                "valid_frac",
                res["photo_settings"][i]["mask_frac"],
                ("WARN target " + ",".join(bad)) if bad else "",
                flush=True,
            )

        def fit_joint(tr):
            X = np.concatenate([S[i][0] for i in tr] + [hin])
            Y = np.concatenate([S[i][1] for i in tr] + [hout])
            w = np.r_[np.ones(sum(len(S[i][0]) for i in tr)), np.full(len(hin), DEFAULT_W_HALD if W_HALD is None else W_HALD)]
            return np.clip(fit_lut(X, Y, n=N, lam=1.0, w=w, prior=G_base), 0, 1)

        loo = {}
        base_key = "xmp_T" if XMP_PATH is not None else "hald_T"
        for k in imgs:
            d = D[k]
            v = d["valid_T"]
            labT = srgb_to_lab(d["yT"][v])
            e = lambda G: round(float(de2000(srgb_to_lab(apply_tetra(G, d["yA"][v])), labT).mean()), 3) if G is not None else None
            loo[k] = {"identity": round(float(de2000(srgb_to_lab(d["yA"][v]), labT).mean()), 3), base_key: e(G_base)}
            if fit_lut is not None and len(imgs) > 1:
                loo[k]["photo+hald_LOO"] = e(fit_joint([i for i in imgs if i != k]))
            print(k, loo[k], flush=True)
        res["photo_dE2000_vs_target"] = loo
        res["mean"] = {
            m: round(float(np.mean([loo[k][m] for k in imgs if loo[k].get(m) is not None])), 3)
            for m in loo[imgs[0]]
            if loo[imgs[0]][m] is not None
        }
        print("mean:", res["mean"], flush=True)
        if W_HALD is not None:
            G_final = fit_joint(imgs)
            res["mode"] = f"photo+hald(w_hald={W_HALD})"
    else:
        print("정합된 target 사진 없음 (prep_targets/register 미실행) -> 사진 진단 생략", flush=True)
        if W_HALD is not None:
            sys.exit("--with-photos 는 정합된 target 사진이 필요합니다")

    common.CACHE.mkdir(exist_ok=True)
    np.save(common.T_PATH, G_final.astype(np.float64))
    common.REPORTS.mkdir(exist_ok=True)
    with open(common.REPORTS / "T_build.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, ensure_ascii=False)
    print("saved", common.T_PATH, "mode", res["mode"])


if __name__ == "__main__":
    main()
