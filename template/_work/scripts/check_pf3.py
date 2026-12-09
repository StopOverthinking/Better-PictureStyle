"""Validate PF3 files against the camera-registration LUT spec (read-only).
Usage: check_pf3.py <file.pf3> [...]      exit code 1 if any file fails. Without arguments the base template
(common.resolve_base_pf3: user base or runtime-generated base) is checked.

Spec (same rule as camera-register/_scripts/register_pf3_cli.py::_validate_pf3_before_arm, plus DLL checks):
  * size == 434,511 bytes, bytes[4:7] == b"PSP"
  * Canon EdsCFParse opens it; 0x40001070 / 0x40001071 are 12-bit 33^3 tables (header <HHH> = 12, 3, 33)
  * both tables own-channel monotone (0 violations, AGENTS.md §1) and base style id (0x114) is a known Canon
    Picture Style id (canon_engine.PICTURE_STYLE_IDS); title and basic params (0x115) are reported."""
import common, sys, json, struct, hashlib, argparse
from pathlib import Path

TABLE_PROPS = (("table70", "0x40001070"), ("table", "0x40001071"))


def gate_errors(size, header, table_headers, mono, base_id, known_ids):
    """Pure gate decision -> list of error strings (empty = pass).
    size: file size; header: bytes[4:7]; table_headers: {prop: (bits, ch, n)}; mono: {prop: {"R": n, ...}};
    base_id: int or None (unreadable); known_ids: iterable of valid Picture Style ids."""
    errs = []
    if size != common.PF3_LUT_SIZE: errs.append(f"size {size:,} != {common.PF3_LUT_SIZE:,} (LUT PF3 규격 아님)")
    if header != b"PSP": errs.append("PSP header missing")
    for prop, hdr in table_headers.items():
        if tuple(hdr) != (12, 3, 33): errs.append(f"{prop} header {tuple(hdr)} != (12,3,33)")
    for prop, m in mono.items():
        n = sum(int(v) for v in m.values())
        if n: errs.append(f"{prop} monotonicity violations {n} {dict(m)} (채널별 단조 위반)")
    if base_id is not None and base_id not in set(known_ids):
        errs.append(f"base style id {hex(base_id)} 는 알려진 Canon 픽처 스타일 id 가 아닙니다 "
                    f"({', '.join(hex(i) for i in sorted(set(known_ids)))})")
    return errs


def check_file(p):
    """Result dict for one file (uses the installed Canon EdsCFParse.dll)."""
    import canon_engine as E
    from pf3io import table_to_array
    import model as PM
    ids = {v: k for k, v in E.PICTURE_STYLE_IDS.items()}
    p = Path(p); r = {"file": str(p)}
    if not p.is_file():
        return {"file": str(p), "ok": False, "errors": ["not found"]}
    b = p.read_bytes(); r["size"] = len(b); r["sha256_16"] = hashlib.sha256(b).hexdigest()[:16]
    hdrs, mono, bid, errs = {}, {}, None, []
    try:
        ins = E.inspect_pf3(common.EDS_DLL, p)
        for key, prop in TABLE_PROPS:
            t = ins[key]; hdrs[prop] = struct.unpack_from("<HHH", t, 0)
            E.validate_canon_table(t); mono[prop] = r[f"{prop}_mono_violations"] = PM.mono_count(table_to_array(t))
        bid = int.from_bytes(ins["props"][0x114][:4], "little")
        r.update(title=ins["title"], base_id=hex(bid), base_style=ids.get(bid, "?"), basic=ins["basic"])
    except Exception as ex:
        errs.append(f"Canon DLL check failed: {ex}")
    errs = gate_errors(len(b), b[4:7], hdrs, mono, bid, ids) + errs
    r["ok"] = not errs; r["errors"] = errs
    return r


def main(argv=None):
    ap = argparse.ArgumentParser(prog="check_pf3.py", allow_abbrev=False,
                                 description="validate LUT PF3 files (read-only); no file = base template")
    ap.add_argument("files", nargs="*", metavar="FILE.pf3")
    a = ap.parse_args(argv)
    bad = 0
    for arg in a.files or [str(common.resolve_base_pf3())]:
        r = check_file(arg); bad += not r["ok"]
        print(json.dumps(r, ensure_ascii=False, default=str))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
