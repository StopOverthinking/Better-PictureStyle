"""Track B monochrome path: 3-axis monotone luma Y + 1D toning curves (model.mono_project / detect_mono),
build_lut.py --mono=auto|on|off and the build_pf3 composition with the base tables.

Everything runs on synthetic 33^3 tables and temp folders; the owner's cache, renders, reports and pf3 folders are
never written. The end-to-end build_pf3 case needs the installed Canon EdsCFParse.dll and is skipped without it.

Run from repository root:
    python -m unittest discover -s template/_work/tests -v
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

TESTS_DIR = Path(__file__).resolve().parent
WORK_DIR = TESTS_DIR.parent
SCRIPTS_DIR = WORK_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import common  # noqa: E402
import build_lut  # noqa: E402
import build_pf3  # noqa: E402
import data  # noqa: E402
import model as PM  # noqa: E402
from color import srgb_to_lab, de2000  # noqa: E402
from lutfit import apply_lut, apply_lut_tetra, grid  # noqa: E402

X = grid(33)
R_, G_, B_ = np.moveaxis(X, -1, 0)


def bw_luma():
    """Black-and-white mixer with a filter that darkens blues (dY/db < 0) plus a gentle S tone curve."""
    y = np.clip(0.40 * R_ + 0.80 * G_ - 0.20 * B_, 0, 1)
    return 0.7 * y + 0.3 * y * y * (3 - 2 * y)


def toned(y, direction):
    """Luminance-dependent tint (strongest in the midtones), e.g. sepia / green / selenium-cool."""
    return np.clip(y[..., None] + 4 * y[..., None] * (1 - y[..., None]) * np.asarray(direction), 0, 1)


SEPIA = (0.05, 0.006, -0.06)
GREEN = (-0.02, 0.03, -0.03)


def vintage(s, cast=(0.03, 0.0, -0.04), lift=0.06):
    """Low-saturation colour look: saturation s around luma, faded blacks, warm midtone cast."""
    y = X @ PM.LUMA
    c = y[..., None] + s * (X - y[..., None])
    return np.clip(lift + (1 - lift - 0.04) * c + 4 * y[..., None] * (1 - y[..., None]) * np.asarray(cast), 0, 1)


def colour_pop():
    """Black and white everywhere except reds, which keep their colour."""
    y = bw_luma()
    mx, mn = X.max(-1), X.min(-1)
    hue = np.where(mx == R_, ((G_ - B_) / np.maximum(mx - mn, 1e-9)) % 6, 3.0) * 60   # only the red sextants matter
    d = np.minimum(hue, 360 - hue)
    w = (np.exp(-(d / 20.0) ** 2) * (mx - mn))[..., None]
    return np.clip(y[..., None] + w * (X - y[..., None]), 0, 1)


def all_axes_violations(G):
    """Strictly negative steps of every output channel along every input axis (Canon only requires own axis)."""
    return sum(int((np.diff(G[..., c], axis=ax) < 0).sum()) for c in range(3) for ax in range(3))


def mean_de(A, B):
    return float(de2000(srgb_to_lab(A), srgb_to_lab(B)).mean())


class MonotoneProjectionTest(unittest.TestCase):
    def test_iso_matches_reference_pava(self):
        from scipy.optimize import isotonic_regression
        rng = np.random.default_rng(3)
        a = rng.normal(size=(40, 33)).cumsum(-1) * 0.2 + rng.normal(size=(40, 33))
        ref = np.stack([isotonic_regression(r).x for r in a])
        np.testing.assert_allclose(PM._iso_last(a), ref, atol=1e-12)

    def test_monotone3_zero_violations_and_l2_optimal_vs_finish_only(self):
        rng = np.random.default_rng(5)
        Y = bw_luma() + 0.03 * rng.normal(size=(33, 33, 33))
        before = PM.axis_violations(Y)
        self.assertTrue(all(v > 0 for v in before.values()), before)
        Yp, info = PM.monotone3(Y)
        self.assertEqual(PM.axis_violations(Yp), {"R": 0, "G": 0, "B": 0})
        self.assertEqual(info["violations_after"], {"R": 0, "G": 0, "B": 0})
        # Dykstra gets (much) closer to Y than the bare cummax/cummin finish (the L2 projection is the closest).
        self.assertLess(((Yp - Y) ** 2).sum(), ((PM._monotone_finish(Y) - Y) ** 2).sum())
        # Already monotone input: untouched, no iterations.
        Z, zi = PM.monotone3(np.asarray(X @ PM.LUMA))
        np.testing.assert_array_equal(Z, X @ PM.LUMA); self.assertEqual(zi["dykstra_iters"], 0)

    def test_monotone3_one_iteration_still_exact(self):
        Y = bw_luma()
        Yp, info = PM.monotone3(Y, iters=1)
        self.assertEqual(PM.axis_violations(Yp), {"R": 0, "G": 0, "B": 0})


class NeutralMonoTest(unittest.TestCase):
    """1) pure neutral black and white with dY/db < 0."""

    def test_neutral_zero_residual_zero_violations_better_dE(self):
        y = bw_luma()
        self.assertTrue((np.diff(y, axis=2) < 0).any(), "synthetic look must darken blues")
        C = np.repeat(y[..., None], 3, -1)
        own = PM.q12(PM.monotone_own(C))
        out, info = PM.mono_project(C); G = PM.q12(out)
        # the problem: own-channel flattens B only -> coloured residual
        self.assertGreater(PM.tint_spread(own)["RB"], 10.0)
        self.assertEqual(PM.tint_spread(G), {"RG": 0.0, "GB": 0.0, "RB": 0.0})
        self.assertEqual(PM.mono_count(G), {"R": 0, "G": 0, "B": 0})
        self.assertEqual(all_axes_violations(G), 0)
        self.assertEqual(info["toning"], "neutral")
        de_own, de_mono = mean_de(own, C), mean_de(G, C)
        self.assertLess(de_mono, de_own)
        self.assertLess(float(de2000(srgb_to_lab(G), srgb_to_lab(C)).max()), float(de2000(srgb_to_lab(own), srgb_to_lab(C)).max()))

    def test_compose33_mono_and_detection(self):
        T = np.repeat(bw_luma()[..., None], 3, -1)
        M = np.clip(grid(17) ** 1.08, 0, 1)
        self.assertTrue(PM.detect_mono(T)[0])
        info = {}
        G = PM.compose33(M, T, mono=True, info=info)
        self.assertEqual(G.shape, (33, 33, 33, 3))
        self.assertEqual(PM.tint_spread(G), {"RG": 0.0, "GB": 0.0, "RB": 0.0})
        self.assertEqual(PM.mono_count(G), {"R": 0, "G": 0, "B": 0}); self.assertEqual(all_axes_violations(G), 0)
        self.assertEqual(info["projection"]["violations_after"], {"R": 0, "G": 0, "B": 0})
        self.assertGreater(info["own_channel_would_give_tint_8bit"]["RB"], 5.0)

    def test_tiny_noise_tint_is_snapped_to_neutral(self):
        rng = np.random.default_rng(9)
        C = np.clip(np.repeat(bw_luma()[..., None], 3, -1) + rng.uniform(-0.6, 0.6, (33, 33, 33, 3)) / 255, 0, 1)
        G = PM.q12(PM.mono_project(C)[0])
        self.assertEqual(PM.tint_spread(G), {"RG": 0.0, "GB": 0.0, "RB": 0.0})


class TonedMonoTest(unittest.TestCase):
    """2) subtle green / sepia toned black and white with dY/db < 0."""

    def _check(self, direction):
        C = toned(bw_luma(), direction)
        self.assertTrue(PM.detect_mono(C)[0])
        out, info = PM.mono_project(C); G = PM.q12(out)
        self.assertEqual(info["toning"], "toned")
        self.assertEqual(PM.mono_count(G), {"R": 0, "G": 0, "B": 0}); self.assertEqual(all_axes_violations(G), 0)
        # gray-axis toning curve preserved: tint at a given luma matches the target's gray-axis tint at that luma
        i = np.arange(33); cd = C[i, i, i]; gd = G[i, i, i]
        yc, yg = cd @ PM.LUMA, gd @ PM.LUMA
        for c in range(3):
            want = np.interp(yg, yc, cd[:, c] - yc)
            self.assertLess(float(np.abs((gd[:, c] - yg) - want).max() * 255), 0.75)
        self.assertAlmostEqual(PM.tint_spread(G[i, i, i])["RB"], PM.tint_spread(cd)["RB"], delta=1.0)
        for k, v in PM.tint_spread(cd).items():                              # every channel pair of the toning kept
            self.assertAlmostEqual(PM.tint_spread(G[i, i, i])[k], v, delta=1.0, msg=k)
        # the tint really is there (green lifts G against R and B, so its R-B spread alone is small)
        self.assertGreater(max(PM.tint_spread(G[i, i, i]).values()), 3.0)
        # equal (projected) luma -> identical colour: no residual from the subject colour
        Yp, _ = PM.monotone3(PM.luma(C))
        _, inv = np.unique(Yp.ravel(), return_inverse=True)
        flat = G.reshape(-1, 3); hi = np.full((inv.max() + 1, 3), -np.inf); lo = np.full_like(hi, np.inf)
        np.maximum.at(hi, inv, flat); np.minimum.at(lo, inv, flat)
        self.assertEqual(float((hi - lo).max()), 0.0)
        self.assertGreater(int(np.bincount(inv).max()), 1)                    # there are such groups
        # own-channel leaves subject-colour residual: off the toning curve by several 8-bit levels
        tone = PM.mono_tone_curve(C)
        self.assertLessEqual(PM.off_curve_8bit(G, tone), 0.5)
        self.assertGreater(PM.off_curve_8bit(PM.q12(PM.monotone_own(C)), tone), 10.0)
        self.assertLess(mean_de(G, C), mean_de(PM.q12(PM.monotone_own(C)), C))

    def test_sepia(self):
        self._check(SEPIA)

    def test_green(self):
        self._check(GREEN)


class ColourLookNotDetectedTest(unittest.TestCase):
    """3) low-saturation / vintage colour looks: auto never fires, colour path bit-identical."""

    def test_detection_rejects_colour_and_accepts_mono(self):
        for s in (0.1, 0.15, 0.3, 0.6, 1.0):
            det, m = PM.detect_mono(vintage(s))
            self.assertFalse(det, (s, m))
        det, m = PM.detect_mono(colour_pop()); self.assertFalse(det, m)
        self.assertFalse(PM.detect_mono(X)[0])                          # identity look
        for C in (np.repeat(bw_luma()[..., None], 3, -1), toned(bw_luma(), SEPIA), toned(bw_luma(), GREEN)):
            self.assertTrue(PM.detect_mono(C)[0])
        self.assertFalse(PM.detect_mono(np.zeros((17, 17, 17, 3)))[0])

    def test_resolve_mono_modes(self):
        V, B = vintage(0.2), np.repeat(bw_luma()[..., None], 3, -1)
        self.assertEqual(PM.resolve_mono("auto", V)[:2], (False, False))
        self.assertEqual(PM.resolve_mono("auto", B)[:2], (True, True))
        self.assertEqual(PM.resolve_mono("on", V)[:2], (True, False))
        self.assertEqual(PM.resolve_mono("off", B), (False, None, None))
        with self.assertRaises(ValueError):
            PM.resolve_mono("yes", B)

    def test_colour_compose_bit_identical_to_previous_formula(self):
        M = np.clip(grid(17) ** 1.08 + 0.02 * (grid(17)[..., [1, 2, 0]] - grid(17)), 0, 1)
        for s in (0.15, 0.4):
            T = vintage(s)
            g = grid(33).reshape(-1, 3)
            C = np.clip(apply_lut_tetra(T, np.clip(apply_lut(M, g), 0, 1)), 0, 1).reshape(33, 33, 33, 3)
            ref = PM.q12(PM.monotone_own(C))
            apply_, _, _ = PM.resolve_mono("auto", T)
            np.testing.assert_array_equal(PM.compose33(M, T, mono=apply_), ref)
            np.testing.assert_array_equal(PM.compose33(M, T), ref)


class BuildLutCliTest(unittest.TestCase):
    """4a) build_lut.py --mono parsing and the report fields, end to end on synthetic images."""

    def test_parse_mono(self):
        self.assertEqual(build_lut.parse_args([]).mono, "auto")
        for v in ("auto", "on", "off"):
            self.assertEqual(build_lut.parse_args([f"--mono={v}"]).mono, v)
            self.assertEqual(build_lut.parse_args(["--mono", v]).mono, v)
        for bad in (["--mono=yes"], ["--mono"], ["--mon=on"], ["--mono=ON"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                build_lut.parse_args(bad)
            self.assertEqual(cm.exception.code, 2, bad)

    def _run(self, T, argv):
        rng = np.random.default_rng(11)

        def fake_load(img, base, need_target=False, **kw):
            x = rng.uniform(0, 1, (48, 48, 3)); yA = np.clip(x ** 1.05, 0, 1)
            return {"x": x, "yA": yA, "yT": np.clip(apply_lut_tetra(T, yA), 0, 1), "valid": np.ones((48, 48), bool),
                    "valid_M": np.ones((48, 48), bool), "labA": srgb_to_lab(yA)}

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            with contextlib.ExitStack() as st:
                for p in (mock.patch.object(common, "require_baseline", lambda *a, **k: ["s1", "s2"]),
                          mock.patch.object(common, "REPORTS", td / "reports"), mock.patch.object(common, "CACHE", td / "cache"),
                          mock.patch.object(common, "LUT_PATH", td / "cache" / "lut.npy"),
                          mock.patch.object(PM, "load_T", lambda: T), mock.patch.object(data, "load", fake_load)):
                    st.enter_context(p)
                st.enter_context(contextlib.redirect_stdout(io.StringIO()))
                self.assertEqual(build_lut.main(["--lams=2", "--samples=1500"] + argv), 0)
            return np.load(td / "cache" / "lut.npy"), json.loads((td / "reports" / "lut_build.json").read_text())

    def test_build_lut_mono_auto_on_bw(self):
        G, rep = self._run(toned(bw_luma(), SEPIA), [])
        self.assertEqual((rep["mono_mode"], rep["mono_detected"], rep["mono_applied"]), ("auto", True, True))
        self.assertEqual(rep["config"]["mono"], "auto")
        self.assertEqual(rep["mono"], {"R": 0, "G": 0, "B": 0}); self.assertEqual(all_axes_violations(G), 0)
        ml = rep["mono_lut"]
        self.assertEqual(ml["toning"], "toned"); self.assertLessEqual(ml["off_curve_8bit"], 0.5)
        self.assertEqual(ml["projection"]["violations_after"], {"R": 0, "G": 0, "B": 0})
        self.assertIn("gain_p90", ml["detect"])

    def test_build_lut_neutral_knee_stays_neutral(self):
        G, rep = self._run(np.repeat(bw_luma()[..., None], 3, -1), ["--knee=0.85:233"])
        self.assertTrue(rep["mono_applied"])
        self.assertEqual(rep["mono_lut"]["residual_tint_8bit"], {"RG": 0.0, "GB": 0.0, "RB": 0.0})
        self.assertEqual(PM.tint_spread(G), {"RG": 0.0, "GB": 0.0, "RB": 0.0}); self.assertEqual(all_axes_violations(G), 0)

    def test_build_lut_colour_auto_identical_to_off(self):
        T = vintage(0.25)
        Ga, ra = self._run(T, [])
        Go, ro = self._run(T, ["--mono=off"])
        self.assertEqual((ra["mono_detected"], ra["mono_applied"]), (False, False))
        self.assertEqual((ro["mono_detected"], ro["mono_applied"]), (None, False))
        np.testing.assert_array_equal(Ga, Go)
        self.assertEqual(ra["summary"], ro["summary"])


def _base_with_crosstalk():
    """Own-channel monotone (as Canon requires) but G and B fall along r. G falls fast enough (0.6 per unit r against
    the mono LUT's luma weights ~0.4 R / ~0.8 G) that LUT∘base falls along r, so own-channel flattening of the neutral
    composition flattens R only and tints it."""
    t = X.copy()
    t[..., 1] = np.clip(0.4 * G_ + 0.6 * (1 - R_), 0, 1)
    t[..., 2] = np.clip(0.05 + 0.95 * B_ - 0.05 * R_, 0, 1)
    t = PM.q12(t)
    assert PM.mono_count(t) == {"R": 0, "G": 0, "B": 0}
    return t


class ComposeWithBaseTest(unittest.TestCase):
    """4b) build_pf3 composition LUT ∘ base tables must not bring residual colour back into a mono LUT."""

    def setUp(self):
        self.neutral = PM.q12(PM.mono_project(np.repeat(bw_luma()[..., None], 3, -1))[0])
        self.sepia = PM.q12(PM.mono_project(toned(bw_luma(), SEPIA))[0])

    def test_identity_base_keeps_lut(self):
        ident = PM.q12(X)
        for G in (self.neutral, self.sepia):
            for tone in (None, PM.mono_tone_curve(G)):
                ap, st = build_pf3.compose_table(G, ident, tone)
                self.assertLessEqual(float(np.abs(ap - G).max() * 255), 0.5)
                self.assertEqual(st["violations_after"], {"R": 0, "G": 0, "B": 0})
        # 12-bit identity codes sit up to 0.5 LSB off the nodes k/32; read back as nodes they keep G bit for bit
        for G in (self.neutral, self.sepia):
            np.testing.assert_array_equal(build_pf3.compose_table(G, ident, None)[0], G)
        ap, _ = build_pf3.compose_table(self.neutral, ident, PM.mono_tone_curve(self.neutral))
        np.testing.assert_array_equal(ap, self.neutral)

    def test_snap_q12_nodes(self):
        k = np.arange(33) / 32
        self.assertTrue((PM.q12(k) != k).any())                                 # the codes really are off-node
        np.testing.assert_array_equal(PM.snap_q12_nodes(PM.q12(k)), k)
        v = PM.q12(np.linspace(0, 1, 4096))
        off = v[~np.isin(v, PM.q12(k))]
        np.testing.assert_array_equal(PM.snap_q12_nodes(off), off)               # other codes untouched
        self.assertLessEqual(float(np.abs(PM.snap_q12_nodes(v) - v).max() * 4095), 0.5)

    def test_luma_exact_on_neutral(self):
        v = PM.q12(np.random.default_rng(2).uniform(0, 1, 5000))
        np.testing.assert_array_equal(PM.luma(np.repeat(v[:, None], 3, 1)), v)
        c = np.array([[0.2, 0.5, 0.9]]); np.testing.assert_array_equal(PM.luma(c), c @ PM.LUMA)

    def test_crosstalk_base_own_path_tints_mono_path_does_not(self):
        t = _base_with_crosstalk()
        own, st_own = build_pf3.compose_table(self.neutral, t, None)
        self.assertEqual(st_own["mode"], "own")
        self.assertGreater(st_own["violations_before"]["R"], 0)             # LUT∘base really falls along r
        self.assertGreater(PM.tint_spread(own)["RG"], 0.0)                 # the hazard is real
        ap, st = build_pf3.compose_table(self.neutral, t, PM.mono_tone_curve(self.neutral))
        self.assertEqual(st["mode"], "mono")
        self.assertEqual(st["residual_tint_8bit"], {"RG": 0.0, "GB": 0.0, "RB": 0.0})
        self.assertEqual(st["violations_after"], {"R": 0, "G": 0, "B": 0}); self.assertEqual(all_axes_violations(ap), 0)
        ap, st = build_pf3.compose_table(self.sepia, t, PM.mono_tone_curve(self.sepia))
        self.assertLessEqual(st["off_curve_8bit"], 0.5)
        self.assertEqual(st["violations_after"], {"R": 0, "G": 0, "B": 0}); self.assertEqual(all_axes_violations(ap), 0)
        i = np.arange(33)
        self.assertGreater(PM.tint_spread(ap[i, i, i])["RB"], 3.0)          # toning survives the composition


def _dll_ok():
    return os.name == "nt" and Path(common.EDS_DLL).is_file()


@unittest.skipUnless(_dll_ok(), "Canon EdsCFParse.dll not installed")
class MonoPf3WithCanonDllTest(unittest.TestCase):
    """4c) build_pf3.main on a mono LUT with the installed Canon DLL, in a temp folder inside _work."""

    def test_build_pf3_mono_lut(self):
        import canon_engine as E
        import check_pf3
        from pf3io import read_all, table_to_array
        with tempfile.TemporaryDirectory(dir=WORK_DIR, prefix="_mono_test_") as td:
            tmp = Path(td)
            base = tmp / "ref" / "PSE_Standard.pf3"; base.parent.mkdir()
            E.create_generated_base_pf3(common.EDS_DLL, base, "Standard")
            G = PM.q12(PM.mono_project(np.repeat(bw_luma()[..., None], 3, -1))[0])
            np.save(tmp / "lut.npy", G)
            (tmp / "reports").mkdir()
            (tmp / "reports" / "lut_build.json").write_text(json.dumps({"config": {"base": "Standard"}, "mono_applied": True}))
            with contextlib.ExitStack() as st:
                for p in (mock.patch.object(common, "USER_BASE_PF3", base), mock.patch.object(common, "PF3_DIR", tmp / "pf3"),
                          mock.patch.object(common, "REPORTS", tmp / "reports"), mock.patch.object(common, "LUT_PATH", tmp / "lut.npy"),
                          mock.patch.object(common, "CACHE", tmp / "cache")):
                    st.enter_context(p)
                st.enter_context(contextlib.redirect_stdout(io.StringIO()))
                self.assertEqual(build_pf3.main(["--name=MonoTest_v1"]), 0)
            out = tmp / "pf3" / "MonoTest_v1_LUT.pf3"
            self.assertEqual(out.stat().st_size, common.PF3_LUT_SIZE)
            self.assertTrue(check_pf3.check_file(out)["ok"])
            log = json.loads((tmp / "reports" / "pf3_build.json").read_text())
            self.assertTrue(log["mono_applied"]); self.assertEqual(log["mono_toning"], "neutral")
            for k, v in log["compose_monotone_projection"].items():
                self.assertEqual(v["mode"], "mono", k)
                self.assertEqual(v["residual_tint_8bit"], {"RG": 0.0, "GB": 0.0, "RB": 0.0}, k)
            props = read_all(out)
            for key in (0x40001070, 0x40001071):
                t = table_to_array(props[key])
                self.assertEqual(PM.tint_spread(t), {"RG": 0.0, "GB": 0.0, "RB": 0.0})
                self.assertEqual(PM.mono_count(t), {"R": 0, "G": 0, "B": 0})


if __name__ == "__main__":
    unittest.main()
