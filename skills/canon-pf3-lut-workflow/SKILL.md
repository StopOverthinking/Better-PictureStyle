---
name: canon-pf3-lut-workflow
description: >-
  Canon 픽처 스타일(PF3, 픽스), 필름톤, 필름 시뮬레이션, 33³ 3D LUT 프리셋을 제작하고
  사전 검증할 때 사용한다. 별도 요청이 없으면 434,511바이트 33³ 12-bit LUT PF3를
  기본 산출물로 제작·검증하고, Track A 앱 또는 검증된 카메라 등록 절차로 안내한다.
---

# Canon 33³ LUT PF3 제작 및 검증 워크플로우

이 스킬은 **진입 안내만** 담습니다. Track B 의 규칙 · 명령 · 완료 게이트의 단일 기준은 저장소 루트 [`../../AGENTS.md`](../../AGENTS.md)(에이전트 단일 진입 문서)이고, 제품 범위는 [`../../docs/product-direction.md`](../../docs/product-direction.md) 가 우선합니다.
이 스킬이 호출되면 `AGENTS.md` 를 **끝까지** 읽고 §0 자율 실행 프로토콜(사전 점검 → 자율 완주 → 품질 분기 → 완료 게이트 → 구조화된 보고 → v2 루프)을 그대로 따릅니다. 이 문서와 `AGENTS.md` 가 다르면 `AGENTS.md` 를 따릅니다. 모든 경로는 저장소 루트 기준 상대경로입니다.

## 어디에 무엇이 있나

| 필요한 것 | 위치 |
|---|---|
| 실행 순서 · 사전 점검 · 자동 품질 분기 · 로그 규칙 · 완료 게이트 · 최종 보고 형식 · v2 루프 | `AGENTS.md` §0 |
| 출력 규격(`434,511` B · `PSP` 헤더 · `0x40001070`/`0x40001071` `(12, 3, 33)`) · 베이스 템플릿 · 스타일 이름 | `AGENTS.md` §1 |
| 입력 경로(Lightroom TIFF + Hald / `crs:RGBTable` 크리에이티브 프로필 `.xmp`) · 기본 기준 세트 · RAW 추가 | `AGENTS.md` §2 |
| 단계별 명령 · 산출물 · 성공 판정 | `AGENTS.md` §3 |
| 환경변수(`CANON_PSE_DIR`, `CANON_REGISTER_CLI`, `ADOBE_LCP_DIR`, `PF3_STYLE_NAME`) · `setup.ps1` | `AGENTS.md` §4 |
| 절대 규칙 · 명시적 비목표 | `AGENTS.md` §5 · §6 |
| 폴더 구조 · Lightroom 내보내기 조건 · 스크립트별 옵션 상세 · PF3 규격 상세 · 카메라 등록 절차 | [`../../template/README.md`](../../template/README.md) |

## 핵심 요약 (상세와 기준은 위 문서)

* 별도 요청이 없으면 산출물은 항상 33³ 12-bit LUT PF3(`434,511` B)입니다. Native PF3 는 사용자가 비교용 · 백업용으로 명시 요청할 때만 보조로 만듭니다.
* "완료" 는 `check_pf3.py` · `validate_for_camera.py` · `pack.py` 세 게이트(`AGENTS.md` §0 P4)를 이번 작업에서 실제로 통과한 뒤에만 선언합니다.
* 카메라 등록은 Track A 앱 `BetterPictureStyle.exe` 를 기본으로 안내하고, 보조 경로(`camera-register/`, 미검증 기종은 읽기 전용 안전 관찰 모드 먼저)는 `template/README.md` 5절을 따릅니다. 등록 후 도구나 스크립트로 테스트 촬영을 하지 않습니다.
* 사진 촬영 기능, 풀 GUI 색감 편집기, `.cube`/XMP 내보내기(Export), 타 브랜드 출력, DPP 호환용 다항식 근사 · 하이브리드 PF3 는 추가하지 않습니다(`AGENTS.md` §6).
