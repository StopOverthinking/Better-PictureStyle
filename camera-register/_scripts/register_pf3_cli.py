from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

TOOL_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = TOOL_ROOT.parent
LOGS_ROOT = TOOL_ROOT / "_logs"
STUDIO_DIR = REPO_ROOT / "studio"
DEFAULT_PF3_DIR = REPO_ROOT / "template" / "_work" / "pf3"

if str(STUDIO_DIR) not in sys.path:
    sys.path.insert(0, str(STUDIO_DIR))

import frida  # noqa: E402
from camera_install.eos_hook import EosRpInstaller  # noqa: E402
from camera_install.rp_payload import canon_style_name  # noqa: E402

EXPECTED_LUT_PF3_SIZE = 434_511
KNOWN_SAFE_CARRIER_SIZES = {83076: "EOS R7 / R8 실기 검증 크기 (canon-17-node)", 16744: "EOS RP 실기 검증 크기"}


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _pick_pf3_file() -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        initial_dir = str(DEFAULT_PF3_DIR if DEFAULT_PF3_DIR.is_dir() else Path.home())
        selected = filedialog.askopenfilename(
            title="카메라에 등록할 LUT PF3 파일 선택 (434,511 bytes)",
            initialdir=initial_dir,
            filetypes=[("Canon Picture Style (*.pf3)", "*.pf3"), ("All Files (*.*)", "*.*")],
        )
        root.destroy()
        return Path(selected) if selected else None
    except Exception as exc:
        print(f"[안내] 파일 선택 창을 열지 못했습니다 ({exc}).")
        raw = input("등록할 .pf3 파일의 전체 경로를 입력(또는 창에 드래그)하세요: ").strip().strip('"')
        return Path(raw) if raw else None


def _validate_pf3_before_arm(pf3_path: Path) -> None:
    if not pf3_path.is_file():
        raise RuntimeError(f"PF3 파일을 찾을 수 없습니다: {pf3_path}")
    size = pf3_path.stat().st_size
    if size != EXPECTED_LUT_PF3_SIZE:
        raise RuntimeError(
            f"선택한 파일 크기({size:,} bytes)가 LUT PF3 규격({EXPECTED_LUT_PF3_SIZE:,} bytes)과 다릅니다.\n"
            "  ※ Native PF3(예: 437,151 bytes)는 이 도구 없이 EOS Utility 3에서 바로 등록하시면 됩니다."
        )
    with pf3_path.open("rb") as fh:
        header = fh.read(8)
    if len(header) < 7 or header[4:7] != b"PSP":
        raise RuntimeError("유효한 Canon PF3 헤더('PSP')가 아닙니다.")


def _prompt_slot(cli_slot: int | None) -> int:
    if cli_slot is not None:
        if cli_slot not in (0, 1, 2, 3):
            raise RuntimeError("슬롯 번호는 0(자동) 또는 1, 2, 3 중 하나여야 합니다.")
        return cli_slot
    return 0


def _prompt_style_name(cli_name: str | None, pf3_path: Path) -> str:
    return canon_style_name(cli_name, pf3_path.stem)


def _wait_for_eos_ready(installer: EosRpInstaller, connect_timeout: float) -> None:
    installer.device = frida.get_local_device()
    deadline = time.monotonic() + float(connect_timeout)
    warned_no_eos = False
    warned_no_cfp = False
    attached_at: float | None = None

    while time.monotonic() < deadline and not installer._stop.is_set():
        if installer._failed.is_set():
            error = installer._hook_error or "Canon 컴파일러/전송 훅 초기화 실패"
            installer.close()
            raise RuntimeError(error)

        processes = installer.device.enumerate_processes()
        match = next((p for p in processes if installer._candidate(p)), None)
        if match is None:
            if not warned_no_eos:
                print("\n[대기 중] 'EOS Utility 3.exe'가 아직 실행되지 않았습니다.")
                print("  → 먼저 [1. EOS Utility 3 직접 실행]을 열어 카메라를 연결해 주세요.")
                warned_no_eos = True
            time.sleep(0.5)
            continue

        if installer.session is None:
            installer._attach(match)
            attached_at = time.monotonic()
            print(f"[연결됨] EOS Utility 3.exe (PID {match.pid})에 안전하게 attach 했습니다.")

        if installer._ready.wait(0.25):
            return

        if not warned_no_cfp and attached_at is not None and (time.monotonic() - attached_at) >= 1.5:
            print("\n[안내] 아직 EOS Utility 3 안에 EdsCFParse.dll이 로드되지 않았습니다.")
            print("  → EOS Utility 3에서 [카메라 설정 → 픽처 스타일(사용자 정의 스타일 등록)] 창을 열어 주세요.")
            print("    (이미 열려 있다면 아무 PF3 파일을 한 번 클릭하면 자동으로 감지됩니다. 대기 중...)")
            warned_no_cfp = True

    installer.close()
    raise RuntimeError(
        "제한 시간 내에 EOS Utility 3 (EdsCFParse/EDSDK) 준비 신호를 받지 못했습니다.\n"
        "카메라 연결 상태와 픽처 스타일 등록 창이 열려 있는지 확인한 뒤 다시 실행해 주세요."
    )


