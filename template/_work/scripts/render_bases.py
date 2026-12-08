"""Step 0 (only if renders/ is missing): render CR3 with DPP4Lib for given styles (+optional WB shifts). One process per image.
Usage: render_bases.py <ID> Standard[,Neutral,Faithful] ["ab:gm,ab:gm"]   e.g. render_bases.py 01_flowers Standard,Neutral,Faithful
Preset-independent: the renders shipped in renders/ are reused for every new style."""
import common, sys, json, time, os
import numpy as np
from PIL import Image
from dpp import Dpp
img=sys.argv[1]; styles=sys.argv[2].split(","); shifts=[tuple(map(float,s.split(":"))) for s in (sys.argv[3].split(",") if len(sys.argv)>3 and sys.argv[3] else [])]
W,H=common.render_size(img)
outdir=common.RENDERS; outdir.mkdir(exist_ok=True)
d=Dpp("NS.ICC"); log=[]
for st in styles:
    for ab,gm in ([(0.0,0.0)]+shifts):
        t=time.time()
        s={"style":st,"wb":"As Shot","exposure":0.0,"contrast":0,"saturation":0,"color_tone":0,"sharp_strength":0,"wb_ab_shift":ab,"wb_gm_shift":gm}
        a=d.render_arr(common.raw(img),s,W,H)
        tag=f"{img}_{st}" + ("" if (ab,gm)==(0,0) else f"_ab{ab:+g}_gm{gm:+g}")
        Image.fromarray(a).save(outdir/f"{tag}.png")
        log.append({"tag":tag,"size":[W,H],"sec":round(time.time()-t,1),"mean":[round(float(x),2) for x in a.reshape(-1,3).mean(0)],
                    "clip_hi_any":float((a.max(-1)>=255).mean()),"clip_lo_any":float((a.min(-1)<=0).mean())})
        print("R",json.dumps(log[-1])); sys.stdout.flush()
d.shutdown()
