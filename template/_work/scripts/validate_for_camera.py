r"""Run the camera-registration pre-arm check on PF3 files (read-only, no frida / camera needed).
Usage: validate_for_camera.py <file.pf3> [...]

Resolution order for the validator:
  1. Environment variable CANON_REGISTER_CLI (explicit path to register_pf3_cli.py)
  2. Repo-relative camera-register/_scripts/register_pf3_cli.py (AST extraction; frida is never imported)
  3. Built-in equivalent contract check (used when Track B is deployed standalone without camera-register/)

Exit code 1 if any file fails or no files are passed."""
import ast
import os
import sys
from pathlib import Path

import common

EXPECTED_LUT_PF3_SIZE = common.PF3_LUT_SIZE


def _builtin_validate_pf3_before_arm(pf3_path: Path) -> None:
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


def _load_validator():
    env_cli = os.environ.get("CANON_REGISTER_CLI", "").strip()
    tool = Path(env_cli).expanduser() if env_cli else common.discover_register_cli()
    if tool is None:
        return _builtin_validate_pf3_before_arm, "builtin-spec"
    if not tool.is_file():
        if env_cli:
            sys.exit(f"CANON_REGISTER_CLI 경로가 존재하지 않습니다: {tool}")
        return _builtin_validate_pf3_before_arm, "builtin-spec"
    tree = ast.parse(tool.read_text(encoding="utf-8"))
    keep = [
        n for n in tree.body
        if (isinstance(n, ast.FunctionDef) and n.name == "_validate_pf3_before_arm")
        or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "EXPECTED_LUT_PF3_SIZE" for t in n.targets))
    ]
    if len(keep) != 2:
        sys.exit(f"{tool} 에서 _validate_pf3_before_arm / EXPECTED_LUT_PF3_SIZE 를 찾지 못함")
    ns = {"Path": Path}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(tool), "exec"), ns)
    return ns["_validate_pf3_before_arm"], str(tool)


def validate_paths(paths):
    validator, source = _load_validator()
    bad = 0
    for a in paths:
        try:
            p = Path(a)
            validator(p)
            print(f"[검증 통과] {a} ({p.stat().st_size:,} B) [{source}]")
        except Exception as ex:
            bad += 1
            print(f"[실패] {a}: {ex}")
    return 1 if bad or not paths else 0


if __name__ == "__main__":
    sys.exit(validate_paths(sys.argv[1:]))
