r"""Run the camera-registration tool's own pre-arm check on PF3 files (read-only, no frida / camera needed).
Usage: validate_for_camera.py <file.pf3> [...]
Extracts EXPECTED_LUT_PF3_SIZE + _validate_pf3_before_arm from
  D:\사진들\Canon_PF3_카메라등록\_scripts\register_pf3_cli.py
via AST (that module imports frida at top level, so it is never imported). Exit code 1 if any file fails."""
import ast, sys
from pathlib import Path

TOOL = Path(r"D:\사진들\Canon_PF3_카메라등록\_scripts\register_pf3_cli.py")
tree = ast.parse(TOOL.read_text(encoding="utf-8"))
keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name == "_validate_pf3_before_arm")
        or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "EXPECTED_LUT_PF3_SIZE" for t in n.targets))]
if len(keep) != 2: sys.exit(f"{TOOL} 에서 _validate_pf3_before_arm / EXPECTED_LUT_PF3_SIZE 를 찾지 못함")
ns = {"Path": Path}
exec(compile(ast.Module(body=keep, type_ignores=[]), str(TOOL), "exec"), ns)
bad = 0
for a in sys.argv[1:]:
    try:
        ns["_validate_pf3_before_arm"](Path(a)); print(f"[검증 통과] {a} ({Path(a).stat().st_size:,} B)")
    except Exception as ex:
        bad += 1; print(f"[실패] {a}: {ex}")
sys.exit(1 if bad or not sys.argv[1:] else 0)
