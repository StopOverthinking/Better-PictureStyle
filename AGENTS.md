# AGENTS.md — canon-pf3-studio Track B 에이전트 단일 진입 문서

이 문서는 Codex · Claude Code · Antigravity 등 **모든 AI 코딩 에이전트**가 Track B(Canon 33³ LUT PF3 제작 · 검증)를 수행할 때 읽는 **유일한 진입 문서이자 단일 기준(Single Source of Truth)** 입니다.
- 작업 전에 이 문서를 **끝까지** 읽습니다. 다른 에이전트 전용 문서는 없습니다.
- Lightroom 내보내기 세부 조건 · 폴더 구조 · 카메라 등록 절차가 필요할 때만 [`template/README.md`](template/README.md) 를 참조합니다.
- 우선순위: [`docs/product-direction.md`](docs/product-direction.md)(제품 범위) > 이 문서 > 그 밖의 문서.

---

## 0. 자율 실행 프로토콜 (Execution Protocol) — 모든 작업에 적용

> 원칙: **입력이 없으면 정확히 안내하고 멈추고, 입력이 있으면 끝까지 완주한다.** 중간 생략 · 추측 · 불필요한 확인 질문은 모두 실패로 간주한다.

### P1. 사전 점검 우선 · 추측 금지 (Preflight First)
1. 어떤 작업이든 가장 먼저 `PY check_env.py` 를 실행하고 출력 전체(`OK` / `TODO` / `FAIL`)를 읽습니다. Lightroom 경로면 이어서 `PY validate_tiffs.py` 를 실행합니다.
2. 필수 입력이 없거나(`check_env.py` 의 해당 경로 `TODO` · `FAIL`) `validate_tiffs.py` 에 `FAIL` 이 있으면:
   - 더미 · 대체 파일 생성, 단계 건너뛰기, 다른 입력으로 바꿔치기, 규격 완화를 **하지 않습니다**.
   - **부족한 입력 목록 + 정확한 준비 방법**(파일명 · 위치 · 내보내기 조건, §2 · `template/README.md` 1절 근거)을 **한 번의 메시지로** 안내하고 사용자를 기다립니다.
3. `WARN` 은 중단 사유가 아닙니다. 내용을 기록해 최종 보고에 포함하고 계속 진행합니다.

### P2. 입력 충족 시 끝까지 자율 완주 (Autonomous End-to-End)
1. 입력 경로(§2.1)와 스타일명이 정해지면 **단계마다 승인을 묻지 않고** 아래 체인을 한 번에 실행합니다.
   - Lightroom 경로: `validate_tiffs` → `prep_targets` → `register` → `build_T` → `build_lut` → `build_pf3` → `preview_grid` → `check_pf3` → `validate_for_camera` → `pack`
   - XMP 경로: `build_T --from-xmp=<PROFILE.xmp>` → `build_lut` → `build_pf3` → `preview_grid` → `check_pf3` → `validate_for_camera` → `pack`
   - 사용자가 추가 · 교체 RAW 를 넣었다면 체인 앞에 `render_bases` → `prep_targets adobe` → `register adobe` 를 1회 실행합니다(`check_env.py` 가 `TODO` 로 알림).
2. **스타일명 결정**: 사용자가 지정한 이름을 그대로 씁니다. 미지정이면 다음 기본 규칙을 적용하고, 사용된 이름을 최종 보고에 명시합니다(질문으로 작업을 멈추지 않음).
   - 출처 프리셋 · 프로필 파일명에서 ASCII 영문 · 숫자만 남겨(공백 · 기호는 `_`) `_v1` 을 붙이고 31자 이내로 자릅니다(예: `My Film.xmp` → `My_Film_v1`).
   - ASCII 로 만들 수 없으면 `Look_v1` 을 사용합니다.
   - P1 안내로 이미 멈추는 상황이면 그 메시지에서 이름도 함께 1회 묻습니다.
