# 테스트 환경 Windows PC 인수인계 체크리스트 (Track A · Track B 실환경 검증)

- 작성일: 2026-12-09
- 기준 커밋: Track A 완료(`afdf2a8`) + Track B 구현 완료(`783f3ce`)
- 문서 상태: 위 커밋 기준 검증 기록입니다. 현재 Track B 절차는 [`AGENTS.md`](../AGENTS.md), 최신 실기 확인 체크리스트는 [`hardening-changes-and-device-checklist.md`](hardening-changes-and-device-checklist.md) 3절을 따릅니다.
- 대상 환경: **Canon 소프트웨어(Picture Style Editor / EOS Utility 3 / DPP4)와 테스트용 `.xmp` 크리에이티브 프로필 · `.pf3` 파일이 준비된 Windows PC**

개발 PC에는 Canon 소프트웨어가 설치되어 있지 않아, 순수 Python 로직 · 모킹 · 패키징 분리 감사까지만 검증을 마쳤습니다.
이 문서는 테스트 PC에서 **실제 Canon DLL(`EdsCFParse.dll`), 실제 Adobe `.xmp` 크리에이티브 프로필, 실제 `.pf3` 파일, 그리고 (선택) 실기 카메라**로 남은 검증을 순서대로 마무리하기 위한 실행 가이드입니다.

> **공통 원칙 준수** ([`docs/product-direction.md`](product-direction.md) §5, [`AGENTS.md`](../AGENTS.md))
> - 사진 촬영 기능(원격 셔터 · 자동 테스트 샷 등)은 실행하거나 추가하지 않습니다. 실기 색 확인은 사람이 카메라를 직접 조작합니다.
> - `camera-register/` · `studio/camera_install/` 및 `template/` 의 사용자 입력 파일(RAW · 사이드카 · 기준 TIFF/Hald)은 수정하지 않습니다.
> - 사용자가 지정한 스타일 이름(ASCII, 최대 31자)을 스타일명 · 파일명 · 팩 폴더명 · 리포트 · 매니페스트에 일관되게 씁니다.

---

## 0단계. 최신 코드 동기화 및 환경 준비

저장소 루트(`canon-pf3-studio`)에서 실행합니다.

```powershell
git pull origin main
```

1. **Track B 기준 사진 Release 에셋 복원 · 가상환경 준비 · 로컬 환경 점검** (기존 가상환경은 재사용, 해시가 맞는 파일은 건너뜀):
   ```powershell
   gh auth login                     # 최초 1회 (기준 사진 <ID>_AdobeStandard.tif 다운로드용)
   powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly
   ```
   *(기존 `camera-register/` 를 직접 쓰려면 `-TrackBOnly` 없이 `.\setup.ps1` 실행)*
2. **Track A 가상환경 확인** (없을 때만 생성):
   ```powershell
   # 이미 app\.venv 가 있으면 생략
   py -3.12 -m venv app\.venv
   app\.venv\Scripts\pip.exe install -r app\requirements.txt
   ```
   *(`app\requirements.txt` 에 EXE 빌드용 `pyinstaller` 가 포함되어 있어야 1-2단계 빌드가 동작합니다.)*
3. **Track B 환경 자가 점검**:
   ```powershell
   cd template\_work\scripts
   ..\.venv\Scripts\python.exe check_env.py
   ```
   - [x] `EdsCFParse.dll` → **`[OK]`** (자동 탐색 성공; 비표준 경로면 `set CANON_PSE_DIR=<PSE설치경로>`)
   - [x] `DPP4Lib` → **`[OK]`**
   - [x] `base PF3` → **`[OK]`** (`434,511 B, PSP, tables [(12, 3, 33), (12, 3, 33)]`; `ref_pf3\PSE_Standard.pf3` 가 없으면 설치된 `EdsCFParse.dll` 로 런타임 베이스 생성을 임시 폴더에서 확인)
   - [x] `camera-register validator` → **`[OK]`**
   - [x] 마지막 줄 **`ENV OK`** (exit 0). 룩마다 새로 넣는 입력(`<ID>.tif` · `HaldCLUT_Identity.tif`)은 `[TODO]` 로 표시됩니다.
