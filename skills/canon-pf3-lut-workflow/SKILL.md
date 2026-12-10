---
name: canon-pf3-lut-workflow
description: >-
  Canon 픽처 스타일(PF3, 픽스), 필름톤, 필름 시뮬레이션, 33³ 3D LUT 프리셋을 제작하고
  사전 검증할 때 사용한다. 별도 요청이 없으면 434,511바이트 33³ 12-bit LUT PF3를
  기본 산출물로 제작·검증하고, Track A 앱 또는 검증된 카메라 등록 절차로 안내한다.
---

# Canon 33³ LUT PF3 제작 및 검증 워크플로우

이 스킬은 저장소 루트 [`../../AGENTS.md`](../../AGENTS.md)(에이전트 단일 진입 문서)와 [`../../docs/product-direction.md`](../../docs/product-direction.md) 의 규칙을 따릅니다. 실행 방식(사전 점검 → 자율 완주 → 품질 분기 → 완료 게이트 → 최종 보고 → v2 루프)은 `AGENTS.md` §0 자율 실행 프로토콜을 그대로 적용합니다. 모든 경로는 저장소 루트 기준 상대경로입니다.

## 1. 기본 제작 원칙 (33³ LUT PF3 우선)

* 사용자가 **"픽스 제작 / PF3 제작 / 필름톤 만들기 / 필름 시뮬레이션 프리셋"** 을 요청하면, 별도로 "Native 전용"을 지정하지 않는 한 **항상 33³ 12-bit LUT PF3 (`434,511` bytes)** 를 기본 산출물로 제작합니다.
* Native PF3(Six Color-Axes + Tone Curve 근사)는 사용자가 비교용 · 백업용으로 명시 요청할 때만 보조로 제작합니다.
* **명시적 비목표 준수**: 사진 촬영 기능, 풀 GUI 색감 편집기, `.cube`/XMP 내보내기(Export), 타 브랜드 출력, DPP 호환용 다항식 근사 · 하이브리드 PF3 는 추가하지 않습니다.

## 2. 필수 출력 규격 (카메라 등록 호환 계약)

Track A 앱(`BetterPictureStyle.exe`) 및 `camera-register/_scripts/register_pf3_cli.py` 가 통과하려면 아래 조건을 모두 만족해야 합니다.

1. **정확한 파일 크기**: **`434,511` bytes** (`common.PF3_LUT_SIZE`)
2. **Canon PF3 헤더**: 바이트 오프셋 `4..7` == `b"PSP"`
3. **33³ LUT 테이블 저장**: `434,511`-byte 베이스 템플릿(`common.resolve_base_pf3()`: 사용자가 Picture Style Editor 에서 저장한 `template/_work/ref_pf3/PSE_Standard.pf3` 우선, 없으면 설치된 `EdsCFParse.dll` 로 생성 · 재검증하는 `template/_work/ref_pf3/runtime_Standard.pf3`)의 `0x40001070` / `0x40001071` 두 33³ 12-bit 테이블(`(12, 3, 33)`)에 채널별 단조 LUT 를 기록합니다.
   * 제작 스크립트 위치: `template/_work/scripts/` (`build_T.py`, `build_lut.py`, `build_pf3.py`, `pf3io.py`, `lutfit.py`, `xmp_profile.py`)
   * Canon 엔진 래퍼: `template/_work/vendor/canon_engine.py` *(참고: `0x00000115` 32바이트 기본 파라미터는 offset `0` = `contrast`, offset `4` = `sharp_strength`)*
   * Canon DLL 경로: `CANON_PSE_DIR` 환경변수 우선, 미설정 시 자동 탐색(사용자 PC 에 설치된 Canon 소프트웨어 사용)
4. **스타일 이름**: ASCII 영문 · 숫자 중심의 짧은 이름(**최대 31자**).
5. **명명 규칙**: 사용자가 지정한 스타일 이름을 PF3 내부 스타일명 · 파일명(`<STYLE>_LUT.pf3`) · 팩 폴더명(`<STYLE>_PF3_Pack`) · 리포트 · 매니페스트에 같은 표기로 일관되게 씁니다. 미지정 시 기본 규칙과 버전 접미사(`_v1`, `_v2`)는 `AGENTS.md` §0 P2 · §5 를 따릅니다.

## 3. 제작 입력 경로 및 파이프라인 실행

작업 디렉터리: `template/_work/scripts`
파이썬: `..\.venv\Scripts\python.exe`

### 기준 데이터 (두 경로 공통)
1. 기본 기준 세트가 준비되어 있습니다: 기준 사진 2장(`template/01_flowers.CR3`, `template/02_sky_tree.CR3`)과 사이드카, `template/_work/renders/` 렌더 6장, `template/_work/cache/aligned/` 정합 캐시 4개, 기준 Hald `template/HaldCLUT_AdobeStandard.tif`. 기준 사진의 `<ID>_AdobeStandard.tif`(Release 에셋)와 `<ID>_AdobeStandard.CR3`(사본)는 저장소 루트 `setup.ps1` 이 복원합니다.
2. `check_env.py` 로 준비 상태 확인 (`TODO` 항목이 다음 할 일)
3. *(선택)* 사용자가 직접 촬영한 Canon RAW(`.CR3`/`.CR2`)를 `template/` 에 추가하거나 기준 사진을 교체하면 자동 탐색됩니다. 새 RAW 는 Adobe Standard · 프리셋 없음 · 렌즈교정/샤프닝/색수차/색노이즈 = 0 · 16-bit Adobe RGB TIFF 로 내보내 `template/<ID>_AdobeStandard.tif` 로 저장한 뒤 `render_bases.py` → `prep_targets.py adobe` → `register.py adobe` 실행 (결과는 룩과 무관하게 재사용)