3. 각 단계는 §3 표의 **성공 판정**을 확인한 뒤에만 다음 단계로 넘어갑니다. 실패하면 오류 원인을 분석 · 수정(명령 인자 · 실행 순서 · 캐시 재생성)해 같은 단계를 재실행합니다. 같은 원인으로 2회 이상 실패하고 사용자 입력 파일 문제로 판단될 때만 P1 방식으로 안내하고 멈춥니다.
4. 스크립트 · 규격 · 테스트를 "개선"하려고 수정하지 않습니다. 제작 작업의 산출물은 `template/_work/` 와 `template/<STYLE>_PF3_Pack/` 뿐입니다.

### P3. 자동 품질 분기 · 로그 규칙
| 조건 | 자동 조치 |
|---|---|
| `validate_tiffs.py` 에 `CameraProfile` 관련 `INFO`(Adobe Standard 외 프로필) | `build_T.py --with-photos` 로 실행 |
| `reports/T_build.json` 의 `mean` 에서 `hald_T` − `photo+hald_LOO` ≥ `0.5`, 또는 `hald_T` ≥ `3.0` (ΔE2000) | `build_T.py --with-photos` 로 재실행 후 `build_lut` 부터 다시 진행 |
| XMP 경로(`--from-xmp`) | `--with-photos` 병용 불가 → 진단 수치만 보고 |
| `crs:RGBTable` 감지 `INFO` 이고 원본 프로필 `.xmp` 가 제공됨 | `build_T.py --from-xmp=<PROFILE.xmp>` 사용 가능 (사용자 지정 경로 우선) |
| 모노크롬(순수 흑백 · 단일 토닝 흑백) 타겟 | `build_lut.py` 기본값 `--mono=auto` 가 자동 감지해 **3축 단조 휘도 `Y` + 그레이축 1D 토닝 커브**로 투영(피사체 잔색 `0.0`, 의도된 틴트 보존, `build_pf3.py` 합성 시에도 유지). 강제/해제는 `--mono=on` · `--mono=off` |

- 무거운 단계(`render_bases.py`, `build_T.py`, `build_lut.py`)는 **백그라운드로 실행**하고 출력 전체를 `template/_work/logs/<단계>.log` 에 기록합니다(예: `build_T.log`, 재실행은 `build_T_with_photos.log`).
  - 실행 예 (PowerShell, `template/_work/scripts` 에서): `$env:PYTHONUTF8 = "1"; ..\.venv\Scripts\python.exe -u build_T.py > ..\logs\build_T.log 2>&1`
- 다음 단계로 넘어가기 전 **완료를 실제로 확인**합니다: 프로세스 종료 코드 `0` + 기대 산출물(`cache/G_T33.npy`, `cache/lut_table33.npy`, 해당 `reports/*.json`) 생성 · 갱신 + 로그에 `Traceback` 없음. 완료 전 다음 단계를 시작하거나 결과를 추측하지 않습니다.

### P4. 필수 완료 게이트 (Hard Completion Gate)
아래 세 조건을 **이번 작업에서 실제로 실행해** 확인하기 전에는 "완료"를 선언하지 않습니다(이전 실행 결과 재사용 · 추정 금지).

| 게이트 | 통과 조건 |
|---|---|
| `PY check_pf3.py ..\pf3\<STYLE>_LUT.pf3` | exit 0 + JSON `"ok": true` |
| `PY validate_for_camera.py ..\pf3\<STYLE>_LUT.pf3` | exit 0 + `[검증 통과]` |
| `PY pack.py --name=<STYLE>` → `reports/pack_manifest.json` | `identical_to_source == true` (+ `registration_tool_ok == true`) |

실패 시 원인을 분석해 해당 단계부터 다시 빌드하고 세 게이트를 모두 재검증합니다.

