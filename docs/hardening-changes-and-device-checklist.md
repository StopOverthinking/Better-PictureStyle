# 안정화 수정 내역과 실기 확인 체크리스트 (2026-12-10)

[`code-hardening-review.md`](code-hardening-review.md) 의 우선순위 상위 항목을 수정한 결과입니다. 커밋 `35fb445` 위의 작업 트리 변경으로 작성했으며, 이후 커밋 `95788d6`(`studio/camera_install/` · `camera-register/`) · `65f15a3`(`app/`) · `a43e421`(Track B) 로 반영되었습니다.

- 자동 테스트: `app/tests` 382개 통과(기존 293 + 신규 89), `template/_work/tests` 73개 통과(기존 45 + 신규 28).
- 기존 산출물 회귀: `template/_work/pf3/` 의 PF3 4개가 강화된 `check_pf3.py` 를 그대로 통과합니다.
- **실제 카메라 · EOS Utility 3 을 연결한 확인은 하지 않았습니다.** 등록 경로의 변경은 모두 가짜 Frida 객체로만 검증했습니다. 3절의 체크리스트가 그 공백을 메우기 위한 것입니다.

## 1. 수정한 항목

| ID | 내용 | 파일 |
|---|---|---|
| R-1 | 관찰 전용 모드 fail-closed | `studio/camera_install/eos_hook.py`, `camera-register/_scripts/register_pf3_cli.py` |
| R-2 | `disarm()` RPC 를 락 밖에서 호출 | `studio/camera_install/eos_hook.py` |
| R-6 | 타임아웃 시 세션 정리, `detached` 핸들러 | `studio/camera_install/eos_hook.py`, `register_pf3_cli.py` |
| R-3 | 등록 세션 프로세스 감시, 기록 단계 시간 상한, `frida_error` 처리 | `app/core/registrar.py`, `app/core/strings_ko.py` |
| R-5 (일부) | 취소 시 `installer.close()` 1회만 호출 | `app/core/registrar.py` |
| R-7 | EOS Utility 는 보이는데 15초 안에 attach 안 되면 전용 오류로 조기 실패 | `app/core/registrar.py` |
| B-1 | 원본 크기 · 수정시각 기반 캐시 무효화 | `template/_work/scripts/common.py`, `prep_targets.py`, `register.py`, `render_bases.py`, `build_T.py` |
| B-2 | 수제 인자 파서를 argparse 로 교체 (오타 · 미지 옵션은 exit 2) | `build_T.py`, `build_lut.py`, `build_pf3.py`, `pack.py`, `preview_grid.py`, `prep_targets.py`, `register.py`, `render_bases.py`, `check_pf3.py` |
| B-3 | `check_pf3` 가 단조성 위반 · 미지 base id 를 실패 처리, `build_pf3` 원자적 쓰기 | `check_pf3.py`, `build_pf3.py`, `pf3io.py` |
| B-6 | `--knee`, `--with-photos`, `--sharpness` 값 검증 | `build_lut.py`, `build_T.py`, `build_pf3.py` |
| B-9 | 공용 스타일명 검증기 | `common.py`, `build_pf3.py`, `pack.py` |
| E-1 | RAW 경로를 ANSI 코드페이지로 인코딩, 불가 시 8.3 경로 폴백 | `studio/canon_dpp_worker.py`, `template/_work/vendor/canon_dpp_worker.py`(바이트 동일), `template/_work/scripts/dpp.py` |
| E-3 | `render_arr` 훅 중첩 제거 | `template/_work/scripts/dpp.py` |
| U-1 | `.pf3` / `.cube` 열기와 저장을 백그라운드 스레드로 이동 | `app/ui/main_window.py` |
| U-2 | 시작 실패 시 메시지 박스 + 로그, 전역 예외 훅 | `app/main.py`, `app/core/strings_ko.py` |
| U-3 (일부) | 문서 로드 시 이중 렌더 제거 | `app/ui/main_window.py` |
| T-3 | vendor 사본 동일성 테스트 | `template/_work/tests/test_track_b_hardening.py` |

신규 테스트 파일: `app/tests/test_eos_hook_safety.py`, `test_hook_error_contract.py`, `test_registration_watchdog.py`, `test_main_window_async_io.py`, `test_startup_failures.py`, `template/_work/tests/test_track_b_hardening.py`.

수정하지 않은 것: `*.js` 에이전트 전부, 카메라 전송 · 시그니처 해석 로직, 그 밖의 `studio/camera_install/` 파일, 검토 문서의 나머지 항목(R-4, R-8, R-9, B-4, B-5, B-7, B-8, U-3 디바운스, U-4 이하, E-2, E-4 이하, T-1, T-2, T-4 이하).