def run_register_mode(args: argparse.Namespace) -> int:
    print("==================================================================")
    print("  Canon PF3 (33^3 LUT) 카메라 안전 등록 도구 (EOS Utility 3.21.x)")
    print("==================================================================")

    pf3_path = Path(args.pf3).resolve() if args.pf3 else _pick_pf3_file()
    if pf3_path is None:
        print("[취소] 파일 선택이 취소되었습니다.")
        return 1
    pf3_path = pf3_path.resolve()
    _validate_pf3_before_arm(pf3_path)
    print(f"[확인] 대상 PF3: {pf3_path.name} ({pf3_path.stat().st_size:,} bytes, PSP 헤더 정상)")

    slot = _prompt_slot(args.slot)
    style_name = _prompt_style_name(args.name, pf3_path)

    slot_tag = f"slot{slot}" if slot in (1, 2, 3) else "slotAuto"
    run_dir = LOGS_ROOT / f"{_stamp()}_{slot_tag}_{pf3_path.stem}"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "events.jsonl"
    done_event = threading.Event()
    closing = threading.Event()
    outcome = {"status": "TIMEOUT", "detail": ""}

    def on_event(event: dict) -> None:
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        kind = event.get("type")
        if kind == "compiler_hooks_resolved":
            vt = (event.get("vtableVerified") or {}).get("verified")
            print(f"[검증 통과] EdsCFParse 시그니처({event.get('resolver')}) + vtable={vt}", flush=True)
        elif kind == "target_pf3_opened":
            print(f"[감지] EOS Utility가 대상 PF3를 열었습니다: {Path(event.get('path', '')).name}", flush=True)
        elif kind == "compiler_input_captured":
            if event.get("input") == "cameraId":
                print(f"[감지] 카메라 ID: {event.get('cameraIdHex')}", flush=True)
            elif event.get("input") == "descriptor":
                print(f"[감지] 카메라 Descriptor: {event.get('size')} bytes", flush=True)
        elif kind == "compiler_validation_pass":
            v = event.get("validation") or {}
            print(
                f"[컴파일 성공] 경로={v.get('compilerPath')}, 크기={v.get('outputSize')}B, "
                f"dense17={v.get('dense17IndicesApplied')}, aux={v.get('auxiliaryApplied')}",
                flush=True,
            )
            print("  ▶ LUT 33^3 테이블 변환 검증 통과! 이제 EOS Utility 3 창에서 [OK]를 눌러 등록하세요.", flush=True)
        elif kind == "compiler_validation_failed":
            print(f"[안전 차단] 컴파일러 검증 실패: {event.get('reason')}", flush=True)
            outcome["status"] = "BLOCKED"
            outcome["detail"] = str(event.get("reason", ""))
            done_event.set()
        elif kind == "compiler_transport_match":
            print(f"[전송 검증] 컴파일러↔EDSDK 바이트 일치={event.get('exact')} ({event.get('size')}B, User Def.{event.get('slot')})", flush=True)
        elif kind == "registration_blocked":
            reason = str(event.get("reason", ""))
            if "did not exactly match" in reason:
                print("\n[안전 차단] 카메라 쓰기를 차단했습니다 (안전 가드는 계속 유지 중!).", flush=True)
                print("  → 원인: [준비 완료!] 전에 이미 선택해 둔 PF3이거나, 다른 PF3 파일이 선택되어 있습니다.", flush=True)
                print("  → 해결: EOS Utility 3 창에서 폴더 아이콘을 눌러 대상 PF3 파일을 '다시 선택'한 뒤", flush=True)
                print("          이 창에 [컴파일 성공]이 뜨면 [OK]를 누르세요.\n", flush=True)
            else:
                print(f"[안전 차단] 카메라 쓰기 전 차단됨: {reason}", flush=True)
                outcome["status"] = "BLOCKED"
                outcome["detail"] = reason
                done_event.set()
        elif kind == "install_success":
            print("\n==================================================================", flush=True)
            print(f"  [등록 성공!] User Def. {event.get('slot')} 슬롯에 '{event.get('styleName')}' LUT 등록 완료!", flush=True)
            print("  (0x00000115 제어 데이터 무변경 · 컴파일러 바이트 일치 확인 완료)", flush=True)
            print("==================================================================", flush=True)
            outcome["status"] = "SUCCESS"
            done_event.set()
        elif kind in {"install_error", "hook_error"}:
            msg = event.get("error") or event.get("reason") or str(event)
            print(f"[오류] {msg}", flush=True)
            outcome["status"] = "ERROR"
            outcome["detail"] = str(msg)
            done_event.set()
        elif kind == "frida_error":
            print(f"[Frida 오류] {event.get('error')}", flush=True)
        elif kind == "detached" and not closing.is_set():
            reason = str(event.get("reason", ""))
            print(f"[오류] EOS Utility 3와의 연결이 끊어졌습니다 (reason={reason}).", flush=True)
            outcome["status"] = "ERROR"
            outcome["detail"] = f"detached: {reason}"
            done_event.set()

    installer = EosRpInstaller(event_callback=on_event)
    try:
        _wait_for_eos_ready(installer, connect_timeout=args.connect_timeout)
        info = installer.prepare_and_arm(
            pf3_path=pf3_path,
            slot=slot,
            style_name=style_name,
            output_dir=run_dir,
            launch_eos=False,
        )
        slot_display = (
            f"User Def. {info['slot']} (참고 지정 · 실제 슬롯은 EOS Utility 3에서 선택)"
            if info.get("slot") in (1, 2, 3)
            else "EOS Utility 3에서 선택한 User Def. 1~3 탭 자동 감지"
        )
        print("\n==================================================================", flush=True)
        print("  [준비 완료!] 안전 가드가 활성화되었습니다.", flush=True)
        print(f"  - 파일 : {pf3_path.name}", flush=True)
        print(f"  - 슬롯 : {slot_display}", flush=True)
        print("  - 권장 : 카메라 본체의 현재 픽처 스타일은 [Standard]로 두세요.", flush=True)
        print("", flush=True)
        print("  ▶ 1) 이제 EOS Utility 3 창에서 위 PF3 파일을 선택하세요.", flush=True)
        print("       (이미 선택해 두셨다면 폴더 아이콘을 눌러 반드시 '다시 선택'하세요!)", flush=True)
        print("  ▶ 2) 이 창에 [컴파일 성공]이 뜬 것을 확인한 뒤 EOS Utility 3에서 [OK]를 누르세요.", flush=True)
        print("       (등록 완료 시 자동으로 무장 해제 및 종료됩니다. 취소: Ctrl+C)", flush=True)
        print("==================================================================", flush=True)

        deadline = time.monotonic() + float(args.wait_timeout)
        while time.monotonic() < deadline:
            if done_event.is_set():
                time.sleep(1.2)
                break
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\n[중단] 사용자가 취소했습니다. 안전하게 해제합니다.")
        outcome["status"] = "CANCELLED"
    finally:
        closing.set()
        installer.close()
        print(f"[정리 완료] EOS Utility 3에서 안전하게 detach 되었습니다.")
        print(f"[로그 위치] {run_dir}")

    if outcome["status"] == "SUCCESS":
        print("\n※ 안내: 다른 슬롯에 PF3를 하나 더 등록할 때는 EOS Utility 3를 한 번 껐다 켜고 진행하세요.")
        return 0
    if outcome["status"] == "TIMEOUT":
        print("\n[시간 초과] 대기 시간 동안 등록 시도가 감지되지 않아 자동 해제되었습니다.")
    return 1


