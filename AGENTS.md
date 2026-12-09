# AGENTS.md — canon-pf3-studio Track B (AI 에이전트 공통 제작 규범)

이 문서는 Codex · Claude Code · Antigravity 등 **모든 AI 에이전트가 Track B(Canon 33³ LUT PF3 제작 · 검증)** 를 자립 실행할 때 따르는 **단일 기준(Single Source of Truth)** 입니다.
최상위 제품 방침은 [`docs/product-direction.md`](docs/product-direction.md) 에 있으며, 범위 충돌 시 제품 방침이 우선합니다.

---

## 1. 단일 핵심 미션과 출력 계약

> **Canon 공식 픽처 스타일 시스템(편집 슬라이더 · 6축 · 톤 커브)으로는 만들 수 없는 톤을 33³ 12-bit 3D LUT PF3 로 구현하고, 실제 Canon 카메라에 등록 가능한 규격으로 검증한다.**

### 필수 산출물 규격 (Track A 앱 · 카메라 등록 도구 호환 계약)

| 항목 | 필수 기준 |
|---|---|
| 파일 크기 | 정확히 **`434,511` bytes** (`common.PF3_LUT_SIZE`) |
| 파일 헤더 | 바이트 오프셋 `4..7` == `b"PSP"` |
| LUT 테이블 | `0x40001070`, `0x40001071` 두 테이블 모두 `12-bit`, `3채널`, `33³` (`<HHH>` = `(12, 3, 33)`), 채널별 단조 |
| 베이스 템플릿 | `template/_work/ref_pf3/PSE_Standard.pf3` (base id `0x114` = `0x81` Standard 등) |
| 스타일 이름 | ASCII 영문 · 숫자 · 기호, **최대 31자** (`--name=<STYLE>` 또는 `PF3_STYLE_NAME`) |
| 필수 통과 게이트 | `check_pf3.py` (exit 0 + JSON `"ok": true`) **및** `validate_for_camera.py` (exit 0 + `[검증 통과]`) |

- 별도 요청이 없는 한 항상 **33³ LUT PF3 (`434,511` B)** 를 기본 산출물로 제작합니다.
- 위 두 검증 게이트 중 하나라도 실패하면 산출물로 인정하지 않습니다.

---

## 2. 입출력 계약 (Input / Pipeline / Output)

### 2.1 입력 경로 (두 가지 지원)

1. **표준 경로 (Lightroom Classic / ACR 내보내기)**
   - 사진 4장: `template/<ID>.tif` (`01_flowers`, `02_sky_tree`, `03_backlight`, `04_portrait`)
     - 16-bit, Adobe RGB (1998), 무압축, 원본 해상도, 크롭/회전 없음
     - `LensProfileEnable=0`, `Sharpness=0`, `AutoLateralCA=0`, `ColorNoiseReduction=0` (`common.CORR_ZERO`)
   - Hald 1장: `template/HaldCLUT_Identity.tif` (`HaldCLUT_Identity.png` 에 동일 프리셋 적용, 샤프닝 · 노이즈 감소 0)
2. **XMP 크리에이티브 프로필 직접 임포트 경로 (`crs:RGBTable` 내장 프로필 전용)**
   - Adobe 크리에이티브 프로필 `.xmp` 파일 1개 (`crs:RGBTable` 포함)
   - `build_T.py --from-xmp=<경로>` 로 Hald 내보내기 없이 바로 **T** (`cache/G_T33.npy`) 생성
   - 슬라이더 전용 현상 프리셋(`.xmp` 에 `crs:RGBTable` 없음)은 이 경로로 변환하지 않고 표준 Lightroom 경로를 사용합니다.

### 2.2 처리 파이프라인 (비대화형 CLI)

- 작업 디렉터리: `template/_work/scripts`
- 파이썬 인터프리터: `template/_work/.venv/Scripts/python.exe` (아래 표에서 `PY` 로 표기)
- 스타일명 지정: 환경변수 `PF3_STYLE_NAME=<STYLE>` 또는 각 명령의 `--name=<STYLE>`