4. **Track B 기준 데이터 확인** (2-3단계 풀 파이프라인에 필요):
   - 기본 기준 사진 2장(`01_flowers`, `02_sky_tree`)의 RAW · 사이드카 · 렌더 · 정합 캐시와 `HaldCLUT_AdobeStandard.tif` 는 저장소에 포함되어 있고, `<ID>_AdobeStandard.tif` · `<ID>_AdobeStandard.CR3` 는 1번의 `setup.ps1` 이 복원합니다.
   - *(선택)* 직접 촬영한 RAW 를 추가 · 교체했다면 `render_bases.py` → `prep_targets.py adobe` → `register.py adobe` 실행 (자세한 내용: [`template/README.md`](../template/README.md) 1절)
   - [x] `check_env.py` 에 `Canon RAW 2장 (기본 기준 사진 2 · 추가 0)` 및 `기준 데이터 (...) 2장 준비 완료` 표시

---

## 1단계. Track A (단일 EXE 앱) Canon DLL · 실기 검증

개발 PC에서는 Canon 소프트웨어 부재로 `test_pf3_codec.py` 의 6개 DLL 테스트가 `skipped` 되었습니다. 테스트 PC에서 **0 skipped, 전체 PASS** 를 확인합니다.
(`ExeSmokeTest` 는 EXE 빌드 전에는 skip 되므로 1-2단계 빌드 후 다시 실행하면 0 skipped 가 됩니다.)

### 1-1. 전체 단위 테스트 (DLL 실호출 포함)

```powershell
# 저장소 루트에서 실행
app\.venv\Scripts\python.exe -m unittest discover -s app\tests -v
```

- [x] `Bridge32Eu3Test` 3개 테스트 **PASS** (32-bit EOS Utility 3 `EdsCFParse.dll`)
- [x] `DirectPse64Test` 3개 테스트 **PASS** (64-bit Picture Style Editor `EdsCFParse.dll`)
- [x] 전체 테스트 **0 failed, 0 errors, 0 skipped** *(실환경 검증 중 단조성 회귀 테스트 2개 추가)*

### 1-2. 단일 EXE 빌드 · 감사 및 테스트 `.pf3` / `.cube` 실사용 점검

```powershell
app\.venv\Scripts\python.exe app\build_exe.py
```

- [x] `app\dist\BetterPictureStyle.exe` 생성 및 `app\build\packaging_audit.json` **`"ok": true`** (Canon 자산 · Track B 파일 0건)
- [ ] `BetterPictureStyle.exe` 실행 후 UI 수동 확인:
  - *(스크립트 실검증 완료: 테스트용 PF3 2종을 Track A 코덱(64-bit PSE 직접 · 32-bit EU3 브리지 양쪽)으로 로드 → 슬라이더 조정 → `434,511` B 저장 → `check_pf3.py` / `validate_for_camera.py` 재검증 통과, 단조성 위반 0. 아래 GUI 항목은 사람이 화면으로 확인)*
  - [ ] 테스트용 `.pf3` 불러오기 → 정상 판정 · 스타일 이름 표시 · 내장 샘플 미리보기 동작
  - [ ] 강도 · 밝기 · 대비 · 채도 슬라이더 조정 후 **[수정본 PF3 파일로 저장]** → 저장된 파일 크기 정확히 **`434,511` B** 확인
  - [ ] *(선택)* 테스트용 `.cube` 불러오기 → 경고 배너 표시 확인 → 수정본 `.pf3` 저장 (`434,511` B)
  - [ ] UI 어디에도 16진수 ID(`0x...`), DLL 이름, 메모리 오프셋, 내부 경로가 노출되지 않는지 확인
