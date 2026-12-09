"""Engine calibration (preset-independent, run once; needed only for build_pf3.py --native):
calibrate native_model emulator variants against PSE-baked 0x40001070 tables (ref_pf3/compare_0, profile_2)
and validate the record builders by re-serialising their records byte-exactly. -> reports/native_calibration.json"""
import common, json, itertools, numpy as np
from scipy.optimize import least_squares
from pf3io import *
import native_model as nm
R=common.WORK/"ref_pf3"; I=identity_array()
_miss=[n for n in ("compare_0","profile_2") if not (R/f"{n}.pf3").exists()]
if _miss:
    raise SystemExit(f"ref_pf3/{_miss}.pf3 없음. --native 보정에는 사용자의 Picture Style Editor 로 저장한 "
                     "compare_0.pf3 / profile_2.pf3 (편집 속성이 담긴 비교용 PF3) 를 template/_work/ref_pf3/ 에 두어야 합니다.")
def load(n):
    p=read_all(R/f"{n}.pf3")
    params=dict(curve=nm.parse_curve(p[0x40001065]), axes=[e["adj"] for e in nm.parse_list(p[0x40001061])],
                specific=nm.parse_list(p[0x40001023]))
    return p, params, table_to_array(p[0x40001070])
res={"record_roundtrip":{}}
for n in ["compare_0","profile_2"]:
    p,params,t=load(n)
    _,recs=nm.parse_1008(p[0x40001008])
    res["record_roundtrip"][n]={"curve":nm.build_curve(params["curve"])==p[0x40001065],
        "axes":nm.build_axes(p[0x40001061],params["axes"])==p[0x40001061],
        "specific":nm.build_specific(params["specific"])==p[0x40001023],
        "1008_enabled_only": nm.build_1008(params["axes"],params["specific"])==p[0x40001008], "1008_has_disabled":any(r["enabled"]==0 for r in recs)}
print(res)
cases={n:load(n) for n in ["compare_0","profile_2"]}
X=I.reshape(-1,3)
def err(cfg, n):
    _,params,t=cases[n]; y=nm.apply_native(X,params,cfg); return (y-t.reshape(-1,3)).ravel()
best=[]
for space,order,weight,smode in itertools.product(["hsl","hsv"],["curve_first","colour_first"],["tri","trap"],["mul","add"]):
    cfg=dict(space=space,order=order,weight=weight,smode=smode,sat_knee=25.0)
    def f(k):
        c=dict(cfg,k=tuple(k[:3]),sat_knee=float(k[3])); return np.concatenate([err(c,"compare_0"),err(c,"profile_2")])
    r=least_squares(f,[1,1,1,25],bounds=([0,0,0,1],[5,5,5,100]),diff_step=0.05,max_nfev=60)
    c=dict(cfg,k=tuple(r.x[:3]),sat_knee=float(r.x[3]))
    m={n:float(np.abs(err(c,n)).mean()*255) for n in cases}
    best.append((m["compare_0"]+m["profile_2"],c,m)); print(round(best[-1][0],3),c,m,flush=True)
best.sort(key=lambda z:z[0]); b=best[0]
curve_only={n:float(np.abs(nm.apply_native(X,dict(curve=cases[n][1]["curve"]),{})-cases[n][2].reshape(-1,3)).mean()*255) for n in cases}
res.update(best_cfg=b[1],best_mae_8bit=b[2],curve_only_mae_8bit=curve_only,all_variants=[(round(s,3),c,m) for s,c,m in best])
common.REPORTS.mkdir(exist_ok=True); json.dump(res,open(common.REPORTS/"native_calibration.json","w"),indent=1,default=str)
print("BEST",b)
