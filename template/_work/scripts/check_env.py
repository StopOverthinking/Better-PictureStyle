"""Step 0: environment / template self-check (read-only for the template; may only touch a temp folder).
  * Python venv + packages, vendor Canon engine imports, PSE / EdsCFParse.dll / DPP4Lib presence
  * PF3 base template: user base ref_pf3/PSE_Standard.pf3, or the runtime base generated through the local
    EdsCFParse.dll (checked in a temporary folder when it has not been generated yet)
  * input inventory: user RAWs (<ID>.CR3/.CR2), Adobe references, Hald pair, new target files, renders/caches
  * sidecars <ID>.xmp: LensProfileEnable / Sharpness / AutoLateralCA / ColorNoiseReduction must be 0 (common.CORR_ZERO)
  * Adobe references: lens/sharpening/CA/NR state (TIFF XMP, else sidecar) vs common.LENS_ON_ADOBE
Missing user inputs are reported as TODO (with the onboarding guide), never as FAIL."""
import common, sys, importlib, struct, tempfile
from pathlib import Path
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
dll_ok = common.EDS_DLL.exists()
line("OK" if dll_ok else "FAIL",
     f"EdsCFParse.dll: {common.EDS_DLL}" + ("" if dll_ok else "  (Canon Picture Style Editor 설치 또는 CANON_PSE_DIR 환경변수 지정 필요)"))
dpp = common.PSE_DIR / "DPP4Lib"
line("OK" if dpp.exists() else "WARN", f"DPP4Lib (render_bases.py 에만 필요): {dpp}")
reg_cli = common.discover_register_cli()
line("OK", f"camera-register validator: {reg_cli if reg_cli else 'builtin-spec (standalone Track B)'}")


def check_base(path, label):
    b = path.read_bytes()
    if len(b) != common.PF3_LUT_SIZE or b[4:7] != b"PSP":
        line("FAIL", f"{label} {path.name}: size {len(b):,} / header {b[4:7]!r}"); return
    import canon_engine as E
    ins = E.inspect_pf3(common.EDS_DLL, path)
    hdr = [struct.unpack_from("<HHH", ins[k], 0) for k in ("table70", "table")]
    E.validate_canon_table(ins["table70"]); E.validate_canon_table(ins["table"])
    line("OK" if hdr == [(12, 3, 33)] * 2 else "FAIL",
         f"{label} {path.name}: {len(b):,} B, PSP, title={ins['title']!r}, base=0x{ins['props'][0x114][0]:02x}, tables {hdr}")


try:
    if common.USER_BASE_PF3.is_file():
        check_base(common.USER_BASE_PF3, "base PF3 (user)")
    elif not dll_ok:
        line("FAIL", "base PF3: EdsCFParse.dll 이 있어야 런타임 베이스를 생성할 수 있습니다")
    elif common.RUNTIME_BASE_PF3.is_file():
        import canon_engine as E
        E.validate_generated_base_pf3(common.EDS_DLL, common.RUNTIME_BASE_PF3, common.BASE_STYLE)
        check_base(common.RUNTIME_BASE_PF3, "base PF3 (runtime)")
    else:
        import canon_engine as E
        with tempfile.TemporaryDirectory() as tmp:
            probe = Path(tmp) / common.RUNTIME_BASE_PF3.name
            E.create_generated_base_pf3(common.EDS_DLL, probe, common.BASE_STYLE)
            E.validate_generated_base_pf3(common.EDS_DLL, probe, common.BASE_STYLE)
            check_base(probe, "base PF3 (runtime, 생성 확인)")
        line("OK", f"build_pf3.py 실행 시 {common.RUNTIME_BASE_PF3.relative_to(common.WORK)} 로 생성됩니다")
except Exception as ex:
    line("FAIL", f"base PF3 DLL check: {ex}")

# ---- template inputs (bundled baseline pair + user-added RAWs, all discovered by common.IMAGES)
BASELINE_IDS = common.BASELINE_IDS
imgs = common.IMAGES
if not imgs:
    line("TODO", "template/ 에 Canon RAW(.CR3/.CR2)가 없습니다 (XMP 임포트 · 사진 경로 모두 build_lut.py 에 기준 사진이 필요)")
    print(common.ONBOARDING)
else:
    n_base = sum(i in BASELINE_IDS for i in imgs)
    line("OK", f"Canon RAW {len(imgs)}장 (기본 기준 사진 {n_base} · 추가 {len(imgs) - n_base}): "
         f"{', '.join(common.raw(i).name for i in imgs)}"
         + ("" if len(imgs) >= 2 else "  (build_lut.py 의 LOO 검증에는 2장 이상 필요)"))
