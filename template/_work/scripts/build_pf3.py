"""Step 6: write PF3 files from cache/lut_table33.npy  ->  pf3/<NAME>_LUT.pf3  (+ pf3/<NAME>_Native.pf3 with --native)

LUT PF3 (camera-registration format, exactly 434,511 B):
  base template common.resolve_base_pf3(): ref_pf3/PSE_Standard.pf3 if the user saved one from Picture Style Editor,
  else ref_pf3/runtime_Standard.pf3 generated locally by the installed EdsCFParse.dll (identity 33^3 tables),
  0x114 = base style id of the M fit (Standard = 0x81),
  0x115 contrast/saturation/colour-tone 0; sharpness from the base, or --sharpness=S:F:T (default 2:2:3) when the
  base carries none (runtime base),
  0x40001070 / 0x40001071 = LUT ∘ base tables (12-bit 33^3, own-channel monotone). A monochrome LUT (lut_build.json
  mono_applied) is re-projected with model.mono_project and its own gray-axis toning curve instead, so a non-identity
  base table cannot bring residual colour back (own-channel flattening of a mono table would tint it).
Native PF3 (optional, size differs -> register via EOS Utility directly): PSE native records
  (tone curve 9 pts + 6 axes + <=12 specific colours) distilled from the LUT + emulator-baked tables.
  Needs reports/native_calibration.json (native_calib.py, preset-independent).
Integrity: Canon EdsCFParse read-back of every property, inspect_pf3, validate_canon_table x2, 0x70 read-back,
base id, PSP header, size, monotonicity, SHA256 x2.  Report: reports/pf3_build.json
Options: --name NAME (default env PF3_STYLE_NAME / common.STYLE_NAME)  --native  --sharpness=S:F:T
  Option values may be given as --opt=value or --opt value; unknown options -> exit 2.
  The internal PF3 title is <NAME>_LUT (<NAME>_Native) when it fits the 31-byte title field, otherwise the bare <NAME>
  (one WARN line; never a truncated string). File names stay <NAME>_LUT.pf3 / <NAME>_Native.pf3.
Each PF3 is written to a temporary .pf3 in pf3/ and moved to its final name only after every check passes."""
import common, os, sys, json, time, itertools, argparse
import numpy as np
from scipy.optimize import least_squares
from pf3io import read_all, write_all, table_to_array, array_to_table, title_bytes, sha256
import canon_engine as E
import model as PM
import data
from lutfit import apply_lut_tetra, grid
from color import srgb_to_lab, de2000


SHARP_DEFAULT = (2, 2, 3)
# Canon Picture Style sharpness ranges (Picture Style Editor / Studio sliders, studio/canon_style_studio.py):
# strength 0..7, fineness 1..5, threshold 1..5.
SHARP_RANGES = (("강도", 0, 7), ("세밀도", 1, 5), ("임계값", 1, 5))


def parse_sharpness(text):
    """--sharpness=S:F:T -> (S, F, T) integers within SHARP_RANGES."""
    parts = str(text).split(":")
    try:
        vals = tuple(int(v) for v in parts)
    except ValueError:
        vals = ()
    if len(vals) != 3 or len(parts) != 3:
        raise argparse.ArgumentTypeError(f"--sharpness 는 강도:세밀도:임계값 정수 세 개입니다 (예: 2:2:3): {text!r}")
    for v, (nm, lo, hi) in zip(vals, SHARP_RANGES):
        if not lo <= v <= hi:
            raise argparse.ArgumentTypeError(f"--sharpness {nm} {v} 이(가) 범위 {lo}..{hi} 밖입니다: {text!r}")
    return vals