| 순서 | 명령 | 입력 | 주요 출력 | 성공 판정 |
|---|---|---|---|---|
| 0 | `PY check_env.py` | 환경 · 기준 파일 | 콘솔 상태표 | exit 0, `ENV OK` |
| 1 | `PY validate_tiffs.py` | `<ID>.tif`, 기준 TIFF, Hald 쌍 | `reports/data_validation_tiffs.json` | exit 0, `FAIL 0` *(XMP 직접 임포트 시 생략 가능)* |
| 2 | `PY prep_targets.py` | `<ID>.tif` 4장 | `cache/targets/*.npy` | exit 0 *(사진 진단 없이 XMP만 쓸 때 생략 가능)* |
| 3 | `PY register.py` | `cache/targets/*.npy` | `cache/aligned/<ID>_target.npy`, `reports/registration.json` | exit 0 *(〃)* |
| 4 | `PY build_T.py [--with-photos[=0.2]]` **또는** `PY build_T.py --from-xmp=<PROFILE.xmp>` | Hald 쌍(+정합 사진) **또는** 크리에이티브 프로필 `.xmp` | `cache/G_T33.npy`, `reports/T_build.json` | exit 0, `cache/G_T33.npy` (33,33,33,3) |
| 5 | `PY build_lut.py [--base Standard]` | `cache/G_T33.npy`, 기준 렌더 · 정합 캐시 | `cache/lut_table33.npy`, `reports/lut_build.json` | exit 0, `cache/lut_table33.npy` (33,33,33,3) |
| 6 | `PY build_pf3.py --name=<STYLE>` | `cache/lut_table33.npy`, `ref_pf3/PSE_Standard.pf3` | `pf3/<STYLE>_LUT.pf3`, `reports/pf3_build.json` | exit 0, 크기 `434,511` B, `readback_mismatch_props == []` |
| 7 | `PY preview_grid.py` | `renders/`, 정합 사진, `lut_table33.npy` | `reports/preview_grid.png` | exit 0 *(정합 사진 없을 때는 생략 가능)* |
| 8 | `PY check_pf3.py ..\pf3\<STYLE>_LUT.pf3` | 생성된 `.pf3` | 콘솔 JSON | **필수** exit 0, `"ok": true` |
| 9 | `PY validate_for_camera.py ..\pf3\<STYLE>_LUT.pf3` | 생성된 `.pf3` | 콘솔 검증 로그 | **필수** exit 0, `[검증 통과]` |
| 10 | `PY pack.py --name=<STYLE>` | `pf3/<STYLE>_LUT.pf3` | `template/<STYLE>_PF3_Pack/`, `reports/pack_manifest.json` | exit 0, `identical_to_source == true`, `registration_tool_ok == true` |

- 무거운 단계(`render_bases.py`, `build_T.py`, `build_lut.py`)는 실행 시간이 길므로 백그라운드로 실행하고 출력 로그를 `template/_work/logs/<단계>.log` 에 기록합니다.

---

## 3. 환경 변수 · 경로 규칙 (하드코딩 금지)

문서와 스크립트에 개인 PC 절대경로(`D:\...`, `C:\Users\<계정>\...`)를 절대 적지 않습니다.

| 환경변수 | 용도 | 기본 동작 (미설정 시) |
|---|---|---|
| `CANON_PSE_DIR` | Canon Picture Style Editor 설치 폴더 | `canon_runtime.discover_pse()` 및 `Program Files\Canon\Picture Style Editor` 자동 탐색 |
| `CANON_REGISTER_CLI` | 카메라 등록 사전검증 스크립트 경로 | 저장소 상대경로 `camera-register/_scripts/register_pf3_cli.py` 자동 탐색, 단독 배포 시 내장 규격 검증 사용 |
| `ADOBE_LCP_DIR` | Adobe 렌즈 프로필 폴더(선택·고급) | `%PROGRAMDATA%\Adobe\CameraRaw\LensProfiles\1.0\Sigma\Canon` |
| `PF3_STYLE_NAME` | 기본 스타일 이름 (ASCII 31자 이내) | `NewStyle` (`--name` 인자 우선) |

