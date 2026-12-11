# Canon 33³ LUT PF3 픽스 제작 템플릿 (바이브코딩용)

Lightroom/ACR 프리셋(필름 룩 등) 또는 Adobe 크리에이티브 프로필(`.xmp`, `crs:RGBTable` 내장)을 **Canon 카메라에 등록 가능한 33³ LUT 픽처 스타일(PF3)** 로 옮기는 Track B 제작 템플릿 폴더다.
AI 에이전트의 진입 문서는 저장소 루트 [`../AGENTS.md`](../AGENTS.md) 하나다(자율 실행 프로토콜 · 입출력 계약 · 완료 게이트 · 비목표). 이 문서는 그 세부 참고 자료(폴더 구조 · Lightroom 내보내기 조건 · 카메라 등록 절차)이며, 제품 범위는 [`../docs/product-direction.md`](../docs/product-direction.md) 를 따른다.

템플릿에는 **기본 기준 사진 2장**(`01_flowers`, `02_sky_tree`)의 RAW · 사이드카 · DPP4Lib 렌더 · 정합 캐시와 기준 Hald 쌍(`HaldCLUT_Identity.png`, `HaldCLUT_AdobeStandard.tif`)이 들어 있어 바로 룩 제작을 시작할 수 있다. 직접 촬영한 Canon RAW 를 더하거나 기준 사진을 교체할 수도 있다(파일명 기반 자동 탐색). 기준 사진의 대용량 Adobe Standard TIFF 는 저장소 루트 `setup.ps1` 이 Release 에셋에서 복원하고, 베이스 PF3 는 사용자 PC 에 설치된 Canon `EdsCFParse.dll` 로 로컬 생성한다.

---

## 1. 폴더 구조와 명명 규칙

```
<루트 = template\>
├─ README.md
├─ HaldCLUT_Identity.png                           ③ 순수 Identity Hald (Level 8, 512×512)  [저장소 포함 · 수정 금지]
│
│  ── 기준 데이터 (룩과 무관하게 재사용) ──
├─ 01_flowers.CR3 · 02_sky_tree.CR3                ① 기본 기준 사진 2장 (+ 선택: 직접 촬영해 추가한 <ID>.CR3 | <ID>.CR2)  [스크립트는 읽기만]
├─ <ID>.xmp                                        ①' ①의 Lightroom 사이드카: 렌즈교정·선명하게 하기·색수차·색노이즈 = 0
├─ <ID>_AdobeStandard.tif (+ .xmp)                 ② Adobe Standard 기준본 (프리셋 없음, 4개 0 설정, 16-bit Adobe RGB)
│                                                     기준 사진은 setup.ps1 이 Release 에셋에서 내려받음 (.xmp 는 저장소 포함)
├─ <ID>_AdobeStandard.CR3                          ②' 기준 사진 <ID>.CR3 의 바이트 동일 사본 (setup.ps1 이 생성, ② 사이드카의 짝)
├─ HaldCLUT_AdobeStandard.tif                      ④ ③을 프리셋 없이 내보낸 Hald 기준본 (저장소 포함, Hald 경로에서 사용)
│
│  ── 룩마다 새로 넣는 것 (Lightroom 경로) ──
├─ <ID>.tif (+ .acr 선택)                          ⑤ 새 프리셋 적용 사진
├─ HaldCLUT_Identity.tif                           ⑥ ③에 새 프리셋을 적용해 내보낸 Hald
│
└─ _work\
   ├─ .venv\          Python 3.12 가상환경 (저장소 루트 setup.ps1 이 생성)
   ├─ requirements.txt
   ├─ scripts\        파이프라인 스크립트 (아래 3절)
   ├─ tests\          Track B 단위 · 계약 · 패키지 감사 테스트
   ├─ vendor\         Canon 엔진 래퍼 (canon_engine / DPP4Lib 워커 등, 수정 불필요)
   ├─ ref_pf3\        434,511 B 베이스 템플릿: PSE_Standard.pf3(사용자가 PSE 에서 저장한 경우) 또는 runtime_Standard.pf3(자동 생성)
   ├─ renders\        RAW 의 DPP4Lib 베이스 렌더 <ID>_{Standard,Neutral,Faithful}.png (기준 사진 6장 포함, 추가 RAW 는 render_bases.py)
   ├─ cache\aligned\  Adobe Standard 기준본 정합 캐시 <ID>_adobe.npy (기준 사진 4개 포함, 추가 RAW 는 prep_targets.py adobe → register.py adobe)
   ├─ cache\          그 외 G_T33.npy, lut_table33.npy, targets\ 등 (실행 시 생성)
   ├─ pf3\  reports\  logs\   실행 시 채워지는 작업 폴더 (PF3 산출물 · 리포트 · 로그)
   ├─ pack_src\  ref_pf2\     현재 스크립트가 쓰지 않는 빈 폴더 (.gitkeep 으로 유지, 팩은 루트 <STYLE>_PF3_Pack\ 에 생성)
   └─ studio_root\    Canon Style Studio 포터블 루트: vendor 엔진(canon_runtime)의 쓰기 루트 (common.py 가 CANON_STYLE_STUDIO_PORTABLE_ROOT 로 지정, 실행 중 app_data\ 등이 생길 수 있음, 지우지 말 것)
```

