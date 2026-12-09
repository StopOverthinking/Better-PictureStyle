# Canon 33³ LUT PF3 픽스 제작 템플릿 (바이브코딩용)

Lightroom/ACR 프리셋(필름 룩 등) 또는 Adobe 크리에이티브 프로필(`.xmp`, `crs:RGBTable` 내장)을 **Canon 카메라에 등록 가능한 33³ LUT 픽처 스타일(PF3)** 로 옮기는 Track B 제작 템플릿 폴더다.
공통 에이전트 규범과 명시적 비목표는 저장소 루트 [`../AGENTS.md`](../AGENTS.md) 및 [`../docs/product-direction.md`](../docs/product-direction.md) 를 따른다.

---

## 1. 폴더 구조와 명명 규칙

```
<루트>
├─ 01_flowers.CR3 … 04_portrait.CR3                ① 원본 RAW 4장 (새 프리셋을 여기에 적용) [보존·수정 금지]
├─ 01_flowers.xmp … 04_portrait.xmp                ①' ①의 기본 사이드카 XMP: 렌즈교정·선명하게 하기·색수차·색노이즈 = 0 [보존·삭제 금지, 4개 0 설정 유지]
├─ <ID>_AdobeStandard.CR3 / .tif / .xmp            ② Adobe Standard 기준본 4쌍(12개, 렌즈교정·샤프닝·색수차·색노이즈 = 0) [보존·수정 금지]
├─ HaldCLUT_Identity.png                           ③ 순수 Identity Hald (Level 8, 512×512)  [보존·수정 금지]
├─ HaldCLUT_AdobeStandard.tif                      ④ ③을 프리셋 없이(Adobe 기본) 내보낸 Hald 기준본 [보존·수정 금지]
├─ (새로 넣을 것) <ID>.tif (+ .xmp)                ⑤ 새 프리셋 적용 사진 4장 (01_flowers.tif … 04_portrait.tif)
├─ (새로 넣을 것) HaldCLUT_Identity.tif            ⑥ ③에 새 프리셋을 적용해 내보낸 Hald
├─ README.md / CLAUDE.md
└─ _work\
   ├─ .venv\          Python 3.12 가상환경 (uv 생성, pip 없음 → `uv pip install --python _work\.venv\Scripts\python.exe <pkg>`)
   ├─ scripts\        파이프라인 스크립트 24개 (아래 3절)
   ├─ vendor\         Canon 엔진 래퍼 (canon_engine / DPP4Lib 워커 등, 수정 불필요)
   ├─ ref_pf3\        PSE_Standard.pf3 (434,511 B, 베이스 템플릿) · standard.pf3 (434,511 B, Canon Standard 참고본)
   ├─ renders\        원본 CR3 4장의 DPP4Lib 베이스 렌더 12장 (<ID>_{Standard,Neutral,Faithful}.png) — 프리셋 무관, 재사용
   ├─ cache\aligned\  Adobe Standard 기준본 정합 캐시 (<ID>_adobe.npy, <ID>_adobe_theta.npy) — 프리셋 무관, 재사용
   ├─ cache\          (그 외 G_T33.npy, lut_table33.npy, targets\ 등은 실행 시 생성)
   ├─ pf3\  reports\  logs\  pack_src\  ref_pf2\   비어 있음 (실행 시 채워짐)
   └─ studio_root\    Canon Style Studio 포터블 루트 (빈 폴더, 지우지 말 것)
```

