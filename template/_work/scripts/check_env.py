"""Step 0: environment / template self-check (read-only). Run first in every new session.
  * Python venv + packages, vendor Canon engine imports, PSE / EdsCFParse.dll / DPP4Lib presence
  * base PF3 template (ref_pf3/PSE_Standard.pf3) passes the LUT PF3 spec through the Canon DLL
  * input inventory: preserved originals, Adobe references, Hald pair, new target files, caches/renders
  * base sidecars <ID>.xmp: LensProfileEnable / Sharpness / AutoLateralCA / ColorNoiseReduction must be 0 (common.CORR_ZERO)
  * Adobe references: lens/sharpening/CA/NR state (TIFF XMP, else sidecar) vs common.LENS_ON_ADOBE"""
import common, sys, importlib, json, struct
ok = True
def line(tag, msg):
    global ok
    ok &= tag != "FAIL"; print(f"[{tag}] {msg}")

line("OK", f"python {sys.version.split()[0]}  exe={sys.executable}")
for m in ("numpy", "scipy", "PIL", "tifffile"):
    try: mod = importlib.import_module(m); line("OK", f"{m} {getattr(mod, '__version__', '')}")
    except Exception as ex: line("FAIL", f"import {m}: {ex}")
for m in ("canon_engine", "canon_dpp_worker", "canon_runtime", "creative_controls", "color", "lutfit", "pf3io", "data", "model", "register", "native_model", "acr_table", "lcp"):
    try: importlib.import_module(m); line("OK", f"import {m}")
    except Exception as ex: line("FAIL", f"import {m}: {ex}")
line("OK" if common.EDS_DLL.exists() else "FAIL",
     f"EdsCFParse.dll: {common.EDS_DLL}" + ("" if common.EDS_DLL.exists() else "  (Canon Picture Style Editor 설치 또는 CANON_PSE_DIR 환경변수 지정 필요)"))
dpp = common.PSE_DIR / "DPP4Lib"
line("OK" if dpp.exists() else "WARN", f"DPP4Lib (render_bases.py 에만 필요): {dpp}")
reg_cli = common.discover_register_cli()
line("OK", f"camera-register validator: {reg_cli if reg_cli else 'builtin-spec (standalone Track B)'}")

b = common.BASE_PF3.read_bytes() if common.BASE_PF3.exists() else b""
if len(b) == common.PF3_LUT_SIZE and b[4:7] == b"PSP":
    try:
        import canon_engine as E
        ins = E.inspect_pf3(common.EDS_DLL, common.BASE_PF3)
        hdr = [struct.unpack_from("<HHH", ins[k], 0) for k in ("table70", "table")]
        E.validate_canon_table(ins["table70"]); E.validate_canon_table(ins["table"])
        line("OK" if hdr == [(12, 3, 33)] * 2 else "FAIL", f"base PF3 {common.BASE_PF3.name}: {len(b):,} B, PSP, title={ins['title']!r}, base=0x{ins['props'][0x114][0]:02x}, tables {hdr}")
    except Exception as ex: line("FAIL", f"base PF3 DLL check: {ex}")
else: line("FAIL", f"base PF3 {common.BASE_PF3}: size {len(b):,} / header {b[4:7]!r}")

for i in common.IMAGES:
    for f, need in ((common.raw(i), "FAIL"), (common.cr3_adobe(i), "FAIL"), (common.tif_adobe(i), "FAIL"), (common.xmp_adobe(i), "FAIL"), (common.tif_target(i), "TODO")):
        line("OK" if f.exists() else need, f"{f.name}" + ("" if f.exists() else ("  <- 새 보정본을 넣어야 함" if need == "TODO" else "  <- 보존 원본 누락!")))

# base sidecar <ID>.xmp (Lightroom defaults lens profile / sharpening / lateral CA / colour NR switched to 0)
for i in common.IMAGES:
    f = common.xmp_base(i)
    if not f.exists():
        line("WARN", f"{f.name}  <- 기본 사이드카 누락 (렌즈교정·샤프닝·색수차·색노이즈 = 0 을 Lightroom 에서 다시 맞출 것)"); continue
    c = common.crs(f); bad = common.corr_violations(c); miss = [k for k in common.CORR_KEYS if k not in c]
    vals = " ".join(f"{k}={c.get(k)}" for k in common.CORR_KEYS)
    line("WARN" if bad or miss else "OK", f"{f.name}: {vals}  CameraProfile={c.get('CameraProfile')!r}"
         + (f"  <- 0 이 아님 {bad}" if bad else "") + (f"  <- 키 없음 {miss}" if miss else ""))

# Adobe Standard references: develop state (TIFF XMP, else sidecar) vs common.LENS_ON_ADOBE (read-only)
det = common.adobe_lens_detected()
for i in common.IMAGES:
    s = common.crs_settings(i, "adobe")
    vals = " ".join(f"{k}={v}" for k, (v, _) in s.items() if k != "CameraProfile")
    srcs = "+".join(sorted({src for _, src in s.values() if src})) or "none"
    exp = i in common.LENS_ON_ADOBE
    tag = "OK" if det[i] == exp else "WARN"
    line(tag, f"{common.tif_adobe(i).name}: {vals} (src={srcs}) LENS_ON_ADOBE={'1' if exp else '0'}"
         + ("" if det[i] is not None else "  <- 렌즈 상태 메타데이터 없음")
         + ("  <- 불일치: 기준본을 다시 내보냈다면 common.LENS_ON_ADOBE 수정 + prep_targets.py adobe --force && register.py adobe --force"
            if det[i] is not None and det[i] != exp else ""))
mm = [i for i in common.IMAGES if common.lens_mismatch(i)]
line("OK", f"build_T 사진쌍 렌즈 불일치 마스크(r < {common.LENS_ON_RMAX}) 대상: {mm or '없음'}  (Adobe 렌즈 ON {sorted(common.LENS_ON_ADOBE)} vs 타깃 LensProfileEnable)")

for f, need in ((common.HALD_IDENTITY, "FAIL"), (common.HALD_ADOBE, "FAIL"), (common.HALD_TARGET, "TODO")):
    line("OK" if f.exists() else need, f"{f.name}" + ("" if f.exists() else ("  <- 새 프리셋 Hald 내보내기 필요" if need == "TODO" else "  <- 보존 원본 누락!")))
missing_r = [f"{i}_Standard.png" for i in common.IMAGES if not (common.RENDERS / f"{i}_Standard.png").exists()]
line("OK" if not missing_r else "WARN", "renders/<ID>_{Standard,Neutral,Faithful}.png" + (f" 누락: {missing_r} -> render_bases.py" if missing_r else ""))
miss_a = [i for i in common.IMAGES if not (common.CACHE / "aligned" / f"{i}_adobe.npy").exists()]
line("OK" if not miss_a else "WARN", "cache/aligned/<ID>_adobe.npy" + (f" 누락: {miss_a} -> prep_targets.py adobe && register.py adobe" if miss_a else ""))
for f in (common.T_PATH, common.LUT_PATH, common.REPORTS / "native_calibration.json"):
    line("OK" if f.exists() else "TODO", f"{f.relative_to(common.WORK)}" + ("" if f.exists() else "  (아직 생성 전)"))
print("ENV OK" if ok else "ENV FAILED")
sys.exit(0 if ok else 1)
