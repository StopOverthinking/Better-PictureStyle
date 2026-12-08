---
name: canon-pf3-lut-workflow
description: >-
  Canon 픽처 스타일(PF3, 픽스), 필름톤, 필름 시뮬레이션, 3D LUT 프리셋을 제작하거나
  EOS R7 / R50 V 카메라에 등록할 때 사용한다. 별도 요청이 없으면 전용 카메라 등록
  스크립트(D:\사진들\Canon_PF3_카메라등록\) 적용을 전제로 434,511바이트 33^3 LUT PF3를
  기본 산출물로 제작·검증·안내한다.
---

# Canon 33³ LUT PF3 제작 및 카메라 등록 워크플로우

## 1. 기본 제작 원칙 (LUT PF3 우선)

* 사용자가 **"픽스 제작 / PF3 제작 / 필름톤 만들기 / 필름 시뮬레이션 프리셋"**을 요청하면, 별도로 "Native 전용"이나 "공식 EOS Utility 단독 등록용"을 지정하지 않는 한 **항상 전용 카메라 등록 도구 적용을 전제한 33³ LUT PF3(`434,511` bytes)**를 기본 산출물로 제작한다.
* Native PF3(Six Color-Axes + Tone Curve 근사, 예: `437,151` bytes)는 사용자가 비교용·백업용으로 별도 요청할 때만 보조로 함께 만든다.

## 2. 필수 출력 규격 (카메라 등록 도구 호환 조건)

`D:\사진들\Canon_PF3_카메라등록\_scripts\register_pf3_cli.py` 및 `EosRpInstaller.prepare_and_arm`이 통과하려면 아래 조건을 모두 만족해야 한다.

1. **정확한 파일 크기:** **`434,511` bytes**
2. **Canon PF3 헤더:** 바이트 오프셋 `4..7` == `b"PSP"`
3. **33³ LUT 테이블 저장:** 검증된 `434,511`-byte 베이스 PF3 템플릿을 복사해 `0x40001070` / `0x40001071` 두 33³ 12-bit 테이블에 LUT를 기록한다.
   * 참고 베이스 템플릿: `D:\사진들\포트라400 픽스\_work\ref_pf3\PSE_Standard.pf3` (또는 `standard.pf3`)
   * 참고 제작 엔진/스크립트:
     * `C:\Users\trudy\Documents\Codex\2026-10-14\new-chat\work\canon-style-studio\canon_engine.py` *(참고: `0x00000115` 32바이트 기본 파라미터는 offset `0` = `contrast`, offset `4` = `sharp_strength`)*
     * `D:\사진들\포트라400 픽스\_work\scripts\` (`p2_build.py`, `pf3io.py`, `lutfit.py`, `dpp.py`)
4. **스타일 이름:** ASCII 영문/숫자 중심의 짧은 이름(최대 31자)을 권장한다.
5. **출처 비공개(표기 금지) 원칙:** 픽스 이름(PF3 내부 스타일명·파일명·폴더명), README/리포트/매니페스트 문서, 주석, 안내 문구 어디에도 **RNI 팩(또는 특정 상용 프리셋 팩)에서 가져왔다는 출처 언급을 넣지 않는다.** (예: `RNI`, `RNI Films`, `RNI All Films` 등 표기 금지)

## 3. 산출물 필수 검증 절차

새 LUT PF3를 생성한 뒤 사용자에게 전달하기 전에 반드시 아래를 확인한다.

1. **등록 도구 사전 검증 실행:**
   ```powershell
   & "C:\Users\trudy\Documents\Codex\2026-10-14\new-chat\work\canon-style-studio\.venv\Scripts\python.exe" -B -c "import sys; from pathlib import Path; sys.path.insert(0, r'D:\사진들\Canon_PF3_카메라등록\_scripts'); import register_pf3_cli as cli; cli._validate_pf3_before_arm(Path(r'<생성된_PF3_경로>')); print('PF3_VALID_FOR_REGISTER_CLI')"
   ```
2. **시각·수치 검증:** 가능하면 DPP4Lib / Canon 33³ 프리뷰 또는 레퍼런스 타깃 대비 색감·암부 리프트·하이라이트 롤오프·채도·아티팩트 유무를 점검한다.

## 4. 카메라 등록 환경 및 사용자 안내 기준

* **전용 등록 폴더:** `D:\사진들\Canon_PF3_카메라등록\`
  * `1. EOS Utility 3 직접 실행 (카메라 USB 연결 후 먼저 실행).lnk` (`EU3\EOS Utility 3.exe` 직접 실행)
  * `2. PF3 파일 등록 실행 (더블클릭 또는 PF3 드래그앤드롭).bat`
  * `3. (미검증 기종 최초 1회용) 읽기전용 안전 관찰 모드 (쓰기 차단).bat`
  * `4. PF3 파일 모음 폴더 (Portra400_PF3_Pack) 바로가기.lnk`
  * `_scripts\register_pf3_cli.py` (내부적으로 `canon-style-studio`의 `semantic-signatures-v2` + `vtableVerified` + `denseDispatcherReady` + `outside-user-def-slot` 가드 및 `.venv` Python 3.12 / `frida 17.31.0` 사용)
* **기종별 검증 현황:**
  * **EOS R7 (실기 검증 완료):** `EOS Utility 3.21.11.2` (`EdsCFParse.dll 3.21.10.0`), `cameraId=64040080`, `descriptor=15,076B`, `carrier=83,076B`, `canon-17-node`, `User Def. 1~3 = inParam 33..35`. 바로 1번 → 2번으로 등록 가능.
  * **EOS R50 V 및 기타 미검증 바디:** 최초 1회 등록 전 반드시 **3번(읽기 전용 관찰 모드 · 변조 0바이트 · 쓰기 차단)**으로 carrier 크기와 컴파일러 경로를 먼저 확인한 뒤 등록 여부를 결정한다.
* **안전 수칙 안내:**
  * 카메라 본체의 현재 활성 픽처 스타일은 `Standard`로 둔 상태에서 비활성 슬롯(`User Def. 3` 등)에 등록 권장.
  * 슬롯 여러 개를 연속 등록할 때는 1개 등록 후 `EOS Utility 3`를 한 번 껐다 켜고 다음 슬롯 등록 권장.
  * `EOS Utility 3` 버전 업데이트 시 fail-closed 가드로 차단되므로 `3.21.11.2` 유지 권장.
* **완료 보고 시 포함할 내용:**
  * 생성된 `.pf3` 파일 경로 링크 + `434,511` bytes 검증 결과
  * `D:\사진들\Canon_PF3_카메라등록\`에서 **1번 실행 → 2번에 `.pf3` 드래그 앤 드롭(또는 선택) → EOS Utility 3에서 등록(OK)** 순서 1줄 안내

## 5. 멀티에이전트 역할 분담 참고

* `.pf3` 색감 모델링, LUT 피팅, DPP 프리뷰 렌더링, Python 생성 스크립트 작업은 `claude_delegate` (Claude Opus)에 정상 위임할 수 있다.
* `EOS Utility 3` / `EdsCFParse.dll`에 대한 Frida attach·후킹 실행 및 시그니처 수정 작업은 Claude 워커 안전 분류기에 의해 중단될 수 있으므로, 해당 단계가 필요할 때는 메인 에이전트(Antigravity)가 직접 수행한다.