- [ ] *(카메라 USB 연결 가능 시)*:
  - [ ] 호환성 자동 검사(읽기 전용) → 로컬 캐시 생성 → 재연결 시 캐시 패스 문구 확인
  - [ ] 검증 기종(예: EOS R7)에서 EOS Utility 3 경유 사용자 정의 슬롯 등록 성공 확인 *(카메라 현재 픽처 스타일은 `[표준]` 권장, 미검증 기종은 읽기 전용 관찰 먼저)*

---

## 2단계. Track B (AI 제작 키트) 실환경 · 실제 XMP / PF3 검증

### 2-1. Track B 단위 테스트

```powershell
# 저장소 루트에서 실행
template\_work\.venv\Scripts\python.exe -m unittest discover -s template\_work\tests -v
```

- [x] 전체 테스트 **PASS** *(실환경 XMP 호환성 회귀 테스트 3개 포함)*

### 2-2. 기존 테스트 `.pf3` 파일로 `check_pf3.py` · `validate_for_camera.py` 실검증

```powershell
cd template\_work\scripts
..\.venv\Scripts\python.exe check_pf3.py "<테스트용_PF3_경로>"
..\.venv\Scripts\python.exe validate_for_camera.py "<테스트용_PF3_경로>"
```

- [x] `check_pf3.py`: JSON 출력 `"ok": true`, `size == 434511`, `0x40001070_mono_violations` / `0x40001071_mono_violations` 확인, exit 0
- [x] `validate_for_camera.py`: `[검증 통과]` 출력, exit 0

### 2-3. 실제 Adobe `.xmp` 크리에이티브 프로필 → 33³ LUT PF3 풀 파이프라인 검증 (핵심!)

> 개발 PC에서는 합성 XMP로만 테스트했습니다. 여기서는 **실제 Lightroom / Adobe Camera Raw 크리에이티브 프로필(`.xmp`, `crs:RGBTable` 포함)** 로 Base85 · zlib · 색공간 변환 · `build_lut` · `build_pf3` · Canon DLL 판독까지 끝까지 통과하는지 확인합니다.
> `build_lut.py` 는 0단계 4번의 기준 데이터(기준 사진 DPP4Lib 렌더 + 정합된 Adobe Standard 기준본)로 M 을 학습합니다.

```powershell
cd template\_work\scripts

# 1) XMP 단독 디코드 점검 (색공간·격자 크기·리샘플 오차·경고 확인)
..\.venv\Scripts\python.exe xmp_profile.py "<테스트용_크리에이티브_프로필.xmp>"

# 2) T 테이블 생성 (Hald 내보내기 없이 직접 임포트)
..\.venv\Scripts\python.exe build_T.py --from-xmp="<테스트용_크리에이티브_프로필.xmp>"

# 3) 최종 33^3 LUT 생성 (M: Canon Standard -> Adobe Standard 합성)
#    시간이 걸리므로 로그 저장 권장
..\.venv\Scripts\python.exe build_lut.py --base=Standard > ..\logs\build_lut_xmptest.log 2>&1

# 4) 434,511 B PF3 생성
..\.venv\Scripts\python.exe build_pf3.py --name=XmpTest_v1

# 5) 필수 2종 게이트 검증
..\.venv\Scripts\python.exe check_pf3.py ..\pf3\XmpTest_v1_LUT.pf3
..\.venv\Scripts\python.exe validate_for_camera.py ..\pf3\XmpTest_v1_LUT.pf3

# 6) 배포용 팩 생성 및 무결성 확인
..\.venv\Scripts\python.exe pack.py --name=XmpTest_v1
```

