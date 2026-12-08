"""Decode Adobe RGBTable (.acr) -> float array [r,g,b,3] in table encoding space."""
import common, zlib, struct, numpy as np, json, sys
from pathlib import Path
PRIMS={0:"sRGB",1:"AdobeRGB",2:"ProPhoto",3:"DisplayP3",4:"Rec2020"}
GAMMAS={0:"linear",1:"sRGB",2:"gamma1.8",3:"gamma2.2",4:"Rec2020"}
def load_acr(path):
    d=Path(path).read_bytes(); assert d[:4]==b"ACR\0"
    raw=zlib.decompress(d[0x38:])
    kind,ver,dims,div=struct.unpack_from("<4I",raw,0); assert (kind,dims)==(1,3),(kind,dims)
    n=div**3*3; deltas=np.frombuffer(raw,dtype="<i2",count=n,offset=16).reshape(div,div,div,3).astype(np.int64)
    idx=np.arange(div); nominal=(idx*0xFFFF+(div>>1))//(div-1)
    nom=np.stack(np.meshgrid(nominal,nominal,nominal,indexing="ij"),-1)
    samples=((nom+deltas)&0xFFFF)/65535.0
    off=16+n*2; prim,gam,gamut=struct.unpack_from("<3I",raw,off); mn,mx=struct.unpack_from("<2d",raw,off+12)
    meta={"version":ver,"divisions":div,"primaries":PRIMS.get(prim,prim),"gamma":GAMMAS.get(gam,gam),"gamut":gamut,"min_amount":mn,"max_amount":mx,
          "trailing_bytes":len(raw)-(off+28),"digest_header":d[20:36].hex().upper()}
    return samples, meta
if __name__=="__main__":
    for p in sys.argv[1:]:
        s,m=load_acr(p); print(Path(p).name,json.dumps(m))
        g=s[np.arange(32),np.arange(32),np.arange(32)]
        print("  gray axis R,G,B @0,8,16,24,31:",[[round(float(v),3) for v in g[i]] for i in (0,8,16,24,31)])
        print("  corners: R",np.round(s[31,0,0],3),"G",np.round(s[0,31,0],3),"B",np.round(s[0,0,31],3),"W",np.round(s[31,31,31],3))
