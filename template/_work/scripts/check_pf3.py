"""Validate PF3 files against the camera-registration LUT spec (read-only).
Usage: check_pf3.py <file.pf3> [...]      exit code 1 if any file fails. Without arguments the base template
(common.resolve_base_pf3: user base or runtime-generated base) is checked.

Spec (same rule as camera-register/_scripts/register_pf3_cli.py::_validate_pf3_before_arm, plus DLL checks):
  * size == 434,511 bytes, bytes[4:7] == b"PSP"
  * Canon EdsCFParse opens it; 0x40001070 / 0x40001071 are 12-bit 33^3 tables (header <HHH> = 12, 3, 33)
  * reports title, base style id (0x114), basic params (0x115), table monotonicity."""
import common, sys, json, struct, hashlib
from pathlib import Path
import numpy as np
import canon_engine as E
from pf3io import table_to_array
import model as PM

IDS = {v: k for k, v in E.PICTURE_STYLE_IDS.items()}
bad = 0
for arg in sys.argv[1:] or [str(common.resolve_base_pf3())]:
    p = Path(arg); r = {"file": str(p)}; errs = []
    if not p.is_file(): print(json.dumps({"file": str(p), "ok": False, "errors": ["not found"]}, ensure_ascii=False)); bad += 1; continue
    b = p.read_bytes(); r["size"] = len(b); r["sha256_16"] = hashlib.sha256(b).hexdigest()[:16]
    if len(b) != common.PF3_LUT_SIZE: errs.append(f"size {len(b):,} != {common.PF3_LUT_SIZE:,} (LUT PF3 규격 아님)")
    if b[4:7] != b"PSP": errs.append("PSP header missing")
    try:
        ins = E.inspect_pf3(common.EDS_DLL, p)
        for key, prop in (("table70", "0x40001070"), ("table", "0x40001071")):
            t = ins[key]; hdr = struct.unpack_from("<HHH", t, 0)
            if hdr != (12, 3, 33): errs.append(f"{prop} header {hdr} != (12,3,33)")
            E.validate_canon_table(t); r[f"{prop}_mono_violations"] = PM.mono_count(table_to_array(t))
        bid = int.from_bytes(ins["props"][0x114][:4], "little")
        r.update(title=ins["title"], base_id=hex(bid), base_style=IDS.get(bid, "?"), basic=ins["basic"])
    except Exception as ex:
        errs.append(f"Canon DLL check failed: {ex}")
    r["ok"] = not errs; r["errors"] = errs; bad += bool(errs)
    print(json.dumps(r, ensure_ascii=False, default=str))
sys.exit(1 if bad else 0)