체크리스트:
- [x] `xmp_profile.py`: 실제 Adobe `.xmp` 디코드 성공 (`divisions`, `primaries`, `gamma`, `resample_mae_8bit` 정상 출력)
- [x] `build_T.py --from-xmp=...`: `template\_work\cache\G_T33.npy` (shape `(33,33,33,3)`) 및 `reports\T_build.json` (`"mode": "xmp_rgbtable"`) 생성
- [x] `build_lut.py`: `template\_work\cache\lut_table33.npy` 및 `reports\lut_build.json` 생성, exit 0
- [x] `build_pf3.py`: `template\_work\pf3\XmpTest_v1_LUT.pf3` 정확히 **`434,511` B**, `reports\pf3_build.json` 의 `readback_mismatch_props == []`
- [x] `check_pf3.py`: `"ok": true`, exit 0
- [x] `validate_for_camera.py`: `[검증 통과]`, exit 0
- [x] `pack.py`: `template\XmpTest_v1_PF3_Pack\01_XmpTest_v1_LUT.pf3` 생성, `reports\pack_manifest.json` 의 `identical_to_source == true`, `registration_tool_ok == true`
- [x] *(선택)* 생성된 `XmpTest_v1_LUT.pf3` 를 Track A 앱(`BetterPictureStyle.exe`)에서 열어 정상 인식 · 미리보기 확인

### 2-4. 슬라이더 전용 `.xmp` 프리셋 거부 동작 확인 (파일이 있을 때)

```powershell
..\.venv\Scripts\python.exe build_T.py --from-xmp="<슬라이더_전용_프리셋.xmp>"
```

- [x] 근사 변환하지 않고 "`XMP 임포트 거부: ... crs:RGBTable` 이 없습니다 ... 표준 Lightroom Hald/TIFF 파이프라인을 사용하세요" 오류 메시지와 함께 non-zero exit 확인
  *(로컬 마스크를 쓴 실제 Lightroom 사이드카는 `crs:CompressedSettings` 가 참조하는 `crs:Table_<MD5>` 를 가지므로, 이를 RGBTable 로 오인하지 않고 위 안내로 거부되는지 함께 확인)*

---

## 3단계. Track B 단독 ZIP 패키지 클린 환경 검증 (B4 최종 확인)

```powershell
# 저장소 루트에서 실행
template\_work\.venv\Scripts\python.exe template\_work\scripts\build_track_b_release.py
```

- [x] `dist\canon-pf3-track-b.zip` 생성 및 `dist\track_b_packaging_audit.json` **`"ok": true`**
  - `violations == []`, `required_entries_missing == []`, `personal_path_hits == []`, `brand_name_hits == []`
  - `track_a_separation.ok == true`, `track_a_separation.track_b_violations == []`
- [x] `dist\canon-pf3-track-b.zip` 을 임시 폴더(예: `C:\Temp\track-b-clean-check`)에 압축 해제한 뒤 단독 실행 확인:
  ```powershell
  cd C:\Temp\track-b-clean-check
  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly -SkipAssets
  cd template\_work\scripts
  ..\.venv\Scripts\python.exe check_pf3.py
  ..\.venv\Scripts\python.exe validate_for_camera.py ..\ref_pf3\runtime_Standard.pf3
  ```
  - [x] `camera-register/` 폴더가 없는 단독 패키지에서도 `validate_for_camera.py` 가 `[builtin-spec]` 으로 `[검증 통과]` 출력
  - [x] `check_pf3.py`(인자 없음)가 사용자 PC 의 `EdsCFParse.dll` 을 자동 탐색해 `ref_pf3\runtime_Standard.pf3` 베이스를 생성하고 `"ok": true` 출력

---

## 4단계. 마무리 정리 및 결과 기록

