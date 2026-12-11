# 코드 안정화 · 최적화 검토 (2026-12-10)

커밋 `35fb445` 기준으로 저장소 전체 코드를 읽고, 기능 추가가 아닌 **안정화 · 최적화** 관점에서 고쳐야 할 점을 정리한 문서입니다. 코드 수정은 하지 않았고, 이 문서가 유일한 변경입니다.

> 문서 상태: 커밋 `35fb445` 시점의 검토 기록입니다. 상위 항목의 수정 결과와 실기 확인 체크리스트는 [`hardening-changes-and-device-checklist.md`](hardening-changes-and-device-checklist.md), 현재 Track B 규칙은 [`AGENTS.md`](../AGENTS.md) 를 따릅니다.

- 범위: `app/`(Track A 앱), `template/_work/scripts/`(Track B 파이프라인), `studio/` 공유 엔진과 `studio/camera_install/`, `camera-register/`, `setup.ps1`, 빌드 · 테스트 구성.
- 제외: 스타일 취향, 신규 기능, [`product-direction.md`](product-direction.md) §5 비목표에 해당하는 모든 것.
- 촬영 경로 점검: 셔터 · 테더 · 라이브뷰를 동작시키는 호출(`EdsSendCommand`, TakePicture 등)은 어디에도 없습니다. `EdsSendStatusCommand` 는 UI 잠금/해제 용도입니다.

## 읽는 법

각 항목의 **근거** 표기는 다음과 같습니다.

| 표기 | 의미 |
|---|---|
| 확인 | 해당 코드를 다시 읽어 결함이 실제로 있음을 확인함 |
| 재현 | 메모리 내 계산 · 함수 호출로 동작까지 재현함 |
| 보고 | 검토에서 지적됐고 논리상 타당하나, 이 문서 작성 시 재확인하지는 않음 |
| 미검증 | Canon DLL · EOS Utility 내부 동작에 달려 있어 코드만으로는 단정할 수 없음 |

심각도는 **높음**(잘못된 산출물 · 의도치 않은 카메라 쓰기 · 무한 대기), **중간**(특정 조건에서 오동작 · 멈춤), **낮음**(위생 · 효율)입니다.

> `studio/camera_install/` 과 `camera-register/` 는 [`AGENTS.md`](../AGENTS.md) §5 에서 에이전트가 읽기 · 실행만 하도록 정한 보존 대상입니다. 이 영역의 항목(R-1, R-2, R-5, R-6 등)은 저장소 소유자가 직접 수정 여부를 결정해야 합니다. `app/core/registrar.py` 쪽에서 우회 방어가 가능한 경우 그 방법도 함께 적었습니다.

---

## 1. 먼저 고칠 것 (우선순위 요약)

| 순위 | ID | 한 줄 요약 | 심각도 |
|---|---|---|---|
| 1 | R-1 | 관찰 전용 모드 설정이 실패해도 훅이 그대로 진행됨 (CLI 는 "기록 안 됨"이라고 안내) | 높음 |
| 2 | B-1 | 파이프라인 캐시가 "파일 존재"만 보고 재사용돼, 룩을 바꿔도 이전 룩 데이터가 섞임 | 높음 |
| 3 | B-2 | 수제 인자 파서가 오타 · 공백 구분 값을 조용히 무시하고 exit 0 | 높음 |
| 4 | R-3 | 등록 세션에 시간 상한과 EOS Utility 종료 감지가 없어 무한 대기 | 높음 |
| 5 | B-3 | 필수 게이트(`check_pf3`)가 단조성 위반을 실패로 처리하지 않음 | 중간 |
| 6 | U-1 | `.pf3` 열기 · 저장이 UI 스레드에서 실행돼 창이 멈춤 (32-bit 브리지 구성에서 최대 수 분) | 높음 |
| 7 | E-1 | 공유 엔진이 RAW 경로를 UTF-8 로 ANSI API 에 넘김 (CLI 는 우회 중) | 높음 |
| 8 | U-2 | 시작 실패 · 슬롯 예외가 EXE 에서 흔적 없이 사라짐 | 중간 |
| 9 | T-1 | CI 가 없고 의존성 고정이 영역마다 다름 | 중간 |

1~5 는 "틀린 결과가 정상처럼 보이는" 종류라 가장 먼저 다루는 것이 좋습니다.

---

## 2. 카메라 등록 경로 (R)

### R-1. 관찰 전용 모드가 fail-open — 높음 · 확인
- 위치: `studio/camera_install/eos_hook.py:232-239`, `camera-register/_scripts/register_pf3_cli.py:148-201`
- 문제: `_attach` 에서 `setobserveonly` RPC 가 실패하면 `frida_error` 이벤트만 내고 attach 를 계속합니다. 에이전트 기본값은 `observeOnly = false` 이므로(`dynamic_camera_agent.js:35`) 관찰 전용 보호가 꺼진 채로 남습니다.
- 시나리오: CLI 의 관찰 모드는 "카메라에 아무것도 기록되지 않는다"고 안내하지만, CLI 의 `on_event` 는 `frida_error` 를 처리하지 않습니다. 사용자가 EOS Utility 에서 [OK] 를 누르면 EOS Utility 의 실제 쓰기가 그대로 통과합니다.
- 현황: Track A 앱은 `app/core/registrar.py:256` 에서 이 경우를 따로 감지합니다. CLI 와 `studio/camera_install/ui.py` 는 감지하지 않습니다.
- 수정: 실패 시 스크립트 unload · detach 후 예외를 던지고, RPC 반환값의 `observeOnly === true` 를 확인합니다.

### R-2. `disarm()` 이 락을 쥔 채 원격 RPC 호출 — 중간 · 확인(교착 자체는 미검증)
- 위치: `studio/camera_install/eos_hook.py:358-369`, `146`
- 문제: `disarm()` 이 `self._lock` 을 쥐고 `exports_sync.disarm()` 을 부르는데, `_on_message` 도 같은 락을 잡습니다. RPC 응답보다 먼저 훅 이벤트가 도착하면 메시지 스레드는 락을, 호출 스레드는 응답을 기다립니다.
- 영향: `close()` 가 끝나지 않아 훅이 EOS Utility 에 남을 수 있습니다.
- 수정: RPC 는 락 밖에서 호출하고, 락은 `_report` 갱신에만 씁니다.

