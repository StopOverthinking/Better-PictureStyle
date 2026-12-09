# canon-pf3-studio

Canon 픽처 스타일(PF3, 33³ LUT) 제작 템플릿 · Canon Style Studio GUI · 카메라 등록 도구 · 작업 스킬 문서를
한 곳에 모은 로컬 작업 저장소입니다.

- Lightroom/ACR 프리셋의 룩을 Canon 33³ 12-bit LUT PF3(정확히 434,511 bytes)로 옮기는 파이프라인
- 대용량 Adobe Standard 기준 TIFF 4장은 저장소가 아닌 **GitHub Release 에셋**으로 관리
- 새 PC 에서는 `setup.ps1` 한 번으로 기준 파일·가상환경을 복원

---

## 1. 폴더 구조

```
canon-pf3-studio/
├─ README.md                      이 문서
├─ AGENTS.md                      Track B AI 에이전트 공통 규범 (단일 출처)
├─ CLAUDE.md                      Track B Claude Code 진입점 (AGENTS.md 참조)
├─ setup.ps1                      새 PC 초기 복원 스크립트 (Windows PowerShell 5.1 호환, -TrackBOnly 지원)
├─ release_assets_sha256.json     Release 에셋·CR3 사본의 크기/SHA-256 기준표
├─ .gitignore / .gitattributes    (모든 파일 바이트 그대로 저장: 줄바꿈 자동 변환 없음)
│
├─ app/                           Track A — 일반 사용자용 단일 EXE 앱 (호환성 검사 · 간편 4종 조정 · 카메라 등록)
│  ├─ main.py / build_exe.py      앱 진입점 · PyInstaller 단일 EXE 빌드 및 분리 감사
│  ├─ core/  ui/  assets/  tests/
│  └─ USER_GUIDE.md
│
├─ template/                      Track B — PF3 제작 템플릿 (상세: AGENTS.md, template/README.md, template/CLAUDE.md)
│  ├─ 01_flowers.CR3 … 04_portrait.CR3        원본 RAW 4장
│  ├─ <ID>.xmp, <ID>_AdobeStandard.xmp         사이드카 XMP 8개
│  ├─ HaldCLUT_Identity.png                    Identity Hald (Level 8)
│  ├─ HaldCLUT_AdobeStandard.tif               Identity Hald 의 Adobe Standard 내보내기
│  ├─ <ID>_AdobeStandard.CR3                   [setup.ps1 이 생성] <ID>.CR3 와 바이트 동일 사본
│  ├─ <ID>_AdobeStandard.tif                   [setup.ps1 이 다운로드] Release 에셋 (각 약 185 MiB)
│  └─ _work/
│     ├─ requirements.txt                      template/_work/.venv 패키지 고정 목록
│     ├─ scripts/                              파이프라인 스크립트 + XMP 임포터 + Track B ZIP 빌더
│     ├─ tests/                                Track B 자동 단위·계약·분리 감사 테스트
│     ├─ vendor/    (6)                        Canon 엔진 래퍼 모듈
│     ├─ ref_pf3/                              PSE_Standard.pf3 · standard.pf3 (434,511 B 베이스)
│     ├─ renders/   (12)                       DPP4Lib 베이스 렌더 PNG
│     ├─ cache/aligned/ (8)                    Adobe Standard 기준본 정합 캐시 .npy
│     └─ logs/ pack_src/ pf3/ ref_pf2/ reports/ studio_root/   (빈 작업 폴더, 실행 시 채워짐)
│
├─ studio/                        Canon Style Studio (레거시 / 참고 보관)
│  ├─ UPSTREAM_INFO.md            upstream URL · 베이스 커밋 · 로컬 수정 파일 목록
│  ├─ requirements.txt            GUI 의존성 (upstream)
│  ├─ requirements-lock.txt       로컬 .venv 스냅샷 (등록 도구용 frida/capstone/pefile)
│  ├─ requirements-build.txt      standalone 빌드용
│  ├─ START_CANON_STYLE_STUDIO.bat
│  └─ camera_install/ … 등
│
├─ camera-register/               PF3 카메라 등록 도구 (원본 그대로 보관)
│  ├─ 0. 사용법 및 주의사항.txt
│  ├─ 2. PF3 파일 등록 실행 (더블클릭 또는 PF3 드래그앤드롭).bat
│  ├─ 3. (미검증 기종 최초 1회용) 읽기전용 안전 관찰 모드 (쓰기 차단).bat
│  ├─ _scripts/register_pf3_cli.py
│  └─ _logs/                      실행 로그 (커밋 제외)
│
├─ docs/
│  ├─ product-direction.md                  확정 제품 방침 (단일 미션 · Track A/B · Non-goals · 로드맵)
│  ├─ picture-bridge-analysis.md            Picture Bridge v1.1 비교 분석 · 발전 제언 (6장: 방침 기준 채택/비채택 표기)
│  └─ test-pc-handoff.md                    테스트 PC(Canon SW · 실파일 보유) 실환경 검증 인수인계 체크리스트
│
└─ skills/canon-pf3-lut-workflow/SKILL.md   Track B 에이전트 워크플로우 스킬 문서
```

