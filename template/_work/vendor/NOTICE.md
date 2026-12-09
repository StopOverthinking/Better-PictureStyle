# NOTICE — `template/_work/vendor/`

이 디렉터리의 6개 파일은 **LvClFER/Lut-to-Canon-Picture-Style (Canon Style Studio)** 의 코드를 기반으로 합니다.

- 원본 저장소: <https://github.com/LvClFER/Lut-to-Canon-Picture-Style>
- 저작자: `LvClFER`
- 원본 라이선스: 원본 저장소에 별도의 오픈소스 `LICENSE` 파일이 명시되어 있지 않습니다. (The upstream repository had no explicit LICENSE file.)

| 파일 | 출처 |
|---|---|
| `canon_engine.py` | 이 저장소 `studio/canon_engine.py` 와 바이트 동일 사본 (원본 베이스 커밋 대비 로컬 수정 포함, `studio/UPSTREAM_INFO.md` 참고) |
| `canon_runtime.py` | 이 저장소 `studio/canon_runtime.py` 와 바이트 동일 사본 |
| `canon_dpp_worker.py` | 이 저장소 `studio/canon_dpp_worker.py` 와 바이트 동일 사본 |
| `dpp_client.py` | 이 저장소 `studio/dpp_client.py` 와 바이트 동일 사본 |
| `creative_controls.py` | 이 저장소 `studio/creative_controls.py` 와 바이트 동일 사본 |
| `render_geometry.py` | 이 저장소 `studio/render_geometry.py` 와 바이트 동일 사본 |

Track B 스크립트(`template/_work/scripts/common.py`)가 이 디렉터리를 import 경로에 추가해 PF3 직렬화 · DPP4Lib 렌더 등에 사용합니다.
이 파일들의 모든 권리는 원작자에게 있으며, 원작자께서 라이선스 조건 지정 · 변경 또는 제거를 요청하시면 즉시 조치합니다.

전체 출처 · 수정 내역 · 서드파티 라이선스는 저장소 루트의 [`THIRD_PARTY_NOTICES.md`](../../../THIRD_PARTY_NOTICES.md) 를 참고하세요.