### R-3. 등록 세션에 시간 상한 · 종료 감지 없음 — 높음 · 확인
- 위치: `app/core/registrar.py:867, 887, 1135`, `842`, `app/ui/register_dialog.py:572-578`
- 문제: `event_timeout` 기본값이 `None` 이고 다이얼로그가 값을 넘기지 않아 `_events.get()` 이 무기한 대기합니다. `registrar.py:842` 는 `process_terminated` / `detached` / `eos_exited` 를 처리하지만, `eos_hook.py` 는 `script.on("message")` 만 등록하므로(227행) 이 이벤트는 발생하지 않습니다.
- 시나리오: 등록 대기 중 EOS Utility 가 종료 · 크래시하면 "등록 중" 화면이 사용자가 취소할 때까지 남습니다.
- 수정: 호환성 확인 경로의 watchdog(`registrar.py:420-426`)과 같은 프로세스 감시를 세션에도 두고, 단계별 타임아웃(특히 REGISTERING)을 추가하며, `frida_error` 를 실패로 분류합니다. 보존 영역을 건드리지 않고 `registrar.py` 만으로 가능합니다.

### R-4. 등록 진행 중에도 닫기 · Esc 가 즉시 취소 — 중간 · 확인(카메라 쪽 영향은 미검증)
- 위치: `app/ui/register_dialog.py:654-665`, `app/core/registrar.py:921-931`
- 문제: 단계와 무관하게 `reject()` 가 `session.cancel()` → `installer.close()` 를 호출합니다. 사용자가 EOS Utility 에서 [OK] 를 누른 직후 닫으면 앱은 "취소"로 끝나지만 카메라에는 기록됐을 수 있습니다.
- 수정: REGISTERING 진입 후에는 결과 이벤트나 짧은 타임아웃까지 닫기를 보류하고, 불확실한 경우 "등록 여부를 카메라에서 확인" 상태로 구분합니다.

### R-5. 취소가 UI 스레드에서 Frida 해제를 동기 실행 — 중간 · 보고
- 위치: `app/ui/register_dialog.py:655-664`, `app/ui/main_window.py:1203-1225`, `app/core/registrar.py:378-412, 921-931`
- 문제: `script.unload()` / `session.detach()` 에 타임아웃이 없어, EOS Utility 가 멈춰 있으면 취소 버튼을 누른 순간 앱도 멈춥니다. `RegistrationSession.cancel` 은 `_installer` 를 비우지 않아 close 가 두 번 호출됩니다.
- 수정: cancel 은 Event 만 세우고, 해제는 세션 스레드에서 1회만 수행합니다.

### R-6. 세션 끊김 · 타임아웃 시 정리 누락 — 중간 · 확인
- 위치: `studio/camera_install/eos_hook.py:120-123, 242-280`
- 문제: `connect()` 의 타임아웃 분기는 `close()` 를 부르지 않습니다(`_failed` 분기만 호출). 세션과 스크립트가 EOS Utility 에 남고, `self.session` 이 남아 재시도 시 재attach 도 건너뜁니다. Frida `error` 메시지는 `_failed` 를 세우지 않습니다.
- 수정: 타임아웃 분기에서도 `close()`, `session.on("detached")` 등록.

### R-7. attach 실패 시 전체 타임아웃을 다 기다림 — 중간 · 보고
- 위치: `app/core/registrar.py:527, 1088`, `eos_hook.py:249-270`
- 문제: attach 예외를 삼키고 0.15초마다 재시도합니다. EOS Utility 가 관리자 권한으로 실행 중이거나 백신이 주입을 막으면 3~5분 "연결 중"이 이어지고, 끝에는 "EOS Utility 가 준비되지 않음"이라는 틀린 안내가 나옵니다.
- 수정: 프로세스는 보이는데 10~15초 안에 attach 되지 않으면 전용 오류 코드로 즉시 실패 처리합니다.

### R-8. 파일 대화상자 자동 입력의 대상 식별이 느슨함 — 중간 · 보고
- 위치: `app/core/file_dialog_autofill.py:231-241, 322-344`
- 문제: EOS Utility PID 의 `#32770` 창 중 파일명 컨트롤과 확인 버튼이 있으면 어디든 경로를 넣고 [열기] 를 누릅니다. 사용자가 그 사이 다른 "열기" 대화상자를 띄우면 거기에 제출됩니다.
- 수정: 파일 형식 콤보에 pf2/pf3 가 있는지, owner 창이 등록 창인지 추가로 확인합니다.

### R-9. 그 밖의 등록 경로 항목 — 낮음 · 보고
- `direct_edsdk_extension.js:244-252`: 0x114 → 0x01000203 → 0x115 순서 쓰기에서 중간 실패 시 복구가 없습니다(읽어 둔 원본을 되쓰지 않음). Track A EXE 에는 번들되지 않는 경로입니다.
- `dynamic_camera_agent.js:170`: PF3 경로를 `allocUtf8String` 으로 ANSI 인자에 넘겨, 비ASCII 경로에서 실패합니다. CLI 는 이때 원인을 "다른 PF3 선택"으로 잘못 안내합니다(`register_pf3_cli.py:179-183`).
- `app/core/registrar.py:391-394, 496-504`: 자동 입력 스레드를 join 하지 않고 임시 폴더를 지워, 좁은 경합에서 EOS Utility 가 삭제된 파일을 열 수 있습니다.
- `app/core/registrar.py:174-191, 815-824`: 훅의 예외를 메시지 부분 문자열로 분류합니다. 훅 문구가 바뀌면 조용히 일반 오류로 떨어집니다. 현재 문구를 고정하는 계약 테스트가 필요합니다.
- `app/core/registrar.py:852-854, 1060`: 스타일명이 `CON` / `NUL` 같은 예약 장치 이름이면 준비 파일 생성이 실패합니다(미검증).

