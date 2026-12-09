# canon-pf3-studio

Canon 픽처 스타일(PF3, 33³ LUT) 제작 템플릿 · 일반 사용자용 등록 앱 · 카메라 등록 도구 · 작업 스킬 문서를
한 곳에 모은 작업 저장소입니다.

- Lightroom/ACR 프리셋 또는 Adobe 크리에이티브 프로필의 룩을 Canon 33³ 12-bit LUT PF3(정확히 434,511 bytes)로 옮기는 파이프라인
- 기본 동봉 기준 사진 2장(`01_flowers`, `02_sky_tree`)과 기준 Hald(`HaldCLUT_AdobeStandard.tif`)로 바로 시작하며,
  직접 촬영한 Canon RAW 를 추가하거나 기준 사진을 교체할 수 있음 (파일명 기반 자동 탐색)
- PC 에 설치된 Canon · Adobe 소프트웨어로 동작 (PF3 베이스는 설치된 `EdsCFParse.dll` 로 로컬 생성)
- 새 PC 에서는 `setup.ps1` 한 번으로 기준 사진 Release 에셋 복원 · 가상환경 생성 · 로컬 환경 점검

---

## 1. 폴더 구조

```
canon-pf3-studio/
├─ README.md                      이 문서
├─ AGENTS.md                      Track B AI 에이전트 공통 규범 (단일 출처)
├─ CLAUDE.md                      Track B Claude Code 진입점 (AGENTS.md 참조)
├─ setup.ps1                      새 PC 초기 설정 스크립트 (Windows PowerShell 5.1 호환, -TrackBOnly 지원)
├─ release_assets_sha256.json     기준 사진 Release 에셋 · CR3 사본의 크기/SHA-256 기준표
├─ .gitignore / .gitattributes    (모든 파일 바이트 그대로 저장: 줄바꿈 자동 변환 없음)
│
├─ app/                           Track A — 일반 사용자용 단일 EXE 앱 Better Picture Style
│  ├─ main.py / build_exe.py      앱 진입점 · PyInstaller 단일 EXE 빌드 및 분리 감사
│  ├─ core/  ui/  assets/  tests/
│  └─ USER_GUIDE.md
│
├─ template/                      Track B — PF3 제작 템플릿 (상세: AGENTS.md, template/README.md, template/CLAUDE.md)
│  ├─ HaldCLUT_Identity.png                    순수 Identity Hald (Level 8)
│  ├─ HaldCLUT_AdobeStandard.tif               Identity Hald 의 Adobe Standard 내보내기 (기준 Hald)
│  ├─ 01_flowers.CR3 · 02_sky_tree.CR3         기본 동봉 기준 사진 2장 (파일명이 <ID>)
│  ├─ <ID>.xmp, <ID>_AdobeStandard.xmp         기준 사진 사이드카 XMP 4개
│  ├─ <ID>_AdobeStandard.CR3                   [setup.ps1 이 생성] <ID>.CR3 와 바이트 동일 사본
│  ├─ <ID>_AdobeStandard.tif                   [setup.ps1 이 다운로드] Release 에셋 (각 약 185 MiB)
│  ├─ (선택) 추가 RAW <ID>.CR3 / <ID>.CR2      직접 촬영한 RAW 를 더하거나 기준 사진을 교체 (자동 탐색)
│  └─ _work/
│     ├─ requirements.txt                      template/_work/.venv 패키지 고정 목록
│     ├─ scripts/                              파이프라인 스크립트 + XMP 임포터 + Track B ZIP 빌더
│     ├─ tests/                                Track B 자동 단위·계약·분리 감사 테스트
│     ├─ vendor/    (6)                        Canon 엔진 래퍼 모듈
│     ├─ ref_pf3/                              434,511 B 베이스 템플릿 (설치된 EdsCFParse.dll 로 자동 생성)
│     ├─ renders/        (6)                   기준 사진 DPP4Lib 렌더 PNG (Standard · Neutral · Faithful)
│     ├─ cache/aligned/  (4)                   기준 사진 Adobe Standard 정합 캐시 .npy
│     └─ logs/ pack_src/ pf3/ ref_pf2/ reports/ studio_root/   작업 폴더 (실행 시 채워짐)
│
├─ studio/                        Canon Style Studio (레거시 / 참고 보관)
│  ├─ UPSTREAM_INFO.md            upstream URL · 베이스 커밋 · 로컬 수정 파일 목록
│  ├─ requirements.txt            GUI 의존성 (upstream)
│  ├─ requirements-lock.txt       등록 도구용 frida/capstone/pefile 포함 고정 목록
│  ├─ requirements-build.txt      standalone 빌드용
│  ├─ START_CANON_STYLE_STUDIO.bat
│  └─ camera_install/ … 등
│
├─ camera-register/               PF3 카메라 등록 도구
│  ├─ 0. 사용법 및 주의사항.txt
│  ├─ 2. PF3 파일 등록 실행 (더블클릭 또는 PF3 드래그앤드롭).bat
│  ├─ 3. (미검증 기종 최초 1회용) 읽기전용 안전 관찰 모드 (쓰기 차단).bat
│  ├─ _scripts/register_pf3_cli.py
│  └─ _logs/                      실행 로그 (커밋 제외)
│
├─ docs/
│  ├─ product-direction.md                  확정 제품 방침 (단일 미션 · Track A/B · Non-goals · 로드맵)
│  ├─ picture-bridge-analysis.md            Picture Bridge v1.1 비교 분석 · 발전 제언 (6장: 방침 기준 채택/비채택 표기)
│  └─ test-pc-handoff.md                    테스트 PC(Canon SW 설치) 실환경 검증 체크리스트
│
└─ skills/canon-pf3-lut-workflow/SKILL.md   Track B 에이전트 워크플로우 스킬 문서
```