### P5. 구조화된 최종 보고
완료 시 아래 세 블록을 간결하게 보고합니다.
1. **산출물**: 스타일명, `template/_work/pf3/<STYLE>_LUT.pf3` 와 `template/<STYLE>_PF3_Pack/` 경로, 파일 크기(`434,511` B).
2. **품질 · 검증**: `T_build.json` 의 `mean`(identity / hald_T 또는 xmp_T / photo+hald_LOO), `lut_build.json` 의 `summary`(canon_original_mean / loo_mean / in_sample_mean), `preview_stats.json`(있으면) ΔE2000 요약, 적용한 자동 분기(P3), `WARN` 목록, 세 게이트 통과 결과.
3. **다음 단계**: Track A 앱 `BetterPictureStyle.exe` 에서 `.pf3` 불러오기 → 호환성 확인 → 사용자 정의 1~3 슬롯 등록(EOS Utility 3 경유). 최종 색 확인은 실제 카메라에서(DPP4 는 33³ 테이블을 무시할 수 있음).

### P6. 반복 미세 조정 (v2) 루프
사용자가 색감 피드백을 주면 같은 프로토콜로 새 버전을 끝까지 완주합니다.
1. 새 이름을 정합니다(`<STYLE>_v1` → `<STYLE>_v2`, 버전 접미사가 없으면 `_v2` 추가). 이전 버전 PF3 · 팩은 덮어쓰지 않습니다.
2. 재빌드 전에 이전 버전의 `reports/{T_build,lut_build,preview_stats}.json` · `reports/preview_grid.png` 를 `template/_work/reports/<이전 STYLE>/` 로 복사해 둡니다.
3. 피드백을 옵션으로 옮겨 필요한 단계부터 재실행합니다.

| 피드백 예 | 옵션 | 재실행 시작 단계 |
|---|---|---|
| 프로필 · 캘리브레이션 차이, 사진과 색이 다름 | `build_T.py --with-photos[=w]` (기본 `w=0.2`) | `build_T` |
| 베이스 톤 변경(더 담백하게 등) | `build_lut.py --base=Neutral` 또는 `--base=Faithful` | `build_lut` |
| 하이라이트가 너무 밝음 · 매트 숄더 | `build_lut.py --knee=0.85:233` (`시작점:최대 8-bit 출력`) | `build_lut` |
| 흑백/토닝 필름 잔색 제거 또는 강제 해제 | `build_lut.py --mono=on` 또는 `--mono=off` (기본 `auto`) | `build_lut` |
| 선명도 | `build_pf3.py --name=<NEW> --sharpness=강도:세밀도:임계값` (기본 `2:2:3`, 런타임 베이스에만 적용) | `build_pf3` |

4. `preview_grid.py` 로 새 미리보기를 만들고 이전 버전 스냅샷과 ΔE2000 · 미리보기를 비교해 보고에 포함한 뒤, P4 게이트를 모두 재통과시키고 P5 형식으로 보고합니다.

> 옵션 값은 반드시 `--옵션=값` 형식으로 씁니다(문서 · 로그 · 보고의 통일 표기입니다. `build_T.py` · `build_lut.py` · `build_pf3.py` · `pack.py` 는 argparse 로 공백 구분 형식도 받지만 문서에는 쓰지 않습니다).

---

## 1. 미션과 출력 계약

> **Canon 공식 픽처 스타일 시스템(편집 슬라이더 · 6축 · 톤 커브)으로는 만들 수 없는 톤을 33³ 12-bit 3D LUT PF3 로 구현하고, 실제 Canon 카메라에 등록 가능한 규격으로 검증한다.**

| 항목 | 필수 기준 |
|---|---|
| 파일 크기 | 정확히 **`434,511` bytes** (`common.PF3_LUT_SIZE`) |
| 파일 헤더 | 바이트 오프셋 `4..7` == `b"PSP"` |
| LUT 테이블 | `0x40001070`, `0x40001071` 두 테이블 모두 `12-bit`, `3채널`, `33³` (`<HHH>` = `(12, 3, 33)`), 채널별 단조 |
| 베이스 템플릿 | `common.resolve_base_pf3()`: 사용자가 Picture Style Editor 에서 저장한 `template/_work/ref_pf3/PSE_Standard.pf3` 우선, 없으면 설치된 `EdsCFParse.dll` 로 생성 · 재검증하는 `template/_work/ref_pf3/runtime_Standard.pf3` (base id `0x114` = `0x81` Standard) |
| 스타일 이름 | ASCII 영문 · 숫자 · 기호, **최대 31자** (`--name=<STYLE>` 또는 `PF3_STYLE_NAME`) |
| 필수 통과 게이트 | `check_pf3.py` · `validate_for_camera.py` · `pack.py` (§0 P4) |