| 이름 | 의미 | 출처 | `common.py` |
|---|---|---|---|
| `<ID>.CR3` / `<ID>.CR2` | Canon RAW: 기본 기준 사진(`01_flowers`, `02_sky_tree`)과 직접 추가한 RAW. 템플릿 루트의 RAW 가 모두 자동으로 `<ID>` 목록이 된다(`*_AdobeStandard.*` 제외) | 저장소 / 카메라 | `IMAGES`, `discover_images()`, `raw(i)`, `BASELINE_IDS` |
| `<ID>.xmp` | RAW 의 Lightroom 사이드카. 렌즈 교정(`LensProfileEnable`)·선명하게 하기(`Sharpness`)·색수차 제거(`AutoLateralCA`)·색노이즈 감소(`ColorNoiseReduction`)를 모두 `0` 으로 둔다. 프리셋 적용 시 Lightroom 이 갱신해도 되지만 4개 값은 `0` 유지 | Lightroom 메타데이터 저장 | `xmp_base(i)` (= `xmp_target(i)`), `CORR_ZERO` |
| `<ID>_AdobeStandard.tif` / `.xmp` | Adobe Standard 프로필, 프리셋 없음, 4개 0 설정, 16-bit Adobe RGB TIFF (사이드카는 TIFF 에 현상 XMP 가 없을 때만 사용) | 기준 사진: Release 에셋(`setup.ps1`) / 추가 RAW: Lightroom 내보내기 | `tif_adobe(i)` / `xmp_adobe(i)` |
| `<ID>.tif` (+`.acr` 선택) | **새 프리셋 적용본** (타깃). 사이드카는 위 `<ID>.xmp` | Lightroom 내보내기 | `tif_target(i)` |
| `HaldCLUT_Identity.png` | 순수 Identity Hald 입력 | 저장소 | `HALD_IDENTITY` |
| `HaldCLUT_AdobeStandard.tif` | Identity Hald → 프리셋 없음 내보내기 | 저장소 | `HALD_ADOBE` |
| `HaldCLUT_Identity.tif` | Identity Hald → **새 프리셋** 내보내기 | Lightroom 내보내기 (룩마다) | `HALD_TARGET` |
| `_work\ref_pf3\PSE_Standard.pf3` | (선택) Picture Style Editor 에서 저장한 Standard 베이스 | 사용자 PSE | `USER_BASE_PF3` |
| `_work\ref_pf3\runtime_Standard.pf3` | 위 파일이 없을 때 설치된 `EdsCFParse.dll` 로 생성하는 Standard 베이스(Identity 33³ 테이블) | 자동 생성 | `RUNTIME_BASE_PF3`, `resolve_base_pf3()` |

경로/이름 규칙은 `_work\scripts\common.py` 한 곳에 정의되어 있다. `_work\renders\<ID>_{Standard,Neutral,Faithful}.png`, `_work\cache\aligned\<ID>_adobe.npy` 도 같은 `<ID>` 를 쓴다.