저장소에 **포함하지 않는** 것: 대용량 기준 TIFF(`<ID>_AdobeStandard.tif`, Release 에셋) · 중복 CR3 사본(`<ID>_AdobeStandard.CR3`),
추가한 RAW · 사이드카 · 룩 내보내기 TIFF(`<ID>.tif`, `HaldCLUT_Identity.tif`), PF3 파일(베이스 · 산출물), Canon DLL · ICC/ICM 프로필,
가상환경(`.venv/`), `__pycache__/`, 실행 산출물(`_work/pf3`, `reports`, `logs`, 기준 세트 외 `renders` · `cache`), `*_PF3_Pack/`,
등록 로그, Windows 바로가기(`.lnk`), Studio 런타임 데이터(`studio/app_data/`), 개인 로컬 설정(`.claude/`).
모두 `.gitignore` 로 제외되며, 각자의 PC 에서 `setup.ps1` 로 복원하거나 만들어 사용합니다.

---

## 2. 사전 요구사항

| 항목 | 용도 | 비고 |
|---|---|---|
| Windows 10/11 64-bit | 전체 | 설치된 Canon DLL 사용 |
| Python 3.12 | 템플릿 파이프라인 · Studio · 등록 도구 | `uv` 가 있으면 자동 설치 가능 |
| [uv](https://docs.astral.sh/uv/) | 가상환경 생성 · 패키지 설치 (권장) | 없으면 `python -m venv` + `pip` 사용 |
| [GitHub CLI `gh`](https://cli.github.com/) | 기준 사진 Release 에셋 다운로드 | `gh auth login` 필요, `-SkipAssets` 로 생략 가능 |
| Canon Picture Style Editor | `EdsCFParse.dll`(PF3 판독 · 베이스 생성), DPP4Lib(기준 렌더) | 기본 경로 `%ProgramFiles%\Canon\Picture Style Editor`, `CANON_PSE_DIR` 로 재정의 |
| Canon Digital Photo Professional 4 | RAW 확인용 | 선택 |
| Canon EOS Utility **3.21.11.2** | 카메라 등록 | 등록 도구가 검증된 버전 |
| Adobe Lightroom Classic / ACR | 프리셋 적용 타깃 TIFF / Hald 내보내기, 추가 RAW 의 Adobe Standard 기준본 | XMP 직접 임포트만 쓰면 선택 |
| (선택) 직접 촬영한 Canon RAW | 기준 사진 추가 · 교체 | 다양한 색 · 하늘/녹지 · 명암 대비 권장 |

---

## 3. 새 PC 초기 설정 (`setup.ps1`)

```powershell
git clone <저장소 URL> canon-pf3-studio
cd canon-pf3-studio
gh auth login                                   # 최초 1회 (Release 에셋 다운로드용)
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 이 하는 일 (저장소의 추적 파일은 수정하지 않음):

1. 기준 사진 `template\<ID>.CR3` → `template\<ID>_AdobeStandard.CR3` 복사 후 SHA-256 검증
2. Release `v1.0-assets` 에서 기준 사진의 `<ID>_AdobeStandard.tif` 2장을 `template\` 로 다운로드 후 SHA-256 검증
   (이미 있고 해시가 일치하면 건너뜀)
3. `template\_work\.venv`, `studio\.venv` 생성 및 requirements 설치 (`uv` 우선, 없으면 `venv` + `pip`)
4. 로컬 Canon 소프트웨어(Picture Style Editor · DPP4 · EOS Utility) 설치 위치와 `EdsCFParse.dll` · DPP4Lib 확인
5. `template\` 입력(기준 사진 · 추가 RAW · `<ID>_AdobeStandard.tif` · `HaldCLUT_AdobeStandard.tif`) 준비 상태를 요약하고 할 일을 `[TODO]` 로 안내

| 옵션 | 설명 |
|---|---|
| `-Repo owner/name` | Release 저장소 지정 (기본: `release_assets_sha256.json` 의 `repo`) |
| `-Tag <tag>` | Release 태그 지정 (기본: `v1.0-assets`) |
| `-SkipAssets` | 기준 TIFF 다운로드 생략 (동봉 렌더 · 정합 캐시로 XMP 경로는 그대로 사용 가능) |
| `-SkipVenv` | 가상환경 생성/설치 생략 |
| `-TrackBOnly` | Track B(`template/_work/.venv`)만 준비하고 `studio/.venv` 생략 |
| `-Force` | 해시가 맞아도 다시 복사/다운로드, 가상환경 재생성 |

실패 항목이 있으면 마지막에 목록을 출력하고 종료 코드 1 로 끝납니다. 여러 번 실행해도 안전합니다.

### 경로 규칙

- 스크립트와 문서는 **저장소 상대경로 · 환경변수 · 자동 탐색**만 사용합니다.

  | 환경변수 | 용도 |
  |---|---|
  | `CANON_PSE_DIR` | Canon Picture Style Editor 설치 폴더 |
  | `CANON_REGISTER_CLI` | `register_pf3_cli.py` 경로 (Track B 사전 검증) |
  | `ADOBE_LCP_DIR` | Adobe 렌즈 프로필 폴더 (고급 · 선택) |
  | `PF3_STYLE_NAME` | 기본 스타일 이름 (ASCII 31자 이내) |

- `camera-register\*.bat` 는 `<저장소>\studio\.venv\Scripts\python.exe` 를, `register_pf3_cli.py` 는 `<저장소>\studio` 와 `<저장소>\template\_work\pf3` 를 기본으로 사용합니다.

### 대용량 기준 TIFF (Release 에셋)

- 기준 사진의 `template/<ID>_AdobeStandard.tif` 2장(각 약 185 MiB)은 GitHub 단일 파일 100 MB 제한 때문에
  저장소가 아닌 Release **`v1.0-assets`** 의 에셋으로 두고, 크기와 SHA-256 은 `release_assets_sha256.json` 의 `assets` 에 기록합니다.
- `<ID>_AdobeStandard.CR3` 는 `<ID>.CR3` 와 바이트가 같으므로 저장소에 두지 않고 `cr3_copies` 매핑대로 `setup.ps1` 이 복사합니다.
- 기준 사진의 렌더(`renders/`)와 정합 캐시(`cache/aligned/`)는 저장소에 들어 있어, TIFF 없이도 `build_lut.py` 까지 진행할 수 있습니다.
  TIFF 는 정합 캐시 재생성(`prep_targets.py adobe` · `register.py adobe`)과 `validate_tiffs.py` 에 쓰입니다.
- 기준본을 다시 내보낸 경우: Release 에셋을 교체하고 `release_assets_sha256.json` 의 `size_bytes`/`sha256` 을 갱신한 뒤,
  `prep_targets.py adobe --force` → `register.py adobe --force` 로 정합 캐시도 다시 만듭니다.

---

## 4. Track B 기준 데이터

기본 기준 사진 2장(`01_flowers`, `02_sky_tree`)은 RAW · 사이드카 · DPP4Lib 렌더 · 정합 캐시와 기준 Hald(`HaldCLUT_AdobeStandard.tif`)까지
준비된 상태로 들어 있어, `setup.ps1` 후 바로 룩 제작을 시작할 수 있습니다.

```bat
cd /d template\_work\scripts
..\.venv\Scripts\python.exe check_env.py
```

직접 촬영한 RAW 를 **추가하거나 기준 사진을 교체**할 때 (`common.IMAGES` 가 `template\` 의 RAW 를 파일명으로 자동 탐색):

1. Canon RAW(`.CR3`/`.CR2`)를 `template\` 에 둡니다. 파일명(확장자 제외)이 `<ID>` 가 됩니다.
2. Lightroom Classic / ACR 에서 각 RAW 를 Adobe Standard · 프리셋 없음 · 렌즈교정/샤프닝/색수차/색노이즈 = 0 으로 두고
   16-bit · Adobe RGB (1998) · 무압축 · 크롭 없음 TIFF 로 내보내 `template\<ID>_AdobeStandard.tif` 로 저장합니다.
3. `template\_work\scripts` 에서 새 RAW 의 기준 데이터를 만듭니다 (이미 있는 렌더 · 캐시는 건너뜀, 룩과 무관하게 재사용):

```bat
..\.venv\Scripts\python.exe render_bases.py
..\.venv\Scripts\python.exe prep_targets.py adobe
..\.venv\Scripts\python.exe register.py adobe
```

PF3 베이스 템플릿(434,511 B)은 `build_pf3.py` 가 설치된 `EdsCFParse.dll` 로 `template\_work\ref_pf3\runtime_Standard.pf3` 를 생성해 사용합니다.
Picture Style Editor 에서 Standard 를 직접 저장한 `PSE_Standard.pf3` 를 같은 폴더에 두면 그 파일이 우선합니다.
자세한 규칙은 [`template/README.md`](template/README.md) 1절을 참고하세요.

---

## 5. PF3 제작 파이프라인 요약 (Track B)

에이전트 공통 규범은 [`AGENTS.md`](AGENTS.md), 세부 규칙은 [`template/README.md`](template/README.md) 를 따릅니다. 기본 흐름:

1. **표준 입력**: Lightroom Classic 에서 각 기준 RAW(사이드카 `<ID>.xmp` 의 4개 0 설정 유지)에 새 프리셋을 적용해 `template\<ID>.tif`(16-bit, Adobe RGB, 무압축, 크롭 없음, 렌즈교정·샤프닝·색수차·색노이즈 = 0)와 `template\HaldCLUT_Identity.tif` 로 내보내기
   - **또는 XMP 직접 임포트**: `crs:RGBTable` 이 내장된 Adobe 크리에이티브 프로필(`.xmp`)은 `build_T.py --from-xmp=<PROFILE.xmp>` 로 Hald 내보내기 없이 바로 입력 가능
2. 스크립트 실행 (`template\_work\scripts` 에서, 파이썬은 `..\.venv\Scripts\python.exe`)

```
check_env → validate_tiffs → prep_targets → register → build_T [--from-xmp=...] → build_lut
          → build_pf3 --name=MyFilm_v1 → preview_grid → check_pf3 → validate_for_camera → pack
```

산출물 `template\_work\pf3\<STYLE>_LUT.pf3` 는 정확히 **434,511 bytes**, `b"PSP"` 헤더,
`0x40001070`/`0x40001071` 33³ 12-bit 테이블을 가져야 합니다. `pack.py` 는 `template\<STYLE>_PF3_Pack\` 을 만듭니다
(커밋 제외 대상).

### Track B 단독 배포 패키지 (ZIP) 빌드 · 감사

Track A EXE (`python app/build_exe.py`) 와 분리된 Track B 전용 ZIP 패키지를 빌드하고 상호 오염 여부를 자동 감사할 수 있습니다:

```powershell
template\_work\.venv\Scripts\python.exe template\_work\scripts\build_track_b_release.py
template\_work\.venv\Scripts\python.exe template\_work\scripts\build_track_b_release.py --audit-only
```

산출물은 `dist/canon-pf3-track-b.zip` 및 `dist/track_b_packaging_audit.json` 에 생성됩니다(커밋 제외 대상).
패키지에는 코드 · 문서 · `setup.ps1` · `release_assets_sha256.json` 과 기본 기준 세트(기준 사진 2장의 RAW · 사이드카, 렌더 6장,
정합 캐시 4개, `HaldCLUT_Identity.png` · `HaldCLUT_AdobeStandard.tif`)가 들어갑니다. 그 밖의 RAW · TIFF(Release 에셋 포함) ·
`*_AdobeStandard.CR3` 사본 · PF3 · DLL/ICC/ICM · 실행 캐시 · 개인 경로 · 상용 프리셋 팩 이름이 발견되면 감사가 실패합니다.

---

## 6. Track A 앱 (Better Picture Style)

```powershell
app\.venv\Scripts\python.exe -m app.main          # 개발 실행
app\.venv\Scripts\python.exe app\build_exe.py     # 단일 EXE 빌드 + 감사 → app\dist\BetterPictureStyle.exe
```

- `.pf3`/`.cube` 선택 · 간편 4종 조정(강도 · 밝기 · 대비 · 채도) · 호환성 확인 · EOS Utility 3 경유 등록.
- 빌드 감사는 Canon DLL · `.pf3`/`.pf2` · `.icc`/`.icm` · `.cr2`/`.cr3`/`.crw` · Track B 파일 · 상용 프리셋 팩 이름이 번들에 있으면 실패합니다.
- 사용 안내: [`app/USER_GUIDE.md`](app/USER_GUIDE.md)

---

## 7. Canon Style Studio GUI (레거시 / 참고)

```powershell
cd studio
.\.venv\Scripts\python.exe -X faulthandler launch_guard.py
```

- 또는 `studio\START_CANON_STYLE_STUDIO.bat` 실행 (시스템 Python 을 찾아 `bootstrap.py` 로 의존성 확인 후 실행).
- RAW 렌더링·PF3 내보내기에는 Canon Picture Style Editor 설치가 필요합니다.
- 런타임 데이터(설정·캐시·로그)는 `studio\app_data\` 에 생기며 커밋되지 않습니다.
- upstream 정보와 로컬 수정 내역은 [`studio/UPSTREAM_INFO.md`](studio/UPSTREAM_INFO.md) 참고.

---

## 8. 카메라 등록 도구 (`camera-register/`)

1. 먼저 PF3 를 사전 검증합니다 (카메라 불필요):
   ```bat
   cd /d template\_work\scripts
   ..\.venv\Scripts\python.exe check_pf3.py ..\pf3\MyFilm_v1_LUT.pf3
   ..\.venv\Scripts\python.exe validate_for_camera.py ..\pf3\MyFilm_v1_LUT.pf3
   ```
2. 카메라 USB 연결 → EOS Utility 3 실행 → 픽처 스타일 사용자 정의 등록 창을 엽니다.
3. `camera-register\2. PF3 파일 등록 실행 (…).bat` 에 `.pf3` 를 드래그 앤 드롭하고 안내를 따릅니다.
4. 새 기종은 처음 한 번 `3. (미검증 기종 최초 1회용) 읽기전용 안전 관찰 모드 (…).bat` 로 확인합니다.

자세한 절차·주의사항은 `camera-register\0. 사용법 및 주의사항.txt` 와 `template/README.md` 5절을 참고하세요.
등록 도구는 `studio\.venv` (frida/capstone/pefile) 를 사용하므로 `setup.ps1` 로 가상환경을 먼저 준비합니다(`-TrackBOnly` 없이 실행).
실행 로그는 `camera-register\_logs\` 에 쌓이며 커밋되지 않습니다. EOS Utility 3 는 시작 메뉴에서 직접 실행합니다.

---

## 참고 문서

**제품 방침 (확정)**: [`docs/product-direction.md`](docs/product-direction.md) — 이 저장소의 최상위 방침. 요약:

- **단일 미션**: Canon 공식 픽처 스타일로는 불가능한 톤을 33³ 12-bit LUT PF3(434,511 B)로 구현해 실제 Canon 카메라에 넣는 것에만 집중
- **Track A — 일반 사용자용 단일 EXE 앱**: `.pf3`/`.cube` 선택 · 간편 4종 조정(강도·밝기·대비·채도) · 호환성 자동 검사 및 로컬 캐시 · EOS Utility 3 경유 카메라 등록
  ([방침 3장](docs/product-direction.md#3-track-a-상세-원칙-pf3-간편-조정--등록-전용-단일-exe-앱))
- **Track B — AI 에이전트 사용자용 제작 환경**: `AGENTS.md` / `CLAUDE.md` / `SKILL.md` 체계로 33³ LUT PF3 제작 · 검증. EXE 릴리즈와 분리 배포
  ([방침 4장](docs/product-direction.md#4-track-b-상세-원칙-ai-에이전트용-pf3-제작-문서-및-환경))
- **명시적 비목표**: 사진 촬영 기능 일절 금지 · GUI 색감 편집 앱 미추가(`studio/` 는 레거시 / 참고 보관) · 범용 포맷 변환 / 타 브랜드 / DPP 호환용 근사 타협 제외
  ([방침 5장](docs/product-direction.md#5-명시적-비목표-hard-non-goals))

**참고 분석 문서**: [`docs/picture-bridge-analysis.md`](docs/picture-bridge-analysis.md) — 외부 오픈소스 Picture Bridge v1.1 과의 PF3 생성 방식 비교 및 우선순위별(P0~P3) 발전 제언.
6장 제언은 제품 방침 기준의 채택(Track A / Track B) / 의도적 비채택 상태로 정렬되어 있습니다
([6장 요약표](docs/picture-bridge-analysis.md#60-제품-방침-기준-정렬-요약)).

---

이 프로젝트는 Canon Inc. 및 Adobe Inc. 와 관련 없는 독립적인 비공식 오픈소스 프로젝트입니다.
Canon, EOS, Picture Style, Lightroom 등 모든 상표는 각 소유자의 자산입니다.
Canon 소프트웨어(EOS Utility, Picture Style Editor 등)는 사용자가 공식 경로로 별도 설치해 사용합니다.