---

## 3. Track B 파이프라인 (B)

### B-1. 캐시 무효화 기준이 "파일 존재"뿐 — 높음 · 확인
- 위치: `template/_work/scripts/prep_targets.py:17`, `register.py:58`, `render_bases.py:40`, `build_T.py:106`
- 문제: 출력 `.npy` / `.png` 가 있으면 `skip (exists)` 로 건너뜁니다. 입력 TIFF · RAW 가 바뀌었는지는 보지 않습니다.
- 시나리오 A: 룩 A 완료 후 룩 B 의 `<ID>.tif` 를 새로 내보내고 `--force` 없이 체인을 돌리면 룩 A 의 target 캐시가 쓰입니다. `T_build.json` 진단이 틀려지고, 자동 분기로 `--with-photos` 가 켜지면 룩 A 사진이 룩 B 의 T 를 오염시킵니다. `AGENTS.md` 의 표준 체인에는 `--force` 가 없으므로 문서대로 실행해도 발생합니다.
- 시나리오 B: XMP 경로는 `prep_targets` / `register` 를 생략하므로, 이전 Lightroom 룩의 `*_target.npy` 가 남아 있으면 `xmp_T` 진단 · `build_lut` 점수 · 미리보기 기준이 모두 다른 룩이 됩니다.
- 수정: 캐시 옆에 원본의 크기 + 수정시각(또는 SHA-256)을 저장해 다르면 재생성합니다. `target` 종류는 항상 재생성하는 편이 단순합니다. XMP 모드에서는 target 캐시를 무시하거나 경고합니다.

### B-2. 수제 인자 파서가 잘못된 입력을 조용히 무시 — 높음 · 확인
- 위치: `build_lut.py:21`, `build_pf3.py:26`, `pack.py:10`, `preview_grid.py:14`, `build_T.py:31-45`
- 문제: `{a.split("=")[0]: a.split("=")[1] ...}` 방식이라 알 수 없는 옵션, 오타, 공백으로 구분한 값이 모두 무시되고 exit 0 입니다.
- 예: `build_lut.py --base Neutral` 은 Standard 로 빌드합니다. `pack.py --name X` 는 `NewStyle` 로 대체되어 예전 `NewStyle_LUT.pf3` 가 있으면 엉뚱한 스타일을 패킹합니다. 값에 `=` 가 있으면 잘립니다.
- 현황: `AGENTS.md` 가 "`--옵션=값` 형식만"이라고 경고하고 있지만, 문서 경고 대신 도구가 실패해야 합니다.
- 수정: `argparse(allow_abbrev=False)` 로 통일해 미지 인자 · 위치 인자는 exit 2. `--옵션=값` 과 `--옵션 값` 을 둘 다 받게 되므로 출력 계약은 바뀌지 않습니다.

### B-3. 필수 게이트가 내용 결함을 놓침 — 중간 · 확인
- 위치: `check_pf3.py:29-31`, `build_pf3.py:76, 89-93, 221-223`
- 문제: `check_pf3` 는 단조성 위반 수와 미지 base id 를 JSON 에 기록만 하고 `errs` 에 넣지 않습니다. `build_pf3` 는 검사 실패로 exit 1 이어도 `<STYLE>_LUT.pf3` 를 최종 경로에 남깁니다. 그 결과 단조성 실패 파일이 세 게이트를 모두 통과할 수 있습니다. `AGENTS.md` §1 은 "채널별 단조"를 필수 기준으로 적고 있습니다.
- 수정: `check_pf3` 에서 위반 > 0 과 미지 base id 를 실패 처리합니다. `build_pf3` 는 임시 이름에 쓰고 검증 통과 시 `os.replace`, 실패 시 삭제합니다.

### B-4. 산출물 사이의 출처 연결이 없고 쓰기가 비원자적 — 중간 · 확인
- 위치: `build_lut.py:30, 68-69`, `build_pf3.py:33`, `build_T.py:173-176`
- 문제: `build_T` 가 실패해도 이전 `G_T33.npy` 가 남아 다음 단계가 이전 룩을 새 이름으로 포장합니다. `build_pf3` 는 base id 를 LUT 가 아니라 `reports/lut_build.json` 에서 읽고, 파일이 없으면 Standard 로 간주합니다. `np.save` 와 `json.dump` 사이에 중단되면 캐시와 리포트가 서로 다른 실행을 가리킵니다.
- 수정: 임시 파일 + `os.replace`. 사이드카에 {base, knee, 옵션, 상류 SHA-256} 을 저장하고 하류에서 대조합니다. 각 단계는 시작할 때 자기 산출물을 먼저 지웁니다.

### B-5. 정합(register) 품질 게이트 없음 — 중간 · 보고
- 위치: `register.py:35-39, 62-73`
- 문제: 통과 타일이 0개면(크롭 · 회전된 TIFF) 원인을 알 수 없는 `IndexError` 가 납니다. 인라이어가 극소수여도 exit 0 으로 캐시가 저장되고, `registration.json` 을 읽는 코드는 없습니다.
- 수정: 타일 수 · 인라이어 비율 · 잔차가 임계를 벗어나면 원인을 적어 실패시킵니다.

### B-6. 옵션 값 검증 부재 — 중간 · 재현
- `build_lut.py:25, 61`, `model.py:60-63`: `--knee=0.95:233` 은 ceiling < k 가 되어 숄더가 뒤집힙니다(최대 출력 250.4, 요청 233). `--knee=0.85` 처럼 값 하나만 주면 전체 LOO 계산이 끝난 뒤에야 `IndexError` 로 죽습니다.
- `build_T.py:143`: `--with-photos=0` 이면 리포트는 `w_hald=0.0` 인데 `W_HALD or 0.2` 때문에 실제 가중치는 0.2 입니다(확인).
- `build_pf3.py:37, 51-52`: `--sharpness` 범위 검증이 없고, 사용자 베이스에 샤프니스가 있으면 옵션이 경고 없이 무시됩니다.
- 수정: 파싱 직후 범위를 검증합니다.

