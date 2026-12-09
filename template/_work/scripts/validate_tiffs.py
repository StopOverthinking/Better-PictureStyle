"""Step 1: validate the input TIFFs (target <ID>.tif, Adobe reference <ID>_AdobeStandard.tif, Hald pair) and write
reports/data_validation_tiffs.json. Prints INFO/WARN/FAIL lines; exit code 1 if a required input is missing/invalid.

Lightroom develop settings (crs:*) are read with common.parse_crs (attribute AND element form). If the TIFF's embedded
XMP has no develop settings (Lightroom "Save Metadata to File" on an exported TIFF keeps only crs:AlreadyApplied/
HasSettings/HasCrop), the values fall back to the
sidecar <ID>.xmp / <ID>_AdobeStandard.xmp and "xmp_source" says so. <ID> = every Canon RAW in template/ (common.IMAGES).
Targets (<ID>.tif + sidecar <ID>.xmp) must keep LensProfileEnable / Sharpness / AutoLateralCA / ColorNoiseReduction = 0
(common.CORR_ZERO) -> WARN otherwise. Adobe references: lens state is compared with common.LENS_ON_ADOBE."""
import common, io, json, re, hashlib, sys
import numpy as np, tifffile
from PIL import ImageCms

rep = {}; problems = []
if not common.IMAGES:
    problems.append("FAIL template/ 에 Canon RAW(.CR3/.CR2)가 없음 -> 아래 기준 데이터 준비 안내 참고")
    print(common.ONBOARDING)
files = ([("target", common.tif_target(i)) for i in common.IMAGES] + [("adobe", common.tif_adobe(i)) for i in common.IMAGES]
         + [("hald_target", common.HALD_TARGET), ("hald_adobe", common.HALD_ADOBE)])
for kind, f in files:
    if not f.exists():
        problems.append(f"FAIL missing {f.name}"); continue
    with tifffile.TiffFile(f) as t:
        p = t.pages[0]; tags = {tg.name: tg.value for tg in p.tags}
        icc = tags.get("InterColorProfile"); desc = None
        if icc: desc = ImageCms.getProfileDescription(ImageCms.ImageCmsProfile(io.BytesIO(bytes(icc)))).strip()
        xmp = tags.get("XMP"); xmp = bytes(xmp).decode("utf8", "ignore") if xmp else ""
        emb = common.parse_crs(xmp)
        img = next((i for i in common.IMAGES if f in (common.tif_target(i), common.tif_adobe(i))), None)
        side = common.crs(common.xmp_adobe(img) if kind == "adobe" else common.xmp_target(img)) if img else {}
        src = {}
        def x(k):
            k = k.split(":", 1)[-1]
            if k in emb: src[k] = "tif"; return emb[k]
            if k in side: src[k] = "sidecar"; return side[k]
            return None
        look = re.search(r'<crs:Look>.*?crs:Name="([^"]*)"', xmp, re.S)
        a = p.asarray()
        rep[f.name] = {"kind": kind, "shape": list(a.shape), "dtype": str(a.dtype), "compression": str(p.compression), "icc": desc,
            "icc_sha": hashlib.sha256(bytes(icc)).hexdigest()[:12] if icc else None,
            "orientation_tag": tags.get("Orientation"), "bits": tags.get("BitsPerSample"), "photometric": str(p.photometric),
            "xmp_CameraProfile": x("crs:CameraProfile"), "xmp_LensProfileEnable": x("crs:LensProfileEnable"), "xmp_LookName": look.group(1) if look else None,
            "xmp_RGBTable": x("crs:RGBTable"), "xmp_NR_color": x("crs:ColorNoiseReduction"), "xmp_Sharpness": x("crs:Sharpness"),
            "xmp_AutoLateralCA": x("crs:AutoLateralCA"), "xmp_HasCrop": x("crs:HasCrop"),
            "xmp_embedded_has_settings": any(k in emb for k in common.CORR_KEYS), "xmp_source": None, "min": int(a.min()), "max": int(a.max()),
            "clip_hi_frac": float((a.max(-1) >= 65535 * 0.999).mean()) if a.ndim == 3 else None,
            "clip_lo_frac": float((a.min(-1) <= 65535 * 0.001).mean()) if a.ndim == 3 else None}
        r = rep[f.name]; r["xmp_source"] = dict(src)
        corr = {"LensProfileEnable": r["xmp_LensProfileEnable"], "Sharpness": r["xmp_Sharpness"],
                "AutoLateralCA": r["xmp_AutoLateralCA"], "ColorNoiseReduction": r["xmp_NR_color"]}
        print(f.name, json.dumps(r, ensure_ascii=False), flush=True)
        if a.dtype != np.uint16 or a.ndim != 3 or a.shape[-1] != 3: problems.append(f"FAIL {f.name}: 16-bit RGB TIFF 가 아님 ({a.dtype}, {a.shape})")
        if desc != "Adobe RGB (1998)": problems.append(f"FAIL {f.name}: ICC 가 Adobe RGB (1998) 이 아님 ({desc})")
        if kind == "target" and r["xmp_HasCrop"] == "True": problems.append(f"WARN {f.name}: 크롭이 적용됨 (정합 실패 가능)")
        if kind in ("target", "hald_target"):
            # embedded XMP = what the exported pixels were rendered with; the sidecar <ID>.xmp is checked separately below
            bad = common.corr_violations(emb) if any(k in emb for k in common.CORR_KEYS) else common.corr_violations(corr)
            if bad: problems.append(f"WARN {f.name}: 렌즈교정/샤프닝/색수차/색노이즈가 0 이 아님 {bad} -> 0 으로 되돌리고 다시 내보내기")
            elif kind == "target" and not any(v is not None for v in corr.values()):
                problems.append(f"WARN {f.name}: 내장 XMP·사이드카 모두 crs 설정 없음 -> {'/'.join(common.CORR_KEYS)}=0 확인 불가")
            if kind == "target" and r["xmp_CameraProfile"] not in (None, "Adobe Standard"):
                problems.append(f"INFO {f.name}: CameraProfile={r['xmp_CameraProfile']!r} (프리셋이 지정한 프로필이면 정상. 아니면 Adobe Standard 로 "
                                "맞춰 다시 내보내기. 프로필 차이는 Hald 에 안 담기므로 build_T.py --with-photos 권장)")
            if kind == "target" and r["xmp_RGBTable"]:
                problems.append(f"INFO {f.name}: crs:RGBTable 감지됨 (원본 크리에이티브 프로필 .xmp 가 있다면 build_T.py --from-xmp=<PROFILE.xmp> 로 직접 임포트 가능)")
        if kind == "adobe" and img:
            lens = r["xmp_LensProfileEnable"]; exp = "1" if img in common.LENS_ON_ADOBE else "0"
            if lens is not None and lens != exp:
                problems.append(f"WARN {f.name}: LensProfileEnable={lens} ({src.get('LensProfileEnable')}) 이지만 common.LENS_ON_ADOBE 는 {exp} "
                                "-> 렌즈교정 0 으로 다시 내보내거나 LENS_ON_ADOBE 수정 후 prep_targets.py adobe --force && register.py adobe --force")
            bad = common.corr_violations(corr, {k: v for k, v in common.CORR_ZERO.items() if k != "LensProfileEnable"})
            if bad: problems.append(f"WARN {f.name}: 기준본의 샤프닝/색수차/색노이즈가 0 이 아님 {bad} -> 0 으로 맞춰 다시 내보내기")
            if r["xmp_CameraProfile"] not in (None, "Adobe Standard"):
                problems.append(f"WARN {f.name}: CameraProfile={r['xmp_CameraProfile']!r} -> 기준본은 Adobe Standard 프로필로 내보내기")
