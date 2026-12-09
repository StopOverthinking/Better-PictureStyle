# template/CLAUDE.md — Canon 33³ LUT PF3 제작 템플릿 안내

공통 규칙 · 입출력 계약 · 명시적 비목표는 저장소 루트 [`../AGENTS.md`](../AGENTS.md) 를 단일 기준으로 따릅니다.
세부 파일 명명 규칙과 Lightroom 내보내기 조건은 [`README.md`](README.md) 를 반드시 읽으세요.

## 템플릿 핵심 규칙

- **템플릿 루트**: 이 파일이 있는 `template/` 폴더(상대경로 기준). `<ID>` = `01_flowers`, `02_sky_tree`(세로), `03_backlight`(세로), `04_portrait`.
- **보존 대상(수정 · 삭제 · 이름변경 금지)**: `<ID>.CR3`, `<ID>_AdobeStandard.{CR3,tif,xmp}`, `HaldCLUT_Identity.png`, `HaldCLUT_AdobeStandard.tif`.
- **기본 사이드카 `<ID>.xmp`**: `LensProfileEnable=0`, `Sharpness=0`, `AutoLateralCA=0`, `ColorNoiseReduction=0` (`common.CORR_ZERO`) 유지. 스크립트는 절대 쓰지 않으며 삭제 · 이름변경 금지.
- **새 입력 (2가지 경로)**:
  1. **Lightroom 표준 경로**: 루트에 `<ID>.tif` 4장(16-bit Adobe RGB, 무압축, 4개 0 설정 유지) + `HaldCLUT_Identity.tif`.
  2. **XMP 크리에이티브 프로필 임포트 경로**: `crs:RGBTable` 이 내장된 `.xmp` 프로필을 `build_T.py --from-xmp=<경로>` 로 직접 입력.
- **Adobe 기준본 상태**: 4장 모두 `CORR_ZERO` + `CameraProfile=Adobe Standard` → `common.LENS_ON_ADOBE = set()`, `cache/aligned/<ID>_adobe*.npy` 반영 완료.
- **파이썬 · 작업 디렉터리**: `_work/.venv/Scripts/python.exe`, 작업 디렉터리 `_work/scripts`. 경로 탐색은 `common.py` (환경변수 `CANON_PSE_DIR`, `CANON_REGISTER_CLI`, `ADOBE_LCP_DIR` 재정의 가능).
- **실행 순서**:
  - 표준: `check_env → validate_tiffs → prep_targets → register → build_T → build_lut → build_pf3 → preview_grid → check_pf3 → validate_for_camera → pack`
  - XMP 직접 임포트: `check_env → build_T --from-xmp=<PROFILE.xmp> → build_lut → build_pf3 → check_pf3 → validate_for_camera → pack`
- **필수 출력 규격**: 정확히 `434,511` B, `b"PSP"` 헤더, `0x40001070`/`0x40001071` = `(12, 3, 33)`, 베이스 `_work/ref_pf3/PSE_Standard.pf3`.
- **쓰기 제한**: 스크립트 산출물은 `_work/` 안에만 기록(예외: `pack.py` → `<STYLE>_PF3_Pack/`). `../camera-register/` 는 읽기 · 실행만.
- **무거운 단계**: `render_bases.py`, `build_T.py`, `build_lut.py` 는 백그라운드 실행 + `_work/logs/` 에 로그 저장.
- **출처 비공개 · 비목표**: 스타일명 · 파일명 · 문서 · 리포트 어디에도 상용 프리셋 팩 출처(`RNI` 등)를 적지 않으며, 사진 촬영 · 범용 포맷 내보내기 · GUI 편집기 추가를 금지합니다.