### B-7. 비유한값(NaN) 방어 없음 — 중간 · 재현
- 위치: `model.py:49`, `pf3io.py:70-74`, `lutfit.py:21-29`, `xmp_profile.py:160-190`
- 문제: NaN 이 든 LUT 는 단조성 검사가 0 을 반환하고, 검정(0)으로 직렬화되며, readback 검사도 통과합니다. `apply_lut_tetra` 는 NaN 입력 행에 `np.empty` 의 미초기화 값을 반환합니다.
- 수정: `load_T`, LUT 저장 전, PF3 직렬화 직전에 `np.isfinite(...).all()` 과 shape `(33,33,33,3)` 을 강제합니다.

### B-8. 입력 TIFF 형식 검사 없이 캐시 생성 — 중간 · 확인
- 위치: `prep_targets.py:22-26`
- 문제: dtype · 채널 수 · 종횡비를 보지 않고 `/65535` 와 리사이즈를 합니다. `prep_targets.py adobe` 는 `validate_tiffs` 보다 먼저 돌 수 있어, 8-bit · RGBA · 크롭된 기준본이 잘못된 캐시로 저장된 뒤 B-1 때문에 계속 재사용됩니다.
- 수정: `uint16`, `(H, W, 3)`, 렌더 종횡비 ±1% 를 확인합니다.

### B-9. 스타일명 검증이 스크립트마다 다름 — 낮음 · 확인
- 위치: `build_pf3.py:27-28, 95`, `pack.py:10-12`
- 문제: PF3 내부 타이틀은 `<NAME>_LUT` 인데 31바이트로 조용히 잘립니다(29자 이름 → `..._L`). `pack.py` 는 이름 검증이 없어 `--name=..\x` 로 `template/` 밖에 폴더를 만들 수 있습니다.
- 수정: 공용 검증기(`[A-Za-z0-9._-]`, 접미사 포함 31자 이내)를 한 곳에 둡니다.

### B-10. 그 밖의 파이프라인 항목 — 낮음 · 보고
- `render_bases.py:46, 29`: `subprocess.call` 에 타임아웃이 없고 PNG 를 최종 경로에 직접 써서, 자식이 중간에 죽으면 잘린 PNG 가 "완료"로 간주됩니다.
- `pf3io.py:41`: 쓰기 범위 가드가 `assert` 라 `-O` 실행 시 사라집니다. `raise` 로 바꾸고 `WORK.resolve()` 와 비교합니다.
- `build_pf3.py:105`: `native_calibration.json` 값에 `eval()` 을 씁니다(`--native` 경로). `ast.literal_eval` 로 교체합니다.
- `validate_for_camera.py:44-53`: 등록 CLI 에서 함수와 상수 2개만 AST 로 떼어 실행합니다. CLI 쪽 함수가 다른 전역을 쓰기 시작하면 정상 PF3 가 `NameError` 로 실패합니다.
- `setup.ps1`: 에셋 다운로드가 인증된 `gh` 에만 의존(SHA 검증이 있으므로 직접 다운로드 폴백 가능), Python 3.12 가 아니어도 경고만 하고 진행, 기존 venv 를 버전 확인 없이 재사용, `-Force` 가 에셋 재다운로드와 venv 삭제를 함께 묶음.

### B-11. 파이프라인 효율 — 낮음 · 보고
- `lutfit.py:20-29`, `xmp_profile.py:155-190`: 사면체 보간이 6개 분기마다 전체 점을 gather 합니다. 마스크 후 gather 로 약 3배 줄일 수 있습니다(현재 175만 점에 1.6초, LOO 루프에서 수십 회 호출).
- `build_lut.py:47-53`, `build_T.py:140-156`, `lutfit.py:42-54`: LOO fold × λ 마다 정규방정식을 다시 만들고 분해합니다. 이미지별 `AᵀA`, `AᵀY` 를 한 번 만들어 합산하면 됩니다.
- `data.py:21-49`, `build_lut.py:31-37`: 전부 float64 이고 사본까지 이미지당 0.4~0.5GB 를 동시에 보유합니다. float32 로 내리고 쓰지 않는 키를 해제합니다.
- `validate_tiffs.py:38, 86`: 전체 해상도 TIFF 를 통째로 디코드하고 Hald 는 두 번 읽으며, `prep_targets` 가 다시 읽습니다.

---

## 4. Track A 앱 (U)

### U-1. `.pf3` 열기 · 저장이 UI 스레드에서 실행 — 높음 · 확인
- 위치: `app/ui/main_window.py:973-979`(`load_file`), `1343-1370`(저장), `1430-1437`(드롭), `app/core/pf3_codec.py:509-528, 647-650`
- 문제: Picture Style Editor 없이 EOS Utility(32-bit DLL)만 있는 PC 에서는 codec 이 32-bit 브리지가 되어, 호출마다 SysWOW64 PowerShell 을 띄우고 C# 을 `Add-Type` 으로 다시 컴파일합니다. 저장은 쓰기와 readback 으로 프로세스를 두 번 띄우고 각각 타임아웃이 120초입니다.
- 영향: 테스트의 브리지 왕복이 2~4초였습니다. 일반 사용자 구성에서 열기 · 저장마다 창이 그만큼 멈추고, 브리지가 걸리면 "응답 없음"이 수 분 이어질 수 있습니다.
- 수정: 로드 · 저장을 워커로 옮깁니다(호환성 확인에 이미 쓰는 token + Signal 패턴 재사용). 브리지는 쓰기 + readback 을 한 프로세스로 합치고, 컴파일된 어셈블리를 캐시합니다.

