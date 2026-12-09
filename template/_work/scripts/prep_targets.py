"""Step 2: TIFF (AdobeRGB 16-bit) -> linear AdobeRGB, box-downsampled (in linear light) to DPP render geometry.
Usage: prep_targets.py [adobe|target ...] [--force]
  default kinds = target (+ adobe only if its aligned cache is missing). Existing outputs are skipped unless --force.
  'adobe' is the one-time baseline step for the user's RAWs (<ID>_AdobeStandard.tif -> aligned reference cache)."""
import common, sys, numpy as np, tifffile
from PIL import Image
from color import adobe_dec

IMGS = common.require_images("prep_targets.py")
out = common.CACHE / "targets"; out.mkdir(parents=True, exist_ok=True)
args = [a for a in sys.argv[1:] if not a.startswith("--")]; force = "--force" in sys.argv
kinds = args or ["target"] + (["adobe"] if any(not common.aligned_adobe(i).exists() for i in IMGS) else [])
for img in IMGS:
    W, H = common.render_size(img)
    for kind in kinds:
        dst = out / f"{img}_{kind}_linAdobe.npy"
        if dst.exists() and not force: print(img, kind, "skip (exists)", flush=True); continue
        path = common.TIFS[kind](img)
        if not path.exists():
            hint = "Adobe Standard 기준본" if kind == "adobe" else "새 룩 보정본"
            sys.exit(f"{path.name} 없음 ({hint}을 template/ 에 내보냈는지 확인)")
        a = tifffile.imread(path)
        res = np.empty((H, W, 3), np.float32)
        for c in range(3):
            lin = adobe_dec(a[..., c].astype(np.float32) / 65535.0).astype(np.float32)
            res[..., c] = np.asarray(Image.fromarray(lin, "F").resize((W, H), Image.Resampling.BOX))
        np.save(dst, res); print(img, kind, a.shape, "->", res.shape, flush=True)
        del a
