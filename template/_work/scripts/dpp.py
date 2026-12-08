"""Thin DPP4Lib harness (derived from canon_dpp_worker.DppCore) with G0 hooks.
Run each experiment in its own process: DPP4Lib may crash on bad inputs."""
import common, ctypes, os, sys, json, time
import numpy as np
from pathlib import Path
import canon_dpp_worker as W
ICC_DIR = common.PSE_DIR / "DPP4Lib" / "icc"
P=ctypes.c_void_p; U=ctypes.c_uint32

class Dpp(W.DppCore):
    def __init__(self, profile="NS.ICC"):
        os.environ["CANON_STYLE_STUDIO_PROFILE_PATH"] = str(ICC_DIR / (profile or "NS.ICC"))
        super().__init__()
        self.use_profile = profile is not None
        self.SetPictureStyleFile = self._fn("DppSetPictureStyleFile", U, [P, P])
        self.GetPropertyData = self._fn("DppGetPropertyData", U, [P, U, U, U, P])
        self.hook = None
        self._keep = []

    def open_raw(self, raw_path):
        # DppCreateFileStreamA expects the ANSI code page (CP949 here), not UTF-8.
        raw_path = str(Path(raw_path).resolve())
        if self.raw_path == raw_path and W._pv(self.recipe): return
        self.close_raw()
        fs = P(); rc = self.CreateFileStreamA(raw_path.encode("mbcs"), 2, 0, ctypes.byref(fs))
        if rc != 0 or not W._pv(fs): raise RuntimeError(f"DppCreateFileStreamA failed: {W._hrc(rc)}")
        recipe = P(); rc2 = self.CreateImageServer(fs, ctypes.byref(recipe))
        if rc2 != 0 or not W._pv(recipe): raise RuntimeError(f"DppCreateImageServer failed: {W._hrc(rc2)}")
        self.fs, self.recipe, self.raw_path = fs, recipe, raw_path

    def mem_stream(self, data: bytes):
        buf = ctypes.create_string_buffer(data, len(data)); self._keep.append(buf)
        s = P(); rc = self.CreateMemoryStreamFromPointer(ctypes.cast(buf, P), len(data), ctypes.byref(s))
        return rc, s

    def file_stream(self, path):
        s = P(); rc = self.CreateFileStreamA(str(path).encode("mbcs"), 2, 0, ctypes.byref(s))
        return rc, s

    def get_u32(self, prop):
        v = ctypes.c_uint32(0xDEADBEEF); rc = self.GetPropertyData(self.recipe, prop, 0, 4, ctypes.byref(v)); return rc, v.value

    def render_arr(self, raw, settings, w, h):
        # replicate worker render with optional profile + hook after settings
        orig_apply = self._apply_settings
        def apply(s):
            orig_apply(s)
            if self.hook: self.hook(self)
        self._apply_settings = apply
        if not self.use_profile:
            self.SetPictureStyleUserProfile = lambda r, s: 0
        im = self.render(raw, settings, w, h)
        return np.asarray(im)
