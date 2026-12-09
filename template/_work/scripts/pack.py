"""Step 8 (optional): copy the built PF3 files to  <template root>/<NAME>_PF3_Pack/  (copies only; sources stay in _work/pf3).
Every copy is verified byte-identical (SHA256) and re-validated through Canon EdsCFParse.
Usage: pack.py [--name NAME]   -> reports/pack_manifest.json
  --name=NAME and --name NAME both work; the name is checked with common.style_name_error (unknown options -> exit 2)."""
import common, sys, json, shutil, hashlib, argparse
from pathlib import Path


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="pack.py", allow_abbrev=False,
                                 description="copy pf3/<NAME>_LUT.pf3 (+ _Native) to template/<NAME>_PF3_Pack/")
    ap.add_argument("--name", default=None, help="style name (default env PF3_STYLE_NAME / NewStyle)")
    a = ap.parse_args(argv)
    if a.name is None:
        a.name = common.STYLE_NAME
    err = common.style_name_error(a.name)
    if err:
        ap.error(f"--name: {err}")
    return a


def main(argv=None):
    a = parse_args(argv)
    import canon_engine as E
    from pf3io import table_to_array
    import model as PM
    NAME = a.name
    PACK = common.ROOT / f"{NAME}_PF3_Pack"
    sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
    srcs = [(f"01_{NAME}_LUT.pf3", common.PF3_DIR / f"{NAME}_LUT.pf3"), (f"02_{NAME}_Native.pf3", common.PF3_DIR / f"{NAME}_Native.pf3")]
    srcs = [(r, s) for r, s in srcs if s.exists()]
    if not srcs: sys.exit(f"pf3/{NAME}_LUT.pf3 없음 -> build_pf3.py --name={NAME} 먼저 실행")
    PACK.mkdir(parents=True, exist_ok=True); rep = {}
    for rel, src in srcs:
        dst = PACK / rel; shutil.copyfile(src, dst)
        ins = E.inspect_pf3(common.EDS_DLL, dst); E.validate_canon_table(ins["table"]); E.validate_canon_table(ins["table70"])
        rep[rel] = {"source": str(src.relative_to(common.WORK)), "size": dst.stat().st_size, "sha256": sha(dst), "identical_to_source": sha(dst) == sha(src),
                    "title": ins["title"], "base_id": ins["props"][0x114].hex(), "basic": ins["basic"], "psp_header": dst.read_bytes()[4:7].decode(),
                    "registration_tool_ok": dst.stat().st_size == common.PF3_LUT_SIZE,
                    "monotone_violations_0x70": sum(PM.mono_count(table_to_array(ins["table70"])).values())}
        print(rel, json.dumps(rep[rel]), flush=True)
    json.dump(rep, open(common.REPORTS / "pack_manifest.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print("->", PACK)
    return 0


if __name__ == "__main__":
    sys.exit(main())
