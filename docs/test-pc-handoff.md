# 테스트 환경 Windows PC 인수인계 체크리스트 (Track A · Track B 실환경 검증)

- 작성일: 2026-12-09
- 기준 커밋: Track A 완료(`afdf2a8`) + Track B 구현 완료(`783f3ce`)
- 대상 환경: **Canon 소프트웨어(Picture Style Editor / EOS Utility 3 / DPP4)와 테스트용 `.xmp` 크리에이티브 프로필 · `.pf3` 파일이 준비된 Windows PC**

개발 PC에는 Canon 소프트웨어가 설치되어 있지 않아, 순수 Python 로직 · 모킹 · 패키징 분리 감사까지만 검증을 마쳤습니다.
이 문서는 테스트 PC에서 **실제 Canon DLL(`EdsCFParse.dll`), 실제 Adobe `.xmp` 크리에이티브 프로필, 실제 `.pf3` 파일, 그리고 (선택) 실기 카메라**로 남은 검증을 순서대로 마무리하기 위한 실행 가이드입니다.

> **공통 원칙 준수** ([`docs/product-direction.md`](product-direction.md) §5, [`AGENTS.md`](../AGENTS.md))
> - 사진 촬영 기능(원격 셔터 · 자동 테스트 샷 등)은 실행하거나 추가하지 않습니다. 실기 색 확인은 사람이 카메라를 직접 조작합니다.
> - `camera-register/` · `studio/camera_install/` 및 `template/` 보존 원본 파일은 수정하지 않습니다.
> - 산출물 이름 · 리포트 · 문서 어디에도 상용 프리셋 팩 출처 표기를 넣지 않습니다.

---

## 0단계. 최신 코드 동기화 및 환경 준비

저장소 루트(`canon-pf3-studio`)에서 실행합니다.

```powershell
git pull origin main
```

1. **Track B 가상환경 · 기준 파일 복원** (이미 복원된 파일/해시가 맞으면 자동 스킵):
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly
   ```
   *(기존 `camera-register/` 를 직접 쓰려면 `-TrackBOnly` 없이 `.\setup.ps1` 실행)*
2. **Track A 가상환경 확인** (없을 때만 생성):
   ```powershell
   # 이미 app\.venv 가 있으면 생략
   py -3.12 -m venv app\.venv
   app\.venv\Scripts\pip.exe install -r app\requirements.txt
   ```
3. **Track B 환경 자가 점검**:
   ```powershell
   cd template\_work\scripts
   ..\.venv\Scripts\python.exe check_env.py
   ```
   - [ ] `EdsCFParse.dll` → **`[OK]`** (자동 탐색 성공; 비표준 경로면 `set CANON_PSE_DIR=<PSE설치경로>`)
   - [ ] `DPP4Lib` → **`[OK]`**
   - [ ] `base PF3 PSE_Standard.pf3` → **`[OK]`** (`434,511 B, PSP, tables [(12, 3, 33), (12, 3, 33)]`)
   - [ ] `camera-register validator` → **`[OK]`**
   - [ ] 마지막 줄 **`ENV OK`** (exit 0)

---

## 1단계. Track A (단일 EXE 앱) Canon DLL · 실기 검증

개발 PC에서는 Canon 소프트웨어 부재로 `test_pf3_codec.py` 의 6개 DLL 테스트가 `skipped` 되었습니다. 테스트 PC에서 **0 skipped, 전체 PASS** 를 확인합니다.

### 1-1. 전체 단위 테스트 (DLL 실호출 포함)

```powershell
# 저장소 루트에서 실행
app\.venv\Scripts\python.exe -m unittest discover -s app\tests -v
```

- [ ] `Bridge32Eu3Test` 3개 테스트 **PASS** (32-bit EOS Utility 3 `EdsCFParse.dll`)
- [ ] `DirectPse64Test` 3개 테스트 **PASS** (64-bit Picture Style Editor `EdsCFParse.dll`)
- [ ] 전체 94개 테스트 **0 failed, 0 errors, 0 skipped**

### 1-2. 단일 EXE 빌드 · 감사 및 테스트 `.pf3` / `.cube` 실사용 점검

```powershell
app\.venv\Scripts\python.exe app\build_exe.py
```

- [ ] `app\dist\CanonBetterPictureStyle.exe` 생성 및 `app\build\packaging_audit.json` **`"ok": true`** (Canon 자산 · Track B 파일 0건)
- [ ] `CanonBetterPictureStyle.exe` 실행 후 UI 수동 확인:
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

- [ ] 15개 테스트 전부 **PASS**

### 2-2. 기존 테스트 `.pf3` 파일로 `check_pf3.py` · `validate_for_camera.py` 실검증

```powershell
cd template\_work\scripts
..\.venv\Scripts\python.exe check_pf3.py "<테스트용_PF3_경로>"
..\.venv\Scripts\python.exe validate_for_camera.py "<테스트용_PF3_경로>"
```

- [ ] `check_pf3.py`: JSON 출력 `"ok": true`, `size == 434511`, `0x40001070_mono_violations` / `0x40001071_mono_violations` 확인, exit 0
- [ ] `validate_for_camera.py`: `[검증 통과]` 출력, exit 0

### 2-3. 실제 Adobe `.xmp` 크리에이티브 프로필 → 33³ LUT PF3 풀 파이프라인 검증 (핵심!)

> 개발 PC에서는 합성 XMP로만 테스트했습니다. 여기서는 **실제 Lightroom / Adobe Camera Raw 크리에이티브 프로필(`.xmp`, `crs:RGBTable` 포함)** 로 Base85 · zlib · 색공간 변환 · `build_lut` · `build_pf3` · Canon DLL 판독까지 끝까지 통과하는지 확인합니다.

```powershell
cd template\_work\scripts