| 이름 | 의미 | 출처 | `common.py` |
|---|---|---|---|
| `<ID>.CR3` | 원본 RAW (새 프리셋 보정용) | 카메라 | `raw(i)` |
| `<ID>.xmp` | `<ID>.CR3` 의 **기본 사이드카**. Lightroom 기본값인 렌즈 교정(`LensProfileEnable`)·선명하게 하기(`Sharpness`)·색수차 제거(`AutoLateralCA`)·색노이즈 감소(`ColorNoiseReduction`)를 모두 `0` 으로 맞춰 둔 것. 프리셋 적용 시 Lightroom 이 이 파일을 갱신해도 되지만 4개 값은 `0` 유지 | 사용자 작성 | `xmp_base(i)` (= `xmp_target(i)`), `CORR_ZERO` |
| `<ID>_AdobeStandard.CR3` | 원본과 동일 바이트의 RAW 사본(Adobe 기준본 짝) | 복사 | `cr3_adobe(i)` |
| `<ID>_AdobeStandard.tif` / `.xmp` | Adobe Standard 프로필, 프리셋 없음, 렌즈교정·샤프닝·색수차·색노이즈 = 0, 16-bit Adobe RGB TIFF | Lightroom 내보내기 | `tif_adobe(i)` / `xmp_adobe(i)` |
| `<ID>.tif` (+`.acr` 선택) | **새 프리셋 적용본** (타깃). 사이드카는 위 `<ID>.xmp` | 새로 넣음 | `tif_target(i)` |
| `HaldCLUT_Identity.png` | 순수 Identity Hald 입력 | 고정 | `HALD_IDENTITY` |
| `HaldCLUT_AdobeStandard.tif` | Identity Hald → 프리셋 없음 내보내기 | 고정 | `HALD_ADOBE` |
| `HaldCLUT_Identity.tif` | Identity Hald → **새 프리셋** 내보내기 | 새로 넣음 | `HALD_TARGET` |

| `<ID>` | 장면 | 방향 |
|---|---|---|
| `01_flowers` | 다양한 색상의 꽃차 · 다색 컬러 테스트 | 가로 |
| `02_sky_tree` | 맑은 하늘·나무·잔디 | 세로 |
| `03_backlight` | 한옥 누각 역광 실루엣 · 암부/명부 | 세로 |
| `04_portrait` | 바닷가 인물 · 피부톤/바다 | 가로 |

경로/이름 규칙은 `_work\scripts\common.py` 한 곳에 정의되어 있다. `_work\renders\<ID>_{Standard,Neutral,Faithful}.png`, `_work\cache\aligned\<ID>_adobe*.npy` 도 같은 `<ID>` 를 쓴다.

### 새 보정본 내보내기 규칙 (Lightroom Classic / ACR)
* 사진: `<ID>.CR3` 를 기본 사이드카 `<ID>.xmp` 가 읽힌 상태(렌즈교정·샤프닝·색수차·색노이즈 = 0)로 불러와 **새 프리셋**을 적용 → TIFF, **16-bit, Adobe RGB (1998), 무압축, 크롭/회전 없음, 원본 해상도**, 파일명 그대로 `<ID>.tif` (예: `01_flowers.tif`).
  * **0 설정 유지 (필수)**: `LensProfileEnable=0`(렌즈 프로파일 교정 끔), `Sharpness=0`(선명하게 하기 0), `AutoLateralCA=0`(색수차 제거 끔), `ColorNoiseReduction=0`(색상 노이즈 감소 0) 상태로 내보낸다.
  * **프리셋이 이 값들을 켜는 경우**(렌즈 교정 ON, 샤프닝 40, 색수차 제거, 색노이즈 25 등을 포함한 프리셋): 프리셋 적용 **후** 현상 > 세부/광학 패널에서 4개 항목을 다시 `0`/끔으로 되돌린 뒤 내보낸다. (`validate_tiffs.py` 가 TIFF 내장 XMP와 사이드카를 검사해 `WARN` 으로 알려 준다.)
  * **프로필(CameraProfile) 확인**: 기본 `<ID>.xmp` 의 프로필은 `Camera Portrait`(01) / `Camera Standard`(02·03·04) 로 저장되어 있다. 프리셋이 프로필을 지정하면 그 프로필을 그대로 쓰고, 지정하지 않으면 **`Adobe Standard`** 로 맞춘 뒤 내보낸다(기준본이 Adobe Standard 이므로). 프로필 차이는 Hald 에 담기지 않으므로 Adobe Standard 가 아닌 프로필을 쓰면 `build_T.py --with-photos` 를 권장한다(`validate_tiffs.py` 가 `INFO` 로 표시).
  * Lightroom 이 `<ID>.xmp` 를 프리셋 설정으로 다시 저장하는 것은 정상이다. 다만 4개 0 설정은 유지하고, 파일을 지우거나 이름을 바꾸지 않는다. 다음 프리셋 작업 전에는 프리셋을 해제(초기화)하되 4개 0 설정과 크롭 없음은 그대로 둔다.