def run_observe_mode(args: argparse.Namespace) -> int:
    print("==================================================================")
    print("  [읽기 전용 안전 관찰 모드] 변조 0바이트 · 카메라 쓰기 전면 차단")
    print("  ※ 처음 연결하는 기종(예: EOS R50 V)의 호환성/크기 확인 전용")
    print("==================================================================")

    run_dir = LOGS_ROOT / f"{_stamp()}_observe_only"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / "observe_events.jsonl"

    def on_event(event: dict) -> None:
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        kind = event.get("type")
        if kind == "compiler_hooks_resolved":
            vt = (event.get("vtableVerified") or {}).get("verified")
            print(f"[시그니처 확인] {event.get('resolver')} / vtableVerified={vt} / variants={event.get('variants')}")
        elif kind == "target_pf3_opened":
            print(f"[PF3 열림] {event.get('path')}")
        elif kind == "compiler_input_captured":
            if event.get("input") == "cameraId":
                print(f"[카메라 ID] {event.get('cameraIdHex')}")
            elif event.get("input") == "descriptor":
                print(f"[Descriptor] {event.get('size')} bytes")
        elif kind == "observe_compile_seen":
            size = event.get("size")
            path_name = event.get("compilerPath")
            note = KNOWN_SAFE_CARRIER_SIZES.get(size, "미검증 크기 — 쓰기 전 전문가/에이전트 확인 권장")
            print(f"[컴파일 관찰] 크기={size} bytes | 경로={path_name} | 판정: {note}")
        elif kind == "observe_registration_seen":
            print(
                f"[전송 관찰] User Def.{event.get('slot')} (inParam={event.get('inParam')}, "
                f"isUserDef={event.get('isUserDefSlot')}) | 크기={event.get('size')} bytes | 차단 예정={event.get('willBlock')}"
            )
        elif kind == "registration_blocked":
            print(f"[쓰기 차단 완료] 카메라에 0바이트 기록됨 ({event.get('reason')})")
        elif kind == "control115_seen":
            print(f"[0x00000115 관찰] slot={event.get('slot')}, size={event.get('size')}B (무변경)")
        elif kind == "hook_error":
            print(f"[훅 오류 — fail-closed] {event.get('component')}: {event.get('error')}")
        elif kind == "frida_error":
            print(f"[Frida 오류] {event.get('error')}")
        elif kind == "detached" and not closing.is_set():
            print(f"[오류] EOS Utility 3와의 연결이 끊어졌습니다 (reason={event.get('reason')}).")
            detached.set()

    closing = threading.Event()
    detached = threading.Event()
    installer = EosRpInstaller(
        event_callback=on_event,
        observe_only=True,
        block_writes_in_observe_only=True,
    )
    device = frida.get_local_device()
    installer.device = device
    exit_code = 0

    try:
        print("[대기 중] 실행 중인 EOS Utility 3.exe를 찾는 중...")
        target = None
        find_deadline = time.monotonic() + float(args.connect_timeout)
        while time.monotonic() < find_deadline:
            procs = device.enumerate_processes()
            target = next((p for p in procs if installer._candidate(p)), None)
            if target is not None:
                break
            time.sleep(0.5)
        if target is None:
            print("[실패] EOS Utility 3.exe가 실행되어 있지 않습니다. 먼저 [1. EOS Utility 3 직접 실행]을 열어 주세요.")
            return 1

        try:
            installer._attach(target)
        except Exception as exc:
            # Observe-only (write blocking) not confirmed: the installer has
            # already detached. Never print the "nothing is written" guidance.
            print(f"[실패 / 안전 차단] 읽기 전용(쓰기 차단) 모드를 확인하지 못해 연결을 해제했습니다: {exc}")
            print("  ▶ EOS Utility 3에서 [OK]를 누르지 마세요. 관찰을 진행하지 않고 종료합니다.")
            return 1
        print(f"\n[관찰 시작] EOS Utility 3.exe (PID {target.pid})에 읽기 전용으로 연결되었습니다.")
        print("  ▶ EOS Utility 3에서 PF3 파일을 선택하고 [등록(OK)]을 눌러 보세요.")
        print("  ▶ 카메라로 전송되기 직전에 자동 차단되므로 카메라에는 아무것도 기록되지 않습니다.")
        print("  ▶ 관찰이 끝나면 이 창에서 [Ctrl+C]를 눌러 안전하게 종료하세요.\n")

        deadline = time.monotonic() + float(args.wait_timeout)
        while time.monotonic() < deadline:
            if installer._failed.is_set():
                print(f"[중단] {installer._hook_error}")
                exit_code = 1
                break
            if detached.is_set():
                print("[중단] 연결이 끊어져 관찰을 종료합니다.")
                exit_code = 1
                break
            time.sleep(0.25)
    except KeyboardInterrupt:
        print("\n[종료] 관찰 모드를 종료합니다.")
    finally:
        closing.set()
        installer.close()
        print(f"[정리 완료] 안전하게 detach 되었습니다. 로그: {log_path}")
    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Canon PF3 (33^3 LUT) 카메라 안전 등록 CLI")
    parser.add_argument("--pf3", type=str, default=None, help="등록할 434,511-byte LUT PF3 파일 경로")
    parser.add_argument("--slot", type=int, default=None, choices=(0, 1, 2, 3), help="User Def. 슬롯 (0=자동, 1~3)")
    parser.add_argument("--name", type=str, default=None, help="스타일 이름 (영문/숫자)")
    parser.add_argument("--observe-only", action="store_true", help="읽기 전용 관찰 모드 (변조 0바이트 + 쓰기 차단)")
    parser.add_argument("--connect-timeout", type=float, default=120.0, help="EOS Utility 3 준비 대기 시간(초)")
    parser.add_argument("--wait-timeout", type=float, default=300.0, help="등록/관찰 최대 대기 시간(초)")
    args = parser.parse_args()

    try:
        if args.observe_only:
            return run_observe_mode(args)
        return run_register_mode(args)
    except Exception as exc:
        print(f"\n[실패 / 차단] {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