def compose_table(G, tb, tone=None):
    """G∘template table tb (33^3) -> (12-bit table, stats). tone=None: own-channel monotone projection (composition
    can re-introduce tiny inversions); tone = model.mono_tone_curve(LUT): monochrome re-projection (luma 3-axis
    monotone + the LUT's toning curve) so the composed table stays on the LUT's 1D curve. Base-table codes of grid
    nodes are read as the exact nodes (model.snap_q12_nodes), so an identity base keeps G bit for bit."""
    a = PM.q12(apply_lut_tetra(G, PM.snap_q12_nodes(tb, G.shape[0]).reshape(-1, 3)).reshape(tb.shape))
    ap = PM.q12(PM.monotone_own(a) if tone is None else PM.mono_project(a, tone)[0])
    st = {"mode": "own" if tone is None else "mono", "violations_before": PM.mono_count(a), "violations_after": PM.mono_count(ap),
          "max_abs_change_8bit": round(float(np.abs(ap - a).max() * 255), 2)}
    if tone is not None:
        st["residual_tint_8bit"] = PM.tint_spread(ap)
        st["off_curve_8bit"] = PM.off_curve_8bit(ap, tone)
    return ap, st


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="build_pf3.py", allow_abbrev=False,
                                 description="write pf3/<NAME>_LUT.pf3 (434,511 B) from cache/lut_table33.npy")
    ap.add_argument("--name", default=None, help="style name (default env PF3_STYLE_NAME / NewStyle)")
    ap.add_argument("--native", action="store_true", help="also distil pf3/<NAME>_Native.pf3")
    ap.add_argument("--sharpness", type=parse_sharpness, default=None, metavar="S:F:T",
                    help="sharpness for a base without sharpness (default 2:2:3)")
    a = ap.parse_args(argv)
    if a.name is None:
        a.name = common.STYLE_NAME
    a.titles, a.title_warnings = {}, []
    try:
        for kind in ("LUT", "Native") if a.native else ("LUT",):
            a.titles[kind], warn = common.pf3_title(a.name, f"_{kind}")
            if warn: a.title_warnings.append(warn)
    except ValueError as ex:
        ap.error(f"--name: {ex}")
    return a