## 2. 보존 영역 변경 내역

허용 범위(R-1, R-2, R-6)에 해당하는 두 파일만 수정했습니다. 기존 이벤트 `type` 이름과 기존 예외 문구는 하나도 바꾸지 않았습니다.

### 2.1 `studio/camera_install/eos_hook.py` (+59 / −7)

| 위치 | 변경 | 항목 |
|---|---|---|
| `__init__` | `self._detached = threading.Event()` 추가 | R-6 |
| 새 메서드 `_on_detached(session, reason=None, *_)` | Frida 세션이 **외부 요인으로** 끊기면 `session` / `script` 참조를 비우고 `{"type": "detached", "reason": ...}` 이벤트를 냅니다. 우리가 스스로 끊은 경우(참조가 이미 비워졌거나 `_stop` 이 설정됨)에는 참조만 정리하고 이벤트는 내지 않습니다. | R-6 |
| 새 메서드 `_release_session()` | 참조를 먼저 비운 뒤 `script.unload()`, `session.detach()` 를 호출합니다. `close()` 와 달리 `_stop` 을 설정하지 않고 disarm RPC 도 보내지 않습니다. | R-1, R-6 |
| `_attach` | `device.attach` 직후 `session.on("detached", ...)` 등록 | R-6 |
| `_attach` 의 관찰 전용 분기 | `setobserveonly` 반환값이 `observeOnly === true` 인지 확인합니다. 쓰기 차단을 요청한 경우 `blockWritesInObserveOnly === true` 도 확인합니다. RPC 예외나 확인 실패 시: ① 기존과 같은 `frida_error` 이벤트(문구에 `setobserveonly failed` 포함)를 먼저 내고 ② `_release_session()` 으로 연결을 해제하고 ③ `_hook_error` 설정 + `_failed.set()` 으로 종료 상태를 만든 뒤 ④ `RuntimeError` 를 던집니다. 실패 시 `observe_only_enabled` · `attached` 이벤트는 내지 않습니다. 성공 경로의 이벤트 순서는 그대로입니다. | R-1 |
| `connect()` 의 타임아웃 분기 | 기존 "not ready" 예외를 던지기 직전에 `_release_session()` 호출. 예외 문구는 그대로입니다. | R-6 |
| `disarm()` | `exports_sync.disarm()` 을 락 밖에서 호출하고, 락은 `armed` · `_report` 갱신에만 사용 | R-2 |

- 새 예외 문구(1개): `Observe-only write blocking could not be confirmed; detached from EOS Utility 3`
  - `registrar.classify_registration_exception` → `register_failed`, `classify_probe_exception` → `compat_unknown`. 앱의 관찰 경로에서는 기존대로 `frida_error` 의 `setobserveonly` 표식이 먼저 잡혀 `compat_unknown` 으로 끝납니다.
- 실패 후 재시도: 관찰 전용 실패는 그 인스턴스에서 종료 상태입니다. 타임아웃은 `_stop` 을 건드리지 않으므로 같은 인스턴스로 다시 `connect()` 할 수 있습니다. 현재 호출부(앱, CLI, `ui.py`)는 모두 시도마다 새 인스턴스를 만듭니다.
- 지시 범위를 조금 넘은 부분: 쓰기 차단 플래그(`blockWritesInObserveOnly`)까지 확인하도록 한 것. CLI 와 앱이 "쓰기 차단"을 안내하기 때문에 넣었습니다.

### 2.2 `camera-register/_scripts/register_pf3_cli.py` (+34 / −3)

| 위치 | 변경 | 항목 |
|---|---|---|
| 등록 모드 `on_event` | `frida_error` 를 `[Frida 오류]` 로 출력. `detached` 는 `[오류]` 출력 후 결과를 ERROR 로 두고 대기 종료. | R-6 |
| 등록 모드 `finally` | `closing` 플래그를 세운 뒤 `close()` — 종료 과정의 detach 가 SUCCESS / TIMEOUT 결과를 덮어쓰지 않게 함 | R-6 |
| 관찰 모드 `on_event` | `frida_error` · `detached` 출력, `detached` 시 플래그 설정 | R-6 |
| 관찰 모드 attach | `installer._attach(target)` 를 try 로 감싸, 실패 시 "[실패 / 안전 차단] … [OK]를 누르지 마세요" 를 출력하고 exit 1. "카메라에는 아무것도 기록되지 않습니다" 안내는 attach 성공 뒤에만 출력됩니다. | R-1 |
| 관찰 모드 대기 루프 | `detached` 시 중단하고 exit 1 | R-6 |
| 관찰 모드 대기 루프 | `hook_error`(`_failed`) 로 중단할 때 exit code 를 0 → 1 로 변경 | 범위 초과 |