- [x] 임시 테스트 산출물 삭제: `template\XmpTest_v1_PF3_Pack\`, `C:\Temp\track-b-clean-check` (실행 캐시/로그는 `.gitignore` 대상이지만 필요 시 정리)
- [x] 버그나 호환성 이슈 발견 시 수정 후 `app\tests` + `template\_work\tests` 재실행
- [x] 아래 결과 표 기입 완료
- [ ] 커밋 · 푸시 *(리뷰 및 사용자 확인 후 진행)*

### 실환경 검증 기록 (테스트 PC에서 기입)

| 항목 | 결과 | 비고 (버전 · 오차 수치 등) |
|---|---|---|
| 테스트 일시 / OS | 2026-12-09 / PASS | Windows 11 Pro 10.0.26300 · Python 3.12.10 (uv 가상환경) |
| Canon PSE / EOS Utility 3 버전 | 확인 | Picture Style Editor 1.32.20.0 (`EdsCFParse.dll` 64-bit 3.10.30.2) · EOS Utility 3 3.21.11.2 (`EdsCFParse.dll` 32-bit 3.21.10.0) · DPP4 4.21.30 |
| Track A 단위 테스트 (`app/tests`) | **98/98 PASS, 0 skipped** | DLL 실호출 6개(`Bridge32Eu3Test` 3 · `DirectPse64Test` 3) PASS, EXE 빌드 후 `ExeSmokeTest` PASS. 채도 단조성 회귀 테스트 포함 |
| Track A EXE 빌드 · 실사용 확인 | 빌드 · 감사 PASS / 코덱 실사용 PASS / GUI 육안 미확인 | PyInstaller 6.22.3, `packaging_audit.json` `"ok": true` (3,658 entries, violations 0). 테스트용 PF3 2종 × 코덱 2종(64-bit 직접 · 32-bit 브리지): 무조정 저장 바이트 동일, 조정 저장 `434,511` B, 테이블 재판독 일치, 나머지 속성 보존, `check_pf3.py` · `validate_for_camera.py` 통과, 단조성 위반 0 |
| Track B 단위 테스트 (`template/_work/tests`) | **38/38 PASS** | 실제 XMP 호환성 회귀 · 사용자 RAW 자동 탐색 · 런타임 베이스 PF3 · 기본 기준 세트(파일 · Release 매니페스트 해시 · 사이드카 · `.gitignore`) 테스트 포함 |
| 기본 기준 사진 2장 + 런타임 베이스 → PF3 (XMP 경로) | **PASS** | `check_env.py` `Canon RAW 2장 (기본 기준 사진 2 · 추가 0)` · 기준 데이터 2장 준비 완료 · `ENV OK`. Adobe 기본 제공 크리에이티브 프로필 1종으로 `build_T --from-xmp` → `build_lut`(LOO 평균 dE 4.593, λ=0.5, 단조성 위반 0) → `build_pf3`(`runtime_Standard.pf3` 베이스, `434,511` B, `readback_mismatch_props == []`) → `check_pf3` `"ok": true` · `validate_for_camera` `[검증 통과]` |
| 실제 XMP 프로필 → `434,511 B` PF3 풀 파이프라인 | **PASS** | Adobe 기본 제공 크리에이티브 프로필 1종(`crs:RGBTable` 32³ · AdobeRGB/gamma2.2, MD5 일치): 리샘플 MAE 0.078 / 최대 9.96 (8-bit), sRGB 클립 0.66 %, 항등 대비 평균 31.5 (8-bit). `build_lut` LOO 평균 dE 3.149 (λ=8), 단조성 위반 0. PF3 `434,511` B, `readback_mismatch_props == []`, `check_pf3` · `validate_for_camera` 통과, `pack.py` `identical_to_source` · `registration_tool_ok` true, Track A 코덱(양쪽) 로드 정상. 이 PC 의 Adobe 프로필 RGBTable 564개 중 479개 디코드 성공, 85개는 본문 없이 해시만 참조하는 카메라 매칭 프로필로 안내 메시지와 함께 거부(정상) |
| 슬라이더 전용 `.xmp` 거부 | **PASS** (수정 후) | 실제 Lightroom 사이드카(로컬 마스크 포함): 수정 전에는 마스크 테이블을 RGBTable 로 오해석해 `지원하지 않는 RGBTable 헤더: kind=3` 트레이스백 → 수정 후 `crs:RGBTable 이 없습니다 … 표준 Lightroom Hald/TIFF 파이프라인` 안내, exit 1, T 미생성 |
| Track B 단독 ZIP 클린 폴더 실행 | **PASS** | `canon-pf3-track-b.zip` 72 entries(기본 기준 세트 포함), 감사 `"ok": true`(violations · missing · personal path · brand 0, Track A 분리 OK). 클린 폴더에서 Release 에셋 없이 `check_env.py` `ENV OK`, XMP 경로 `build_T` → `build_lut` → `build_pf3` 후 `[builtin-spec]` 으로 `[검증 통과]`, `check_pf3.py` `"ok": true`, 단독 패키지 내 테스트 37 PASS + 1 skip(git 저장소 전용 `.gitignore` 검사) |
| *(선택)* 카메라 실기 등록 확인 | 미실시 | 사용자 수동 확인 대상 (기종 / 펌웨어 / 슬롯 기입) |

### 실환경 검증 중 수정한 사항

1. **Track A 채도 슬라이더가 Canon 테이블 단조성을 깨뜨림** (`app/core/lut_math.py`): 채도는 Rec.709 luma 로 채널을 섞기 때문에 교차 채널 성분이 있는 룩(필름 계열)에서 출력 채널이 자기 입력 축을 따라 감소했습니다(테스트용 PF3 에서 채도 -15 시 위반 11,058 · 25,852건). 채도 단계 뒤에 Track B 와 같은 own-channel 단조 투영(`monotone_own`)을 적용해 위반 0 으로 만들었고, 미리보기와 저장이 같은 함수를 쓰므로 결과가 일치합니다. 강도 · 밝기 · 대비는 원래 단조성을 보존하므로 변경 없습니다.
2. **EXE 빌드 의존성 누락** (`app/requirements.txt`): 문서 절차대로 가상환경을 만들면 `PyInstaller` 가 없어 `build_exe.py` 가 실패하던 문제를 `pyinstaller>=6.0` 추가로 해결했습니다.
3. **실제 Lightroom 사이드카의 마스크 테이블을 RGBTable 로 오인** (`template/_work/scripts/xmp_profile.py`, `build_T.py`): `crs:RGBTable` 참조가 없을 때 첫 `crs:Table_*` 를 무조건 LUT 로 해석하던 동작을, 다른 속성(`CompressedSettings` 등)이 참조하는 테이블은 제외하고 실제 RGBTable 헤더로 디코드되는 것만 채택하도록 바꿨습니다. 거부 시 CLI 는 트레이스백 대신 `XMP 임포트 거부: …` 메시지와 exit 1 을 냅니다. 해시만 있고 본문이 없는 프로필의 거부 메시지에도 대안 경로 안내를 추가했습니다.
4. **단독 ZIP 에서 Track B 테스트 1건 오류** (`template/_work/tests/test_track_b.py`): 개인 경로 누출 검사가 ZIP 에 포함되지 않는 저장소 전용 문서를 필수로 읽던 문제를 "있을 때만 검사"로 바꾸고, 이 문서(`docs/test-pc-handoff.md`)도 검사 대상에 넣었습니다.

### 남은 수동 확인 항목

- `BetterPictureStyle.exe` GUI 육안 확인(1-2 의 UI 항목, `.cube` 경고 배너, 기술 정보 비노출)
- *(카메라 USB 연결 가능 시)* 호환성 자동 검사 · 캐시 문구 · 사용자 정의 슬롯 등록 및 실기 색 확인

---

## 부록. 테스트 PC의 AI 에이전트에게 바로 붙여넣을 지시문

테스트 PC에서 Claude Code / Codex / Antigravity 를 연 뒤 아래 문장을 그대로 붙여넣으면 됩니다:

```text
먼저 git pull origin main 을 실행하고, docs/test-pc-handoff.md 와 AGENTS.md 를 읽어라.
이 PC에는 Canon 소프트웨어와 테스트용 .xmp / .pf3 파일이 준비되어 있다.
docs/test-pc-handoff.md 의 0단계부터 4단계까지 순서대로 실행하며 실환경 검증을 진행해 줘.
(테스트용 .xmp / .pf3 파일 경로가 필요하면 시작 전에 나에게 물어봐.)
실패하거나 수정이 필요한 부분이 나오면 원인 분석 후 고치고 테스트를 다시 통과시켜 줘.
마지막에 검증 결과를 docs/test-pc-handoff.md 의 '실환경 검증 기록' 표에 정리하고 커밋 전 요약 보고해 줘.
```