초기 복원은 저장소 루트에서 `powershell -ExecutionPolicy Bypass -File .\setup.ps1` (Track B 만 복원할 때는 `-TrackBOnly` 추가) 로 수행하며, 기준 파일 무결성은 `release_assets_sha256.json` 의 SHA-256 으로 검증합니다.

---

## 4. 절대 규칙 및 보안 · 배포 원칙

1. **보존 파일 수정 금지**:
   - `template/<ID>.CR3`, `template/<ID>_AdobeStandard.{CR3,tif,xmp}`, `template/HaldCLUT_Identity.png`, `template/HaldCLUT_AdobeStandard.tif` 는 1바이트도 수정 · 삭제 · 이름변경하지 않습니다.
   - `template/<ID>.xmp` 는 스크립트가 절대 쓰지 않으며, `CORR_ZERO` 4개 0 설정을 유지합니다.
   - `camera-register/`, `studio/camera_install/` 은 원본 보존 대상이므로 수정하지 않습니다.
2. **쓰기 범위 제한**: 스크립트 산출물은 `template/_work/` 내부에만 씁니다(유일한 예외: `pack.py` 의 `template/<STYLE>_PF3_Pack/`).
3. **출처 비공개 원칙**: 스타일 이름, 파일명, 폴더명, 리포트, 매니페스트, 주석, 안내 문구 어디에도 특정 상용 프리셋 팩(예: `RNI`, `RNI Films`, `RNI All Films` 등)의 출처 표기를 넣지 않습니다.
4. **Canon 자산 비재배포**: `EdsCFParse.dll`, `DppCore.dll`, Canon `.icc` 등 Canon 소유 바이너리 · 프로필은 저장소나 배포 패키지에 포함하지 않고, 사용자 PC 에 설치된 Canon 소프트웨어에서 읽어 사용합니다.
5. **카메라 등록 안내 경로**: Track B 는 카메라 없이 제작 · 사전검증까지 완결합니다. 최종 카메라 등록은 **Track A 단일 EXE 앱(`CanonBetterPictureStyle.exe`)** 을 기본 경로로 안내하고, 필요 시 저장소의 `camera-register/` 절차를 보조 안내합니다.
   - 참고: PC 현상 소프트웨어(DPP4 등)는 `0x40001070`/`0x40001071` 33³ 테이블을 무시할 수 있으므로 최종 색 확인은 실제 카메라에서 수행하도록 안내합니다.

---

## 5. 명시적 비목표 (Hard Non-Goals — 추가 · 제안 금지)

에이전트는 "개선"이라는 명목으로 아래 기능을 절대 추가하지 않습니다([`docs/product-direction.md` §5](docs/product-direction.md#5-명시적-비목표-hard-non-goals)).

1. **사진 촬영 기능 일절 금지**: 원격 셔터, 테더 촬영, 라이브뷰 촬영, 등록 후 테스트 샷 등 카메라 셔터를 동작시키는 모든 코드 · 명령 금지.
2. **풀 GUI 색감 편집 앱 미추가**: Track B 는 CLI 제작 파이프라인이며 GUI 편집기를 만들지 않습니다. `studio/` 는 레거시 보관 대상입니다.
3. **범용 변환기화 금지**:
   - `.cube` · XMP 크리에이티브 프로필 · Photoshop LUT 등으로 **내보내기(Export)** 금지 *(입력 재료로서의 XMP 임포트만 허용)*.
   - 타 브랜드(LUMIX 등) 출력 금지.
   - DPP 호환을 위한 다항식 근사 · 하이브리드 PF3 · 33³ 포기 금지.
