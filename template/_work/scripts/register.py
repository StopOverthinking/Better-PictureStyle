"""Step 3: register Adobe-Standard / target TIFF caches (linear AdobeRGB) onto the DPP render geometry.
Tile phase-correlation on high-passed encoded luminance -> robust radial+similarity polynomial warp.
Usage: register.py [adobe|target ...] [--force]   (default: target, + adobe if missing)
Up-to-date outputs are skipped unless --force. cache/source_manifest.json records the cache/targets/*.npy input and the
render PNG each aligned output was derived from: 'target' outputs are rebuilt when there is no record or either input
changed; 'adobe' outputs without a record (bundled baseline) are kept. prep_targets.py marks the aligned output stale
when it regenerates an existing input."""
import common, sys, json, argparse, numpy as np
from PIL import Image
from scipy import ndimage
from color import ADOBE2SRGB, srgb_enc, srgb_dec
def lum_enc_from_srgb8(a): lin=srgb_dec(a/255.0); return srgb_enc(lin@[.2126,.7152,.0722])
def lum_enc_from_linadobe(l): lin=np.clip(l@ADOBE2SRGB.T,0,None); return srgb_enc(np.clip(lin@[.2126,.7152,.0722],0,1))
def highpass(x): return x-ndimage.gaussian_filter(x,6)
def phase_shift(a,b):
    w=np.outer(np.hanning(a.shape[0]),np.hanning(a.shape[1])); A=np.fft.fft2(a*w); B=np.fft.fft2(b*w)
    R=A*np.conj(B); R/=np.abs(R)+1e-9; c=np.real(np.fft.ifft2(R)); c=np.fft.fftshift(c)
    py,px=np.unravel_index(np.argmax(c),c.shape); peak=c[py,px]
    def sub(cm,c0,cp): d=cm-2*c0+cp; return 0 if abs(d)<1e-12 else .5*(cm-cp)/d
    dy=sub(c[py-1,px],peak,c[(py+1)%c.shape[0],px]) if 0<py<c.shape[0]-1 else 0
    dx=sub(c[py,px-1],peak,c[py,(px+1)%c.shape[1]]) if 0<px<c.shape[1]-1 else 0
    cy,cx=c.shape[0]//2,c.shape[1]//2
    return (py+dy-cy),(px+dx-cx),peak   # shift s.t. a(x) ~ b(x - shift)  -> b sampled at x - shift
def basis2(x,y,W,H):
    """Radial-distortion + similarity model, linearised. Returns (Bx,By) with d = B@theta."""
    R=np.hypot(W,H)/2; u=(x-W/2)/R; v=(y-H/2)/R; r2=u*u+v*v; o=np.ones_like(u); z=np.zeros_like(u)
    Bx=np.stack([o,z,u*R,-v*R,u*r2*R,u*r2*r2*R,u*r2**3*R],-1); By=np.stack([z,o,v*R,u*R,v*r2*R,v*r2*r2*R,v*r2**3*R],-1)
    return Bx,By
def estimate(ref,mov,tile=128,step=64,maxs=48):
    H,W=ref.shape; r=highpass(ref); m=highpass(mov); pts=[]
    for y0 in range(0,H-tile+1,step):
        for x0 in range(0,W-tile+1,step):
            a=r[y0:y0+tile,x0:x0+tile]; b=m[y0:y0+tile,x0:x0+tile]
            if a.std()<0.004 or b.std()<0.004: continue
            dy,dx,pk=phase_shift(a,b)
            if pk<0.08 or abs(dx)>maxs or abs(dy)>maxs: continue
            pts.append((x0+tile/2,y0+tile/2,-dx,-dy,pk))
    P=np.array(pts); Bx,By=basis2(P[:,0],P[:,1],W,H); w=P[:,4].copy(); keep=np.ones(len(P),bool)
    for it in range(8):
        A=np.concatenate([Bx[keep],By[keep]])*np.concatenate([w[keep],w[keep]])[:,None]
        th=np.linalg.lstsq(A,np.concatenate([P[keep,2],P[keep,3]])*np.concatenate([w[keep],w[keep]]),rcond=None)[0]
        res=np.hypot(Bx@th-P[:,2],By@th-P[:,3]); thr=max(0.6,3*np.median(res[keep])*1.4826); keep=res<thr
    return th,None,P,res,keep
def field(th,W,H):
    yy,xx=np.mgrid[0:H,0:W].astype(np.float64); Bx,By=basis2(xx,yy,W,H); return xx,yy,Bx@th,By@th
