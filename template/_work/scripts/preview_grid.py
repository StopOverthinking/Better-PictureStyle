"""Step 7: offline preview grid  Canon base (DPP4Lib) | target | LUT prediction | ΔE2000 heat map (0..10)
-> reports/preview_grid.png + reports/preview_stats.json

Predictions = the 12-bit LUT (cache/lut_table33.npy, or --lut=path.npy) applied tetrahedrally to the un-blurred DPP render.
NOTE: DPP4Lib ignores PF3 tables 0x40001070/71 (verified 'Case C'), so a real DPP render of the PF3 cannot be used
as a preview; check on the camera after registration.
Options: --lut=path.npy (or --lut path.npy); unknown options -> exit 2."""
import common, sys, json, argparse, numpy as np
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import data
from lutfit import apply_lut_tetra
from color import srgb_to_lab, de2000

try: FONT = ImageFont.truetype("C:/Windows/Fonts/malgun.ttf", 13)
except Exception: FONT = ImageFont.load_default()

def heat(de, vmax=10):
    t = np.clip(de / vmax, 0, 1); r = np.clip(1.5 * t, 0, 1); g = np.clip(1.5 - np.abs(2 * t - 1) * 1.5, 0, 1) * (t > 0.15); b = np.clip(1 - 2 * t, 0, 1)
    return (np.stack([r, g, b], -1) * 255).astype(np.uint8)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="preview_grid.py", allow_abbrev=False,
                                 description="offline preview grid -> reports/preview_grid.png + preview_stats.json")
    ap.add_argument("--lut", default=None, metavar="PATH.npy", help="33^3 LUT (default cache/lut_table33.npy)")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    LUT = np.load(Path(a.lut) if a.lut else common.LUT_PATH)
    lb = common.REPORTS / "lut_build.json"
    BASE = json.load(open(lb))["config"]["base"] if lb.exists() else "Standard"
    u8 = lambda a: (np.clip(a, 0, 1) * 255 + .5).astype(np.uint8)
    IMGS = common.require_baseline("preview_grid.py", BASE)
    TH = 300; rows = []; st = {}
    for img in IMGS:
        d = data.load(img, BASE, blur=0, need_target=False); v = d["valid"]
        pred = apply_lut_tetra(LUT, d["dpp"]); tgt = d["yT"]
        tiles = [u8(d["dpp"]), u8(pred)]; labels = [f"Canon {BASE} (DPP4Lib)", "LUT 예측"]
        if tgt is not None:
            labT = srgb_to_lab(tgt); de0 = de2000(srgb_to_lab(d["dpp"]), labT); de = de2000(srgb_to_lab(pred), labT)
            hm = heat(de); hm[~v] = (hm[~v] * 0.25).astype(np.uint8)
            st[img] = {"canon_vs_target_dE": round(float(de0[v].mean()), 2), "lut_vs_target_dE": round(float(de[v].mean()), 2)}
            tiles = [tiles[0], u8(tgt), tiles[1], hm]
            labels = [labels[0], f"목표 보정본 ({img}.tif)", f"LUT 예측  ΔE {st[img]['lut_vs_target_dE']:.2f}", "ΔE2000 히트맵 (0..10)"]
        ims = []
        for t, lab_ in zip(tiles, labels):
            im = Image.fromarray(t); sc = TH / max(im.size); im = im.resize((int(im.width * sc), int(im.height * sc)), Image.LANCZOS)
            can = Image.new("RGB", (TH, TH + 22), "white"); can.paste(im, ((TH - im.width) // 2, 22 + (TH - im.height) // 2))
            ImageDraw.Draw(can).text((4, 3), f"{img}  {lab_}", fill=(0, 0, 0), font=FONT); ims.append(can)
        row = Image.new("RGB", (len(ims) * (TH + 6), TH + 26), "white")
        for k, c in enumerate(ims): row.paste(c, (k * (TH + 6), 2))
        rows.append(row)
    sheet = Image.new("RGB", (max(r.width for r in rows), sum(r.height for r in rows)), "white"); y = 0
    for r in rows: sheet.paste(r, (0, y)); y += r.height
    common.REPORTS.mkdir(exist_ok=True)
    sheet.save(common.REPORTS / "preview_grid.png")
    json.dump(st, open(common.REPORTS / "preview_stats.json", "w"), indent=1)
    print(json.dumps(st, indent=1), "\n->", common.REPORTS / "preview_grid.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
