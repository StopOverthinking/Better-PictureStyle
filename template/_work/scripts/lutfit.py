"""Regularised scattered-data 3D LUT regression (trilinear), with optional prior function."""
import numpy as np, scipy.sparse as sp, scipy.sparse.linalg as spl
def _corners(X,n):
    t=np.clip(X,0,1)*(n-1); i0=np.clip(np.floor(t).astype(int),0,n-2); f=t-i0
    idx=[];wts=[]
    for dr in (0,1):
        for dg in (0,1):
            for db in (0,1):
                w=(f[:,0] if dr else 1-f[:,0])*(f[:,1] if dg else 1-f[:,1])*(f[:,2] if db else 1-f[:,2])
                idx.append(((i0[:,0]+dr)*n+(i0[:,1]+dg))*n+(i0[:,2]+db)); wts.append(w)
    return np.stack(idx,1),np.stack(wts,1)
def apply_lut(G,X):
    n=G.shape[0]; X=np.asarray(X,dtype=np.float64); sh=X.shape; X=X.reshape(-1,3)
    idx,w=_corners(X,n); flat=G.reshape(-1,3)
    return (flat[idx]*w[...,None]).sum(1).reshape(sh)
def apply_lut_tetra(G,X):
    """Tetrahedral interpolation (Canon/most hardware LUTs)."""
    n=G.shape[0]; X=np.asarray(X,dtype=np.float64); sh=X.shape; X=X.reshape(-1,3)
    t=np.clip(X,0,1)*(n-1); i=np.clip(np.floor(t).astype(int),0,n-2); f=t-i; r,g,b=f.T
    def V(dr,dg,db): return G[i[:,0]+dr,i[:,1]+dg,i[:,2]+db]
    c000=V(0,0,0);c111=V(1,1,1);out=np.empty_like(X)
    conds=[(r>=g)&(g>=b),(r>=b)&(b>g),(b>r)&(r>=g),(g>r)&(r>=b),(g>=b)&(b>r),(b>g)&(g>r)]
    seq=[((1,0,0),(1,1,0),r,g,b),((1,0,0),(1,0,1),r,b,g),((0,0,1),(1,0,1),b,r,g),((0,1,0),(1,1,0),g,r,b),((0,1,0),(0,1,1),g,b,r),((0,0,1),(0,1,1),b,g,r)]
    done=np.zeros(len(X),bool)
    for c,(p1,p2,a,bb,cc) in zip(conds,seq):
        c=c&~done; done|=c
        if not c.any(): continue
        A,B_,C=a[c,None],bb[c,None],cc[c,None]
        out[c]=c000[c]+A*(V(*p1)[c]-c000[c])+B_*(V(*p2)[c]-V(*p1)[c])+C*(c111[c]-V(*p2)[c])
    return out.reshape(sh)
def laplacian(n):
    N=n**3; rows=[];cols=[];vals=[]; r=0
    ids=np.arange(N).reshape(n,n,n)
    for ax in range(3):
        sl0=[slice(None)]*3; sl1=[slice(None)]*3; sl2=[slice(None)]*3
        sl0[ax]=slice(0,n-2); sl1[ax]=slice(1,n-1); sl2[ax]=slice(2,n)
        a,b,c=ids[tuple(sl0)].ravel(),ids[tuple(sl1)].ravel(),ids[tuple(sl2)].ravel(); m=len(a)
        rr=np.arange(r,r+m); rows+= [rr,rr,rr]; cols+=[a,b,c]; vals+=[np.ones(m),-2*np.ones(m),np.ones(m)]; r+=m
    return sp.csr_matrix((np.concatenate(vals),(np.concatenate(rows),np.concatenate(cols))),shape=(r,N))
def grid(n):
    g=np.linspace(0,1,n); return np.stack(np.meshgrid(g,g,g,indexing="ij"),-1)
def fit_lut(X,Y,n=17,lam=1.0,w=None,prior=None,mu=1e-3):
    """min sum w|A g - Y|^2 + lam*|L (g-prior)|^2 + mu*|g-prior|^2 ; prior: (n,n,n,3) or None(identity)."""
    X=np.asarray(X,float).reshape(-1,3); Y=np.asarray(Y,float).reshape(-1,3); N=n**3
    w=np.ones(len(X)) if w is None else np.asarray(w,float)
    idx,wt=_corners(X,n)
    A=sp.csr_matrix(((wt*np.sqrt(w)[:,None]).ravel(),(np.repeat(np.arange(len(X)),8),idx.ravel())),shape=(len(X),N))
    P=(grid(n) if prior is None else prior).reshape(-1,3)
    L=laplacian(n); scale=len(X)/N
    Mtx=(A.T@A + lam*scale*(L.T@L) + mu*scale*sp.identity(N)).tocsc()
    rhs=A.T@(Y*np.sqrt(w)[:,None]) + lam*scale*(L.T@(L@P)) + mu*scale*P
    solve=spl.factorized(Mtx)
    G=np.stack([solve(rhs[:,c]) for c in range(3)],-1)
    return G.reshape(n,n,n,3)