def warp(img,th,_=None,extra=None):
    H,W=img.shape[:2]; xx,yy,dx,dy=field(th,W,H)
    sx=xx+dx; sy=yy+dy
    return np.stack([ndimage.map_coordinates(img[...,c],[sy,sx],order=1,mode="nearest") for c in range(img.shape[2])],-1).astype(np.float32), np.hypot(dx,dy)
KINDS=("adobe","target")
def parse_args(argv=None):
    ap=argparse.ArgumentParser(prog="register.py",allow_abbrev=False,description="align cache/targets/* onto the DPP render geometry")
    ap.add_argument("kinds",nargs="*",metavar="KIND",help="adobe | target (default: target, + adobe if missing)")
    ap.add_argument("--force",action="store_true",help="rebuild even if up to date")
    a=ap.parse_args(argv)
    bad=[k for k in a.kinds if k not in KINDS]
    if bad: ap.error(f"알 수 없는 종류 {bad} (허용: {', '.join(KINDS)})")
    return a
def sources(img,kind): return [common.CACHE/"targets"/f"{img}_{kind}_linAdobe.npy", common.render_png(img)]
def output_status(img,kind):
    """(up_to_date, reason) of cache/aligned/<ID>_<kind>.npy vs its inputs (target kind = strict)."""
    return common.cache_status(common.ALIGNED/f"{img}_{kind}.npy",sources(img,kind),strict=(kind=="target"))
def main(argv=None):
    a=parse_args(argv); force=a.force
    IMGS=common.require_images("register.py")
    T=common.CACHE/"targets"; OUT=common.ALIGNED; OUT.mkdir(parents=True,exist_ok=True)
    kinds=a.kinds or ["target"]+(["adobe"] if any(not (OUT/f"{i}_adobe.npy").exists() for i in IMGS) else [])
    miss=[i for i in IMGS if not common.render_png(i).exists()]
    if miss: sys.exit(f"renders/<ID>_Standard.png 없음: {miss} -> 먼저 render_bases.py 실행")
    rp=common.REPORTS/"registration.json"; rep=json.load(open(rp)) if rp.exists() else {}
    for img in IMGS:
        ref=lum_enc_from_srgb8(np.asarray(Image.open(common.RENDERS/f"{img}_Standard.png")).astype(np.float64))
        rep.setdefault(img,{})
        for kind in kinds:
            if not force:
                ok,why=output_status(img,kind)
                if ok: print(img,kind,f"skip ({why})",flush=True); continue
                if (OUT/f"{img}_{kind}.npy").exists(): print(img,kind,f"rebuild ({why})",flush=True)
            src=T/f"{img}_{kind}_linAdobe.npy"
            if not src.exists(): sys.exit(f"{src.name} 없음 -> 먼저 prep_targets.py {kind}")
            stamps=[common.source_stamp(s) for s in sources(img,kind)]
            mov_lin=np.load(src); mov=lum_enc_from_linadobe(mov_lin)
            th,_,P,res,keep=estimate(ref,mov)
            for it in range(2):
                al,disp=warp(mov_lin,th)
                th2,_,P_,res_,keep_=estimate(ref,lum_enc_from_linadobe(al),tile=96,maxs=16)
                th=th+th2
            al,disp=warp(mov_lin,th); np.save(OUT/f"{img}_{kind}.npy",al); np.save(OUT/f"{img}_{kind}_theta.npy",th)
            if [common.source_stamp(s) for s in sources(img,kind)]==stamps: common.record_sources(OUT/f"{img}_{kind}.npy",sources(img,kind))
            else: common.invalidate_outputs([OUT/f"{img}_{kind}.npy"],"input changed while registering")
            # verification: re-estimate residual shifts after warp
            _,_,P2,res2,keep2=estimate(ref,lum_enc_from_linadobe(al),tile=96,maxs=16)
            rep[img][kind]={"tiles":int(len(P)),"inliers":int(keep.sum()),"fit_resid_px_median":float(np.median(res[keep])),
                "disp_px_max":float(disp.max()),"disp_px_median":float(np.median(disp)),"disp_px_corner_mean":float(np.mean([disp[0,0],disp[0,-1],disp[-1,0],disp[-1,-1]])),
                "post_warp_shift_px_median":float(np.median(np.hypot(P2[:,2],P2[:,3]))),"post_warp_shift_px_p90":float(np.percentile(np.hypot(P2[:,2],P2[:,3]),90))}
            print(img,kind,json.dumps(rep[img][kind]),flush=True)
    common.REPORTS.mkdir(exist_ok=True); json.dump(rep,open(rp,"w"),indent=1)
    return 0
if __name__=="__main__":
    sys.exit(main())
