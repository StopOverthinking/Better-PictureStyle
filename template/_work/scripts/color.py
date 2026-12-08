"""Colour math (D65): AdobeRGB(1998), sRGB, Lab, CIEDE2000 (validated vs Sharma pairs)."""
import numpy as np
SRGB2XYZ=np.array([[.4124564,.3575761,.1804375],[.2126729,.7151522,.0721750],[.0193339,.1191920,.9503041]])
ADOBE2XYZ=np.array([[.5767309,.1855540,.1881852],[.2973769,.6273491,.0752741],[.0270343,.0706872,.9911085]])
XYZ2SRGB=np.linalg.inv(SRGB2XYZ); ADOBE2SRGB=XYZ2SRGB@ADOBE2XYZ; SRGB2ADOBE=np.linalg.inv(ADOBE2SRGB)
WHITE=np.array([.95047,1.,1.08883])
AG=563/256
def adobe_dec(v): return np.sign(v)*np.abs(v)**AG
def adobe_enc(v): return np.sign(v)*np.abs(v)**(1/AG)
def srgb_dec(v):
    v=np.asarray(v,dtype=np.float64); a=np.abs(v)
    return np.sign(v)*np.where(a<=.04045,a/12.92,((a+.055)/1.055)**2.4)
def srgb_enc(v):
    v=np.asarray(v,dtype=np.float64); a=np.abs(v)
    return np.sign(v)*np.where(a<=.0031308,12.92*a,1.055*a**(1/2.4)-.055)
def lin_to_lab(lin, M=SRGB2XYZ):
    xyz=np.asarray(lin)@M.T/WHITE; d=6/29
    f=np.where(xyz>d**3,np.cbrt(np.maximum(xyz,0)),xyz/(3*d*d)+4/29)
    return np.stack([116*f[...,1]-16,500*(f[...,0]-f[...,1]),200*(f[...,1]-f[...,2])],-1)
def srgb_to_lab(enc): return lin_to_lab(srgb_dec(enc))
def lab_to_srgb_lin(lab):
    L,a,b=np.moveaxis(lab,-1,0); fy=(L+16)/116; fx=fy+a/500; fz=fy-b/200; d=6/29
    finv=lambda f: np.where(f>d,f**3,3*d*d*(f-4/29))
    xyz=np.stack([finv(fx),finv(fy),finv(fz)],-1)*WHITE
    return xyz@XYZ2SRGB.T
def de2000(lab1,lab2):
    L1,a1,b1=np.moveaxis(np.asarray(lab1,dtype=float),-1,0); L2,a2,b2=np.moveaxis(np.asarray(lab2,dtype=float),-1,0)
    C1=np.hypot(a1,b1);C2=np.hypot(a2,b2);cm=(C1+C2)/2;g=.5*(1-np.sqrt(cm**7/(cm**7+25**7)))
    ap1=(1+g)*a1;ap2=(1+g)*a2;cp1=np.hypot(ap1,b1);cp2=np.hypot(ap2,b2)
    hp1=np.mod(np.degrees(np.arctan2(b1,ap1)),360);hp2=np.mod(np.degrees(np.arctan2(b2,ap2)),360)
    hp1=np.where(cp1==0,0,hp1);hp2=np.where(cp2==0,0,hp2)
    dl=L2-L1;dc=cp2-cp1;dh=hp2-hp1
    dh=np.where(cp1*cp2==0,0,np.where(dh>180,dh-360,np.where(dh<-180,dh+360,dh)))
    dH=2*np.sqrt(cp1*cp2)*np.sin(np.radians(dh/2));lm=(L1+L2)/2;cmp_=(cp1+cp2)/2
    hm=np.where(cp1*cp2==0,hp1+hp2,np.where(np.abs(hp1-hp2)<=180,(hp1+hp2)/2,np.where(hp1+hp2<360,(hp1+hp2+360)/2,(hp1+hp2-360)/2)))
    T=1-.17*np.cos(np.radians(hm-30))+.24*np.cos(np.radians(2*hm))+.32*np.cos(np.radians(3*hm+6))-.20*np.cos(np.radians(4*hm-63))
    Sl=1+.015*(lm-50)**2/np.sqrt(20+(lm-50)**2);Sc=1+.045*cmp_;Sh=1+.015*cmp_*T
    rt=-2*np.sqrt(cmp_**7/(cmp_**7+25**7))*np.sin(np.radians(60*np.exp(-((hm-275)/25)**2)))
    return np.sqrt((dl/Sl)**2+(dc/Sc)**2+(dH/Sh)**2+rt*(dc/Sc)*(dH/Sh))
_cases=[([50,2.6772,-79.7751],[50,0,-82.7485],2.0425),([50,3.1571,-77.2803],[50,0,-82.7485],2.8615),([50,2.8361,-74.0200],[50,0,-82.7485],3.4412),([50,-1.3802,-84.2814],[50,0,-82.7485],1.0000),([50,0,0],[50,-1,2],2.3669),([50,2.5,0],[73,25,-18],27.1492)]
for _a,_b,_e in _cases: assert abs(float(de2000(np.array(_a),np.array(_b)))-_e)<1e-4,(_a,_b)
