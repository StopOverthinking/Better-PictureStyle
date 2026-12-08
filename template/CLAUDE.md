# CLAUDE.md — Canon 33³ LUT PF3 픽스 템플릿

작업 전 반드시 `README.md` 를 읽는다 (명명 규칙, 파이프라인 순서, PF3 규격, 등록 절차).

핵심 규칙
- 템플릿 경로: `D:\사진들\Canon_PF3_제작_템플릿`. `<ID>` = `01_flowers`, `02_sky_tree`(세로), `03_backlight`(세로), `04_portrait`.
- 보존(수정·삭제·이름변경 금지): `<ID>.CR3`, `<ID>_AdobeStandard.CR3/.tif/.xmp`, `HaldCLUT_Identity.png`, `HaldCLUT_AdobeStandard.tif`.
- 기본 사이드카 `<ID>.xmp`(01_flowers.xmp~04_portrait.xmp): 라룸 기본값인 렌즈교정·선명하게 하기·색수차·색노이즈를 모두 0 으로 맞춘 보정용 XMP (`LensProfileEnable=0`, `Sharpness=0`, `AutoLateralCA=0`, `ColorNoiseReduction=0`, `common.CORR_ZERO`). 스크립트는 절대 쓰지 않고 삭제·이름변경 금지. 프리셋 적용으로 Lightroom 이 갱신하는 것은 허용하되 4개 0 설정은 유지.
- 새 입력: 루트에 `<ID>.tif`(새 프리셋 사진 4장, 기본 `<ID>.xmp` 의 4개 0 설정을 유지한 `<ID>.CR3` 에 프리셋 적용 후 그대로 내보내기. 프리셋이 렌즈교정/샤프닝/색수차/색노이즈를 켜면 다시 0 으로 되돌린 뒤 내보내기. `CameraProfile` 은 프리셋 지정 프로필, 없으면 `Adobe Standard`)와 `HaldCLUT_Identity.tif`(새 프리셋 Hald).
- Adobe 기준본 상태: `<ID>_AdobeStandard` 4장 모두 렌즈교정·샤프닝·색수차·색노이즈 = 0, `CameraProfile=Adobe Standard` (2026-12-08 재내보내기, TIFF 내장 XMP·사이드카 동일) → `common.LENS_ON_ADOBE = set()`, `cache\aligned\<ID>_adobe*.npy` 재생성 완료. 기본 상태에서는 `build_T.py`(`data.valid_T`)·`build_lut.py`(`valid_M`) 모두 렌즈 불일치 마스킹 없이 전체 프레임을 쓴다(타깃을 렌즈교정 ON 으로 내보낸 장만 `r < LENS_ON_RMAX` 마스킹). 기준본을 다시 바꾸면 `LENS_ON_ADOBE` 수정 + `prep_targets.py adobe --force` → `register.py adobe --force`.
- 파이썬: `_work\.venv\Scripts\python.exe`, 작업 디렉터리 `_work\scripts`. 경로 정의는 `common.py`.
- 순서: check_env → validate_tiffs → prep_targets → register → build_T → build_lut → build_pf3 → preview_grid → check_pf3 → validate_for_camera → pack.
- 산출 PF3 는 정확히 434,511 B, `b"PSP"` 헤더, 0x40001070/0x40001071 = (12,3,33), 베이스 `_work\ref_pf3\PSE_Standard.pf3`.
- `D:\사진들\Canon_PF3_카메라등록\` 은 읽기/실행만. 스크립트 산출물은 `_work` 안에만 (예외: pack.py → `<STYLE>_PF3_Pack\`).
- `render_bases.py`, `build_T.py`, `build_lut.py` 는 무겁다: 백그라운드 실행 + `_work\logs` 에 로그.
- 픽스 이름(PF3 스타일명·파일명·팩 폴더명) 및 모든 생성 문서·리포트·설명에 RNI 팩 출처 언급(`RNI` 등)을 절대 넣지 않는다.