### U-2. 실패가 흔적 없이 사라짐 — 중간 · 확인
- 위치: `app/main.py:64-70, 106-112`, `app/ui/main_window.py:1440-1447`
- 문제 1: `_default_window_factory` 가 `app.ui.main_window` import 중의 모든 `ImportError` 를 "UI 없음"으로 보고 exit 0 을 반환합니다. PySide6 · numpy DLL 로드 실패도 여기에 걸립니다. windowed EXE 는 stderr 가 없어 메시지도 없습니다.
- 문제 2: `sys.excepthook` 이 없습니다(저장소 전체 검색 결과 없음). 슬롯에서 예외가 나면 EXE 에서는 기록 없이 화면 상태만 어긋납니다.
- 시나리오: 백신 격리로 DLL 하나가 빠지면 EXE 를 더블클릭해도 아무 일도 일어나지 않고 로그도 없습니다.
- 수정: frozen 실행에서는 `ImportError` 를 네이티브 MessageBox + 로그로 알립니다. `main()` 에 최상위 예외 로깅과 `sys.excepthook` / `threading.excepthook` 을 설치합니다.

### U-3. 미리보기가 슬라이더 틱마다 UI 스레드에서 전체 재계산 — 중간 · 확인(시간은 측정값)
- 위치: `app/ui/main_window.py:991-993, 937-948`, `app/core/lut_math.py:219-238`
- 측정: 960x640 기준 프레임당 약 120 ms(약 8 fps). 디바운스가 없어 쌓인 `valueChanged` 를 전부 순차 처리하므로 손을 뗀 뒤에도 밀린 렌더가 이어집니다.
- 수정: 0~30 ms single-shot `QTimer` 로 마지막 값만 렌더합니다. 이미지에만 의존하는 인덱스 · 가중치는 이미지별로 캐시합니다.
- 관련: `main_window.py:969-971` 에서 문서 로드 시 같은 프레임을 두 번 렌더합니다(`_on_reset_adjustments()` 가 이미 렌더한 뒤 다시 호출).

### U-4. 등록 세션 수명을 메인 창이 추적하지 않음 — 중간 · 확인
- 위치: `app/ui/register_dialog.py:654-665`, `app/ui/main_window.py:1307-1341, 1398-1417`
- 문제: 다이얼로그가 닫히면 세션 스레드(daemon)는 detach 와 임시 폴더 정리를 계속하지만 아무도 기다리지 않습니다. 호환성 확인에는 `_abandoned_runs` + 종료 대기가 있는데 등록에는 없습니다.
- 시나리오: 취소 직후 다시 [카메라에 등록] 을 누르면 이전 세션이 detach 하는 중에 새 세션이 attach 합니다. 취소 직후 앱을 닫으면 `reg_*` 임시 폴더가 남습니다.
- 수정: 세션에 `wait()` 를 노출하고, 메인 창이 진행 · 취소 중인 세션을 보관해 끝나기 전에는 재등록을 막고 `closeEvent` 에서 기한부로 기다립니다.

### U-5. "취소 중" 화면에서 빠져나갈 수 없음 — 중간 · 보고
- 위치: `app/ui/main_window.py:1217-1225`, `app/ui/onboarding.py:507-512`
- 문제: 취소 후 버튼이 0개가 되고, 탈출은 실행의 완료 콜백에만 의존합니다. 카메라 감지(타임아웃 15초, 중단 불가) 중 취소하면 그동안 조작할 수 없습니다.
- 수정: 취소 즉시 token 을 버리고 "취소됨" 화면을 표시합니다. 늦은 결과는 이미 무시되도록 되어 있습니다.

### U-6. 진단 로그의 경로 마스킹이 공백에서 끊김 — 중간 · 재현
- 위치: `app/core/diagnostics.py:83-87, 111-119`
- 문제: `_USER_DIR` 와 `_DRIVE_PATH` 정규식이 공백에서 매칭을 멈춥니다.
- 재현: `C:\Users\John Smith\AppData\...` → `<USER_DIR> Smith\AppData\...`, `D:\My Photos\secret project\a.pf3` → `<PATH> Photos\secret project\a.pf3`. 계정명 치환은 그 뒤에 돌아 잘린 조각은 잡지 못합니다.
- 영향: 사용자가 공유하는 진단 ZIP 에 계정명 일부와 폴더명이 남습니다.
- 수정: 계정명 · 호스트명 치환을 먼저 수행하고, 경로 정규식이 공백을 포함해 줄 끝 · 따옴표까지 소비하게 합니다.

### U-7. 스타일명 입력 검증 부재 — 낮음 · 확인
- 위치: `app/ui/main_window.py:710`, `app/core/pf3_codec.py:213-216`
- 문제: 입력란에 `setMaxLength(31)` 만 있습니다. 비ASCII 는 `encode("ascii", errors="replace")` 로 조용히 `?` 가 됩니다("필름룩" → 카메라에 "???"). `\ / : * ?` 가 있으면 저장 기본 파일명이 깨집니다.
- 수정: ASCII printable 검증기를 붙이고 파일명은 따로 정리합니다.

### U-8. .cube 경로의 단조성 보정이 채도 슬라이더에 좌우됨 — 중간 · 확인(카메라 영향은 미검증)
- 위치: `app/core/lut_math.py:105-126`
- 문제: `monotone_own` 은 채도 ≠ 0 일 때만 적용됩니다. 자기 채널 방향으로 비단조인 .cube 는 채도 0 이면 그대로 PF3 테이블로 나갑니다.
- 수정: cube 경로는 항상 보정하거나, 테이블 직렬화 직전에 단조성을 검증합니다.

### U-9. .cube 파싱에 크기 상한이 사실상 없음 — 중간 · 보고
- 위치: `app/core/lut_math.py:151, 183-194`
- 문제: 파일 전체를 읽고 `LUT_3D_SIZE` 256(1,670만 행)까지 허용하며 `MemoryError` 를 사용자 오류로 바꾸지 않습니다. UI 스레드에서 호출됩니다.
- 수정: 파일 크기 상한(예: 64 MB), size ≤ 129, numpy 로 직접 파싱.