### 기본 기준 세트
* 기준 사진 2장: `01_flowers`(가로, 꽃 · 다양한 채도) · `02_sky_tree`(세로, 하늘 · 녹지). 두 장으로 `build_lut.py` 의 leave-one-out 검증이 동작한다.
* 저장소 포함: `<ID>.CR3`, `<ID>.xmp`, `<ID>_AdobeStandard.xmp`, `_work\renders\<ID>_{Standard,Neutral,Faithful}.png`, `_work\cache\aligned\<ID>_adobe.npy` · `<ID>_adobe_theta.npy`, `HaldCLUT_AdobeStandard.tif`.
* `setup.ps1` 이 복원: `<ID>_AdobeStandard.tif`(Release 에셋, 각 약 185 MiB) · `<ID>_AdobeStandard.CR3`(사본). 크기/SHA-256 은 저장소 루트 `release_assets_sha256.json` 기준. TIFF 는 정합 캐시 재생성과 `validate_tiffs.py` 에 쓰이며, 동봉된 렌더 · 정합 캐시만으로도 `build_T.py --from-xmp` → `build_lut.py` 를 진행할 수 있다.
* 베이스 PF3 는 자동으로 준비된다(설치된 `EdsCFParse.dll` 로 `_work\ref_pf3\runtime_Standard.pf3` 생성). Picture Style Editor 에서 Standard 를 직접 저장해 쓰고 싶으면 `_work\ref_pf3\PSE_Standard.pf3` 로 두면 그 파일이 우선 사용된다.

