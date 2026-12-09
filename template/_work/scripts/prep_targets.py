"""Step 2: TIFF (AdobeRGB 16-bit) -> linear AdobeRGB, box-downsampled (in linear light) to DPP render geometry.
Usage: prep_targets.py [adobe|target ...] [--force]
  default kinds = target (+ adobe only if its aligned cache is missing). Up-to-date outputs are skipped unless --force:
  'target' outputs are rebuilt whenever <ID>.tif differs (size / mtime) from the stamp recorded in
  cache/source_manifest.json, or no stamp exists; 'adobe' outputs without a stamp are kept (bundled baseline).
  'adobe' is the one-time baseline step for the user's RAWs (<ID>_AdobeStandard.tif -> aligned reference cache)."""
import common, sys, argparse

KINDS = ("adobe", "target")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(prog="prep_targets.py", allow_abbrev=False,
                                 description="TIFF -> linear AdobeRGB cache at DPP render geometry (cache/targets/)")
    ap.add_argument("kinds", nargs="*", metavar="KIND", help="adobe | target (default: target, + adobe if missing)")
    ap.add_argument("--force", action="store_true", help="rebuild even if up to date")
    a = ap.parse_args(argv)
    bad = [k for k in a.kinds if k not in KINDS]
    if bad:
        ap.error(f"알 수 없는 종류 {bad} (허용: {', '.join(KINDS)})")
    return a


def target_cache(img, kind): return common.CACHE / "targets" / f"{img}_{kind}_linAdobe.npy"


def output_status(img, kind):
    """(up_to_date, reason) of cache/targets/<ID>_<kind>_linAdobe.npy vs its source TIFF (target kind = strict)."""
    return common.cache_status(target_cache(img, kind), [common.TIFS[kind](img)], strict=(kind == "target"))


def main(argv=None):
    a = parse_args(argv)
    import numpy as np, tifffile
    from PIL import Image
    from color import adobe_dec
    IMGS = common.require_images("prep_targets.py")
    out = common.CACHE / "targets"; out.mkdir(parents=True, exist_ok=True)
    kinds = a.kinds or ["target"] + (["adobe"] if any(not common.aligned_adobe(i).exists() for i in IMGS) else [])
    for img in IMGS:
        W, H = common.render_size(img)
        for kind in kinds:
            dst = target_cache(img, kind)
            if not a.force:
                ok, why = output_status(img, kind)
                if ok: print(img, kind, f"skip ({why})", flush=True); continue
                if dst.exists(): print(img, kind, f"rebuild ({why})", flush=True)
            path = common.TIFS[kind](img)
            if not path.exists():
                hint = "Adobe Standard 기준본" if kind == "adobe" else "새 룩 보정본"
                sys.exit(f"{path.name} 없음 ({hint}을 template/ 에 내보냈는지 확인)")
            existed = dst.exists()
            stamp = common.source_stamp(path)
            arr = tifffile.imread(path)
            res = np.empty((H, W, 3), np.float32)
            for c in range(3):
                lin = adobe_dec(arr[..., c].astype(np.float32) / 65535.0).astype(np.float32)
                res[..., c] = np.asarray(Image.fromarray(lin, "F").resize((W, H), Image.Resampling.BOX))
            np.save(dst, res); print(img, kind, arr.shape, "->", res.shape, flush=True)
            del arr
            if common.source_stamp(path) != stamp:
                print(img, kind, f"WARN {path.name} 이 읽는 도중 바뀜 -> 다음 실행에서 다시 만듭니다", flush=True)
                common.invalidate_outputs([dst], f"{path.name} changed while reading")
            else:
                common.record_sources(dst, [path])
            if existed or a.force:      # regenerated input -> register.py must re-align
                common.invalidate_outputs([common.ALIGNED / f"{img}_{kind}.npy"], f"{dst.name} regenerated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