### 경로 A — 표준 Lightroom TIFF + Hald 입력
1. `check_env.py` → `validate_tiffs.py` 실행 (FAIL 있으면 중단 후 원인 보고)
2. `prep_targets.py` → `register.py` → `build_T.py` *(사진 LOO 오차가 크면 `--with-photos` 재실행)*
3. `build_lut.py` *(모노크롬 · 토닝 타겟은 기본 `--mono=auto` 로 3축 단조 휘도 + 1D 토닝 투영 자동 적용)* → `build_pf3.py --name=<STYLE>` → `preview_grid.py`

### 경로 B — Adobe 크리에이티브 프로필(`.xmp`, `crs:RGBTable` 내장) 직접 임포트
1. `check_env.py`
2. `build_T.py --from-xmp=<PROFILE.xmp>` *(Hald 내보내기 없이 `cache/G_T33.npy` 직접 생성; 정합된 타깃 사진이 있으면 LOO 진단도 함께 수행)*
3. `build_lut.py` → `build_pf3.py --name=<STYLE>`

> 무거운 단계(`render_bases.py`, `build_T.py`, `build_lut.py`)는 백그라운드로 실행하고 `template/_work/logs/` 에 로그를 남깁니다.

## 4. 산출물 필수 검증 절차 (카메라 없이 완결)

새 LUT PF3 를 생성한 뒤 사용자에게 전달하기 전에 **반드시** 두 검증을 모두 실행합니다.

```powershell
cd template\_work\scripts
..\.venv\Scripts\python.exe check_pf3.py ..\pf3\<STYLE>_LUT.pf3
..\.venv\Scripts\python.exe validate_for_camera.py ..\pf3\<STYLE>_LUT.pf3
```

1. **`check_pf3.py`**: 크기 `434,511` B, `PSP` 헤더, Canon `EdsCFParse.dll` 판독, `0x40001070`/`0x40001071` `(12, 3, 33)` 헤더 및 단조성 검증 (`"ok": true`, exit 0).
2. **`validate_for_camera.py`**: 카메라 등록 사전 규격 검증 (`[검증 통과]`, exit 0). `CANON_REGISTER_CLI` 환경변수 → 저장소 상대경로 `camera-register/_scripts/register_pf3_cli.py` → 단독 배포 시 내장 규격 순으로 자동 선택합니다.
3. **패키징**: `..\.venv\Scripts\python.exe pack.py --name=<STYLE>` 으로 `template/<STYLE>_PF3_Pack/` 및 `reports/pack_manifest.json` 생성.
4. **참고**: DPP4Lib / DPP4 데스크톱 앱은 `0x40001070`/`0x40001071` 테이블을 무시할 수 있으므로 최종 색 확인은 실제 카메라에서 수행합니다.

## 5. 카메라 등록 안내 기준 (완료 보고 시 포함)

* **기본 권장 경로 (Track A 앱)**: 완성된 `434,511` B `.pf3` 파일을 일반 사용자용 단일 EXE 앱(`BetterPictureStyle.exe`)에서 불러와 호환성 확인 → 슬롯(사용자 정의 1~3) 선택 → EOS Utility 3 경유 등록을 안내합니다.
* **보조 경로 (저장소 내 기존 도구 `camera-register/`)**:
  * 검증 완료 기종(예: EOS R7 · R50 V): EOS Utility 3 실행 → `camera-register/2. PF3 파일 등록 실행 (...).bat` 에 `.pf3` 드래그 앤 드롭 → EOS Utility 3 에서 등록(OK).
  * 미검증 바디: 최초 1회 등록 전 반드시 `camera-register/3. (미검증 기종 최초 1회용) 읽기전용 안전 관찰 모드 (쓰기 차단).bat` 로 쓰기 차단 관찰을 먼저 수행.
* **안전 수칙**:
  * 카메라 본체의 현재 활성 픽처 스타일은 `Standard` 로 둔 상태에서 비활성 슬롯(`User Def. 1~3`)에 등록 권장.
  * 여러 슬롯을 연속 등록할 때는 1개 등록 후 EOS Utility 3 를 재시작 권장.
  * 등록 완료 후 도구나 스크립트로 테스트 촬영을 실행하지 않습니다(촬영 기능 일절 금지).
* **완료 보고 포함 항목**:
  * 생성된 `.pf3` 파일 경로 링크 + `434,511` B · `check_pf3.py` · `validate_for_camera.py` 통과 결과
  * Track A 앱(또는 `camera-register/`)을 통한 등록 순서 1줄 안내