### 기준 사진 추가 · 교체 (선택)
* 템플릿 루트에 Canon RAW 를 넣으면 자동으로 `<ID>` 목록에 합류한다. 기준 사진을 교체하려면 기준 사진의 RAW 를 빼고 원하는 RAW 를 둔다(최소 2장 권장: leave-one-out 검증, 1장이면 중간 λ 를 쓰고 리포트에 표시).
* 다양한 색 · 하늘/녹지 · 명암 대비가 고루 담기도록 고른다. 가로 · 세로 모두 가능하다(렌더 크기는 `common.render_size` 가 자동 결정).
* 파일명은 ASCII 를 권장한다(예: `IMG_0123.CR3` → `<ID>` = `IMG_0123`).
1. Lightroom Classic / ACR 에서 새 RAW 를 **Adobe Standard** 프로필, 프리셋 없음, 렌즈교정 · 선명하게 하기 · 색수차 제거 · 색상 노이즈 감소 = 0 으로 두고, **16-bit · Adobe RGB (1998) · 무압축 · 원본 해상도 · 크롭/회전 없음** TIFF 로 내보내 `<ID>_AdobeStandard.tif` 로 저장한다. 같은 설정을 RAW 사이드카 `<ID>.xmp` 에도 저장해 둔다(메타데이터를 파일에 저장).
2. `_work\scripts` 에서 `render_bases.py` → `prep_targets.py adobe` → `register.py adobe` 를 실행한다(이미 있는 렌더 · 캐시는 건너뜀). 결과(`renders\`, `cache\aligned\`)는 룩과 무관하게 재사용된다.
3. 기준 Hald(`HaldCLUT_AdobeStandard.tif`)는 `HaldCLUT_Identity.png` 를 같은 내보내기 조건 · 프리셋 없음으로 내보낸 것이다. Lightroom 의 "프리셋 없음" 렌더도 Identity 가 아니므로 이 기준 Hald 가 필요하다. 다른 Lightroom/ACR 버전으로 바꿔 쓸 때만 같은 방법으로 다시 내보낸다.

### 새 보정본 내보내기 규칙 (Lightroom Classic / ACR, 룩마다)
* 사진: `<ID>` RAW 를 사이드카 `<ID>.xmp` 가 읽힌 상태(렌즈교정·샤프닝·색수차·색노이즈 = 0)로 불러와 **새 프리셋**을 적용 → TIFF, **16-bit, Adobe RGB (1998), 무압축, 크롭/회전 없음, 원본 해상도**, 파일명 그대로 `<ID>.tif`.
  * **0 설정 유지 (필수)**: `LensProfileEnable=0`(렌즈 프로파일 교정 끔), `Sharpness=0`(선명하게 하기 0), `AutoLateralCA=0`(색수차 제거 끔), `ColorNoiseReduction=0`(색상 노이즈 감소 0) 상태로 내보낸다.
  * **프리셋이 이 값들을 켜는 경우**(렌즈 교정 ON, 샤프닝 40, 색수차 제거, 색노이즈 25 등을 포함한 프리셋): 프리셋 적용 **후** 현상 > 세부/광학 패널에서 4개 항목을 다시 `0`/끔으로 되돌린 뒤 내보낸다. (`validate_tiffs.py` 가 TIFF 내장 XMP와 사이드카를 검사해 `WARN` 으로 알려 준다.)
  * **프로필(CameraProfile) 확인**: 프리셋이 프로필을 지정하면 그 프로필을 그대로 쓰고, 지정하지 않으면 **`Adobe Standard`** 로 맞춘 뒤 내보낸다(기준본이 Adobe Standard 이므로). 프로필 차이는 Hald 에 담기지 않으므로 Adobe Standard 가 아닌 프로필을 쓰면 `build_T.py --with-photos` 를 권장한다(`validate_tiffs.py` 가 `INFO` 로 표시).
  * Lightroom 이 `<ID>.xmp` 를 프리셋 설정으로 다시 저장하는 것은 정상이다. 다만 4개 0 설정은 유지한다. 다음 프리셋 작업 전에는 프리셋을 해제(초기화)하되 4개 0 설정과 크롭 없음은 그대로 둔다.
* Hald: `HaldCLUT_Identity.png` 를 가져와 **같은 프리셋**을 적용 → 같은 TIFF 설정으로 내보내기 → 파일명 그대로 `HaldCLUT_Identity.tif` 로 루트에 둔다. (`HaldCLUT_AdobeStandard.tif` 를 덮어쓰지 말 것!) 프리셋이 샤프닝·노이즈 감소를 켜면 Hald 에서도 0 으로 되돌린다(Hald 에 샤프닝이 걸리면 LUT 가 깨진다).
* Hald 는 전역 색/톤만 담는다. 프로필·캘리브레이션·렌즈·마스크·그레인 같은 RAW 전용 설정은 사진 쌍으로 보완한다(`build_T.py --with-photos`).

### Adobe Standard 기준본의 렌즈/디테일 상태
* 기준본은 렌즈교정·선명하게 하기·색수차·색노이즈 = **0** 으로 내보내는 것이 기본이다. 스크립트는 TIFF 내장 XMP 를 먼저, 없으면 사이드카 `.xmp` 를 읽는다(`common.crs_settings`).
* 이 기본값에 맞춰 `common.LENS_ON_ADOBE = set()` 이다(`check_env.py`/`validate_tiffs.py` 가 매번 메타데이터와 대조).
  * `build_lut.py` 의 M(Canon → AdobeStd) 은 모든 기준 사진을 전체 프레임으로 학습한다(`valid_M`).
  * `build_T.py` 사진 쌍(AdobeStd → 타깃)도 타깃을 0 설정으로 내보내면 **렌즈 불일치 마스킹 없이 전체 프레임**을 쓴다(`valid_T`). 타깃을 렌즈교정 ON 으로 내보낸 장만 `r < 0.62` 로 자동 마스킹된다. 샤프닝·색수차·색노이즈 차이는 축소(box)·1px 블러·엣지 마스크로 억제되며 `reports\T_build.json` 의 `photo_settings` 에 기록된다.
* 기준본을 렌즈교정 ON 으로 내보낸 경우: 해당 `<ID>` 를 `common.LENS_ON_ADOBE` 에 넣고 `prep_targets.py adobe --force` → `register.py adobe --force` 로 정합 캐시를 다시 만든다. 그대로 두면 `check_env.py`/`validate_tiffs.py` 가 `WARN` 을 낸다.

---

## 2. 절대 규칙
요약본이다. 기준은 [`../AGENTS.md`](../AGENTS.md) §5 · §6 이며, 다르면 그쪽을 따른다.

1. RAW(①, 기준 사진 · 추가 RAW)와 ②' 사본은 스크립트가 읽기만 한다. ①' `<ID>.xmp` 와 ②④ 기준본도 스크립트가 쓰지 않으며, 사용자는 4개 0 설정(`LensProfileEnable`/`Sharpness`/`AutoLateralCA`/`ColorNoiseReduction`)을 유지한다(프리셋 적용으로 Lightroom 이 사이드카를 갱신하는 것은 허용). ③ `HaldCLUT_Identity.png` 는 수정하지 않는다.
2. 스크립트는 `_work` 안에만 쓴다. 예외: `pack.py` → 루트에 `<STYLE>_PF3_Pack\` 생성.
3. 카메라 등록 도구 폴더 `../camera-register/` 의 파일은 **읽기/실행만** 한다(수정 금지).
4. 항상 venv 파이썬을 쓴다: `_work\.venv\Scripts\python.exe` (작업 디렉터리 `_work\scripts`).
5. DPP4Lib 는 PF3 의 0x40001070/71 테이블을 무시한다 → DPP 렌더로 결과 PF3 를 미리보기할 수 없다. 최종 확인은 카메라에서.
6. **명명 규칙**: 사용자가 지정한 스타일 이름(ASCII 영문·숫자·기호, 최대 31자)을 PF3 스타일명·파일명(`<STYLE>_LUT.pf3`)·팩 폴더명(`<STYLE>_PF3_Pack`)·리포트·매니페스트에 같은 표기로 일관되게 쓴다. 버전은 `_v1`, `_v2` 접미사로 구분한다.
7. **명시적 비목표 준수**: 사진 촬영 기능 · 풀 GUI 편집기 · `.cube`/XMP 내보내기 · 타 브랜드 출력 · 하이브리드 PF3 를 추가하지 않는다.

---

## 3. 파이프라인 (`_work\scripts`, 실행 순서)

단계별 성공 판정과 실행 규칙(자동 품질 분기 · 로그 · 완료 게이트)의 기준은 [`../AGENTS.md`](../AGENTS.md) §0 · §3 이다. 아래 표는 각 스크립트의 역할 · 산출물 · 옵션 상세다.

작업 디렉터리: `cd template\_work\scripts`, 파이썬: `..\.venv\Scripts\python.exe` (아래에선 `py` 로 표기)
스타일 이름: `set PF3_STYLE_NAME=MyFilm_v1` (ASCII, 31자 이하) 또는 각 스크립트에 `--name=MyFilm_v1`.
경로 재정의 환경변수(필요 시만): `CANON_PSE_DIR`(Picture Style Editor 설치 폴더), `CANON_REGISTER_CLI`(`register_pf3_cli.py` 경로), `ADOBE_LCP_DIR`(Adobe 렌즈 프로필 폴더).

| 단계 | 명령 | 역할 / 산출물 | 무게 |
|---|---|---|---|
| 0 | `py check_env.py` | venv·패키지·Canon DLL·베이스 PF3(사용자 베이스 또는 런타임 생성 확인)·입력 파일·캐시 자가 점검, `<ID>.xmp` 4개 0 설정·기준본 렌즈 상태 vs `LENS_ON_ADOBE` 대조 (읽기 전용). 아직 없는 사용자 입력은 `TODO` 로 안내 | 가벼움 |
| B1 | `py render_bases.py` | (RAW 추가 · 교체 시 1회) 렌더가 없는 모든 RAW 를 DPP4Lib 로 Standard/Neutral/Faithful 렌더 → `renders\`. `--all [--force]`, `<ID> [Styles]` 로 개별 지정 가능 | 무거움 |
| B2 | `py prep_targets.py adobe` | (RAW 추가 · 교체 시 1회) `<ID>_AdobeStandard.tif` → 선형 AdobeRGB, 렌더 크기로 축소 → `cache\targets\` | 보통 |
| B3 | `py register.py adobe` | (RAW 추가 · 교체 시 1회) 기준본을 DPP 렌더 기하에 정합 → `cache\aligned\<ID>_adobe.npy` | 보통 |
| 1 | `py validate_tiffs.py` | 새 `<ID>.tif`·Adobe 기준본·Hald 쌍 규격 검사 + 타깃 TIFF/사이드카의 렌즈교정·샤프닝·색수차·색노이즈 = 0 검사(`WARN`), 프로필 `INFO` → `reports\data_validation_tiffs.json` *(XMP 직접 임포트 시 생략 가능)* | 보통 |
| 2 | `py prep_targets.py` | 타깃 TIFF → 선형 AdobeRGB, 렌더 크기로 축소 → `cache\targets\` (기준본 캐시가 없으면 함께 처리) *(XMP 단독 시 생략 가능)* | 보통 |
| 3 | `py register.py` | 타깃을 DPP 렌더 기하에 정합 → `cache\aligned\<ID>_target.npy`, `reports\registration.json` *(XMP 단독 시 생략 가능)* | 보통 |
| 4 | `py build_T.py [--with-photos[=0.2]]` | T: Adobe Standard → 타깃 룩 33³ (Hald 쌍 기반, 사진 LOO 진단) → `cache\G_T33.npy`, `reports\T_build.json` | 무거움 |
| 4 (대안) | `py build_T.py --from-xmp=<PROFILE.xmp>` | `crs:RGBTable` 이 내장된 Adobe 크리에이티브 프로필 `.xmp` 를 직접 디코드해 **T** (`cache\G_T33.npy`) 생성 (Hald 내보내기 불필요; 정합 사진이 있으면 LOO 진단 자동 수행) | 가벼움 |
| 5 | `py build_lut.py [--base=Standard] [--knee=0.85:233] [--mono=auto\|on\|off]` | 최종 LUT = q12(monotone(T∘M)) (M: Canon 베이스 → Adobe Standard, 기준 데이터로 학습). 모노크롬(순수 흑백 · 단일 토닝) 타겟은 `--mono=auto`(기본)가 자동 감지해 3축 단조 휘도 `Y` + 그레이축 1D 토닝 커브로 투영(피사체 잔색 `0.0` · 의도된 틴트 보존) → `cache\lut_table33.npy`, `reports\lut_build.json` | 무거움 |
| 6 | `py build_pf3.py --name=MyFilm_v1 [--sharpness=2:2:3]` | 베이스 템플릿(`common.resolve_base_pf3()`)에 0x40001070/71 기록 → `pf3\MyFilm_v1_LUT.pf3` (434,511 B). 모노크롬 LUT(`lut_build.json` `mono_applied=true`)는 베이스 테이블 합성 시에도 동일 1D 토닝 커브로 재투영해 잔색 재유입을 차단. 베이스에 샤프니스가 없으면(런타임 베이스) `--sharpness=강도:세밀도:임계값` 적용(기본 `2:2:3`) | 보통 |
| 6b | `py build_pf3.py --name=... --native` | (선택) Native PF3. `native_calib.py` 결과와 기준 사진 2장 이상 필요 — 아래 주의 참고 | 무거움 |
| 7 | `py preview_grid.py` | 오프라인 미리보기 (베이스 / 타깃 / LUT 예측 / ΔE 히트맵) → `reports\preview_grid.png`, `reports\preview_stats.json` | 보통 |
| 8 | `py check_pf3.py ..\pf3\MyFilm_v1_LUT.pf3` | PF3 규격 + Canon DLL 판독 + 단조성 검사 (인자 없이 실행하면 베이스 템플릿 검사) | 가벼움 |
| 9 | `py validate_for_camera.py ..\pf3\MyFilm_v1_LUT.pf3` | 카메라 등록 사전 규격 검증 (저장소 `camera-register/` AST 검증 또는 단독 배포 내장 규격) | 가벼움 |
| 10 | `py pack.py --name=MyFilm_v1` | 루트 `MyFilm_v1_PF3_Pack\` 로 복사(`01_MyFilm_v1_LUT.pf3`, Native 가 있으면 `02_MyFilm_v1_Native.pf3`) + SHA256/DLL 재검증 → `reports\pack_manifest.json` | 가벼움 |

보조 모듈(직접 실행 안 함): `common.py`(경로·자동탐색·명명, RAW 탐색, 베이스 PF3 결정, `crs:*` XMP 읽기 헬퍼), `data.py`(정합 데이터 로드), `color.py`, `lutfit.py`, `model.py`, `pf3io.py`, `dpp.py`, `acr_table.py`(.acr RGBTable 디코더), `xmp_profile.py`(Adobe 크리에이티브 프로필 XMP `crs:RGBTable` 임포터), `native_model.py`, `lcp.py`(렌즈 비네팅 모델, 고급/선택), `pf3_dump.py`(PF3 덤프), `native_calib.py`(Native 전용 1회 보정). 배포 도구: `build_track_b_release.py`(Track B 단독 ZIP 빌드 · 감사).

**Native PF3 주의**: `native_calib.py` 는 Picture Style Editor 에서 편집 속성을 넣어 저장한 비교용 PF3 `ref_pf3\compare_0.pf3`, `ref_pf3\profile_2.pf3` 가 필요하다. `--native` 를 쓸 때만 직접 만들어 `template\_work\ref_pf3\` 에 둔다. Native PF3 는 크기가 434,511 B 가 아니므로 등록 도구가 아니라 EOS Utility 3 에서 직접 등록한다.

---

## 4. Canon 33³ LUT PF3 필수 규격 (등록 도구 호환)

| 항목 | 값 |
|---|---|
| 파일 크기 | **정확히 434,511 bytes** (`common.PF3_LUT_SIZE`) |
| 헤더 | `bytes[4:7] == b"PSP"` |
| 베이스 템플릿 | `common.resolve_base_pf3()`: `_work\ref_pf3\PSE_Standard.pf3`(사용자 저장본) 우선, 없으면 `_work\ref_pf3\runtime_Standard.pf3`(설치된 `EdsCFParse.dll` 로 생성 · 매번 재검증). base id 0x114 = `0x81` Standard |
| LUT 테이블 | `0x40001070`, `0x40001071` — 12-bit, 3채널, 33³ (헤더 `<HHH>` = `(12, 3, 33)`), 채널별 단조 |
| 기본 파라미터 0x115 | contrast / saturation / color tone = 0, 샤프니스는 베이스 값 유지(베이스에 없으면 `--sharpness`, 기본 `2:2:3`). 32바이트 레이아웃(`vendor\canon_engine.py` `modify_basic_0115`): offset `0` contrast, `4` sharp_strength, `8` saturation, `12` color tone, `24` fineness, `28` threshold |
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
- **기본 권장 경로**: 완성된 `434,511` B `.pf3` 파일을 Track A 일반 사용자용 단일 EXE 앱(`BetterPictureStyle.exe`)에서 불러와 호환성 확인 → 슬롯(사용자 정의 1~3) 선택 → EOS Utility 3 경유 등록을 진행한다.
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

에이전트는 저장소 루트 `AGENTS.md` 의 **자율 실행 프로토콜(§0)** 대로 사전 점검 → 전체 파이프라인 → 완료 게이트 → 구조화된 보고까지 스스로 진행한다. 프롬프트에는 **목표 · 스타일 이름 · 입력 경로**만 주면 된다(실행 순서 · 품질 분기 · 로그 · 검증 규칙을 다시 적을 필요 없음).

```text
AGENTS.md 를 끝까지 읽고 그 자율 실행 프로토콜대로 진행해 줘.
목표: Lightroom 프리셋으로 만든 룩을 Canon 33³ LUT PF3 로 만든다. 스타일 이름 = MyFilm_v1
입력: template/ 에 새 프리셋으로 내보낸 <ID>.tif 와 HaldCLUT_Identity.tif 를 넣어 두었다 (Lightroom 경로).
```

XMP 크리에이티브 프로필 경로:

```text
AGENTS.md 를 끝까지 읽고 그 자율 실행 프로토콜대로 진행해 줘.
목표: path/to/MyProfile.xmp (crs:RGBTable 내장 프로필)를 Canon 33³ LUT PF3 로 만든다. 스타일 이름 = MyFilm_v1
```

짧은 변형 예시 (v2 미세 조정 루프 · 검증 전용):
* "`MyFilm_v1` 을 Neutral 베이스(`build_lut.py --base=Neutral`)로 바꾼 `MyFilm_v2` 를 만들어 v1 과 preview_grid ΔE 를 비교해 줘."
* "하이라이트가 너무 밝다. `build_lut.py --knee=0.85:233` 로 매트 숄더를 넣은 v2 를 만들어 줘."
* "흑백/토닝 필름의 모노크롬 경로를 강제(`build_lut.py --mono=on`)하거나 끄고(`--mono=off`) 비교해 줘."
* "사진 쪽 색이 Hald 결과와 다르다. `build_T.py --with-photos` 로 보완한 v2 를 만들어 줘."
* "카메라 등록 전 `pf3\*.pf3` 전부 `check_pf3.py`, `validate_for_camera.py` 로 검증만 해 줘."