### U-10. '준비' 화면 폴링 — 중간 · 보고
- 위치: `app/ui/main_window.py:68, 1031-1055`, `app/core/camera_detect.py:413-432`
- 문제: 창이 최소화돼 있어도 2초 간격으로 계속 돌며 매번 스레드 2개와 WPD COM 열거를 수행합니다. WPD 호출이 멈추면 타임아웃된 감지 스레드를 버리고 다음 폴링이 새 스레드를 만들어 누적됩니다.
- 수정: 미검출이 이어지면 간격을 5~10초로 늘리고 최소화 시 일시정지합니다. 이전 감지 스레드가 살아 있으면 새로 만들지 않습니다.

### U-11. 그 밖의 앱 항목 — 낮음 · 보고
- `main_window.py:1372-1393`: 진단 ZIP 생성 실패가 에디터 페이지의 오류 칩에만 표시돼, 다른 페이지에서는 아무 반응이 없습니다.
- `main_window.py:1409-1417, 1395-1396`: 모달 다이얼로그를 `exec()` 후 `deleteLater()` 하지 않아 열 때마다 메인 창 자식으로 쌓입니다.
- `register_dialog.py:562-579`: 페이지 전환 뒤 세션 생성 · 시작에 예외 처리가 없어, 실패 시 종료 상태가 없는 진행 화면이 남습니다.
- `register_dialog.py:628-652`: 실패 화면에서 파일 도우미 버튼이 보이지만 작업 폴더가 이미 지워져 무반응입니다.
- `main_window.py:1318-1340`: 종료 시 대기가 `1 + 3 + 3N` 초로 상한이 없습니다. 전체 기한 하나를 공유하게 합니다.
- `main_window.py:108-134, 593-603`: 샘플 썸네일 하나가 손상되면 생성자가 예외로 끝나 앱이 뜨지 않습니다(U-2 와 겹치면 무반응 종료).
- `main_window.py:829-857, 788-815`: 값이 바뀌지 않아도 상태 갱신마다 `setStyleSheet` · re-polish 를 반복합니다.
- `pf3_codec.py:256-273` 등: 강제 종료 시 `rd_` / `wr_` / `obs_` / `reg_*` 임시 파일이 남고 시작 시 청소가 없습니다. 사용자 PF3 사본이 들어 있습니다.
- `pf3_codec.py:515-521`: PowerShell 5.1 출력(OEM 코드페이지)을 UTF-8 로 디코드해 한국어 오류가 로그에서 깨지고, 실패 원인이 모두 `bridge_failed` 하나로 뭉칩니다.
- `lut_math.py:298-299` 등: PF3 하나를 여는 데 파일을 세 번 읽고, 읽기 `PermissionError` 가 "저장할 수 없습니다"로 표시됩니다.
- `env_detect.py:258-267`: `_bounded_glob` 은 전체 트리를 순회한 뒤 깊이로 걸러 실제로는 bounded 가 아닙니다. Canon 소프트웨어가 없는 PC 에서 폴링마다 반복됩니다.

---

## 5. 공유 엔진 (E)

`studio/` 의 엔진 6개 파일은 `template/_work/vendor/` 에 바이트 동일 사본으로 들어가 CLI 파이프라인에서 실제로 쓰입니다. 아래 줄 번호는 `studio/` 기준이며 vendor 사본에도 같습니다.

### E-1. RAW 경로를 UTF-8 로 ANSI API 에 전달 — 높음 · 확인
- 위치: `studio/canon_dpp_worker.py:182`, `template/_work/scripts/dpp.py:20-28`
- 문제: `DppCreateFileStreamA` 에 `os.fsencode()`(Windows 에서 UTF-8)를 넘깁니다. 비ASCII 경로의 RAW 는 열기에 실패합니다.
- 현황: CLI 는 `dpp.py` 에서 `open_raw` 를 통째로 재정의해 `mbcs` 로 우회하고 있습니다. 같은 엔진의 `canon_engine.win_bytes`(130-135)도 `mbcs` 를 씁니다. 공유 모듈 원본만 고쳐지지 않은 상태라, 이 재정의가 빠지는 순간 다시 깨집니다.
- 한계: `mbcs` 도 시스템 코드페이지에 없는 문자는 처리하지 못합니다(예: 한국어 Windows 가 아닌 PC 의 한글 경로).
- 수정: 워커에서 `win_bytes` 를 쓰고, 표현 불가 문자는 `GetShortPathNameW` 로 폴백하거나 명확한 오류를 냅니다. 그 뒤 `dpp.py` 의 중복 재정의를 제거합니다.

### E-2. PF3 를 최종 경로에 직접 기록 — 중간 · 보고
- 위치: `studio/canon_engine.py:856-901, 755-772`, `template/_work/scripts/pf3io.py`(`write_all`)
- 문제: `CREATE_ALWAYS` 로 최종 파일명에 바로 쓰고 실패 시 지우지 않습니다. 직렬화 중 예외나 크기 검증 실패에도 깨진 `.pf3` 가 최종 이름으로 남습니다(B-3 과 같은 뿌리).
- 수정: 같은 폴더의 임시 이름에 쓰고 헤더 · 크기 검증 후 `os.replace`.

### E-3. `render_arr` 가 호출마다 훅을 한 겹씩 더 감쌈 — 낮음 · 확인
- 위치: `template/_work/scripts/dpp.py:43-52`
- 문제: 호출할 때마다 `self._apply_settings` 를 새 래퍼로 덮어써, N번째 렌더에서 래퍼가 N겹이 됩니다. `hook` 기본값이 `None` 이라 지금은 잠복 상태입니다. `_keep` 리스트도 무한히 늘어납니다.
- 수정: 래핑을 `__init__` 에서 한 번만 합니다.

### E-4. 프로필 버퍼 수명 — 중간 · 미검증
- 위치: `studio/canon_dpp_worker.py:258-268, 344`
- 문제: `CreateMemoryStreamFromPointer` 는 복사 없이 파이썬 버퍼를 가리키고, 그 스트림을 장수명 recipe 에 설정한 뒤 렌더가 끝나면 버퍼가 GC 됩니다. DPP 가 스트림을 지연해서 읽는다면 해제된 메모리를 읽게 됩니다(DPP 내부 동작은 확인 불가).
- 수정: 버퍼와 스트림을 한 번 만들어 `close_raw` / `shutdown` 까지 유지합니다. 렌더마다의 프로필 복사도 없어집니다.