* Hald: `HaldCLUT_Identity.png` 를 가져와 **같은 프리셋**을 적용 → 같은 TIFF 설정으로 내보내기 → 파일명 그대로 `HaldCLUT_Identity.tif` 로 루트에 둔다. (`HaldCLUT_AdobeStandard.tif` 를 덮어쓰지 말 것!) 프리셋이 샤프닝·노이즈 감소를 켜면 Hald 에서도 0 으로 되돌린다(Hald 에 샤프닝이 걸리면 LUT 가 깨진다).
* Hald 는 전역 색/톤만 담는다. 프로필·캘리브레이션·렌즈·마스크·그레인 같은 RAW 전용 설정은 사진 쌍으로 보완한다(`build_T.py --with-photos`).

### Adobe Standard 기준본의 렌즈/디테일 상태 (2026-12-08 23:21–23:22 재내보내기, 통일 완료)
| 기준본 | LensProfileEnable | Sharpness | AutoLateralCA | ColorNoiseReduction | CameraProfile |
|---|---|---|---|---|---|
| `01_flowers_AdobeStandard` | 0 | 0 | 0 | 0 | Adobe Standard |
| `02_sky_tree_AdobeStandard` | 0 | 0 | 0 | 0 | Adobe Standard |
| `03_backlight_AdobeStandard` | 0 | 0 | 0 | 0 | Adobe Standard |
| `04_portrait_AdobeStandard` | 0 | 0 | 0 | 0 | Adobe Standard |

* 4장 모두 렌즈교정·선명하게 하기·색수차·색노이즈 = **0** 으로 다시 내보냈다(16-bit, Adobe RGB (1998), 무압축, 크롭/회전 없음, 6960×4640 / 세로 4640×6960). TIFF 내장 XMP 와 사이드카 `.xmp` 가 같은 값을 가진다(스크립트는 내장 XMP 를 먼저, 없으면 사이드카를 읽는다 — `common.crs_settings`).
* 따라서 `common.LENS_ON_ADOBE = set()` 이다(`check_env.py`/`validate_tiffs.py` 가 매번 메타데이터와 대조).
  * `build_lut.py` 의 M(Canon → AdobeStd) 은 4장 모두 전체 프레임으로 학습한다(`valid_M`).
  * `build_T.py` 사진 쌍(AdobeStd → 타깃)도 타깃을 0 설정으로 내보내면 **렌즈 불일치 마스킹이 필요 없고 전체 프레임**을 쓴다(`valid_T`). 타깃을 렌즈교정 ON 으로 내보낸 장만 `r < 0.62` 로 자동 마스킹된다. 샤프닝·색수차·색노이즈 차이는 축소(box)·1px 블러·엣지 마스크로 억제되며 `reports\T_build.json` 의 `photo_settings` 에 기록된다.
