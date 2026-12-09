"""PF3 property I/O through Canon EdsCFParse.dll (read-all / write-all with Canon checksumming).
Re-created in Phase 1B (original helper was lost on the previous worker timeout).
Never writes outside _work; never touches the Picture Style Editor installation."""
import common, ctypes, hashlib, struct
import numpy as np
from pathlib import Path
import canon_engine as E

N = 33
TABLE_SIZE = 215628

def _api():
    api = E.EdsCFParse(common.EDS_DLL); api.initialize(); return api

def prop_size(api, ref, prop):
    dt = ctypes.c_uint32(); sz = ctypes.c_uint32()
    rc = api.dll.EdsCfpGetPropertySize(ref, prop, 0, ctypes.byref(dt), ctypes.byref(sz))
    return (rc, dt.value, sz.value)

def read_all(path, props=None):
    """Return {prop: bytes} for every property in PROPERTY_ORDER (sizes queried from the DLL)."""
    props = props or [p for p, _ in E.PROPERTY_ORDER]
    with E._EDS_CFP_LOCK:
        api = _api(); ref = None
        try:
            ref = api.create_ref(Path(path), E.OPEN_EXISTING, E.READ); out = {}
            for p in props:
                rc, dt, sz = prop_size(api, ref, p)
                if rc == 0 and sz: out[p] = api.get_property(ref, p)
            return out
        finally:
            try:
                if ref: api.release(ref)
            except Exception: pass
            try: api.terminate()
            except Exception: pass

def write_all(path, props):
    """Serialize via Canon DLL (CREATE_ALWAYS + ReflectProperty). Returns sha256 of the result."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    if common.WORK.resolve() not in path.resolve().parents:
        raise PermissionError(f"refusing to write outside _work: {path}")
    order = [p for p, _ in E.PROPERTY_ORDER if p in props] + [p for p in props if p not in dict(E.PROPERTY_ORDER)]
    with E._EDS_CFP_LOCK:
        api = _api(); ref = None
        try:
            ref = api.create_ref(path, E.CREATE_ALWAYS, E.WRITE)
            for p in order: api.set_property(ref, p, props[p])
            api.reflect(ref)
        finally:
            try:
                if ref: api.release(ref)
            except Exception: pass
            try: api.terminate()
            except Exception: pass
    E.validate_pf3_header(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()

def title_bytes(t):
    """32-byte PF3 title field: <= 31 ASCII bytes + NUL. Raises instead of silently truncating / replacing."""
    b = t.encode("ascii")
    if len(b) > 31: raise ValueError(f"PF3 title {t!r} is {len(b)} bytes (max 31)")
    return b + b"\x00" * (32 - len(b))

def identity_array(n=N):
    g = np.linspace(0, 1, n); return np.stack(np.meshgrid(g, g, g, indexing="ij"), -1)

def table_to_array(data):
    """Canon 33^3 12-bit table -> float [r,g,b,3] in 0..1 (index ((r*n+g)*n+b))."""
    n = E.validate_canon_table(data)
    v = np.frombuffer(data, dtype="<u2", count=n ** 3 * 3, offset=6).reshape(n, n, n, 3)
    return v.astype(np.float64) / 4095.0

def array_to_table(arr):
    arr = np.asarray(arr, dtype=np.float64); n = arr.shape[0]; assert arr.shape == (n, n, n, 3) and n == N
    q = np.clip(np.rint(arr * 4095.0), 0, 4095).astype("<u2")
    out = struct.pack("<HHH", 12, 3, n) + q.tobytes()
    E.validate_canon_table(out); return out

def sha256(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
