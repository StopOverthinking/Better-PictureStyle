# CLAUDE.md — Claude Code 진입점

이 저장소의 Track B(Canon 33³ LUT PF3 제작 · 검증) 규칙은 루트 [`AGENTS.md`](AGENTS.md) 를 **단일 기준(Single Source of Truth)** 으로 따릅니다.
제품 전체 방향(Track A / Track B 구분 및 명시적 비목표)은 [`docs/product-direction.md`](docs/product-direction.md) 를 참고하세요.

## Claude Code 작업 시 핵심 체크리스트

1. **작업 시작 전 확인**: `AGENTS.md` 의 입출력 계약 · 보존 파일 규칙 · 비목표(§5)를 먼저 확인합니다.
2. **실행 위치와 파이썬**:
   - 제작 파이프라인 작업 디렉터리: `template/_work/scripts`
   - 파이썬: `template/_work/.venv/Scripts/python.exe` (초기 복원은 루트에서 `.\setup.ps1 -TrackBOnly`)
3. **무거운 단계 실행**: `render_bases.py`, `build_T.py`, `build_lut.py` 는 백그라운드로 실행하고 로그를 `template/_work/logs/` 에 남깁니다.
4. **필수 완료 게이트**: 산출물 전달 전 반드시 `check_pf3.py` 와 `validate_for_camera.py` 를 통과해야 하며, 크기(`434,511` B) · `PSP` 헤더 · 단조성을 확인합니다.
5. **금지 사항 요약**:
   - 개인 PC 절대경로 하드코딩 금지 (환경변수 `CANON_PSE_DIR`, `CANON_REGISTER_CLI`, `ADOBE_LCP_DIR` 사용)
   - 상용 프리셋 팩 출처 표기 금지
   - `camera-register/` · `studio/camera_install/` 및 `template/` 기준 원본 파일 수정 금지
   - 사진 촬영 기능 · 범용 포맷 내보내기(XMP/CUBE/타 브랜드) · 하이브리드 PF3 추가 금지
6. **세부 파이프라인 문서**: `template/` 내부 작업 시 [`template/README.md`](template/README.md) 와 [`template/CLAUDE.md`](template/CLAUDE.md) 를 함께 참조합니다.