* `cache\aligned\<ID>_adobe*.npy` 8개는 재내보내기한 기준본으로 `prep_targets.py adobe --force` → `register.py adobe --force` 재생성했다(중간 산출물 `cache\targets\*_adobe_linAdobe.npy` 와 `reports\registration.json` 은 정리함). 정합 결과(DPP Standard 렌더 기준, 정합 후 잔여 이동 중앙값/p90 px):

  | `<ID>` | 잔여 이동 (이전 → 현재) | 고역 NCC (이전 → 현재) | 비고 |
  |---|---|---|---|
  | `01_flowers` | 0.125/0.314 → **0.110/0.274** | 0.985 → 0.982 | 렌즈 OFF 로 주변부 밝기 프로필이 03/04 와 같은 경향이 됨 |
  | `02_sky_tree` | 0.061/0.151 → 0.064/0.152 | 0.941 → **0.951** | 〃 |
  | `03_backlight` | 0.097/0.589 → 0.101/**0.494** | 0.965 → 0.965 | 색노이즈 25 → 0 만 변경 |
  | `04_portrait` | 0.091/0.236 → 동일 | 0.971 → 동일 | 픽셀 동일(이미 0/0/0/0) |
* 기준본을 나중에 다른 설정으로 **다시 내보내면**(①② 보존 규칙 예외로 사용자가 결정한 경우만): 렌즈교정 ON 인 `<ID>` 를 `common.LENS_ON_ADOBE` 에 넣고 `prep_targets.py adobe --force` → `register.py adobe --force` 로 정합 캐시를 재생성한다. 고치지 않으면 `check_env.py`/`validate_tiffs.py` 가 `WARN` 을 낸다.

---

## 2. 절대 규칙
1. ①②③④ 파일은 1바이트도 수정·삭제·이름변경하지 않는다. ①' `<ID>.xmp` 는 스크립트가 절대 쓰지 않으며, 사용자는 삭제·이름변경하지 않고 4개 0 설정(`LensProfileEnable`/`Sharpness`/`AutoLateralCA`/`ColorNoiseReduction`)을 유지한다(프리셋 적용으로 Lightroom 이 갱신하는 것은 허용).
2. 스크립트는 `_work` 안에만 쓴다. 예외: `pack.py` → 루트에 `<STYLE>_PF3_Pack\` 생성.
3. 카메라 등록 도구 폴더 `../camera-register/` 의 파일은 **읽기/실행만** 한다(수정 금지).
4. 항상 venv 파이썬을 쓴다: `_work\.venv\Scripts\python.exe` (작업 디렉터리 `_work\scripts`).
5. DPP4Lib 는 PF3 의 0x40001070/71 테이블을 무시한다 → DPP 렌더로 결과 PF3 를 미리보기할 수 없다. 최종 확인은 카메라에서.
6. **출처 표기 금지**: 픽스 이름(PF3 스타일명·파일명·팩 폴더명)과 모든 생성 문서·리포트·매니페스트·안내 문구에 특정 상용 프리셋 팩 출처 언급(`RNI` 등)을 일절 넣지 않는다.
7. **명시적 비목표 준수**: 사진 촬영 기능 · 풀 GUI 편집기 · `.cube`/XMP 내보내기 · 타 브랜드 출력 · 하이브리드 PF3 를 추가하지 않는다.

---

## 3. 파이프라인 (`_work\scripts`, 실행 순서)

작업 디렉터리: `cd template\_work\scripts`, 파이썬: `..\.venv\Scripts\python.exe` (아래에선 `py` 로 표기)
스타일 이름: `set PF3_STYLE_NAME=MyFilm_v1` (ASCII, 31자 이하) 또는 각 스크립트에 `--name=MyFilm_v1`.
경로 재정의 환경변수(필요 시만): `CANON_PSE_DIR`(Picture Style Editor 설치 폴더), `CANON_REGISTER_CLI`(`register_pf3_cli.py` 경로), `ADOBE_LCP_DIR`(Adobe 렌즈 프로필 폴더).

| 단계 | 명령 | 역할 / 산출물 | 무게 |
|---|---|---|---|
| 0 | `py check_env.py` | venv·패키지·Canon DLL·베이스 PF3·입력 파일·캐시 자가 점검, 기본 `<ID>.xmp` 4개 0 설정·기준본 렌즈 상태 vs `LENS_ON_ADOBE` 대조 (읽기 전용) | 가벼움 |
| (0b) | `py render_bases.py <ID> Standard,Neutral,Faithful` | `renders\` 가 없을 때만. DPP4Lib 베이스 렌더 (이미 12장 있음) | 무거움 |
| 1 | `py validate_tiffs.py` | 새 `<ID>.tif`·Adobe 기준본·Hald 쌍 규격 검사 + 타깃 TIFF/사이드카의 렌즈교정·샤프닝·색수차·색노이즈 = 0 검사(`WARN`), 프로필 `INFO` → `reports\data_validation_tiffs.json` *(XMP 직접 임포트 시 생략 가능)* | 보통 |
| 2 | `py prep_targets.py` | 타깃 TIFF → 선형 AdobeRGB, 렌더 크기로 축소 → `cache\targets\` *(XMP 단독 시 생략 가능)* | 보통 |
| 3 | `py register.py` | 타깃을 DPP 렌더 기하에 정합 → `cache\aligned\<ID>_target.npy`, `reports\registration.json` *(XMP 단독 시 생략 가능)* | 보통 |
| 4 | `py build_T.py [--with-photos[=0.2]]` | T: Adobe Standard → 타깃 룩 33³ (Hald 기반, 사진 LOO 진단) → `cache\G_T33.npy`, `reports\T_build.json` | 무거움 |
| 4 (대안) | `py build_T.py --from-xmp=<PROFILE.xmp>` | `crs:RGBTable` 이 내장된 Adobe 크리에이티브 프로필 `.xmp` 를 직접 디코드해 **T** (`cache\G_T33.npy`) 생성 (Hald 내보내기 불필요; 정합 사진이 있으면 LOO 진단 자동 수행) | 가벼움 |
| 5 | `py build_lut.py [--base Standard]` | 최종 LUT = q12(monotone(T∘M)) (M: Canon 베이스 → Adobe Standard) → `cache\lut_table33.npy`, `reports\lut_build.json` | 무거움 |
| 6 | `py build_pf3.py --name=MyFilm_v1` | `PSE_Standard.pf3` 베이스에 0x40001070/71 기록 → `pf3\MyFilm_v1_LUT.pf3` (434,511 B) | 보통 |
| 6b | `py build_pf3.py --name=... --native` | (선택) Native PF3. `native_calib.py` 결과 필요 — 아래 주의 참고 | 무거움 |
| 7 | `py preview_grid.py` | 오프라인 미리보기 (베이스 / 타깃 / LUT 예측 / ΔE 히트맵) → `reports\preview_grid.png` | 보통 |
| 8 | `py check_pf3.py ..\pf3\MyFilm_v1_LUT.pf3` | PF3 규격 + Canon DLL 판독 + 단조성 검사 | 가벼움 |
| 9 | `py validate_for_camera.py ..\pf3\MyFilm_v1_LUT.pf3` | 카메라 등록 사전 규격 검증 (저장소 `camera-register/` AST 검증 또는 단독 배포 내장 규격) | 가벼움 |
| 10 | `py pack.py --name=MyFilm_v1` | 루트 `MyFilm_v1_PF3_Pack\` 로 복사 + SHA256/DLL 재검증 → `reports\pack_manifest.json` | 가벼움 |

보조 모듈(직접 실행 안 함): `common.py`(경로·자동탐색·명명, `crs:*` XMP 읽기 헬퍼), `data.py`(정합 데이터 로드), `color.py`, `lutfit.py`, `model.py`, `pf3io.py`, `dpp.py`, `acr_table.py`(.acr RGBTable 디코더), `xmp_profile.py`(Adobe 크리에이티브 프로필 XMP `crs:RGBTable` 임포터), `native_model.py`, `lcp.py`(렌즈 비네팅 모델, 고급/선택), `pf3_dump.py`(PF3 덤프), `native_calib.py`(Native 전용 1회 보정).

**Native PF3 주의**: `native_calib.py` 는 `ref_pf3\compare_0.pf3`, `ref_pf3\profile_2.pf3` 가 필요한데 템플릿 기본 구성에서 제외되어 있다. `--native` 가 필요할 때만 별도 보관된 두 기준 파일을 `template\_work\ref_pf3\` 에 복사해 온다. Native PF3 는 크기가 434,511 B 가 아니므로 등록 도구가 아니라 EOS Utility 3 에서 직접 등록한다.

---

## 4. Canon 33³ LUT PF3 필수 규격 (등록 도구 호환)

| 항목 | 값 |
|---|---|
| 파일 크기 | **정확히 434,511 bytes** (`common.PF3_LUT_SIZE`) |
| 헤더 | `bytes[4:7] == b"PSP"` |
| 베이스 템플릿 | `_work\ref_pf3\PSE_Standard.pf3` (title `PSE Standard Template`, base id 0x114 = `0x81` Standard) |
| LUT 테이블 | `0x40001070`, `0x40001071` — 12-bit, 3채널, 33³ (헤더 `<HHH>` = `(12, 3, 33)`), 채널별 단조 |
| 기본 파라미터 0x115 | contrast / saturation / color tone = 0 (샤프니스는 템플릿 값 유지) |
| 스타일 이름 | ASCII, 31자 이하 |
| 판독 검증 | 사용자 PC 에 설치된 Canon Picture Style Editor 의 `EdsCFParse.dll` 로 열려야 함 (`check_pf3.py`, `CANON_PSE_DIR` 로 경로 지정 가능) |

---

## 5. 카메라 등록 (Track A 앱 권장 / 보조: `../camera-register/`)

### 5-1. 사전 검증 (카메라 불필요, 읽기 전용)
```bat
cd /d template\_work\scripts
..\.venv\Scripts\python.exe check_pf3.py ..\pf3\MyFilm_v1_LUT.pf3
..\.venv\Scripts\python.exe validate_for_camera.py ..\pf3\MyFilm_v1_LUT.pf3
```
`validate_for_camera.py` 는 `CANON_REGISTER_CLI` 환경변수 또는 저장소 상대경로 `../camera-register/_scripts/register_pf3_cli.py` 의 `_validate_pf3_before_arm` 과 `EXPECTED_LUT_PF3_SIZE` 를 AST 로 꺼내 실행하며(`frida` 미임포트), Track B 단독 배포 패키지에서는 동일한 내장 규격으로 검증한다. `[검증 통과]` + exit 0 이어야 한다.

### 5-2. 등록 절차 (EOS R7 등 검증 기종)
- **기본 권장 경로**: 완성된 `434,511` B `.pf3` 파일을 Track A 일반 사용자용 단일 EXE 앱(`CanonBetterPictureStyle.exe`)에서 불러와 호환성 확인 → 슬롯(사용자 정의 1~3) 선택 → EOS Utility 3 경유 등록을 진행한다.
- **보조 경로 (`../camera-register/` 직접 사용)**:
  1. 카메라 USB 연결·전원 ON (카메라 픽처 스타일은 Standard 권장).
  2. EOS Utility 3 실행 → 카메라 설정 → 픽처 스타일(사용자 정의 등록) 창을 열어 둔다.
  3. `camera-register\2. PF3 파일 등록 실행 (...).bat` 에 434,511 B LUT `.pf3` 를 드래그 앤 드롭(또는 더블클릭 후 선택) → `[검증 통과]` → `[준비 완료!]` 확인.
  4. EOS Utility 3 에서 User Def. 1~3 탭 선택 → 폴더 아이콘으로 `.pf3` 를 **다시** 선택.
  5. `[컴파일 성공]` 확인 후 EOS Utility 3 `[OK]`.
  6. `[등록 성공!]` 후 자동 detach 되면 완료. 로그는 `camera-register\_logs\`.
* 새 기종 최초 1회는 `3. 읽기전용 안전 관찰 모드` 로 먼저 확인.
* 슬롯을 연속 등록할 땐 하나 등록 후 EOS Utility 3 를 재시작.

---

## 6. 새 픽스 제작용 바이브코딩 프롬프트 예시

```text
저장소 루트의 AGENTS.md 와 template/README.md 를 먼저 읽고 규칙을 지켜라.
목표: Lightroom 프리셋 "<프리셋 이름>" 을 Canon 33³ LUT PF3 로 만든다. 스타일 이름 = <MyFilm_v1>.
입력: template/ 루트에 01_flowers.tif / 02_sky_tree.tif / 03_backlight.tif / 04_portrait.tif (새 프리셋, 16-bit AdobeRGB, 렌즈교정·샤프닝·색수차·색노이즈 = 0, 프로필 = 프리셋 지정 또는 Adobe Standard)와 HaldCLUT_Identity.tif 를 넣어 두었다.
순서:
 1) template/_work/scripts 에서 ..\.venv\Scripts\python.exe check_env.py → validate_tiffs.py 를 돌리고 FAIL/WARN 을 보고하라.
 2) prep_targets.py → register.py → build_T.py (photo LOO 에서 Hald-T 가 크게 빗나가면 --with-photos 로 재실행)
    → build_lut.py → build_pf3.py --name=<MyFilm_v1> → preview_grid.py 순으로 실행하고, 단계별 ΔE2000 요약을 보고하라.
 3) check_pf3.py 와 validate_for_camera.py 로 pf3\<MyFilm_v1>_LUT.pf3 가 434,511 B / PSP / 0x40001070·71 (12,3,33) 규격인지 확인하라.
 4) pack.py --name=<MyFilm_v1> 로 패키지를 만들고, 등록 절차(template/README.md 5절)를 안내하라.
제약: template/ 의 <ID>.CR3, <ID>.xmp, <ID>_AdobeStandard.*, HaldCLUT_Identity.png, HaldCLUT_AdobeStandard.tif 는 절대 수정 금지. camera-register/ 는 읽기/실행만.
      무거운 단계(build_T/build_lut/render_bases)는 백그라운드로 실행하고 로그는 template/_work/logs 에 남겨라.
```

짧은 변형 예시:
* "`build_T.py --from-xmp=path/to/MyProfile.xmp` 로 XMP 크리에이티브 프로필을 직접 임포트해 `MyFilm_v1` PF3 를 만들고 검증해 줘."
* "`build_lut.py --base Neutral` 로 Neutral 베이스 버전도 만들어 Standard 버전과 preview_grid ΔE 를 비교해 줘."
* "하이라이트가 너무 밝다. `build_lut.py --knee 0.85:233` 로 매트 숄더를 넣은 v2 를 만들어 줘."
* "카메라 등록 전 `pf3\*.pf3` 전부 `check_pf3.py`, `validate_for_camera.py` 로 검증만 해 줘."