저장소에 **포함하지 않는** 것: 가상환경(`.venv/`), `__pycache__/`, 대용량 기준 TIFF, 중복 CR3 사본,
실행 산출물(`_work/pf3`, `reports`, `logs`, 그 외 `cache/*`), `*_PF3_Pack/`, 등록 로그, Windows 바로가기(`.lnk`),
Studio 런타임 데이터(`studio/app_data/`), 개인 로컬 설정(`.claude/`).

---

## 2. 사전 요구사항

| 항목 | 용도 | 비고 |
|---|---|---|
| Windows 10/11 64-bit | 전체 | Canon DLL 사용 |
| Python 3.12 | 템플릿 파이프라인 · Studio · 등록 도구 | `uv` 가 있으면 자동 설치 가능 |
| [uv](https://docs.astral.sh/uv/) | 가상환경 생성 · 패키지 설치 (권장) | 없으면 `python -m venv` + `pip` 사용 |
| [GitHub CLI `gh`](https://cli.github.com/) | Release 에셋 다운로드 | `gh auth login` 필요 (비공개 저장소) |
| Canon Picture Style Editor | `EdsCFParse.dll`, DPP4Lib (PF3 판독·렌더) | 기본 경로 `C:\Program Files\Canon\Picture Style Editor` |
| Canon Digital Photo Professional 4 | RAW 확인용 | |
| Canon EOS Utility **3.21.11.2** | 카메라 등록 | 등록 도구가 검증된 버전 |
| Adobe Lightroom Classic | 프리셋 적용 타깃 TIFF / Hald 내보내기 | |

---

## 3. 새 PC 초기 복원 (`setup.ps1`)

```powershell
git clone https://github.com/StopOverthinking/canon-pf3-studio.git
cd canon-pf3-studio
gh auth login                                   # 최초 1회
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` 이 하는 일:

1. `template\<ID>.CR3` → `template\<ID>_AdobeStandard.CR3` 복사 후 SHA-256 검증
2. Release `v1.0-assets` 에서 `*_AdobeStandard.tif` 4장을 `template\` 로 다운로드 후 SHA-256 검증
   (이미 있고 해시가 일치하면 건너뜀)
3. `template\_work\.venv`, `studio\.venv` 생성 및 requirements 설치 (`uv` 우선)
4. 스크립트·배치 파일에 남은 로컬 기본 경로와 Canon 소프트웨어 설치 위치를 점검해 확인할 지점을 요약

| 옵션 | 설명 |
|---|---|
| `-Repo owner/name` | Release 저장소 지정 (기본: `release_assets_sha256.json` 의 `repo`) |
| `-Tag <tag>` | Release 태그 지정 (기본: `v1.0-assets`) |
| `-SkipAssets` | TIFF 다운로드 생략 |
| `-SkipVenv` | 가상환경 생성/설치 생략 |
| `-TrackBOnly` | Track B(`template/_work/.venv`)만 준비하고 `studio/.venv` 및 `camera-register/` 점검 생략 |
| `-Force` | 해시가 맞아도 다시 복사/다운로드, 가상환경 재생성 |

실패 항목이 있으면 마지막에 목록을 출력하고 종료 코드 1 로 끝납니다. 여러 번 실행해도 안전합니다.

### 로컬 경로 확인 (중요)

- **Track B (`template/_work/scripts/`)** 는 개인 절대경로를 모두 제거하고 **저장소 상대경로 · 환경변수(`CANON_PSE_DIR`, `CANON_REGISTER_CLI`, `ADOBE_LCP_DIR`) · 자동 탐색**으로 동작합니다.
- `camera-register/` 와 `studio/camera_install/` 은 원본을 **수정 없이** 보관한 것이라, 원래 PC 의 절대 경로가 남아 있습니다.
  `setup.ps1` 4단계가 아래 항목을 점검하고 새 위치(권장값)를 안내하므로, `camera-register/` 를 직접 쓸 때만 필요한 항목을 수정하세요.
  - `camera-register\2. …bat`, `3. …bat` 의 `VENV_PY` → `<저장소>\studio\.venv\Scripts\python.exe`
  - `camera-register\_scripts\register_pf3_cli.py` 의 `STUDIO_DIR` → `<저장소>\studio`, `DEFAULT_PF3_DIR`

---

## 4. 대용량 기준 TIFF 관리 (Release 에셋)

- `template/<ID>_AdobeStandard.tif` 4장(각 약 185 MiB)은 GitHub 의 단일 파일 100 MB 제한 때문에
  저장소가 아닌 Release **`v1.0-assets`** 의 에셋으로 올립니다.
- 각 파일의 크기와 SHA-256 은 `release_assets_sha256.json` 의 `assets` 에 기록되어 있고,
  `setup.ps1` 이 다운로드 후 반드시 대조합니다.
- `<ID>_AdobeStandard.CR3` 는 `<ID>.CR3` 와 바이트가 100% 같으므로 저장소에 두지 않고
  `cr3_copies` 매핑대로 `setup.ps1` 이 복사합니다.
- 기준본을 다시 내보낸 경우: 새 파일로 Release 에셋을 교체하고, `release_assets_sha256.json` 의
  `size_bytes`/`sha256` 를 갱신해 함께 커밋합니다. (`template/_work/cache/aligned/*.npy` 도 재생성 필요 —
  `template/README.md` 참고)

수동 다운로드:

```powershell
gh release download v1.0-assets --repo StopOverthinking/canon-pf3-studio --pattern "*_AdobeStandard.tif" --dir template
```

---

## 5. PF3 제작 파이프라인 요약 (Track B)

에이전트 공통 규범은 [`AGENTS.md`](AGENTS.md), 세부 규칙은 [`template/README.md`](template/README.md) 를 따릅니다. 기본 흐름:

1. **표준 입력**: Lightroom Classic 에서 `template\<ID>.CR3`(기본 사이드카 `<ID>.xmp` 적용 상태)에 새 프리셋을 적용해 `template\<ID>.tif` 4장(16-bit, Adobe RGB, 무압축, 크롭 없음, 렌즈교정·샤프닝·색수차·색노이즈 = 0)과 `template\HaldCLUT_Identity.tif` 로 내보내기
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
python template/_work/scripts/build_track_b_release.py
```

산출물은 `dist/canon-pf3-track-b.zip` 및 `dist/track_b_packaging_audit.json` 에 생성됩니다(커밋 제외 대상).

---

## 6. Canon Style Studio GUI

```powershell
cd studio
.\.venv\Scripts\python.exe -X faulthandler launch_guard.py
```

- 또는 `studio\START_CANON_STYLE_STUDIO.bat` 실행 (시스템 Python 을 찾아 `bootstrap.py` 로 의존성 확인 후 실행).
- RAW 렌더링·PF3 내보내기에는 Canon Picture Style Editor 설치가 필요합니다.
- 런타임 데이터(설정·캐시·로그)는 `studio\app_data\` 에 생기며 커밋되지 않습니다.
- upstream 정보와 로컬 수정 내역은 [`studio/UPSTREAM_INFO.md`](studio/UPSTREAM_INFO.md) 참고.

---

## 7. 카메라 등록 도구 (`camera-register/`)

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
등록 도구는 `studio\.venv` (frida/capstone/pefile) 를 사용하므로 `setup.ps1` 로 가상환경을 먼저 준비하고,
배치 파일의 `VENV_PY` 경로를 확인하세요. 실행 로그는 `camera-register\_logs\` 에 쌓이며 커밋되지 않습니다.
EOS Utility 3 바로가기(`.lnk`)는 저장소에 없으므로 시작 메뉴에서 직접 실행합니다.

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
