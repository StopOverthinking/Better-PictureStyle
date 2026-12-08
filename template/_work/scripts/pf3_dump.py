import common, struct, hashlib, sys, json, ctypes
import numpy as np
import canon_engine as e
from pathlib import Path
IDS=[k for k,_ in e.PROPERTY_ORDER]
def read_all(p):
    api=e.EdsCFParse(common.EDS_DLL); api.initialize(); ref=api.create_ref(p,e.OPEN_EXISTING,e.READ); out={}
    try:
        for k in IDS:
            try: out[k]=api.get_property(ref,k,None)
            except Exception as ex: out[k]=ex
    finally: api.release(ref); api.terminate()
    return out
def table_stats(t):
    a=np.frombuffer(t[6:],dtype='<u2').reshape(33,33,33,3).astype(float)
    g=np.linspace(0,4095,33); I=np.stack(np.meshgrid(g,g,g,indexing='ij'),-1)
    gray=a[np.arange(33),np.arange(33),np.arange(33)]
    return {"hdr":struct.unpack_from('<HHH',t,0),"mae_id":round(float(np.abs(a-I).mean()),2),"max":float(np.abs(a-I).max()),
            "sha":hashlib.sha256(t).hexdigest()[:12],"gray_R":[int(x) for x in gray[::4,0]]}
if __name__=="__main__":
  for p in sys.argv[1:]:
    p=Path(p); props=read_all(p)
    print("###",p.name,p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest()[:16])
    for k in IDS:
        v=props[k]
        if isinstance(v,Exception): print(f"  {k:08X} ERR {v}"); continue
        if k in e.BIG_TABLES and len(v)==215628: print(f"  {k:08X}",table_stats(v)); continue
        if k==0x115: print(f"  {k:08X}",e.parse_basic_0115(v)); continue
        if k==0x40001002: print(f"  {k:08X} title={v.split(b'\0')[0]}"); continue
        print(f"  {k:08X} len={len(v)} nz={sum(1 for b in v if b)} sha={hashlib.sha256(v).hexdigest()[:10]} head={v[:32].hex()}")