- 마지막 줄은 지시 범위를 조금 넘는 변경입니다. EDSDK 훅이 실패하면 쓰기 차단이 없는 상태이므로 같은 취지로 넣었지만, 원치 않으면 그 한 줄(`exit_code = 1`)만 되돌리면 됩니다.

### 2.3 계약 고정 테스트

`app/tests/test_hook_error_contract.py` 가 `eos_hook.py` 의 예외 문구를 소스에서 글자 그대로 확인하고, 각 문구가 `registrar` 의 분류 함수에서 어떤 오류 코드로 가는지 고정합니다. 훅 문구를 바꾸면 이 테스트가 실패합니다.

## 3. 실기(카메라 + EOS Utility 3) 확인 체크리스트

자동 테스트로는 확인할 수 없는 항목입니다. **1번을 가장 먼저** 하고, 평소 쓰지 않는 User Def. 슬롯으로 진행하는 것을 권합니다.

### 3.1 정상 경로 회귀 (가장 중요)

- [ ] 앱에서 호환성 확인이 이전과 같이 통과한다.
- [ ] 앱에서 등록이 끝까지 성공하고 "등록 완료" 화면이 나온다. 카메라의 해당 슬롯에 스타일이 들어가 있다.
- [ ] 등록 성공 직후 앱에 엉뚱한 오류(예: "EOS Utility 가 실행 중이 아님")가 뜨지 않는다. → 스스로 detach 할 때 `detached` 이벤트가 새지 않는지 확인하는 항목입니다.
- [ ] 등록 CLI(`register_pf3_cli.py`) 등록 모드가 `[등록 성공!]` 으로 끝나고 종료 코드가 이전과 같다.
- [ ] 등록 CLI 관찰 모드가 "읽기 전용으로 연결되었습니다" 를 출력하고, EOS Utility 에서 [OK] 를 눌러도 카메라 슬롯이 바뀌지 않는다.

### 3.2 연결 끊김 감지 (R-3, R-6)

- [ ] 앱 등록 진행 중(파일 선택 대기 단계) EOS Utility 를 종료 → 수 초 안에 실패 화면으로 바뀐다. (이전에는 무한 대기)
- [ ] 같은 상황을 작업 관리자의 강제 종료로 반복 → 같은 결과.
- [ ] 등록 CLI 대기 중 EOS Utility 종료 → `[오류] EOS Utility 3와의 연결이 끊어졌습니다` 출력 후 종료. (이전에는 최대 300초 후 "시간 초과")
- [ ] 실패 후 EOS Utility 를 다시 띄우고 재시도하면 정상 등록된다. EOS Utility 가 불안정해지지 않는다.

### 3.3 타임아웃 · 연결 실패 (R-6, R-7)

- [ ] EOS Utility 는 켜 두고 픽처 스타일 등록 창을 열지 않은 채 앱에서 등록 시작 → 기존과 같은 "준비되지 않음" 안내가 나온다("실행 중이 아님"이 아님).
- [ ] 위 타임아웃 뒤 EOS Utility 가 계속 정상 동작하고, 다시 시도하면 attach 된다.
- [ ] (가능하면) EOS Utility 를 관리자 권한으로 실행하고 앱은 일반 권한으로 등록 시도 → 약 15초 뒤 "실행 중인 EOS Utility 3 에 연결하지 못했습니다" 안내가 나온다. 정상 환경에서는 이 안내가 잘못 뜨지 않는다.

### 3.4 기록 단계 시간 상한 (R-3)

- [ ] 보유 기종에서 [OK] 를 누른 뒤 "등록 완료"까지 걸리는 시간을 재서 90초보다 충분히 짧은지 확인한다. (R50 V full33 등 전송량이 큰 기종 포함)
- [ ] 90초에 근접하는 기종이 있다면 `app/core/registrar.py` 의 `DEFAULT_STAGE_TIMEOUTS` 값을 늘려야 합니다. 상한에 걸리면 "등록 여부를 확인하지 못했습니다, 카메라 슬롯을 확인" 안내가 나옵니다.

### 3.5 취소 · 종료 (R-2, R-5)