### E-5. 엔진 효율 — 중간 · 보고
- `canon_dpp_worker.py:339-342, 409`, `dpp_client.py:168-189`: 프레임당 대용량 복사가 6~7회 일어납니다(24MP 기준 프레임당 72MB × 여러 번). `np.frombuffer` 로 직접 뷰를 만들고 BGR→RGB 한 번만 수행합니다.
- `canon_engine.py:416-434, 404-413, 724-728`: 33³ 테이블(35,937 노드)을 순수 파이썬 루프로 처리합니다. `np.frombuffer('<u2')` 와 벡터화 보간으로 바꿉니다.
- `canon_runtime.py:177-208`: `discover_pse()` 가 캐시되지 않아 import · 워커 시작마다 버전 조회와 재귀 glob 을 반복합니다.
- `canon_engine.py:684-698` 등: 입출력마다 `EdsCFParse` 객체를 새로 만들고 `os.add_dll_directory` 핸들을 닫지 않습니다. `initialize()` 실패 시에도 `finally` 가 `terminate()` 를 불러 초기화 카운트가 어긋납니다.

### E-6. 레거시 GUI 전용 워커 프로토콜 — 낮음 · 보고
`studio/dpp_client.py` 는 레거시 GUI 만 쓰고 CLI 는 `DppCore` 를 직접 상속하므로 우선순위가 낮습니다. 보관만 할 계획이면 건드리지 않아도 됩니다.
- `dpp_client.py:62, 91, 234`: 워커 입출력에 타임아웃이 없어 DppCore 가 멈추면 앱 종료도 막힙니다.
- `dpp_client.py:127-197`: 메모리 캐시를 락 밖에서 변경합니다.
- `canon_dpp_worker.py:176-179`: RAW 캐시를 경로 문자열로만 비교해, 같은 경로의 파일을 교체하면 이전 스트림으로 렌더합니다.
- `canon_dpp_worker.py:357-359, 384`: 잘못된 요청 한 줄이 워커 전체를 종료시킵니다.

---

## 6. 테스트 · 빌드 · 저장소 위생 (T)

### T-1. CI 와 정적 검사가 없음 — 중간 · 확인
- 저장소 루트에 `.github/workflows`, `pyproject.toml`, ruff · mypy 설정이 없습니다. `.github` 는 `studio/.github/ISSUE_TEMPLATE` 뿐인데 루트가 아니라 GitHub 가 인식하지 않습니다.
- `app/tests`(293개, 전부 통과, 약 30초)와 `template/_work/tests/test_track_b.py` 는 Canon DLL 없이도 대부분 돌 수 있어 Windows 러너에 바로 올릴 수 있습니다.
- 권장: push 마다 두 테스트 스위트 + ruff(오류 규칙만)를 돌리는 워크플로 하나.

### T-2. 의존성 고정이 영역마다 다름 — 중간 · 확인
| 파일 | 상태 |
|---|---|
| `template/_work/requirements.txt` | 전부 `==` 고정 (해시 없음) |
| `app/requirements.txt` | 하한만 (`frida>=16.0`, `PySide6>=6.6` 등) |
| `studio/requirements.txt`, `requirements-build.txt` | 버전 없음 |
| `studio/requirements-lock.txt` | 3개만 고정 (`frida==17.31.0` 등) |

- 위험: 프로세스 주입에 쓰는 frida 는 메이저 버전에 민감합니다. `app/` 은 상한이 없어, 빌드 시점에 따라 다른 frida 가 EXE 에 들어갑니다.
- 수정: 배포 EXE 를 만드는 `app/` 에 고정 lock 파일을 두고 빌드는 그것만 사용합니다.

### T-3. vendor 사본의 동기화 강제 장치 없음 — 낮음 · 확인
- `studio/*.py` 6개와 `template/_work/vendor/*.py` 는 현재 바이트 동일하지만, 이를 강제하는 테스트가 없습니다(`test_track_b.py:815-824` 는 NOTICE 에 파일명이 있는지만 확인).
- 수정: `studio/` 가 있을 때 SHA-256 을 비교하는 테스트 하나, 또는 패키징 시 복사 생성.

### T-4. 중복 상수 · 죽은 코드 — 낮음 · 확인
- `434,511` / `PROPERTY_ORDER` 가 `canon_engine.py`, `app/core/pf3_codec.py:39-53`, `common.py`, `eos_hook.py:284`, `direct_edsdk.py:220`, `register_pf3_cli.py:24`, JS 에이전트에 각각 하드코딩돼 있고 "동기화 유지" 주석뿐입니다.
- 검증된 carrier 크기 목록이 `dynamic_camera_agent.js:56-65` 와 `register_pf3_cli.py:25` 에 따로 있습니다.
- `direct_edsdk_extension.js:49` 는 `semantic-signatures-v1` 을 보고하지만 에이전트와 검증기는 v2 를 요구합니다.
- PSE 환경변수: `canon_runtime` 은 `CANON_STYLE_STUDIO_PSE_DIR` 만 읽고, 문서화된 `CANON_PSE_DIR` 은 `common.py:105` 만 압니다.
- `app/core/registrar.py`: `eu3_version_outcome`(166행)과 `plan_registration`(731행)은 프로덕션 호출처가 없고 테스트에서만 쓰입니다. 842행의 종료 이벤트 분기는 발생하지 않습니다(R-3).
- EOS Utility 실행 파일명이 `app/core` 4곳에, `process_bits` 와 앱 데이터 폴더 계산이 각각 2곳에 중복돼 있습니다.
- 수정: 계약 테스트 하나로 Python 쪽 상수 일치를 검사하고, 죽은 코드는 제거하거나 실제로 연결합니다.

