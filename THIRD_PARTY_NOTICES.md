# Third-Party Notices (서드파티 고지)

이 문서는 Better Picture Style 저장소와 배포물(Track A 앱 `BetterPictureStyle.exe`, Track B ZIP)에 포함되거나
기반으로 사용한 외부 프로젝트 · 오픈소스 구성 요소의 출처와 라이선스를 정리합니다.
아래 내용은 이 저장소의 git 히스토리와 파일 기록(`studio/UPSTREAM_INFO.md`)으로 확인 가능한 사실만 적었습니다.

---

## 1. LvClFER/Lut-to-Canon-Picture-Style (Canon Style Studio)

| 항목 | 내용 |
|---|---|
| 프로젝트 | Canon Style Studio (`Lut-to-Canon-Picture-Style`) |
| 저장소 | <https://github.com/LvClFER/Lut-to-Canon-Picture-Style> |
| 저작자 | `LvClFER` |
| 가져온 기준 | 브랜치 `main`, 베이스 커밋 `1fe5b77fb3e8bf915dfb815c86036c3ffe8e4785` (`Document alpha.27 build`, 태그 `v1.0.0-alpha.27`, 2026-09-15) |
| 스냅샷 일자 | 2026-12-09 (이 저장소 최초 커밋 `d0985f6` 에 포함) |
| 라이선스 | **원본 저장소에 별도의 오픈소스 `LICENSE` 파일이 명시되어 있지 않습니다.** (The upstream repository had no explicit LICENSE file.) |

### 1.1 포함 경로와 주요 파일

| 경로 | 내용 |
|---|---|
| `studio/` | 원본 저장소 워킹트리 스냅샷(`.git/`, `.venv/`, `__pycache__/`, `app_data/` 런타임 캐시 제외). 주요 파일: `canon_style_studio.py`, `canon_engine.py`, `canon_runtime.py`, `canon_dpp_worker.py`, `dpp_client.py`, `creative_controls.py`, `render_geometry.py`, `project_state.py`, `launch_guard.py`, `bootstrap.py`, `build_standalone.py`, `package_public_alpha.py`, `test_report.py`, 회귀 · 스모크 테스트(`REGRESSION_TESTS.py`, `SELF_TEST.py`, `UI_SMOKE_TEST.py`, `PF3_UI_EXPORT_TEST.py`, `PUBLIC_ALPHA_REGRESSION.py`), 문서(`README.md`, `ARCHITECTURE_STATUS.md`, `TESTING_GUIDE.md`, `PUBLIC_ALPHA_RELEASE_NOTES.md`), `example_luts/` |
| `studio/camera_install/` | 카메라 등록 모듈: `__init__.py`, `direct_edsdk.py`, `direct_edsdk_extension.js`, `dynamic_camera_agent.js`, `eos_hook.py`, `rp_assets.py`, `rp_loader_agent.js`, `rp_payload.py`, `ui.py` |
| `template/_work/vendor/` | `studio/` 의 6개 파일 사본: `canon_engine.py`, `canon_runtime.py`, `canon_dpp_worker.py`, `dpp_client.py`, `creative_controls.py`, `render_geometry.py` |

### 1.2 수정 여부 (기록으로 확인되는 사실)

- **가져온 시점의 로컬 수정**: `studio/` 는 원본 저장소 로컬 워킹트리를 수정본 그대로 가져왔습니다. 베이스 커밋 대비 수정 상태였던 파일은
  `REGRESSION_TESTS.py`, `camera_install/direct_edsdk.py`, `camera_install/direct_edsdk_extension.js`,
  `camera_install/dynamic_camera_agent.js`, `camera_install/eos_hook.py`, `camera_install/rp_payload.py`,
  `canon_engine.py` 7개입니다(`git diff --numstat` 기준 +387 / -68 줄, `studio/UPSTREAM_INFO.md` 기록).
- **이 저장소에서 수정한 원본 파일**: `studio/UI_SMOKE_TEST.py` (커밋 `df1b268`, 점검용 RAW 경로를 환경변수로 지정),
  `studio/camera_install/eos_hook.py` (커밋 `95788d6`, 읽기 전용 관찰 모드 fail-closed · 세션 정리),
  `studio/canon_dpp_worker.py` (커밋 `a43e421`, RAW 경로를 ANSI 코드페이지로 인코딩 · 8.3 경로 폴백).
- **이 저장소에서 추가한 파일**: `studio/UPSTREAM_INFO.md`, `studio/requirements-lock.txt`, `studio/NOTICE.md`, `template/_work/vendor/NOTICE.md`.
- **`template/_work/vendor/`**: 6개 파일은 같은 이름의 `studio/` 파일과 바이트 단위로 동일한 사본입니다(위 로컬 수정이 포함된 `canon_engine.py`, 이 저장소에서 수정한 `canon_dpp_worker.py` 포함).
- 원본과 비교하는 방법은 [`studio/UPSTREAM_INFO.md`](studio/UPSTREAM_INFO.md) 를 참고하세요.

### 1.3 이 프로젝트에서의 사용 방식

| 영역 | 사용 방식 |
|---|---|
| Track A 앱 (`app/`) | 이 프로젝트의 독자 개발 코드입니다. 카메라 등록 단계에서 `studio/camera_install/` 의 `__init__.py`, `eos_hook.py`, `rp_payload.py`, `rp_assets.py`, `dynamic_camera_agent.js` 를 런타임에 사용하며, 단일 EXE 에 이 5개 파일을 함께 번들합니다(`app/build_exe.py`). `app/core/pf3_codec.py` 는 원본 `canon_engine.py` 의 Canon 라이브러리 호출 규약과 상수에 맞춰 작성되었습니다(파일 주석에 명시). |
| Track B 파이프라인 (`template/_work/scripts/`) | 이 프로젝트의 독자 개발 코드입니다. `common.py` 가 `template/_work/vendor/` 를 import 경로에 추가해 원본 엔진 모듈(PF3 직렬화 · DPP4Lib 렌더 등)을 호출합니다. Track B ZIP 에는 `template/_work/vendor/` 가 포함됩니다. |
| `studio/` 자체 | 레거시 / 참고 보관 대상이며, Track A EXE 와 Track B ZIP 에는 `studio/` 폴더가 포함되지 않습니다(위 번들 파일 제외). |

