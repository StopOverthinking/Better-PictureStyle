"""Track A 사용자 표시 한국어 문구의 단일 출처 (docs/product-direction.md §3, §3.3).

규칙
- 앱 화면에 보이는 모든 문구는 이 모듈에서만 가져온다. UI 코드에 문자열을 직접 쓰지 않는다.
- 내부 기술 정보(16진수 ID, DLL·모듈 이름, 파일 크기·헤더·해시, 내부 경로, 예외 원문 등)를 넣지 않는다.
  app/tests/test_ui_privacy.py 가 이 모듈의 모든 문자열을 검사한다.
- 오류 메시지는 (무엇이 문제인지, 사용자가 할 일) 두 문장 튜플로 작성한다.
- 자리표시자는 str.format 형식({model}, {slot} 등)만 사용한다.

(이 docstring 은 개발자용이며 화면에 표시하지 않는다.)
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 앱 제목 · 단계 표시
# ---------------------------------------------------------------------------
APP = {
    "title": "Better Picture Style",
    "subtitle": "",
    "loading": "준비 중입니다. 잠시만 기다려 주세요.",
    "button_next": "다음",
    "button_back": "이전",
    "button_cancel": "취소",
    "button_close": "닫기",
    "button_ok": "OK",
    "button_retry": "다시 시도",
    "button_help": "도움말",
    "disabled_reason_prefix": "지금은 진행할 수 없습니다: {reason}",
    "already_running": "Better Picture Style 이 이미 실행 중입니다. 작업 표시줄에서 열려 있는 창을 확인해 주세요.",
    "startup_failed": (
        "프로그램을 시작하지 못했습니다. 프로그램 파일 일부가 없거나 손상되었을 수 있습니다. "
        "백신 프로그램이 파일을 격리했는지 확인한 뒤 프로그램을 다시 설치해 주세요."
    ),
}

STEPS = {
    "indicator": "{current} / {total} 단계: {title}",
    "total": 4,
    "titles": (
        "준비",
        "호환성 확인",
        "픽처스타일 선택 및 조정",
        "등록",
    ),
    # 상단 단계 표시의 상태 표기 (호환성 확인을 마쳤거나 건너뛴 경우)
    "done_mark": "✓",
    "skipped_badge": "건너뜀",
    "verified_tooltip": "이 카메라의 호환성 확인을 마쳤습니다.",
    "skipped_tooltip": "이미 확인된 카메라라 호환성 확인을 건너뛰었습니다.",
}

# ---------------------------------------------------------------------------
# 시작 화면 '준비' (카메라 연결 대기)
# ---------------------------------------------------------------------------
PREPARE = {
    "heading": "카메라 연결을 기다리고 있습니다",
    "instruction": "카메라를 USB로 연결하고 EOS Utility 3를 실행해 주세요.",
    "item_eu3_installed": "EOS Utility 3 설치",
    "item_camera": "카메라 연결",
    "item_eu3_running": "EOS Utility 3 실행",
    "value_ok": "확인됨",
    "value_checking": "확인 중",
    "value_waiting": "기다리는 중",
    "value_missing": "설치 필요",
    "value_multiple": "두 대 이상 연결됨",
    "hint_checking": "연결 상태를 확인하고 있습니다.",
    "hint_waiting": "카메라를 USB 케이블로 연결하고 카메라 전원을 켜 주세요. 연결되면 자동으로 다음 단계로 넘어갑니다.",
    "hint_needs_eu3": "카메라가 연결되었습니다. EOS Utility 3를 실행해 주세요.",
    "hint_eu3_missing": "EOS Utility 3 가 설치되어 있지 않습니다. Canon 공식 홈페이지에서 설치한 뒤 [다시 확인] 을 눌러 주세요.",
    "hint_multiple": "Canon 카메라가 두 대 이상 연결되어 있습니다. 등록할 카메라 한 대만 연결해 주세요.",
    "hint_ready": "{model} 이(가) 연결되었습니다. 호환성 확인으로 넘어갑니다.",
    "button_recheck": "다시 확인",
    "button_skip": "카메라 없이 미리보기 · 저장만 하기",
    "skip_note": "카메라 등록은 나중에 카메라를 연결한 뒤 할 수 있습니다.",
}

# ---------------------------------------------------------------------------
# '호환성 확인' 화면 (확인 진행 · 성공 · 건너뛰기 · 실패)
# ---------------------------------------------------------------------------
COMPAT_PAGE = {
    "camera_unknown": "카메라 확인 중",
    "firmware": "펌웨어 {firmware}",
    "checking_title": "호환성을 확인하고 있습니다",
    "steps_title": "EOS Utility 3 에서 차례대로 해 주세요",
    "action_steps": (
        "EOS Utility 3 에서 [카메라 설정] 을 엽니다.",
        "[픽처 스타일 파일 등록] 창을 엽니다.",
        "폴더 아이콘을 누르고 아무 .pf3 파일을 한 번 선택합니다. [OK] 는 누르지 않아도 됩니다.",
    ),
    "action_step_auto": "폴더 아이콘을 누르면 자동으로 확인됩니다. [OK] 는 누르지 않아도 됩니다.",
    "no_write_note": "이 확인 중에는 카메라에 아무것도 기록되지 않습니다.",
    "success_title": "이 카메라에 등록할 수 있습니다",
    "success_body": "호환성 확인을 마쳤습니다. 잠시 후 픽처스타일 선택 화면으로 이동합니다.",
    "skip_badge": "확인 건너뛰기",
    "skip_title": "이미 확인된 카메라입니다",
    "skip_body": "이미 호환성이 확인된 카메라입니다. 확인 단계를 건너뜁니다.",
    "record_note": "이전 확인 기록에 따른 결과입니다. 다시 확인하려면 [다시 확인] 을 눌러 주세요.",
    "button_go_now": "바로 이동",
    "button_recheck_force": "다시 확인하기",
    "button_retry": "다시 확인",
    "button_edit_only": "카메라 없이 편집만 하기",
}

# '픽처스타일 선택 및 조정' 화면 상단 안내 (카메라 없이 편집할 때만 표시)
EDITOR_BANNER = {
    "no_camera_title": "카메라 없이 편집하고 있습니다",
    "no_camera_body": "파일 조정과 저장은 할 수 있습니다. 카메라에 등록하려면 카메라를 연결해 주세요.",
    "button_connect": "카메라 연결하기",
    "status_tooltip": "눌러서 카메라 연결 상태를 다시 확인합니다.",
}

# ---------------------------------------------------------------------------
# 환경 · 카메라 연결 상태
# ---------------------------------------------------------------------------
ENVIRONMENT = {
    "checking": "Canon 소프트웨어를 확인하고 있습니다.",
    "canon_software_ok": "Canon 소프트웨어 확인됨",
    "eos_utility_missing": "EOS Utility 3 가 설치되어 있지 않습니다.",
    "eos_utility_missing_hint": "Canon 공식 홈페이지에서 EOS Utility 3 를 설치한 뒤 이 프로그램을 다시 실행해 주세요.",
    "canon_software_not_bundled": "이 프로그램은 Canon 소프트웨어를 포함하지 않으며, 이 컴퓨터에 설치된 Canon 소프트웨어를 사용합니다.",
    "save_only_available": "카메라 등록은 할 수 없지만, 파일 조정과 저장은 계속할 수 있습니다.",
}

CAMERA = {
    "waiting": "카메라를 USB 케이블로 연결하고 카메라 전원을 켜 주세요.",
    "not_connected": "카메라가 연결되지 않았습니다. USB 케이블과 카메라 전원을 확인하세요.",
    "connected": "{model} 이(가) 연결되었습니다",
    "disconnected_during_work": "카메라 연결이 끊어졌습니다. 케이블을 다시 연결한 뒤 처음부터 진행해 주세요.",
    "busy_other_program": "다른 프로그램이 카메라를 사용하고 있습니다.",
}

# ---------------------------------------------------------------------------
# 호환성 확인 (읽기 전용 · fail-closed)
# ---------------------------------------------------------------------------
COMPAT = {
    "checking": "이 카메라에 등록할 수 있는지 확인하고 있습니다.",
    "compatible": "이 카메라에 등록할 수 있습니다",
    "incompatible": "이 카메라 환경은 아직 지원되지 않습니다",
    "incompatible_detail": "안전을 위해 카메라 등록은 막아 두었습니다. 파일 조정과 저장은 계속할 수 있습니다.",
    "unknown": "이 카메라에 등록할 수 있는지 확인하지 못했습니다",
    "unknown_detail": "확실하지 않은 상태에서는 등록하지 않습니다. 카메라를 다시 연결한 뒤 다시 확인해 주세요.",
    "button_recheck": "호환성 다시 확인",
    "register_blocked_reason": "호환성 확인을 통과한 카메라에만 등록할 수 있습니다.",
    "register_blocked_checking": "호환성을 확인하는 중입니다. 확인이 끝나면 등록할 수 있습니다.",
    "cached": "이전에 확인된 환경이라 검사를 건너뛰었습니다.",
    "status_checking": "확인 중",
    "status_unknown": "확인 필요",
    "status_incompatible": "지원 안 됨",
    "button_cancel_check": "확인 취소",
    "button_dismiss": "닫기",
    "cached_short": "이전에 확인된 환경",
    "cancelling": "확인을 취소하고 있습니다.",
    "check_needs_action": "EOS Utility 3 에서 해 주실 일이 있습니다",
    # 진행 단계별 안내 (읽기 전용 확인 · 카메라에는 아무것도 기록하지 않음)
    "phase_detecting": "연결된 카메라와 EOS Utility 3 를 확인하고 있습니다.",
    "phase_checking": "이 카메라에 등록할 수 있는지 확인하고 있습니다.",
    "phase_connecting": "EOS Utility 3 와 연결하고 있습니다. 이 확인은 카메라에 아무것도 기록하지 않습니다.",
    "phase_open_window": (
        "EOS Utility 3 에서 [카메라 설정] 의 [픽처 스타일 파일 등록] 창을 열어 주세요. "
        "준비되면 자동으로 다음 안내로 넘어갑니다. "
        "잠시 기다려도 넘어가지 않으면 폴더 아이콘으로 아무 .pf3 파일을 하나 선택해 주세요."
    ),
    "phase_select_file": (
        "[픽처 스타일 파일 등록] 창에서 폴더 아이콘을 누르고 아무 .pf3 파일을 한 번 선택해 주세요. "
        "[OK] 는 누르지 않아도 되며, 이 확인 중에는 카메라에 아무것도 기록되지 않습니다."
    ),
    "phase_select_file_auto": (
        "[픽처 스타일 파일 등록] 창에서 폴더 아이콘을 누르면 자동으로 확인됩니다. "
        "[OK] 는 누르지 않아도 되며, 이 확인 중에는 카메라에 아무것도 기록되지 않습니다."
    ),
    "phase_wait_note": "확인이 끝날 때까지 몇 분 정도 기다릴 수 있습니다. 언제든 [확인 취소] 를 누를 수 있습니다.",
}

# ---------------------------------------------------------------------------
# 파일 선택 · 확인
# ---------------------------------------------------------------------------
FILE = {
    "drop_hint": "픽처 스타일 파일(.pf3) 또는 LUT 파일(.cube)을 여기에 끌어다 놓으세요",
    "button_open": "파일 선택",
    "dialog_title": "픽처 스타일 파일 선택",
    "dialog_filter": "픽처 스타일 · LUT 파일 (*.pf3 *.cube)",
    "checking": "파일을 확인하고 있습니다.",
    "pf3_valid": "정상적인 픽처 스타일 파일입니다",
    "pf3_invalid": "이 파일은 사용할 수 없습니다 (파일이 손상되었거나 지원하지 않는 형식)",
    "status_ok": "정상",
    "status_unusable": "사용할 수 없음",
    "style_name_label": "스타일 이름: {name}",
    "style_name_edit_label": "스타일 이름",
    "style_name_rule": "영문 · 숫자 · 기호로 31자까지 입력할 수 있습니다.",
    "style_name_invalid": "스타일 이름에는 영문 · 숫자 · 기호만 31자까지 쓸 수 있습니다.",
    "cube_warning": "일반 .cube 파일은 카메라 색공간 보정이 없어 원본과 색감이 다를 수 있으며, Log용 LUT는 색이 깨질 수 있습니다.",
    "cube_warning_dismiss": "알겠습니다",
    "no_file_selected": "아직 선택한 파일이 없습니다.",
}

# ---------------------------------------------------------------------------
# 참고 미리보기
# ---------------------------------------------------------------------------
PREVIEW = {
    "notice": "참고용 미리보기",
    "samples": ("인물", "풍경", "실내"),
    "button_open_image": "내 사진 불러오기 (JPEG · PNG)",
    "image_filter": "사진 파일 (*.jpg *.jpeg *.png)",
    "toggle_before": "적용 전",
    "toggle_after": "적용 후",
    "toggle_label": "전후 비교",
    "rendering": "미리보기를 만들고 있습니다.",
}

# ---------------------------------------------------------------------------
# 간편 조정 4종 · 저장
# ---------------------------------------------------------------------------
ADJUST = {
    "section_title": "간편 조정",
    "strength": "강도",
    "brightness": "밝기",
    "contrast": "대비",
    "saturation": "채도",
    "reset": "초기화",
    "strength_value": "{value}%",
    "signed_value": "{value:+d}",
    "button_save": "수정본 PF3 파일로 저장",
    "save_dialog_title": "수정본 저장",
    "save_filter": "픽처 스타일 파일 (*.pf3)",
    "saving": "파일을 저장하고 있습니다.",
    "saved": "저장했습니다: {file_name}",
    "save_without_camera_note": "카메라가 연결되지 않아도 파일은 저장할 수 있습니다.",
}

# ---------------------------------------------------------------------------
# 카메라 등록 (EOS Utility 3 경유)
# ---------------------------------------------------------------------------
REGISTER = {
    "dialog_title": "카메라에 등록",
    "slot_prompt": "등록할 사용자 정의 슬롯을 고르세요",
    "slot_names": ("사용자 정의 1", "사용자 정의 2", "사용자 정의 3"),
    "slot_target": "{slot} 에 등록합니다",
    "slot_target_hint": "EOS Utility 3 에서도 같은 번호의 [사용자 설정 {number}] 탭을 골라 주세요.",
    "precheck_title": "등록 전에 확인해 주세요",
    "precheck_standard": "카메라의 현재 픽처 스타일을 [표준(Standard)] 으로 두는 것을 권장합니다.",
    "precheck_overwrite": "선택한 슬롯에 이미 등록된 스타일은 새 스타일로 바뀝니다.",
    "precheck_do_not_unplug": "등록이 끝날 때까지 케이블을 뽑거나 카메라를 끄지 마세요.",
    "precheck_confirm": "위 내용을 확인했습니다",
    # 3단계 안내. {number} 는 고른 슬롯 번호(1~3)로 채운다.
    "guide_steps": (
        "1단계: EOS Utility 3 에서 [픽처 스타일 파일 등록] 창을 열고 [사용자 설정 {number}] 탭의 폴더 아이콘을 클릭하세요. (파일이 자동으로 입력됩니다)",
        "2단계: 앱이 파일 준비를 자동으로 확인했습니다. EOS Utility 3 에서 [확인] 을 누르세요.",
        "3단계: 등록이 끝났습니다.",
    ),
    "autofill_waiting": "폴더 아이콘을 누르면 파일 선택 창에 준비된 파일이 자동으로 입력됩니다.",
    "autofill_done": "준비된 파일을 자동으로 입력했습니다.",
    "autofill_manual": "자동 입력이 되지 않았습니다. 아래 [파일 위치 복사] 를 누르고 파일 선택 창의 [파일 이름] 칸에 붙여 넣은 뒤 [열기] 를 눌러 주세요.",
    "autofill_preload_failed": "등록 창 준비가 늦어지고 있습니다. 폴더 아이콘으로 아래 준비된 파일을 한 번 선택하면 준비가 끝납니다.",
    "slot_mismatch": "선택한 {requested} 이(가) 아니라 {actual} 에 등록되었습니다. EOS Utility 3 에서 다른 탭이 골라져 있었을 수 있으니, 필요하면 아래 [원래대로 되돌리는 방법] 을 참고해 주세요.",
    "verifying": "등록할 파일이 올바른지 확인하고 있습니다.",
    "verified": "등록할 파일 확인을 마쳤습니다.",
    "in_progress": "등록 중입니다. 케이블을 뽑거나 카메라를 끄지 마세요.",
    "done": "카메라 메뉴 > 픽처 스타일 > {slot} 에서 선택하세요",
    "rollback_title": "원래대로 되돌리는 방법",
    "rollback_guide": (
        "카메라 메뉴에서 해당 사용자 정의 슬롯을 기본 픽처 스타일로 다시 지정할 수 있습니다.",
        "카메라 메뉴 > 픽처 스타일 > 해당 사용자 정의 슬롯에서 [상세 설정] 을 엽니다.",
        "픽처 스타일 항목을 [표준] 등 기본 스타일로 바꾸면 원래 상태로 돌아갑니다.",
    ),
    "pc_software_note": "이 스타일은 카메라용으로 만들어졌으며, PC 현상 소프트웨어(DPP 등)에서는 같은 색이 보장되지 않습니다.",
    "no_shooting_note": "이 프로그램은 사진을 찍지 않습니다. 결과는 카메라로 직접 촬영해 확인해 주세요.",
    "prepared_file_hint": "자동 입력이 안 되면 직접 고를 수 있습니다.",
    "button_copy_location": "파일 위치 복사",
    "copy_location_done": "파일 위치를 복사했습니다. EOS Utility 3 의 파일 선택 창에서 [파일 이름] 칸에 붙여 넣고 [열기] 를 누르세요.",
    "button_open_folder": "폴더 열기",
}

# ---------------------------------------------------------------------------
# 환경 정보(접이식) · 문제 신고용 파일
# ---------------------------------------------------------------------------
ENV_INFO = {
    "section_title": "환경 정보",
    "show": "환경 정보 보기",
    "hide": "환경 정보 숨기기",
    "camera_model": "카메라 모델",
    "firmware_version": "펌웨어 버전",
    "eos_utility_version": "EOS Utility 버전",
    "unknown_value": "알 수 없음",
    "not_connected_value": "연결 안 됨",
}

DIAGNOSTICS = {
    "button": "문제 신고용 파일 만들기",
    "description": "개인 정보를 지운 확인용 파일을 만듭니다. 파일은 자동으로 전송되지 않습니다.",
    "creating": "문제 신고용 파일을 만들고 있습니다.",
    "created": "문제 신고용 파일을 만들었습니다: {file_name}",
}

CREDITS = {
    "button": "오픈소스 · 출처",
    "tooltip": "이 앱의 기반 프로젝트와 오픈소스 고지를 봅니다.",
    "dialog_title": "오픈소스 · 출처",
    "heading": "출처 및 오픈소스 고지",
    "based_on": (
        "이 앱의 카메라 연결 및 픽처 스타일 처리 기능 일부는 "
        "LvClFER/Lut-to-Canon-Picture-Style (Style Studio) 프로젝트를 기반으로 합니다. "
        "원작자 LvClFER 님께 감사드립니다."
    ),
    "project_link_label": "원본 프로젝트 보기",
    "project_url": "https://github.com/LvClFER/Lut-to-Canon-Picture-Style",
    "open_source": (
        "이 앱은 여러 오픈소스 소프트웨어를 사용하며, 각 소프트웨어는 고유한 라이선스를 따릅니다. "
        "전체 출처와 라이선스 목록은 함께 제공되는 오픈소스 고지 문서에서 확인할 수 있습니다."
    ),
    "author_request": "원작자께서 출처 표기 방식 변경이나 사용 중단을 요청하시면 즉시 그에 따르겠습니다.",
    "button_open_notices": "전체 고지 문서 보기",
}

# ---------------------------------------------------------------------------
# 오류 메시지 사전: (무엇이 문제인지, 사용자가 할 일) 두 문장
# ---------------------------------------------------------------------------
ERRORS = {
    "eos_utility_missing": (
        "EOS Utility 3 가 이 컴퓨터에 설치되어 있지 않습니다.",
        "Canon 공식 홈페이지에서 EOS Utility 3 를 설치한 뒤 프로그램을 다시 실행해 주세요.",
    ),
    "canon_software_unusable": (
        "설치된 EOS Utility 3 버전에서는 안전한 카메라 등록을 보장할 수 없습니다.",
        "동작이 확인된 EOS Utility 3 (예: 3.21.11.2) 버전을 설치한 뒤 다시 시도해 주세요.",
    ),
    "camera_not_connected": (
        "카메라가 연결되지 않았습니다.",
        "USB 케이블과 카메라 전원을 확인해 주세요.",
    ),
    "camera_disconnected": (
        "작업 중에 카메라 연결이 끊어졌습니다.",
        "케이블을 다시 연결하고 카메라를 켠 뒤 처음부터 다시 진행해 주세요.",
    ),
    "camera_busy": (
        "다른 프로그램이 카메라를 사용하고 있습니다.",
        "EOS Utility 등 카메라를 사용하는 다른 프로그램을 닫은 뒤 다시 시도해 주세요.",
    ),
    "compat_incompatible": (
        "이 카메라 환경은 아직 지원되지 않습니다.",
        "카메라 등록 대신 수정본 파일 저장은 계속할 수 있습니다.",
    ),
    "compat_unknown": (
        "이 카메라에 등록할 수 있는지 확인하지 못했습니다.",
        "카메라를 다시 연결한 뒤 [호환성 다시 확인] 을 눌러 주세요.",
    ),
    "pf3_invalid": (
        "이 파일은 사용할 수 없습니다.",
        "파일이 손상되지 않았는지 확인하거나 다른 픽처 스타일 파일을 선택해 주세요.",
    ),
    "pf3_unreadable": (
        "파일을 열지 못했습니다.",
        "파일이 다른 프로그램에서 열려 있지 않은지 확인한 뒤 다시 선택해 주세요.",
    ),
    "file_not_found": (
        "선택한 파일을 찾을 수 없습니다.",
        "파일이 옮겨지거나 지워지지 않았는지 확인한 뒤 다시 선택해 주세요.",
    ),
    "unsupported_file_type": (
        "지원하지 않는 파일 형식입니다.",
        "확장자가 .pf3 또는 .cube 인 파일을 선택해 주세요.",
    ),
    "cube_invalid": (
        "이 LUT 파일을 읽을 수 없습니다.",
        "3D LUT 형식의 .cube 파일인지 확인한 뒤 다시 선택해 주세요.",
    ),
    "image_unreadable": (
        "이 사진을 불러오지 못했습니다.",
        "JPEG 또는 PNG 형식의 다른 사진을 선택해 주세요.",
    ),
    "style_name_invalid": (
        "스타일 이름에 쓸 수 없는 글자가 들어 있습니다.",
        "영문 · 숫자 · 기호만 사용해 31자 이내로 입력해 주세요.",
    ),
    "save_failed": (
        "수정본 파일을 저장하지 못했습니다.",
        "다른 폴더를 선택하거나 잠시 후 다시 저장해 주세요.",
    ),
    "save_location_unwritable": (
        "선택한 폴더에 파일을 저장할 수 없습니다.",
        "문서 폴더처럼 쓰기 가능한 다른 폴더를 선택해 주세요.",
    ),
    "disk_full": (
        "저장 공간이 부족합니다.",
        "필요 없는 파일을 정리한 뒤 다시 저장해 주세요.",
    ),
    "register_failed": (
        "카메라 등록을 마치지 못했습니다.",
        "케이블 연결을 확인하고 [원래대로 되돌리는 방법] 을 참고한 뒤 다시 시도해 주세요.",
    ),
    "register_verify_failed": (
        "등록할 파일을 확인하는 중 문제가 발견되었습니다.",
        "안전을 위해 등록을 멈췄으니 파일을 다시 선택한 뒤 진행해 주세요.",
    ),
    "eos_utility_not_running": (
        "EOS Utility 3 가 실행되고 있지 않습니다.",
        "카메라를 연결하고 EOS Utility 3 를 실행한 뒤 [호환성 다시 확인] 을 눌러 주세요.",
    ),
    "eos_utility_not_ready": (
        "EOS Utility 3 의 픽처 스타일 파일 등록 창이 열리지 않았습니다.",
        "EOS Utility 3 의 [카메라 설정] 에서 [픽처 스타일 파일 등록] 창을 연 뒤 다시 시도해 주세요.",
    ),
    "compat_observe_timeout": (
        "정해진 시간 안에 EOS Utility 3 에서 파일 선택이 확인되지 않았습니다.",
        "[호환성 다시 확인] 을 누르고 안내에 따라 등록 창에서 .pf3 파일을 선택해 주세요.",
    ),
    "compat_cancelled": (
        "호환성 확인을 취소했습니다.",
        "준비가 되면 [호환성 다시 확인] 을 눌러 주세요.",
    ),
    "camera_multiple": (
        "Canon 카메라가 두 대 이상 연결되어 있습니다.",
        "등록할 카메라 한 대만 연결한 뒤 [호환성 다시 확인] 을 눌러 주세요.",
    ),
    "camera_info_unreadable": (
        "카메라의 펌웨어 정보를 읽지 못했습니다.",
        "카메라 전원을 껐다 켜고 케이블을 다시 연결한 뒤 [호환성 다시 확인] 을 눌러 주세요.",
    ),
    "notices_unavailable": (
        "오픈소스 고지 문서를 열지 못했습니다.",
        "잠시 후 다시 시도하거나, 앱을 받은 배포 페이지에서 고지 문서를 확인해 주세요.",
    ),
    "diagnostics_failed": (
        "문제 신고용 파일을 만들지 못했습니다.",
        "다른 폴더를 선택한 뒤 다시 시도해 주세요.",
    ),
    "register_outcome_unknown": (
        "EOS Utility 3 가 카메라에 기록하는 도중 응답이 끊겨 등록 여부를 확인하지 못했습니다.",
        "카메라 메뉴의 픽처 스타일에서 사용자 정의(User Def.) 슬롯을 열어 등록되었는지 확인한 뒤, 필요하면 다시 시도해 주세요.",
    ),
    "register_wait_timeout": (
        "정해진 시간 안에 EOS Utility 3 에서 등록 진행이 확인되지 않아 등록을 멈췄습니다.",
        "EOS Utility 3 의 등록 창을 닫았다가 다시 연 뒤 처음부터 다시 진행해 주세요.",
    ),
    "register_hook_error": (
        "EOS Utility 3 와의 연결에서 안전 확인 기능에 문제가 생겨 등록을 멈췄습니다.",
        "EOS Utility 3 를 다시 실행한 뒤 처음부터 다시 진행해 주세요.",
    ),
    "eos_utility_attach_failed": (
        "실행 중인 EOS Utility 3 에 연결하지 못했습니다.",
        "EOS Utility 3 를 관리자 권한 없이 다시 실행하고 보안 프로그램이 차단하지 않는지 확인한 뒤 다시 시도해 주세요.",
    ),
    "unexpected": (
        "예상하지 못한 문제가 생겼습니다.",
        "프로그램을 다시 실행해 보고, 계속되면 [문제 신고용 파일 만들기] 로 만든 파일을 보내 주세요.",
    ),
}


def error_message(code: str) -> str:
    """오류 코드를 화면 표시용 두 문장으로 변환한다. 모르는 코드는 일반 오류 문구로 대체한다."""
    what, todo = ERRORS.get(code, ERRORS["unexpected"])
    return f"{what} {todo}"


def step_indicator(index: int) -> str:
    """index: 1부터 시작하는 단계 번호."""
    titles = STEPS["titles"]
    return STEPS["indicator"].format(current=index, total=len(titles), title=titles[index - 1])
