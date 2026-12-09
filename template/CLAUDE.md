# template/CLAUDE.md — Canon 33³ LUT PF3 제작 템플릿 안내

공통 규칙 · 입출력 계약 · 명시적 비목표는 저장소 루트 [`../AGENTS.md`](../AGENTS.md) 를 단일 기준으로 따릅니다.
세부 파일 명명 규칙과 Lightroom 내보내기 조건은 [`README.md`](README.md) 를 반드시 읽으세요.

## 템플릿 핵심 규칙

- **템플릿 루트**: 이 파일이 있는 `template/` 폴더(상대경로 기준). Canon RAW(`.CR3`/`.CR2`)의 파일명(확장자 제외)이 `<ID>` 가 되며, `common.IMAGES` 가 자동으로 찾습니다.
- **기본 기준 세트 (룩과 무관, 준비 완료)**: 기준 사진 `01_flowers.CR3` · `02_sky_tree.CR3` 와 사이드카, `_work/renders/` 렌더 6장, `_work/cache/aligned/` 정합 캐시 4개, `HaldCLUT_AdobeStandard.tif`. 기준 사진의 `<ID>_AdobeStandard.tif`(Release 에셋)와 `<ID>_AdobeStandard.CR3`(사본)는 루트 `setup.ps1` 이 `release_assets_sha256.json` 기준으로 복원합니다.
- **추가 · 교체 RAW (선택)**: 직접 촬영한 RAW 를 루트에 두고 `<ID>_AdobeStandard.tif`(Adobe Standard · 프리셋 없음 · 4개 0 설정 · 16-bit Adobe RGB)를 내보낸 뒤 `render_bases.py` → `prep_targets.py adobe` → `register.py adobe` 로 렌더 · 정합 캐시를 만듭니다. 입력이 없으면 `check_env.py` 와 각 스크립트가 준비 안내를 출력합니다.
- **읽기 전용 입력**: RAW(기준 · 추가), `<ID>.xmp`, `<ID>_AdobeStandard.{tif,xmp,CR3}`, `HaldCLUT_Identity.png`, `HaldCLUT_AdobeStandard.tif` 는 스크립트가 쓰지 않습니다.
- **사이드카 `<ID>.xmp`**: `LensProfileEnable=0`, `Sharpness=0`, `AutoLateralCA=0`, `ColorNoiseReduction=0` (`common.CORR_ZERO`) 유지.
- **새 입력 (2가지 경로)**:
  1. **Lightroom 표준 경로**: 루트에 `<ID>.tif`(16-bit Adobe RGB, 무압축, 4개 0 설정 유지) + `HaldCLUT_Identity.tif`.
  2. **XMP 크리에이티브 프로필 임포트 경로**: `crs:RGBTable` 이 내장된 `.xmp` 프로필을 `build_T.py --from-xmp=<경로>` 로 직접 입력.
- **Adobe 기준본 렌즈 상태**: 기본값은 `CORR_ZERO` + `CameraProfile=Adobe Standard` → `common.LENS_ON_ADOBE = set()`. 렌즈교정 ON 으로 내보낸 기준본은 `LENS_ON_ADOBE` 에 추가 후 `prep_targets.py adobe --force && register.py adobe --force`.
- **베이스 PF3**: `common.resolve_base_pf3()` — `_work/ref_pf3/PSE_Standard.pf3`(사용자가 Picture Style Editor 에서 저장한 경우) 우선, 없으면 설치된 `EdsCFParse.dll` 로 `_work/ref_pf3/runtime_Standard.pf3` 를 생성 · 재검증해 사용합니다.
- **파이썬 · 작업 디렉터리**: `_work/.venv/Scripts/python.exe`, 작업 디렉터리 `_work/scripts`. 경로 탐색은 `common.py` (환경변수 `CANON_PSE_DIR`, `CANON_REGISTER_CLI`, `ADOBE_LCP_DIR` 재정의 가능).
- **실행 순서**:
  - 기준 데이터(RAW 추가 · 교체 시 1회): `check_env → render_bases → prep_targets adobe → register adobe`
  - 표준: `check_env → validate_tiffs → prep_targets → register → build_T → build_lut → build_pf3 → preview_grid → check_pf3 → validate_for_camera → pack`
  - XMP 직접 임포트: `check_env → build_T --from-xmp=<PROFILE.xmp> → build_lut → build_pf3 → check_pf3 → validate_for_camera → pack`
- **필수 출력 규격**: 정확히 `434,511` B, `b"PSP"` 헤더, `0x40001070`/`0x40001071` = `(12, 3, 33)`, 채널별 단조, base id `0x114` = `0x81`(Standard).
- **쓰기 제한**: 스크립트 산출물은 `_work/` 안에만 기록(예외: `pack.py` → `<STYLE>_PF3_Pack/`). `../camera-register/` 는 읽기 · 실행만.
- **무거운 단계**: `render_bases.py`, `build_T.py`, `build_lut.py` 는 백그라운드 실행 + `_work/logs/` 에 로그 저장.
- **이름 규칙 · 비목표**: 스타일명 · 파일명 · 문서 · 리포트에는 사용자가 정한 스타일 이름만 쓰고 상용 프리셋 팩의 이름이나 출처는 적지 않으며, 사진 촬영 · 범용 포맷 내보내기 · GUI 편집기 추가를 금지합니다.
