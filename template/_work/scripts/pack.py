"""Step 8 (optional): copy the built PF3 files to  <template root>/<NAME>_PF3_Pack/  (copies only; sources stay in _work/pf3).
Every copy is verified byte-identical (SHA256) and re-validated through Canon EdsCFParse.
Usage: pack.py [--name NAME]   -> reports/pack_manifest.json"""
import common, sys, json, shutil, hashlib
from pathlib import Path
import canon_engine as E
from pf3io import table_to_array
import model as PM

opt = {a.split("=")[0]: (a.split("=")[1] if "=" in a else "") for a in sys.argv[1:]}
NAME = opt.get("--name") or common.STYLE_NAME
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