- 별도 요청이 없는 한 항상 **33³ LUT PF3 (`434,511` B)** 를 기본 산출물로 제작합니다. Native PF3(`build_pf3.py --native`)는 사용자가 명시 요청할 때만 보조로 만듭니다(`template/README.md` 3절 주의).

---

## 2. 입력 계약

### 2.0 기준 데이터 (룩과 무관, 준비 완료)
- **기본 동봉 기준 세트**: `template/01_flowers.CR3`, `template/02_sky_tree.CR3` 와 사이드카(`<ID>.xmp`, `<ID>_AdobeStandard.xmp`), DPP4Lib 렌더 `_work/renders/<ID>_{Standard,Neutral,Faithful}.png` 6장, 정합 캐시 `_work/cache/aligned/<ID>_adobe.npy`(+`_theta`) 4개, 기준 Hald `template/HaldCLUT_AdobeStandard.tif`.
- `template/<ID>_AdobeStandard.tif`(Release 에셋)와 `<ID>_AdobeStandard.CR3`(`<ID>.CR3` 바이트 동일 사본)는 `setup.ps1` 이 `release_assets_sha256.json` 의 크기/SHA-256 으로 검증해 복원합니다(`validate_tiffs.py` · 정합 캐시 재생성에 사용).
- **추가 · 교체 RAW (선택)**: `template/` 의 Canon RAW(`<ID>.CR3`/`.CR2`)는 파일명이 `<ID>` 가 되어 `common.discover_images()` 가 자동 탐색합니다. 새 RAW 는 Adobe Standard 기준본 `<ID>_AdobeStandard.tif`(프리셋 없음, `CORR_ZERO`, 16-bit Adobe RGB (1998), 무압축, 크롭/회전 없음)를 내보낸 뒤 `render_bases.py` → `prep_targets.py adobe` → `register.py adobe` 를 1회 실행합니다.
- 기준본을 렌즈교정 ON 으로 내보낸 경우에만 해당 `<ID>` 를 `common.LENS_ON_ADOBE` 에 넣고 `prep_targets.py adobe --force` → `register.py adobe --force` 로 정합 캐시를 다시 만듭니다(기본값 `set()`).

### 2.1 룩 입력 경로 (둘 중 하나)
1. **Lightroom Classic / ACR 경로**
   - 기준 RAW 마다 새 프리셋을 적용한 `template/<ID>.tif`: 16-bit, Adobe RGB (1998), 무압축, 원본 해상도, 크롭/회전 없음, `LensProfileEnable=0` · `Sharpness=0` · `AutoLateralCA=0` · `ColorNoiseReduction=0` (`common.CORR_ZERO`), 프로필은 프리셋 지정값 또는 Adobe Standard.
   - Hald 1장: `template/HaldCLUT_Identity.tif` (`HaldCLUT_Identity.png` 에 같은 프리셋 적용, 샤프닝 · 노이즈 감소 0, 같은 TIFF 설정).
2. **XMP 크리에이티브 프로필 경로 (`crs:RGBTable` 내장 프로필 전용)**
   - `.xmp` 1개를 `build_T.py --from-xmp=<경로>` 로 직접 임포트해 Hald 없이 T(`cache/G_T33.npy`)를 만듭니다.
   - `crs:RGBTable` 이 없는 슬라이더 전용 현상 프리셋은 거부되므로 Lightroom 경로를 안내합니다.

---

## 3. 파이프라인 명령표 (비대화형 CLI)