def main(argv=None):
    a = parse_args(argv)
    NAME = a.name
    SHARP = a.sharpness or SHARP_DEFAULT
    W = common.WORK; PF = common.PF3_DIR; REP = common.REPORTS
    t0 = time.time()
    def tick(*a): print(f"[{time.time() - t0:7.1f}s]", *a, flush=True)
    for warn in a.title_warnings: tick(warn)
    LB_JSON = REP / "lut_build.json"
    LB = {}
    if LB_JSON.exists():
        with open(LB_JSON, encoding="utf-8") as fh: LB = json.load(fh)
    BASE = LB["config"]["base"] if LB else "Standard"
    MONO = bool(LB.get("mono_applied", False))
    BASE_ID = E.PICTURE_STYLE_IDS[BASE]
    if not common.LUT_PATH.exists(): sys.exit(f"{common.LUT_PATH.name} 없음 -> 먼저 build_lut.py 실행")
    G2 = np.load(common.LUT_PATH)
    log = {"name": NAME, "base": BASE, "base_id": hex(BASE_ID), "lut": str(common.LUT_PATH.relative_to(W)), "lut_mono": PM.mono_count(G2),
           "mono_applied": MONO}
    TONE = PM.mono_tone_curve(G2) if MONO else None
    if MONO:
        log["mono_toning"] = "toned" if TONE["toned"] else "neutral"
        tick("monochrome LUT -> mono re-projection of the composed tables", log["mono_toning"], "lut tint", PM.tint_spread(G2))

    # ================================================================== PF3 serialisation
    try:
        BASE_PF3 = common.resolve_base_pf3()
    except Exception as ex:
        sys.exit(f"베이스 PF3 준비 실패: {ex}")
    log["base_template"] = {"path": str(BASE_PF3.relative_to(W)), "source": "user" if BASE_PF3 == common.USER_BASE_PF3 else "runtime-generated",
                            "sha256": sha256(BASE_PF3)}
    tick("base template", log["base_template"])
    tmpl = read_all(BASE_PF3)
    _bs = E.parse_basic_0115(tmpl[0x115])
    SHARP_OVERRIDE = not any(_bs[k] for k in ("sharp_strength", "fineness", "threshold"))
    log["sharpness"] = dict(zip(("sharp_strength", "fineness", "threshold"), SHARP)) if SHARP_OVERRIDE else "base"
    if a.sharpness is not None and not SHARP_OVERRIDE:
        tick(f"WARN: 베이스 템플릿에 샤프니스가 있어 --sharpness={':'.join(map(str, a.sharpness))} 는 적용되지 않습니다 "
             f"(베이스 값 {_bs['sharp_strength']}:{_bs['fineness']}:{_bs['threshold']} 유지)")
    t70b, t71b = table_to_array(tmpl[0x40001070]), table_to_array(tmpl[0x40001071])
    COMPOSE_PROJ = {}
    def compose_tables(G, tag="", tone=None):
        """G∘template for both tables (compose_table), 12-bit."""
        out = []
        for nm_, tb in (("0x70", t70b), ("0x71", t71b)):
            ap, COMPOSE_PROJ[f"{tag}{nm_}"] = compose_table(G, tb, tone)
            out.append(array_to_table(ap))
        return out[0], out[1]

    def make(name, title, G, native=None, tone=None):
        """Write pf3/<name>.pf3 with internal title `title` (= name, or the bare style name when name > 31 bytes)."""
        import native_model as nm
        p = dict(tmpl); p[0x40001002] = title_bytes(title); p[0x114] = int(BASE_ID).to_bytes(4, "little")
        p[0x115] = E.modify_basic_0115(tmpl[0x115], 0, 0, 0, SHARP_OVERRIDE, *SHARP)   # contrast/sat/colour-tone 0
        p[0x40001070], p[0x40001071] = compose_tables(G, name + ':', tone)
        if native:
            p[0x40001065] = nm.build_curve(native["curve"])
            axes_rec = [tuple(int(v) for v in a) for a in native["axes"]]
            p[0x40001061] = nm.build_axes(tmpl[0x40001061], axes_rec); p[0x40001062] = nm.build_axes(tmpl[0x40001062], axes_rec)
            p[0x40001023] = nm.build_specific(native["specific"]); p[0x4000102B] = p[0x40001023]
            p[0x40001008] = nm.build_1008(axes_rec, native["specific"])
        path = PF / f"{name}.pf3"
        tmp = PF / f"~tmp{os.getpid()}_{name}.pf3"          # same folder (inside _work: pf3io write guard), .pf3 suffix
        try:
            sha = write_all(tmp, p)
            back = read_all(tmp); mism = [hex(k) for k in p if back.get(k) != p[k]]
            ins = E.inspect_pf3(common.EDS_DLL, tmp)
            E.validate_canon_table(ins["table"]); E.validate_canon_table(ins["table70"])
            t70 = table_to_array(ins["table70"]); t71 = table_to_array(ins["table"])
            rt = float(np.abs(t70 - table_to_array(p[0x40001070])).max())
            gray = np.array([t70[i, i, i].mean() for i in range(33)])
            rec = {"path": str(path.relative_to(W)), "size": tmp.stat().st_size, "sha256": sha, "sha256_recheck": sha256(tmp) == sha,
                   "title": title, "readback_mismatch_props": mism, "inspect_title": ins["title"], "inspect_basic": ins["basic"], "validate_canon_table": "ok(12,3,33)x2",
                   "table70_readback_maxabs": rt, "base_id": ins["props"][0x114].hex(), "psp_header": tmp.read_bytes()[4:7].decode(),
                   "monotonicity_table70": PM.mono_count(t70), "monotonicity_table71": PM.mono_count(t71),
                   "table70_white_in_out_8bit": [round(float(v * 255), 1) for v in t70[-1, -1, -1]],
                   "table70_gray_axis_8bit": [round(float(gray[i] * 255), 1) for i in (0, 8, 16, 24, 32)]}
            ok = (not mism and rec["sha256_recheck"] and rt == 0 and rec["base_id"] == int(BASE_ID).to_bytes(4, "little").hex() and rec["psp_header"] == "PSP"
                  and sum(rec["monotonicity_table70"].values()) == 0 and sum(rec["monotonicity_table71"].values()) == 0
                  and (native is not None or rec["size"] == common.PF3_LUT_SIZE))
            rec["all_checks_pass"] = bool(ok)
            if ok:
                os.replace(tmp, path)
            else:
                rec["written"] = False
                tick(f"{name}: 검사 실패 -> {path.name} 로 옮기지 않음 (임시 파일 삭제" +
                     (", 이전 실행의 같은 이름 파일은 그대로 남아 있음)" if path.exists() else ")"))
            return rec
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass

    log["pf3"] = {"LUT": make(f"{NAME}_LUT", a.titles["LUT"], G2, tone=TONE)}
    tick("LUT", json.dumps(log["pf3"]["LUT"]))

    # ================================================================== optional Native distillation
    if a.native:
        import native_model as nm
        CALP = REP / "native_calibration.json"
        if not CALP.exists(): sys.exit("reports/native_calibration.json 없음 -> 먼저 native_calib.py 실행")
        with open(CALP, encoding="utf-8") as fh: CAL = json.load(fh)["best_cfg"]
        CFG = dict(space=CAL["space"], order=CAL["order"], weight=CAL["weight"], smode=CAL["smode"], sat_knee=float(CAL["sat_knee"]),
                   k=tuple(float(v) for v in (CAL["k"] if isinstance(CAL["k"], (list, tuple)) else eval(CAL["k"].replace("np.float64", "")))))
        rng = np.random.default_rng(77)
        CURVE_X = [0, 32, 64, 96, 128, 160, 192, 224, 255]; N_PER = 6000; G9 = grid(9).reshape(-1, 3)
        pool = {}
        IMGS = common.require_baseline("build_pf3.py --native", BASE, min_n=2)
        for img in IMGS:
            d = data.load(img, BASE, need_target=False)
            pool[img] = d["x"].reshape(-1, 3)[rng.choice(np.flatnonzero(d["valid"].ravel()), N_PER, replace=False)]

        def make_set(imgs):
            X = np.concatenate([pool[i] for i in imgs] + [G9]); Y = apply_lut_tetra(G2, X)
            w = np.r_[np.ones(len(X) - len(G9)), 0.3 * np.ones(len(G9))]; return X, srgb_to_lab(Y), w

        def unpack(p, centers):
            curve = list(zip(CURVE_X, np.clip(p[:9], 0, 255)))
            axes = [(p[9 + 2 * i], p[10 + 2 * i], 0) for i in range(6)]
            spec = [dict(center=c, lo=(c[0] - 25, max(0, c[1] - 22), max(0, c[2] - 22)), hi=(c[0] + 25, min(100, c[1] + 22), min(100, c[2] + 22)),
                         adj=(p[21 + 2 * j], p[22 + 2 * j], 0)) for j, c in enumerate(centers)]
            return dict(curve=curve, axes=axes, specific=spec)

        def resid(p, centers, X, labY, w, rho):
            y = nm.apply_native(X, unpack(p, centers), CFG); r = ((srgb_to_lab(y) - labY) * np.sqrt(w)[:, None]).ravel()
            if centers and rho > 0:
                adj = np.asarray(p[21:]).reshape(-1, 2) / np.array([30.0, 60.0]); r = np.r_[r, np.sqrt(rho * len(X)) * adj.ravel()]
            return r

        def gray_init():
            g = np.linspace(0, 1, 256); yg = apply_lut_tetra(G2, np.stack([g] * 3, -1)).mean(-1) * 255
            return [float(yg[x]) for x in CURVE_X]

        LB = np.r_[np.zeros(9), np.tile([-30, -60], 6)]; UB = np.r_[np.full(9, 255), np.tile([30, 60], 6)]

        def fit_curve_axes(X, labY, w):
            return least_squares(resid, np.r_[gray_init(), np.zeros(12)], args=([], X, labY, w, 0), bounds=(LB, UB), diff_step=1e-3, max_nfev=40).x

        def pick_centers(p, X, labY, k, min_hue_sep=20.0):
            n = len(X) - len(G9); y = nm.apply_native(X[:n], unpack(p, []), CFG); e = np.linalg.norm(srgb_to_lab(y) - labY[:n], axis=1)
            H, S, L = nm.rgb_to_hsl(X[:n]); m = S > 8
            F = np.c_[np.cos(np.radians(H[m])) * S[m] / 50, np.sin(np.radians(H[m])) * S[m] / 50, L[m] / 50]; wt = e[m] ** 2
            kk = k + 8                      # over-cluster, merge near-duplicates, keep the k heaviest
            cent = F[rng.choice(len(F), kk, replace=False, p=wt / wt.sum())]
            for _ in range(30):
                lab_ = np.argmin(((F[:, None] - cent[None]) ** 2).sum(-1), 1)
                cent = np.array([np.average(F[lab_ == j], axis=0, weights=wt[lab_ == j]) if (lab_ == j).any() else cent[j] for j in range(kk)])
            mass = np.array([wt[lab_ == j].sum() for j in range(kk)])
            C = []
            for c, ms in sorted(zip(cent, mass), key=lambda z: -z[1]):
                if len(C) >= k: break
                h = float(np.degrees(np.arctan2(c[1], c[0])) % 360); s = float(np.hypot(c[0], c[1]) * 50); l = float(c[2] * 50)
                if any(abs((h - q[0] + 180) % 360 - 180) < min_hue_sep and abs(s - q[1]) < 22 and abs(l - q[2]) < 22 for q in C): continue
                C.append((int(round(h)) % 360, int(np.clip(round(s), 1, 99)), int(np.clip(round(l), 1, 99))))
            return sorted(C)

        def conflict_pairs(spec):
            """overlapping hue windows (<25 deg) and S/L windows, opposite-sign saturation moves >= 10."""
            out = []
            for a, b in itertools.combinations(spec, 2):
                dh = abs((a["center"][0] - b["center"][0] + 180) % 360 - 180)
                if dh < 25 and abs(a["center"][1] - b["center"][1]) < 44 and abs(a["center"][2] - b["center"][2]) < 44 and a["adj"][1] * b["adj"][1] < 0 and min(abs(a["adj"][1]), abs(b["adj"][1])) >= 10:
                    out.append((a, b))
            return out

        RESOLVE_LOG = []
        def fit_full(imgs, k, rho, resolve=False):
            X, labY, w = make_set(imgs); p1 = fit_curve_axes(X, labY, w)
            centers = pick_centers(p1, X, labY, k)
            for it in range(4):
                p0 = np.r_[p1, np.zeros(2 * len(centers))]
                lb = np.r_[LB, np.tile([-30, -60], len(centers))]; ub = np.r_[UB, np.tile([30, 60], len(centers))]
                p = least_squares(resid, p0, args=(centers, X, labY, w, rho), bounds=(lb, ub), diff_step=1e-3, max_nfev=30).x
                pn = np.rint(p); pn[:9] = np.clip(pn[:9], 0, 255)
                nat = unpack(pn, centers); nat["specific"] = [e for e in nat["specific"] if any(abs(a) >= 1 for a in e["adj"])]
                if not resolve: return nat
                bad = conflict_pairs(nat["specific"])
                if not bad: return nat
                drop = {tuple(min(pr, key=lambda e: abs(e["adj"][1]))["center"]) for pr in bad}
                RESOLVE_LOG.append({"iter": it, "dropped_centers": sorted(drop)})
                centers = [c for c in centers if tuple(c) not in drop]
            return nat

        def holdout_err(nat, img):
            X = pool[img]; y = nm.apply_native(X, nat, CFG); return float(de2000(srgb_to_lab(y), srgb_to_lab(apply_lut_tetra(G2, X))).mean())

        K = 12; RHOS = [0.003, 0.01, 0.03, 0.1]; cv = {}
        for rho in RHOS:
            errs = [holdout_err(fit_full([i for i in IMGS if i != h], K, rho), h) for h in IMGS]
            cv[str(rho)] = {"per_img": [round(e, 3) for e in errs], "mean": round(float(np.mean(errs)), 3)}; tick("native rho", rho, cv[str(rho)])
        rho = min(RHOS, key=lambda r: cv[str(r)]["mean"])
        TRIALS = []; NAT = None
        for kf in (14, 16, 18, 20):
            RESOLVE_LOG.clear(); cand = fit_full(IMGS, kf, rho, resolve=True)
            TRIALS.append({"k_candidates": kf, "n_after_resolve": len(cand["specific"]), "conflicts": len(conflict_pairs(cand["specific"])), "resolve": list(RESOLVE_LOG)})
            tick("native trial", TRIALS[-1])
            if len(cand["specific"]) >= 10 and not conflict_pairs(cand["specific"]): NAT = cand; break
        if NAT is None: NAT = cand
        if len(NAT["specific"]) > 12:
            keep = sorted(NAT["specific"], key=lambda e: -np.hypot(e["adj"][0] / 30, e["adj"][1] / 60))[:12]
            cs = [tuple(e["center"]) for e in keep]; X_, labY_, w_ = make_set(IMGS)
            p1_ = np.r_[[b for _, b in NAT["curve"]], np.array(NAT["axes"])[:, :2].ravel()]
            lb_ = np.r_[LB, np.tile([-30, -60], 12)]; ub_ = np.r_[UB, np.tile([30, 60], 12)]
            pp = least_squares(resid, np.r_[p1_, np.array([e["adj"][:2] for e in keep]).ravel()], args=(cs, X_, labY_, w_, rho), bounds=(lb_, ub_), diff_step=1e-3, max_nfev=20).x
            pp = np.rint(pp); pp[:9] = np.clip(pp[:9], 0, 255); NAT = unpack(pp, cs)
            NAT["specific"] = [e for e in NAT["specific"] if any(abs(a) >= 1 for a in e["adj"])]
        NAT_raw = PM.q12(nm.apply_native(grid(33).reshape(-1, 3), NAT, CFG).reshape(33, 33, 33, 3)); NATG = PM.q12(PM.monotone_own(NAT_raw))
        log["native_fit"] = {"K": K, "rho_cv": cv, "rho": rho, "final_trials": TRIALS, "n_specific": len(NAT["specific"]),
                             "curve": [(int(a), int(b)) for a, b in NAT["curve"]], "axes": [tuple(int(v) for v in a) for a in NAT["axes"]],
                             "specific": [{q: tuple(int(v) for v in e[q]) for q in ("center", "lo", "hi", "adj")} for e in NAT["specific"]],
                             "conflicting_pairs": len(conflict_pairs(NAT["specific"])),
                             "native_vs_lut_dE_mean": {i: round(holdout_err(NAT, i), 3) for i in IMGS}}
        np.save(common.CACHE / "native_table33.npy", NATG)
        log["pf3"]["Native"] = make(f"{NAME}_Native", a.titles["Native"], NATG, NAT)
        tick("Native", json.dumps(log["pf3"]["Native"]))

    log["compose_monotone_projection"] = COMPOSE_PROJ
    REP.mkdir(exist_ok=True)
    with open(REP / "pf3_build.json", "w") as fh:
        json.dump(log, fh, indent=1, default=str)
    bad = [k for k, r in log["pf3"].items() if not r["all_checks_pass"]]
    tick("FAILED checks: " + ",".join(bad) if bad else "all PF3 integrity checks pass")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