for i in imgs:
    W, H = common.render_size(i)
    line("OK", f"{i}: 렌더 크기 {W}x{H}")
    ref_hint = ("Release 에셋: setup.ps1 로 다운로드 (렌더 · 정합 캐시가 준비돼 있으면 XMP 경로에는 선택)"
                if i in BASELINE_IDS else "Adobe Standard 기준본 내보내기 필요 (최초 1회)")
    for f, need, hint in ((common.tif_adobe(i), "TODO", ref_hint),
                          (common.tif_target(i), "TODO", "새 룩 보정본 (Lightroom 경로)")):
        line("OK" if f.exists() else need, f"{f.name}" + ("" if f.exists() else f"  <- {hint}"))

# sidecar <ID>.xmp (lens profile / sharpening / lateral CA / colour NR switched to 0)
for i in imgs:
    f = common.xmp_base(i)
    if not f.exists():
        line("INFO", f"{f.name} 없음 (Lightroom 에서 렌즈교정·샤프닝·색수차·색노이즈 = 0 으로 맞춘 뒤 '메타데이터를 파일에 저장' 권장)"); continue
    c = common.crs(f); bad = common.corr_violations(c); miss = [k for k in common.CORR_KEYS if k not in c]
    vals = " ".join(f"{k}={c.get(k)}" for k in common.CORR_KEYS)
    line("WARN" if bad or miss else "OK", f"{f.name}: {vals}  CameraProfile={c.get('CameraProfile')!r}"
         + (f"  <- 0 이 아님 {bad}" if bad else "") + (f"  <- 키 없음 {miss}" if miss else ""))

# Adobe Standard references: develop state (TIFF XMP, else sidecar) vs common.LENS_ON_ADOBE (read-only)
refs = [i for i in imgs if common.tif_adobe(i).exists()]
det = common.adobe_lens_detected(refs)
for i in refs:
    s = common.crs_settings(i, "adobe")
    vals = " ".join(f"{k}={v}" for k, (v, _) in s.items() if k != "CameraProfile")
    srcs = "+".join(sorted({src for _, src in s.values() if src})) or "none"
    exp = i in common.LENS_ON_ADOBE
    tag = "OK" if det[i] in (None, exp) else "WARN"
    bad = common.corr_violations({k: v for k, (v, _) in s.items()})
    line("WARN" if bad else tag, f"{common.tif_adobe(i).name}: {vals} (src={srcs}) LENS_ON_ADOBE={'1' if exp else '0'}"
         + ("" if det[i] is not None else "  <- 렌즈 상태 메타데이터 없음")
         + (f"  <- 0 이 아님 {bad}: 0 으로 맞춰 다시 내보내기 권장" if bad else "")
         + ("  <- 불일치: common.LENS_ON_ADOBE 수정 + prep_targets.py adobe --force && register.py adobe --force"
            if det[i] is not None and det[i] != exp else ""))
if imgs:
    mm = [i for i in imgs if common.lens_mismatch(i)]
    line("OK", f"build_T 사진쌍 렌즈 불일치 마스크(r < {common.LENS_ON_RMAX}) 대상: {mm or '없음'}")

for f, hint in ((common.HALD_IDENTITY, None), (common.HALD_ADOBE, "Hald 경로: 프리셋 없이 내보낸 기준 Hald 필요 (최초 1회)"),
                (common.HALD_TARGET, "Hald 경로: 새 프리셋 Hald 내보내기 필요")):
    if f.exists(): line("OK", f.name)
    else: line("FAIL" if hint is None else "TODO", f"{f.name}" + (f"  <- {hint}" if hint else "  <- 템플릿 기본 파일 누락"))

if imgs:
    miss = common.baseline_missing(imgs)
    if miss:
        for i, m in miss.items(): line("TODO", f"{i} 기준 데이터: " + "; ".join(m))
    else:
        line("OK", f"기준 데이터 (renders/<ID>_Standard.png + cache/aligned/<ID>_adobe.npy) {len(imgs)}장 준비 완료")
for f in (common.T_PATH, common.LUT_PATH, common.REPORTS / "native_calibration.json"):
    line("OK" if f.exists() else "TODO", f"{f.relative_to(common.WORK)}" + ("" if f.exists() else "  (아직 생성 전)"))
print("ENV OK" if ok else "ENV FAILED")
sys.exit(0 if ok else 1)