for i in common.IMAGES:
    sc = common.xmp_target(i)
    if sc.exists():
        bad = common.corr_violations(common.crs(sc))
        rep.setdefault("_sidecar_target", {})[sc.name] = {k: common.crs(sc).get(k) for k in common.CORR_KEYS + ("CameraProfile",)}
        if bad: problems.append(f"WARN {sc.name}: 사이드카의 렌즈교정/샤프닝/색수차/색노이즈가 0 이 아님 {bad} (프리셋이 켰다면 0 으로 되돌릴 것)")
    a, t = rep.get(common.tif_adobe(i).name), rep.get(common.tif_target(i).name)
    if a and t and a["shape"] != t["shape"]: problems.append(f"FAIL {i}: target {t['shape']} != adobe {a['shape']} (크롭/회전/리사이즈 금지)")
ha, ht = rep.get(common.HALD_ADOBE.name), rep.get(common.HALD_TARGET.name)
if ha and ht:
    if ht["shape"] != [512, 512, 3]: problems.append(f"FAIL {common.HALD_TARGET.name}: 512x512 Level-8 Hald 가 아님 {ht['shape']}")
    da = tifffile.imread(common.HALD_ADOBE).astype(float); dt = tifffile.imread(common.HALD_TARGET).astype(float)
    if da.shape == dt.shape:
        diff = float(np.abs(da - dt).mean() / 257); rep["_hald_target_vs_adobe_mean_abs_8bit"] = round(diff, 3)
        if diff < 0.5: problems.append(f"WARN Hald target 와 Adobe Hald 가 거의 같음 (평균 {diff:.2f}/255): 프리셋이 적용되지 않았을 수 있음")
rep["_problems"] = problems
common.REPORTS.mkdir(exist_ok=True)
json.dump(rep, open(common.REPORTS / "data_validation_tiffs.json", "w"), indent=1)
for p in problems: print(p)
print(f"summary: FAIL {sum(p.startswith('FAIL') for p in problems)}  WARN {sum(p.startswith('WARN') for p in problems)}  INFO {sum(p.startswith('INFO') for p in problems)}")
print("OK" if not any(p.startswith("FAIL") for p in problems) else "FAILED")
sys.exit(1 if any(p.startswith("FAIL") for p in problems) else 0)