- 작업 디렉터리 `template/_work/scripts`, 파이썬 `template/_work/.venv/Scripts/python.exe` (`PY`), 스타일명 `--name=<STYLE>` 또는 `PF3_STYLE_NAME`.

| 순서 | 명령 | 주요 출력 | 성공 판정 |
|---|---|---|---|
| 0 | `PY check_env.py` | 콘솔 상태표 | exit 0, `ENV OK` (`TODO` = 아직 없는 사용자 입력) |
| 0b | `PY render_bases.py` → `PY prep_targets.py adobe` → `PY register.py adobe` | `renders/`, `cache/aligned/<ID>_adobe.npy` | exit 0 *(RAW 추가 · 교체 시 1회)* |
| 1 | `PY validate_tiffs.py` | `reports/data_validation_tiffs.json` | exit 0, `FAIL 0` *(XMP 경로 생략)* |
| 2 | `PY prep_targets.py` | `cache/targets/*.npy` | exit 0 *(XMP 경로 생략)* |
| 3 | `PY register.py` | `cache/aligned/<ID>_target.npy`, `reports/registration.json` | exit 0 *(XMP 경로 생략)* |
| 4 | `PY build_T.py [--with-photos[=0.2]]` 또는 `PY build_T.py --from-xmp=<PROFILE.xmp>` | `cache/G_T33.npy`, `reports/T_build.json` | exit 0, `G_T33.npy` (33,33,33,3) |
| 5 | `PY build_lut.py [--base=Standard] [--knee=a:b] [--mono=auto\|on\|off]` | `cache/lut_table33.npy`, `reports/lut_build.json` | exit 0, `lut_table33.npy` (33,33,33,3) |
| 6 | `PY build_pf3.py --name=<STYLE> [--sharpness=2:2:3]` | `pf3/<STYLE>_LUT.pf3`, `reports/pf3_build.json` | exit 0, 크기 `434,511` B, `readback_mismatch_props == []` |
| 7 | `PY preview_grid.py` | `reports/preview_grid.png`, `reports/preview_stats.json` | exit 0 |
| 8 | `PY check_pf3.py ..\pf3\<STYLE>_LUT.pf3` | 콘솔 JSON | **필수** exit 0, `"ok": true` |
| 9 | `PY validate_for_camera.py ..\pf3\<STYLE>_LUT.pf3` | 콘솔 검증 로그 | **필수** exit 0, `[검증 통과]` |
| 10 | `PY pack.py --name=<STYLE>` | `template/<STYLE>_PF3_Pack/`, `reports/pack_manifest.json` | **필수** exit 0, `identical_to_source == true`, `registration_tool_ok == true` |

---

## 4. 환경 변수 · 경로 규칙 (하드코딩 금지)

문서 · 스크립트 · 로그 안내에 개인 PC 절대경로(`D:\...`, `C:\Users\<계정>\...`)를 적지 않습니다. 저장소 상대경로 · 환경변수 · 자동 탐색만 사용합니다.

| 환경변수 | 용도 | 기본 동작 (미설정 시) |
|---|---|---|
| `CANON_PSE_DIR` | Canon Picture Style Editor 설치 폴더 | `CANON_STYLE_STUDIO_PSE_DIR` → `canon_runtime.discover_pse()` → `Program Files` · `Program Files (x86)` 의 `Canon\Picture Style Editor` 자동 탐색 |
| `CANON_REGISTER_CLI` | 카메라 등록 사전검증 스크립트 경로 | 저장소 상대경로 `camera-register/_scripts/register_pf3_cli.py`, 단독 배포 시 내장 규격 |
| `ADOBE_LCP_DIR` | Adobe 렌즈 프로필 폴더(선택 · 고급) | `%PROGRAMDATA%\Adobe\CameraRaw\LensProfiles\1.0` (하위 폴더에서 사진의 렌즈와 일치하는 `.lcp` 를 재귀 탐색) |
| `PF3_STYLE_NAME` | 기본 스타일 이름 (ASCII 31자 이내) | `NewStyle` (`--name` 인자 우선) |