### 1.4 라이선스 상태와 저작자 요청 시 조치

원본 저장소에는 별도의 오픈소스 `LICENSE` 파일이 명시되어 있지 않습니다. 이 프로젝트는 원작자 `LvClFER` 님의 작업에 감사드리며,
출처를 이 문서와 각 디렉터리의 `NOTICE.md` 에 명확히 밝힙니다. 이 표기는 원본 코드에 대한 라이선스 부여나 재라이선스를 의미하지 않으며,
해당 코드의 모든 권리는 원작자에게 있습니다.

원작자께서 라이선스 조건을 지정 · 변경하시거나, 표기 방식 수정 또는 해당 코드의 제거를 요청하시면 **즉시 그에 따라 조치**하겠습니다.
요청은 이 저장소의 이슈로 남겨 주시면 됩니다.

> The upstream repository had no explicit LICENSE file. All rights to the upstream code remain with its author, `LvClFER`.
> This attribution does not grant or change any license. If the author specifies or changes license terms, or asks for the
> attribution to be changed or the code to be removed, we will comply promptly.

---

## 2. 오픈소스 의존성

각 패키지의 라이선스는 해당 패키지 배포물(설치된 `*.dist-info` 메타데이터 · 라이선스 파일)과 공식 저장소 기준이며,
전문은 각 패키지 배포물에서 확인할 수 있습니다. 아래 라이선스 요약은 이 저장소의 가상환경에 설치된 버전의 메타데이터로 확인했습니다.

### 2.1 Track A 앱 — [`app/requirements.txt`](app/requirements.txt)

| 패키지 | 요구 버전 | 확인 버전 | 용도 | 라이선스 | 출처 |
|---|---|---|---|---|---|
| PySide6 (Qt for Python, shiboken6 포함) | `>=6.6` | 6.12.1 | 앱 화면 | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | <https://pypi.org/project/PySide6/> |
| Pillow | `>=10.0` | 13.0.0 | 미리보기 이미지 입출력 | MIT-CMU (HPND) | <https://github.com/python-pillow/Pillow> |
| NumPy | `>=1.26` | 2.5.5 | 33³ 테이블 연산 | BSD-3-Clause (번들 구성 요소: 0BSD, MIT, Zlib, CC0-1.0) | <https://github.com/numpy/numpy> |
| Frida | `>=16.0` | 17.31.1 | 카메라 등록 단계 | wxWindows Library Licence 3.1 | <https://github.com/frida/frida-python> |
| pefile | `>=2023.2.7` | 2024.8.26 | 카메라 등록 단계 | MIT | <https://github.com/erocarrera/pefile> |
| Capstone | `>=5.0` | 5.0.9 | 카메라 등록 단계 | BSD License | <https://github.com/capstone-engine/capstone> |
| PyInstaller (빌드 전용) | `>=6.0` | 6.22.3 | 단일 EXE 빌드 · 감사 | GPL-2.0-or-later + 부트로더 예외(빌드된 프로그램의 배포 조건을 제한하지 않음) | <https://github.com/pyinstaller/pyinstaller> |

- 단일 EXE 에는 PyInstaller 가 Python 런타임(PSF License 2.0, <https://www.python.org/>)을 함께 포함합니다.

### 2.2 Track B 파이프라인 — [`template/_work/requirements.txt`](template/_work/requirements.txt)

| 패키지 | 고정 버전 | 라이선스 | 출처 |
|---|---|---|---|
| Capstone | 5.0.9 | BSD License | <https://github.com/capstone-engine/capstone> |
| imagecodecs | 2026.11.11 | BSD-3-Clause | <https://github.com/cgohlke/imagecodecs> |
| NumPy | 2.5.5 | BSD-3-Clause (번들 구성 요소: 0BSD, MIT, Zlib, CC0-1.0) | <https://github.com/numpy/numpy> |
| pefile | 2024.8.26 | MIT | <https://github.com/erocarrera/pefile> |
| Pillow | 13.0.0 | MIT-CMU (HPND) | <https://github.com/python-pillow/Pillow> |
| SciPy | 1.18.1 | BSD-3-Clause | <https://github.com/scipy/scipy> |
| tifffile | 2026.11.26 | BSD-3-Clause | <https://github.com/cgohlke/tifffile> |

- Track B ZIP 에는 위 패키지가 포함되지 않습니다. `setup.ps1` 이 사용자 PC 의 가상환경에 설치합니다.
- `studio/requirements*.txt` 는 레거시 `studio/` 전용이며 배포물에 포함되지 않습니다.

---

## 3. Canon · Adobe 소프트웨어와 상표

- Canon 소프트웨어(EOS Utility, Picture Style Editor, Digital Photo Professional)와 그 라이브러리 · 색 프로필 · PF3 베이스는
  이 저장소와 배포물에 포함하지 않습니다. 사용자가 공식 경로로 설치한 프로그램을 사용자 PC 에서 그대로 사용합니다.
- 이 프로젝트는 Canon Inc. 및 Adobe Inc. 와 관련 없는 독립적인 비공식 프로젝트입니다. Canon, EOS, Picture Style, Lightroom 등
  모든 상표는 각 소유자의 자산입니다.