### T-5. 패키징 감사의 빈틈 — 중간 · 보고
- `app/build_exe.py:131-151, 174-188`: EXE 내부를 읽지 못해도(`entries_from_exe` 가 예외 시 `[]` 반환) 감사가 통과할 수 있습니다.
- `app/build_exe.py:33-34, 50, 219-223`: `camera_install` 을 데이터로 번들해 PyInstaller 의 import 분석을 받지 못하고, `HIDDEN_IMPORTS` 를 손으로 맞춥니다. 훅에 import 하나가 추가되면 빌드와 감사는 통과하고 실제 PC 의 등록 단계에서만 실패합니다. 번들된 `rp_assets.py` 는 제외 모듈 `canon_runtime` 을 import 하는 죽은 파일입니다.
- 수정: 빌드 후 EXE 에서 `camera_install.eos_hook` 를 import 해 보는 스모크 테스트를 추가하고, EXE 를 읽지 못하면 감사를 실패시킵니다.

### T-6. 테스트 공백과 불안정 요소 — 낮음 · 보고
- 공백(앱): `RegisterDialog` 테스트는 화면만 구동합니다. 등록 시작 · 실행 중 취소 · 닫힌 뒤 도착한 이벤트, 저장 · 진단 실패 경로, 드롭, 슬라이더 렌더는 테스트가 없습니다.
- 공백(파이프라인): `lutfit` 의 fit/apply, `model` 의 단조 · 양자화 · 니, `pf3io` 테이블 왕복과 축 순서, CLI 파싱, 캐시 무효화, `check_pf3` 의 실패 케이스.
- 타이밍 의존: `test_compat_ui.py:401-407`(50 ms 후 상태 단정), `test_lut_math.py:260-272`(< 150 ms 단정인데 실측 약 120 ms), `test_eu3_autofill.py` 의 고정 `sleep`.
- 환경 의존: Canon 소프트웨어나 빌드된 EXE 가 없으면 `test_pf3_codec` 일부와 `ExeSmokeTest` 가 조용히 skip 돼 PC 마다 검증 범위가 달라집니다.
- 출력 소음: 의도된 `log.exception` Traceback 이 다수 출력돼 실제 실패와 구분이 어렵습니다(`assertLogs` 로 흡수).

---

## 7. 구조 관찰

개별 결함의 상당수는 아래 네 가지에서 나옵니다. 리팩터링을 한다면 이 순서가 효율적입니다.

1. **파이프라인 스크립트가 import 시 바로 실행됩니다.** `build_T.py` 만 `main()` 이 있고 나머지는 모듈 최상위 코드입니다. 그래서 단위 테스트와 인자 검증 공유가 불가능합니다(B-2, B-6, T-6 의 뿌리). `main(argv)` + argparse 로 감싸는 것이 첫 단계입니다.
2. **캐시와 리포트가 고정 파일명 + 존재 여부로만 관리됩니다.** 입력 해시 · 옵션 · 상류 해시를 담은 실행 매니페스트 하나와 원자적 쓰기를 도입하면 B-1, B-3, B-4 가 함께 해결됩니다.
3. **등록 세션이 호환성 확인 경로만큼 보호되지 않습니다.** 호환성 확인에는 watchdog · 취소 · 늦은 결과 폐기 · 종료 대기가 갖춰져 있고 테스트도 잘 돼 있습니다. 실제로 카메라에 쓰는 등록 세션에는 같은 장치가 빠져 있습니다(R-3, R-4, R-5, U-4). 두 경로의 "EOS Utility attach 수명 관리"를 공통 헬퍼로 묶는 것이 맞습니다.
4. **UI 가 무거운 core 호출을 메인 스레드에서 부릅니다.** `MainWindow`(1,447줄)에 위젯 구성, 폴링 상태기계, 호환성 실행 수명, 미리보기 렌더, 파일 · 진단 액션이 섞여 있습니다. 폴링 · 호환성 컨트롤러 · 미리보기 렌더러를 떼어내면 U-1, U-3, U-5 가 구조적으로 정리됩니다.

## 8. 확인했으나 문제없던 것

- ctypes `argtypes` / `restype`: DppCore, EdsCFParse, `app/core` 의 Win32 · WPD 호출 모두 선언돼 있어 64-bit 포인터 절단 위험이 없습니다.
- `app/core` 의 `open()` 은 모두 encoding 을 지정하거나 바이너리 모드입니다.
- `compat_cache` 는 임시 파일 + fsync + `os.replace` 로 원자적이며 손상 시 "캐시 없음"으로 처리합니다.
- PF3 envelope · 테이블 파싱은 고정 크기 검사 후 오프셋에 접근해 범위 초과가 없습니다.
- 시그니처 해석기는 고정 RVA 없이 유일 매치 + vtable 교차검증으로 fail-closed 입니다.
- 워커 stderr 는 파일로 리다이렉트돼 파이프 교착이 없고, 부모가 죽으면 워커는 stdin EOF 로 종료합니다.
- 개인 PC 절대경로 하드코딩은 없습니다(테스트 픽스처의 가짜 경로뿐).
- `build_track_b_release.py` 는 argparse · 원자적 쓰기 · 감사를 갖추고 있고, `setup.ps1` 의 에셋 복원은 스테이징 → SHA-256 검증 → 이동 순서입니다.
- UI 타이머 · 애니메이션은 `stop_all` 로 일관되게 정리됩니다.

## 9. 이 검토가 다루지 않은 것

- 실제 카메라 · EOS Utility 를 연결한 동작 확인은 하지 않았습니다. "미검증" 항목은 그 확인이 필요합니다.
- 무거운 파이프라인 단계(`render_bases`, `build_T`, `build_lut`)는 실행하지 않았습니다. 효율 항목의 수치는 검토 중 측정한 부분 값입니다.
- `studio/canon_style_studio.py`(레거시 GUI, 1,780줄)의 내부 문제는 보관 대상이라 개별로 나열하지 않았습니다.
- `app/ui/theme.py`, `icons.py`, `studio/camera_install/` 의 `rp_loader_agent.js` · `rp_assets.py` · `ui.py` 는 전문 정독이 아니라 관련 부분만 확인했습니다.
