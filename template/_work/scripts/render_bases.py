"""Baseline (once per RAW, preset-independent): render the user's Canon RAWs with DPP4Lib -> renders/<ID>_<Style>.png
Usage:
  render_bases.py                                   every RAW in template/ that still lacks an up-to-date render (Standard,Neutral,Faithful)
  render_bases.py --all [Styles] [--force]          every RAW in template/ (one child process per image)
  render_bases.py <ID> [Standard,Neutral,Faithful] ["ab:gm,ab:gm"]   one image (+ optional WB shifts)
A render is out of date when it is missing or when cache/source_manifest.json recorded a different RAW (size / mtime);
bundled renders without a record are kept. --force re-renders everything.
DPP4Lib may crash on bad inputs, so each image is rendered in its own process."""
import common, sys, os, json, time, subprocess, argparse

DEFAULT_STYLES = "Standard,Neutral,Faithful"
# Picture Style names DPP4Lib understands (canon_dpp_worker.PICTURE_STYLES; unknown names silently render Neutral).
KNOWN_STYLES = ("Standard", "Portrait", "Landscape", "Neutral", "Faithful", "Fine Detail")


def parse_styles(text):
    styles = [s.strip() for s in str(text).split(",")]
    bad = [s for s in styles if s not in KNOWN_STYLES]
    if bad or not styles:
        raise ValueError(f"알 수 없는 픽처 스타일 {bad} (허용: {', '.join(KNOWN_STYLES)})")
    return styles


def parse_shifts(text):
    out = []
    for s in (text.split(",") if text else []):
        parts = s.split(":")
        try:
            ab, gm = (float(v) for v in parts)
        except ValueError:
            raise ValueError(f"WB 시프트는 ab:gm 숫자 쌍입니다 (예: 1:-1): {s!r}") from None
        out.append((ab, gm))
    return out


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="render_bases.py", allow_abbrev=False,
                                 description="render Canon RAWs with DPP4Lib -> renders/<ID>_<Style>.png")
    ap.add_argument("pos", nargs="*", metavar="ARG", help="[--all] [Styles]  |  <ID> [Styles] [ab:gm,...]")
    ap.add_argument("--all", action="store_true", help="every RAW in template/")
    ap.add_argument("--force", action="store_true", help="re-render even if up to date (with --all / no <ID>)")
    a = ap.parse_args(argv)
    a.batch = a.all or not a.pos
    if a.batch:
        if len(a.pos) > 1:
            ap.error(f"--all 에는 스타일 목록 하나만 줄 수 있습니다: {a.pos}")
        styles_txt = a.pos[0] if a.pos else DEFAULT_STYLES
        a.img, a.shifts = None, []
    else:
        if len(a.pos) > 3:
            ap.error(f"인자가 너무 많습니다: {a.pos} (<ID> [Styles] [ab:gm,...])")
        a.img = a.pos[0]
        styles_txt = a.pos[1] if len(a.pos) > 1 else DEFAULT_STYLES
        try:
            a.shifts = parse_shifts(a.pos[2] if len(a.pos) > 2 else "")
        except ValueError as ex:
            ap.error(str(ex))
    try:
        a.styles = parse_styles(styles_txt)
    except ValueError as ex:
        ap.error(str(ex))
    return a


def render_status(img, style="Standard"):
    """(up_to_date, reason) of renders/<ID>_<style>.png vs its RAW (non-strict: bundled renders have no record)."""
    return common.cache_status(common.render_png(img, style), [common.raw(img)], strict=False)


def render_one(img, styles, shifts):
    import numpy as np
    from PIL import Image
    from dpp import Dpp
    if not common.raw(img).is_file():
        sys.exit(f"{common.raw(img).name} 없음 (template/ 의 RAW: {', '.join(common.IMAGES) or '없음'})")
    W, H = common.render_size(img)
    outdir = common.RENDERS; outdir.mkdir(exist_ok=True)
    raw = common.raw(img); stamp = common.source_stamp(raw)
    d = Dpp("NS.ICC"); log = []
    try:
        for st in styles:
            for ab, gm in ([(0.0, 0.0)] + shifts):
                t = time.time()
                s = {"style": st, "wb": "As Shot", "exposure": 0.0, "contrast": 0, "saturation": 0, "color_tone": 0,
                     "sharp_strength": 0, "wb_ab_shift": ab, "wb_gm_shift": gm}
                a = d.render_arr(raw, s, W, H)
                tag = f"{img}_{st}" + ("" if (ab, gm) == (0, 0) else f"_ab{ab:+g}_gm{gm:+g}")
                dst = outdir / f"{tag}.png"; tmp = outdir / f"{tag}.partial.png"
                Image.fromarray(a).save(tmp); os.replace(tmp, dst)
                if common.source_stamp(raw) == stamp: common.record_sources(dst, [raw])
                else: common.invalidate_outputs([dst], f"{raw.name} changed while rendering")
                log.append({"tag": tag, "size": [W, H], "sec": round(time.time() - t, 1),
                            "mean": [round(float(x), 2) for x in a.reshape(-1, 3).mean(0)],
                            "clip_hi_any": float((a.max(-1) >= 255).mean()), "clip_lo_any": float((a.min(-1) <= 0).mean())})
                print("R", json.dumps(log[-1])); sys.stdout.flush()
    finally:
        d.shutdown()
    return 0


def render_all(styles, force=False):
    styles = parse_styles(styles) if isinstance(styles, str) else list(styles)
    imgs = common.require_images("render_bases.py")
    todo = []
    for i in imgs:
        stale = [(st, why) for st in styles for ok, why in [render_status(i, st)] if not ok]
        if force or stale:
            todo.append(i)
            if stale and not force: print(f"{i}: " + ", ".join(f"{st} {why}" for st, why in stale), flush=True)
    joined = ",".join(styles)
    if not todo:
        print(f"renders/ 준비 완료 ({len(imgs)}장, {joined}) - 다시 만들려면 --force"); return 0
    failed = []
    for i in todo:
        print(f"== {i} ({common.raw(i).name}) {joined}", flush=True)
        rc = subprocess.call([sys.executable, __file__, i, joined])
        if rc: failed.append(i)
    if failed:
        print("FAILED:", ", ".join(failed)); return 1
    print(f"done: {len(todo)}장 렌더 -> {common.RENDERS}"); return 0


def main(argv=None):
    a = parse_args(argv)
    if a.batch:
        return render_all(a.styles, force=a.force)
    return render_one(a.img, a.styles, a.shifts)


if __name__ == "__main__":
    sys.exit(main())