환경이 준비되지 않았으면(`check_env.py` 가 venv · 패키지 · Canon DLL 문제 보고) 저장소 루트에서 `powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly` 를 실행합니다(기준 사진 Release 에셋 복원 · SHA-256 검증, 가상환경 생성, Canon 소프트웨어 · 입력 상태 요약; 에셋 다운로드 생략은 `-SkipAssets`). Canon 소프트웨어 미설치는 사용자가 설치해야 하므로 P1 방식으로 안내합니다.

---

## 5. 절대 규칙

1. **입력 파일 읽기 전용**: RAW(`template/<ID>.CR3`/`.CR2`), `template/<ID>.xmp`, `template/<ID>_AdobeStandard.{tif,xmp,CR3}`, `template/HaldCLUT_Identity.png`, `template/HaldCLUT_AdobeStandard.tif` 는 수정 · 삭제 · 이름변경하지 않습니다. `<ID>.xmp` 는 `CORR_ZERO` 4개 0 설정을 유지합니다.
2. **보존 대상**: `camera-register/`, `studio/camera_install/` 은 읽기 · 실행만 합니다.
3. **쓰기 범위**: 산출물은 `template/_work/` 안에만 씁니다(예외: `pack.py` 의 `template/<STYLE>_PF3_Pack/`).
4. **명명 규칙**: 사용자가 지정한 스타일 이름(ASCII 영문 · 숫자 · 기호, 최대 31자, 미지정 시 §0 P2 기본 규칙)을 PF3 내부 스타일명 · 파일명(`<STYLE>_LUT.pf3`) · 팩 폴더명(`<STYLE>_PF3_Pack`) · 리포트 · 매니페스트 · 보고에 **같은 표기로 일관되게** 사용합니다. 버전은 `_v1`, `_v2` 접미사로 구분합니다.
5. **배포 범위**: 저장소와 배포 패키지에 들어가는 사진 데이터는 기본 기준 세트(§2.0)뿐입니다. 추가 RAW · 사이드카, 룩 내보내기 TIFF, Release 에셋 사본, PF3, 그 밖의 렌더 · 캐시는 각자의 PC 에서만 씁니다(`.gitignore`, `build_track_b_release.py` 감사).
6. **Canon 소프트웨어는 사용자 PC 설치본 사용**: `EdsCFParse.dll`, `DppCore.dll`, Canon `.icc`/`.icm`, PF3 베이스는 저장소 · 배포 패키지에 넣지 않습니다.
7. **카메라 등록 경로**: Track B 는 카메라 없이 제작 · 사전검증까지 완결합니다. 최종 등록은 **Track A 단일 EXE 앱(`BetterPictureStyle.exe`)** 을 기본으로 안내하고, 필요 시 `camera-register/` 절차(`template/README.md` 5절)를 보조로 안내합니다.

---

## 6. 명시적 비목표 (Hard Non-Goals — 추가 · 제안 금지)

에이전트는 "개선"이라는 명목으로 아래 기능을 절대 추가하지 않습니다([`docs/product-direction.md` §5](docs/product-direction.md#5-명시적-비목표-hard-non-goals)).

1. **사진 촬영 기능 일절 금지**: 원격 셔터, 테더 촬영, 라이브뷰 촬영, 등록 후 테스트 샷 등 카메라 셔터를 동작시키는 모든 코드 · 명령 금지.
2. **풀 GUI 색감 편집 앱 미추가**: Track B 는 CLI 제작 파이프라인입니다. `studio/` 는 레거시 보관 대상입니다.
3. **범용 변환기화 금지**:
   - `.cube` · XMP 크리에이티브 프로필 · Photoshop LUT 등으로 **내보내기(Export)** 금지 *(입력 재료로서의 XMP 임포트만 허용)*.
   - 타 브랜드(LUMIX 등) 출력 금지.
   - DPP 호환을 위한 다항식 근사 · 하이브리드 PF3 · 33³ 포기 금지.