- [ ] 앱 등록 대기 중 [취소] → 다이얼로그가 멈추지 않고 닫히고, 바로 다시 등록을 시작할 수 있다.
- [ ] 등록 CLI 대기 중 Ctrl+C → `[정리 완료]` 까지 출력되고 프로세스가 끝난다(멈추지 않음).
- [ ] 취소 · 종료 뒤 EOS Utility 가 정상 동작한다.

### 3.6 Frida 실제 동작 확인 (가정에 의존한 부분)

- [ ] 로그(`events.jsonl` 또는 앱 로그)에서 EOS Utility 종료 시 `detached` 이벤트가 실제로 기록되는지 확인한다. 기록되지 않아도 앱은 프로세스 감시로 실패를 잡지만, CLI 는 이 이벤트에만 의존합니다.
- [ ] 정상 등록 과정에서 `frida_error` 이벤트가 한 번도 기록되지 않는지 확인한다. 앱은 이제 등록 중 `frida_error` 를 치명 오류로 처리하므로, 정상 과정에서 발생한다면 등록이 중단됩니다.

### 3.7 앱 일반 동작 (U-1, U-2)

- [ ] Picture Style Editor 없이 EOS Utility 만 설치된 PC(32-bit 브리지 구성)에서 `.pf3` 열기 · 저장 중 창이 멈추지 않고 "확인 중" / "저장 중" 표시가 나온 뒤 정상 완료된다.
- [ ] 저장 중 창을 닫아도 저장된 파일이 온전하다(크기 434,511 B, 다시 열림).
- [ ] 빌드한 EXE 를 두 번 실행하면 "이미 실행 중" 메시지 박스가 뜬다.
- [ ] 빌드한 EXE 가 정상 시작하고 `app.log` 가 기록된다.

### 3.8 Track B 파이프라인 (B-1, E-1)

카메라 없이 가능하지만 무거운 단계라 자동 테스트에서는 실행하지 않았습니다.

- [ ] 표준 체인(`validate_tiffs` → … → `pack`)을 기존 룩 하나로 끝까지 돌려 세 게이트가 통과한다.
- [ ] 룩 TIFF 를 다른 룩으로 바꿔 다시 내보낸 뒤 `--force` 없이 체인을 돌리면 `prep_targets` / `register` 가 `rebuild (source changed: …)` 를 출력하고 다시 만든다.
- [ ] `render_bases.py` 가 한글 경로의 RAW 를 정상적으로 연다(공용 `open_raw` 로 바뀐 부분).
- [ ] `--base Neutral` 처럼 공백으로 구분한 옵션이 실제로 적용되고, 오타 옵션은 exit 2 로 끝난다.

## 4. 사용자가 알아야 할 동작 변화

- **파이프라인 옵션**: 오타 · 미지 옵션 · 범위를 벗어난 값이 이제 exit 2 로 실패합니다. `--옵션=값` 과 `--옵션 값` 을 모두 받습니다. `AGENTS.md` §0 의 "공백으로 구분한 값을 무시합니다" 문장은 이제 사실과 다릅니다(`=` 형식은 계속 동작하므로 문서대로 써도 문제는 없습니다).
- **`--with-photos=0`**: 이제 실제로 Hald 가중치 0 입니다. 이전에는 리포트만 0.0 이고 실제로는 0.2 였습니다.
- **스타일명 28~31자**: 파일명은 그대로 `<이름>_LUT.pf3` 이고, PF3 내부 제목은 잘린 문자열 대신 `<이름>` 그대로 기록되며 WARN 이 출력됩니다. 27자 이하는 이전과 같습니다.
- **target 캐시**: 원본 `<ID>.tif` 가 바뀌거나 기록이 없으면 다시 만듭니다. 동봉 기준 데이터(Adobe Standard 정합 캐시, 렌더)는 기록이 없어도 그대로 재사용합니다. 캐시 기록은 `template/_work/cache/source_manifest.json` 에 저장됩니다.
- **`check_pf3.py`**: 단조성 위반이 있거나 base id 가 알려진 픽처 스타일이 아니면 실패합니다.
- **앱 새 오류 안내 4종**: 등록 여부 확인 불가(`register_outcome_unknown`), 안전 확인 기능 오류(`register_hook_error`), 연결 실패(`eos_utility_attach_failed`), 대기 시간 초과(`register_wait_timeout`, 기본 설정에서는 발생하지 않음).
- **앱 `load_file`**: 비동기가 되어 호출 즉시 문서가 적용되지 않습니다. 동기 적용이 필요한 코드는 `load_document(doc)` 를 쓰거나 `file_job_finished` 시그널을 기다려야 합니다.