# 1) XMP 단독 디코드 점검 (색공간·격자 크기·리샘플 오차·경고 확인)
..\.venv\Scripts\python.exe xmp_profile.py "<테스트용_크리에이티브_프로필.xmp>"

# 2) T 테이블 생성 (Hald 내보내기 없이 직접 임포트)
..\.venv\Scripts\python.exe build_T.py --from-xmp="<테스트용_크리에이티브_프로필.xmp>"

# 3) 최종 33^3 LUT 생성 (M: Canon Standard -> Adobe Standard 합성)
#    시간이 걸리므로 로그 저장 권장
..\.venv\Scripts\python.exe build_lut.py --base Standard > ..\logs\build_lut_xmptest.log 2>&1

# 4) 434,511 B PF3 생성
..\.venv\Scripts\python.exe build_pf3.py --name=XmpTest_v1

# 5) 필수 2종 게이트 검증
..\.venv\Scripts\python.exe check_pf3.py ..\pf3\XmpTest_v1_LUT.pf3
..\.venv\Scripts\python.exe validate_for_camera.py ..\pf3\XmpTest_v1_LUT.pf3

# 6) 배포용 팩 생성 및 무결성 확인
..\.venv\Scripts\python.exe pack.py --name=XmpTest_v1
```

체크리스트:
- [ ] `xmp_profile.py`: 실제 Adobe `.xmp` 디코드 성공 (`divisions`, `primaries`, `gamma`, `resample_mae_8bit` 정상 출력)
- [ ] `build_T.py --from-xmp=...`: `template\_work\cache\G_T33.npy` (shape `(33,33,33,3)`) 및 `reports\T_build.json` (`"mode": "xmp_rgbtable"`) 생성
- [ ] `build_lut.py`: `template\_work\cache\lut_table33.npy` 및 `reports\lut_build.json` 생성, exit 0
- [ ] `build_pf3.py`: `template\_work\pf3\XmpTest_v1_LUT.pf3` 정확히 **`434,511` B**, `reports\pf3_build.json` 의 `readback_mismatch_props == []`
- [ ] `check_pf3.py`: `"ok": true`, exit 0
- [ ] `validate_for_camera.py`: `[검증 통과]`, exit 0
- [ ] `pack.py`: `template\XmpTest_v1_PF3_Pack\01_XmpTest_v1_LUT.pf3` 생성, `reports\pack_manifest.json` 의 `identical_to_source == true`, `registration_tool_ok == true`
- [ ] *(선택)* 생성된 `XmpTest_v1_LUT.pf3` 를 Track A 앱(`CanonBetterPictureStyle.exe`)에서 열어 정상 인식 · 미리보기 확인

### 2-4. 슬라이더 전용 `.xmp` 프리셋 거부 동작 확인 (파일이 있을 때)

```powershell
..\.venv\Scripts\python.exe build_T.py --from-xmp="<슬라이더_전용_프리셋.xmp>"
```

- [ ] 근사 변환하지 않고 "`crs:RGBTable` 이 없습니다 ... 표준 Lightroom Hald/TIFF 파이프라인을 사용하세요" 오류 메시지와 함께 non-zero exit 확인

---

## 3단계. Track B 단독 ZIP 패키지 클린 환경 검증 (B4 최종 확인)

```powershell
# 저장소 루트에서 실행
template\_work\.venv\Scripts\python.exe template\_work\scripts\build_track_b_release.py
```

- [ ] `dist\canon-pf3-track-b.zip` 생성 및 `dist\track_b_packaging_audit.json` **`"ok": true`**
  - `violations == []`, `required_entries_missing == []`, `personal_path_hits == []`
  - `track_a_separation.ok == true`, `track_a_separation.track_b_violations == []`
- [ ] `dist\canon-pf3-track-b.zip` 을 임시 폴더(예: `C:\Temp\track-b-clean-check`)에 압축 해제한 뒤 단독 실행 확인:
  ```powershell
  cd C:\Temp\track-b-clean-check
  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -TrackBOnly -SkipAssets
  cd template\_work\scripts
  ..\.venv\Scripts\python.exe check_pf3.py ..\ref_pf3\PSE_Standard.pf3
  ..\.venv\Scripts\python.exe validate_for_camera.py ..\ref_pf3\PSE_Standard.pf3
  ```
  - [ ] `camera-register/` 폴더가 없는 단독 패키지에서도 `validate_for_camera.py` 가 `[builtin-spec]` 으로 `[검증 통과]` 출력
  - [ ] `check_pf3.py` 가 사용자 PC 의 `EdsCFParse.dll` 을 자동 탐색해 `"ok": true` 출력

---

## 4단계. 마무리 정리 및 결과 기록

- [ ] 임시 테스트 산출물 삭제: `template\XmpTest_v1_PF3_Pack\`, `C:\Temp\track-b-clean-check` (실행 캐시/로그는 `.gitignore` 대상이지만 필요 시 정리)
- [ ] 버그나 호환성 이슈 발견 시 수정 후 `app\tests` + `template\_work\tests` 재실행
- [ ] 아래 결과 표를 채워 커밋 · 푸시

### 실환경 검증 기록 (테스트 PC에서 기입)

| 항목 | 결과 | 비고 (버전 · 오차 수치 등) |
|---|---|---|
| 테스트 일시 / OS | | Windows / Python 3.12 |
| Canon PSE / EOS Utility 3 버전 | | |
| Track A 단위 테스트 (`app/tests`) | | (목표: 94/94 PASS, 0 skipped) |
| Track A EXE 빌드 · 실사용 확인 | | |
| Track B 단위 테스트 (`template/_work/tests`) | | (목표: 15/15 PASS) |
| 실제 XMP 프로필 → `434,511 B` PF3 풀 파이프라인 | | |
| Track B 단독 ZIP 클린 폴더 실행 | | |
| *(선택)* 카메라 실기 등록 확인 | | 기종 / 펌웨어 / 슬롯 |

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
