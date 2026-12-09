"""Baseline (once per RAW, preset-independent): render the user's Canon RAWs with DPP4Lib -> renders/<ID>_<Style>.png
Usage:
  render_bases.py                                   every RAW in template/ that still lacks a render (Standard,Neutral,Faithful)
  render_bases.py --all [Styles] [--force]          every RAW in template/ (one child process per image)
  render_bases.py <ID> [Standard,Neutral,Faithful] ["ab:gm,ab:gm"]   one image (+ optional WB shifts)
DPP4Lib may crash on bad inputs, so each image is rendered in its own process."""
import common, sys, json, time, subprocess

DEFAULT_STYLES = "Standard,Neutral,Faithful"


def render_one(img, styles, shifts):
    import numpy as np
    from PIL import Image
    from dpp import Dpp
    if not common.raw(img).is_file():
        sys.exit(f"{common.raw(img).name} 없음 (template/ 의 RAW: {', '.join(common.IMAGES) or '없음'})")
    W, H = common.render_size(img)
    outdir = common.RENDERS; outdir.mkdir(exist_ok=True)
    d = Dpp("NS.ICC"); log = []
    try:
        for st in styles:
            for ab, gm in ([(0.0, 0.0)] + shifts):
                t = time.time()
                s = {"style": st, "wb": "As Shot", "exposure": 0.0, "contrast": 0, "saturation": 0, "color_tone": 0,
                     "sharp_strength": 0, "wb_ab_shift": ab, "wb_gm_shift": gm}
                a = d.render_arr(common.raw(img), s, W, H)
                tag = f"{img}_{st}" + ("" if (ab, gm) == (0, 0) else f"_ab{ab:+g}_gm{gm:+g}")
                Image.fromarray(a).save(outdir / f"{tag}.png")
                log.append({"tag": tag, "size": [W, H], "sec": round(time.time() - t, 1),
                            "mean": [round(float(x), 2) for x in a.reshape(-1, 3).mean(0)],
                            "clip_hi_any": float((a.max(-1) >= 255).mean()), "clip_lo_any": float((a.min(-1) <= 0).mean())})
                print("R", json.dumps(log[-1])); sys.stdout.flush()
    finally:
        d.shutdown()


def render_all(styles, force=False):
    imgs = common.require_images("render_bases.py")
    todo = [i for i in imgs if force or any(not common.render_png(i, st).exists() for st in styles.split(","))]
    if not todo:
        print(f"renders/ 준비 완료 ({len(imgs)}장, {styles}) - 다시 만들려면 --force"); return 0
    failed = []
    for i in todo:
        print(f"== {i} ({common.raw(i).name}) {styles}", flush=True)
        rc = subprocess.call([sys.executable, __file__, i, styles])
        if rc: failed.append(i)
    if failed:
        print("FAILED:", ", ".join(failed)); return 1
    print(f"done: {len(todo)}장 렌더 -> {common.RENDERS}"); return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--all" in sys.argv or not args:
        sys.exit(render_all(args[0] if args else DEFAULT_STYLES, force="--force" in sys.argv))
    img = args[0]; styles = (args[1] if len(args) > 1 else DEFAULT_STYLES).split(",")
    shifts = [tuple(map(float, s.split(":"))) for s in (args[2].split(",") if len(args) > 2 and args[2] else [])]
    render_one(img, styles, shifts)
