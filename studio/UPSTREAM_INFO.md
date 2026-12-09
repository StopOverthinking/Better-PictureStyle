# Upstream 정보

이 `studio/` 폴더는 아래 upstream 저장소의 로컬 워킹트리를 **로컬 수정본 그대로** 가져온 스냅샷이다.
(`.git/`, `.venv/`, `__pycache__/`, `app_data/` 런타임 캐시는 제외)

| 항목 | 값 |
|---|---|
| Upstream URL | `https://github.com/LvClFER/Lut-to-Canon-Picture-Style.git` |
| 브랜치 | `main` |
| 베이스 커밋 | `1fe5b77fb3e8bf915dfb815c86036c3ffe8e4785` |
| 커밋 제목 | `Document alpha.27 build` (태그 `v1.0.0-alpha.27`, 2026-09-15) |
| 스냅샷 일자 | 2026-12-09 |

## 로컬 수정 파일 (`git status --short`)

```
 M REGRESSION_TESTS.py
 M camera_install/direct_edsdk.py
 M camera_install/direct_edsdk_extension.js
 M camera_install/dynamic_camera_agent.js
 M camera_install/eos_hook.py
 M camera_install/rp_payload.py
 M canon_engine.py
```

`git diff --numstat` 기준: 7개 파일, +387 / -68 줄. 추적되지 않은 신규 파일은 없다.

> 줄바꿈: 로컬 워킹트리(`core.autocrlf=true` 체크아웃) 바이트를 그대로 보존했으므로 텍스트 파일이 CRLF 로 저장되어 있다.
> upstream 과 diff 할 때는 줄바꿈 차이를 무시하는 옵션(`git diff --ignore-cr-at-eol` 등)을 사용한다.

## 이 저장소에서 추가한 파일

- `UPSTREAM_INFO.md` (이 파일)
- `requirements-lock.txt` — 원본 `.venv` 설치 패키지 스냅샷 (카메라 등록 도구용 `frida`/`capstone`/`pefile`)
- `NOTICE.md` — 원본 출처 고지 (전체 고지는 루트 `THIRD_PARTY_NOTICES.md`)

## 이 저장소에서 수정한 upstream 파일

- `UI_SMOKE_TEST.py` — 필름스트립 점검용 세로 RAW 경로를 환경변수 `CANON_STYLE_STUDIO_SMOKE_RAW` 로 지정 (미지정 · 파일 없음이면 해당 단계 건너뜀)

## upstream 과 다시 비교하는 방법

```powershell
git clone https://github.com/LvClFER/Lut-to-Canon-Picture-Style.git upstream
git -C upstream checkout 1fe5b77fb3e8bf915dfb815c86036c3ffe8e4785
# upstream 워킹트리와 이 studio/ 폴더를 diff 도구로 비교
```
