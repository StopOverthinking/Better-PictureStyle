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
        # Optional hook after the worker's settings, wrapped exactly once (not per render call).
        # open_raw comes from canon_dpp_worker.DppCore, which encodes the RAW path for the ANSI API (ansi_path_bytes).
        orig_apply = self._apply_settings
        def apply(s):
            orig_apply(s)
            if self.hook: self.hook(self)
        self._apply_settings = apply
        if not self.use_profile:
            self.SetPictureStyleUserProfile = lambda r, s: 0

    def mem_stream(self, data: bytes):
        buf = ctypes.create_string_buffer(data, len(data)); self._keep.append(buf)
        s = P(); rc = self.CreateMemoryStreamFromPointer(ctypes.cast(buf, P), len(data), ctypes.byref(s))
        return rc, s

    def file_stream(self, path):
        s = P(); rc = self.CreateFileStreamA(W.ansi_path_bytes(path), 2, 0, ctypes.byref(s))
        return rc, s

    def get_u32(self, prop):
        v = ctypes.c_uint32(0xDEADBEEF); rc = self.GetPropertyData(self.recipe, prop, 0, 4, ctypes.byref(v)); return rc, v.value

    def render_arr(self, raw, settings, w, h):
        # worker render with optional profile + hook after settings (both installed once in __init__)
        im = self.render(raw, settings, w, h)
        return np.asarray(im)
