"""Track B hardening tests: CLI argument parsing (B-2) and option validation (B-6), shared style-name validator (B-9),
source-manifest cache invalidation (B-1), check_pf3 gate decisions and build_pf3 temp-file writes (B-3),
ANSI RAW path encoding in the shared DPP worker (E-1) / single hook wrap in dpp.py (E-3), vendor sync (T-3).

Everything runs on temp directories / synthetic arrays; the owner's cache, renders, reports and pf3 folders are never
written. Tests that need the installed Canon EdsCFParse.dll are skipped without it.

Run from repository root:
    python -m unittest discover -s template/_work/tests -v
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

TESTS_DIR = Path(__file__).resolve().parent
WORK_DIR = TESTS_DIR.parent
TEMPLATE_DIR = WORK_DIR.parent
REPO_ROOT = TEMPLATE_DIR.parent
SCRIPTS_DIR = WORK_DIR / "scripts"
VENDOR_DIR = WORK_DIR / "vendor"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import common  # noqa: E402  (also puts vendor/ on sys.path)
import build_T  # noqa: E402
import build_lut  # noqa: E402
import build_pf3  # noqa: E402
import check_pf3  # noqa: E402
import pack  # noqa: E402
import prep_targets  # noqa: E402
import preview_grid  # noqa: E402
import register  # noqa: E402
import render_bases  # noqa: E402
import pf3io  # noqa: E402


def _exit_code(fn, *args):
    """Run fn(*args) expecting SystemExit; return its code (stderr usage text swallowed)."""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            fn(*args)
        except SystemExit as ex:
            return ex.code
    return None


class ArgParsingTest(unittest.TestCase):
    """B-2 / B-6: typos, unknown options and positionals -> exit 2; '=' and space-separated values both work."""

    def test_build_lut(self):
        self.assertEqual(build_lut.parse_args([]).base, "Standard")
        self.assertEqual(build_lut.parse_args([]).lams, [0.5, 2.0, 8.0])
        self.assertEqual(build_lut.parse_args([]).samples, 150_000)
        self.assertIsNone(build_lut.parse_args([]).knee)
        self.assertEqual(build_lut.parse_args(["--base", "Neutral"]).base, "Neutral")
        self.assertEqual(build_lut.parse_args(["--base=Faithful"]).base, "Faithful")
        self.assertEqual(build_lut.parse_args(["--knee=0.85:233"]).knee, (0.85, 233.0))
        self.assertEqual(build_lut.parse_args(["--knee", "0.85:233"]).knee, (0.85, 233.0))
        self.assertEqual(build_lut.parse_args(["--lams=1,4", "--samples", "1000"]).lams, [1.0, 4.0])
        for bad in (["--bsae=Neutral"], ["--base=Neutrl"], ["Neutral"], ["--kne=0.85:233"], ["--knee=0.85"],
                    ["--knee=0.95:233"], ["--knee=0.85:256"], ["--knee=0:233"], ["--knee=nan:233"], ["--knee=0.85:233:1"],
                    ["--lams=0,2"], ["--lams=a"], ["--samples=0"], ["--samples=1.5"], ["--base"]):
            self.assertEqual(_exit_code(build_lut.parse_args, bad), 2, bad)

    def test_build_pf3(self):
        a = build_pf3.parse_args(["--name", "MyFilm_v1"])
        self.assertEqual((a.name, a.sharpness, a.native), ("MyFilm_v1", None, False))
        self.assertEqual(a.titles, {"LUT": "MyFilm_v1_LUT"})
        a = build_pf3.parse_args(["--name=MyFilm_v1", "--sharpness=7:5:5", "--native"])
        self.assertEqual(a.sharpness, (7, 5, 5))
        self.assertEqual(a.titles["Native"], "MyFilm_v1_Native")
        self.assertEqual(build_pf3.parse_args(["--sharpness", "0:1:1"]).sharpness, (0, 1, 1))
        with mock.patch.object(common, "STYLE_NAME", "EnvStyle"):
            self.assertEqual(build_pf3.parse_args([]).name, "EnvStyle")
        # title boundary: <NAME>_LUT if it fits 31 bytes, else bare <NAME> + one WARN; never truncated
        a = build_pf3.parse_args(["--name=" + "A" * 27])
        self.assertEqual((a.titles["LUT"], a.title_warnings), ("A" * 27 + "_LUT", []))
        for n in (28, 31):
            a = build_pf3.parse_args(["--name=" + "A" * n])
            self.assertEqual(a.titles["LUT"], "A" * n)
            self.assertEqual(len(a.title_warnings), 1)
            self.assertIn("A" * n + "_LUT", a.title_warnings[0]); self.assertIn("WARN", a.title_warnings[0])
        a = build_pf3.parse_args(["--name=" + "A" * 24, "--native"])
        self.assertEqual((a.titles, a.title_warnings), ({"LUT": "A" * 24 + "_LUT", "Native": "A" * 24 + "_Native"}, []))
        for n in (25, 31):
            a = build_pf3.parse_args(["--name=" + "A" * n, "--native"])
            self.assertEqual(a.titles["Native"], "A" * n)
            self.assertEqual(len(a.title_warnings), 1 if n < 28 else 2)
        for bad in (["--nmae=X"], ["--name"], ["X"], ["--name=..\\x"], ["--name=a/b"], ["--name=café"],
                    ["--name=" + "A" * 32], ["--name=" + "A" * 32, "--native"],
                    ["--sharpness=2:2"], ["--sharpness=8:2:3"], ["--sharpness=2:0:3"], ["--sharpness=2:2:6"],
                    ["--sharpness=a:b:c"], ["--sharpness=-1:2:3"], ["--sharpnes=2:2:3"], ["--nat"]):
            self.assertEqual(_exit_code(build_pf3.parse_args, bad), 2, bad)

    def test_pack_and_preview_and_check(self):
        self.assertEqual(pack.parse_args(["--name", "X_v2"]).name, "X_v2")
        self.assertEqual(pack.parse_args(["--name=X_v2"]).name, "X_v2")
        for bad in (["--nmae=X"], ["--name=..\\x"], ["--name=../x"], ["X"], ["--name="]):
            self.assertEqual(_exit_code(pack.parse_args, bad), 2, bad)
        self.assertEqual(preview_grid.parse_args(["--lut", "a.npy"]).lut, "a.npy")
        self.assertEqual(preview_grid.parse_args(["--lut=a.npy"]).lut, "a.npy")
        for bad in (["--lutt=a.npy"], ["a.npy"], ["--lu=a.npy"]):
            self.assertEqual(_exit_code(preview_grid.parse_args, bad), 2, bad)
        self.assertEqual(_exit_code(check_pf3.main, ["--strict", "x.pf3"]), 2)

    def test_build_T(self):
        p = build_T._parse_args
        self.assertEqual((p([]).with_photos, p([]).from_xmp), (None, None))
        self.assertEqual(p(["--with-photos"]).with_photos, 0.2)
        self.assertEqual(p(["--with-photos=0.5"]).with_photos, 0.5)
        self.assertEqual(p(["--with-photos", "0.5"]).with_photos, 0.5)
        self.assertEqual(p(["--with-photos=0"]).with_photos, 0.0)
        self.assertEqual(p(["--from-xmp", "a b.xmp"]).from_xmp, "a b.xmp")
        self.assertEqual(p(["--from-xmp=x=y.xmp"]).from_xmp, "x=y.xmp")
        for bad in (["--with-photo"], ["--with-photos=-1"], ["--with-photos=nan"], ["--with-photos=inf"],
                    ["--with-photos=abc"], ["--from-xmp"], ["--from-xmp="], ["--from_xmp=a.xmp"], ["a.xmp"],
                    ["--from-xmp=a.xmp", "--with-photos"], ["--with-photos", "--from-xmp", "a.xmp"]):
            self.assertEqual(_exit_code(build_T.main, bad), 2, bad)

    def test_build_T_with_photos_zero_really_is_zero(self):
        """--with-photos=0 must weight the Hald samples 0 (it used to become 0.2 via `W_HALD or 0.2`)."""
        import data
        import lutfit
        import tifffile
        seen = []

        def fake_fit(X, Y, n=17, lam=1.0, w=None, prior=None, mu=1e-3):
            seen.append(None if w is None else np.asarray(w, float))
            return lutfit.grid(n)

        rng = np.random.default_rng(0)
        fake = {"valid_T": np.ones((4, 4), bool), "yA": rng.random((4, 4, 3)), "yT": rng.random((4, 4, 3)),
                "lens_mismatch": False}
        for weight, expect in (("0", 0.0), ("0.7", 0.7), (None, None)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp); seen.clear()
                hald = (np.linspace(0, 65535, 48).reshape(4, 4, 3)).astype(np.uint16)
                tifffile.imwrite(root / "HaldCLUT_AdobeStandard.tif", hald)
                tifffile.imwrite(root / "HaldCLUT_Identity.tif", hald)
                (root / "cache" / "aligned").mkdir(parents=True)
                np.save(root / "cache" / "aligned" / "X_target.npy", np.zeros((4, 4, 3), np.float32))
                argv = [] if weight is None else [f"--with-photos={weight}"]
                with mock.patch.object(common, "HALD_ADOBE", root / "HaldCLUT_AdobeStandard.tif"), \
                        mock.patch.object(common, "HALD_TARGET", root / "HaldCLUT_Identity.tif"), \
                        mock.patch.object(common, "ROOT", root), mock.patch.object(common, "IMAGES", ["X"]), \
                        mock.patch.object(common, "CACHE", root / "cache"), \
                        mock.patch.object(common, "T_PATH", root / "cache" / "G_T33.npy"), \
                        mock.patch.object(common, "REPORTS", root / "reports"), \
                        mock.patch.object(data, "load", lambda i, *a, **k: fake), \
                        mock.patch.object(lutfit, "fit_lut", fake_fit), \
                        contextlib.redirect_stdout(io.StringIO()):
                    build_T.main(argv)
                if expect is None:
                    self.assertEqual(len(seen), 1)            # Hald-only T, no joint fit with a single image
                    continue
                joint = seen[-1]
                self.assertIsNotNone(joint)
                np.testing.assert_allclose(joint[-16:], expect)   # the 16 Hald samples
                self.assertTrue(np.all(joint[:-16] == 1.0))


class StyleNameTest(unittest.TestCase):
    """B-9: one validator for build_pf3 and pack."""

    def test_valid_names(self):
        for name in ("MyFilm_v1", "My_Film_v1", "Look_v1", "NewStyle", "A-b.c+d (2)", "x" * 31):
            self.assertIsNone(common.style_name_error(name), name)
            self.assertEqual(common.validate_style_name(name), name)

    def test_invalid_names(self):
        for name in ("", "..\\x", "../x", "a/b", "a\\b", "C:x", 'a"b', "a|b", "a?b", "a*b", "a<b", "café", "필름",
                     "x" * 32, " x", "x ", "x.", "..", ".", "a\tb", "a\x00b", None):
            self.assertIsNotNone(common.style_name_error(name), repr(name))
            with self.assertRaises(ValueError):
                common.validate_style_name(name)

    def test_pf3_title_never_truncates(self):
        self.assertEqual(common.pf3_title("x" * 27, "_LUT"), ("x" * 27 + "_LUT", None))
        for n in (28, 31):
            title, warn = common.pf3_title("x" * n, "_LUT")
            self.assertEqual(title, "x" * n); self.assertIn("WARN", warn)
        self.assertEqual(common.pf3_title("x" * 24, "_Native"), ("x" * 24 + "_Native", None))
        self.assertEqual(common.pf3_title("x" * 25, "_Native")[0], "x" * 25)
        with self.assertRaises(ValueError):
            common.pf3_title("x" * 32, "_LUT")
        self.assertEqual(len(pf3io.title_bytes("x" * 31)), 32)
        with self.assertRaises(ValueError):
            pf3io.title_bytes("x" * 32)
        with self.assertRaises(UnicodeEncodeError):
            pf3io.title_bytes("café")


class CacheInvalidationTest(unittest.TestCase):
    """B-1: cache/source_manifest.json stamps (size + mtime_ns) of each output's sources."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / "_work" / "cache"
        self.patches = [mock.patch.object(common, "ROOT", self.root), mock.patch.object(common, "CACHE", self.cache),
                        mock.patch.object(common, "ALIGNED", self.cache / "aligned"),
                        mock.patch.object(common, "RENDERS", self.root / "_work" / "renders")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self._tmp.cleanup()

    def _write(self, path, data=b"x"):
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data); return path

    def _touch_later(self, path, data):
        st = path.stat()
        path.write_bytes(data)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

    def test_cache_status_rules(self):
        src = self._write(self.root / "X.tif", b"look A")
        out = self._write(self.cache / "targets" / "X_target_linAdobe.npy")
        # no record: strict (target) -> stale, non-strict (baseline) -> up to date
        self.assertEqual(common.cache_status(out, [src], strict=True)[0], False)
        self.assertEqual(common.cache_status(out, [src], strict=False)[0], True)
        common.record_sources(out, [src])
        self.assertEqual(common.cache_status(out, [src], strict=True), (True, "up to date"))
        self._touch_later(src, b"look B, different size")
        ok, why = common.cache_status(out, [src], strict=True)
        self.assertFalse(ok); self.assertIn("changed", why)
        self.assertFalse(common.cache_status(out, [src], strict=False)[0])     # recorded + changed -> stale
        common.record_sources(out, [src])
        self.assertTrue(common.cache_status(out, [src], strict=True)[0])
        # same size, only mtime differs -> stale
        self._touch_later(src, b"look C, different size")
        self.assertFalse(common.cache_status(out, [src], strict=True)[0])
        # missing source: baseline keeps, target rebuilds
        common.record_sources(out, [src]); src.unlink()
        self.assertTrue(common.cache_status(out, [src], strict=False)[0])
        self.assertFalse(common.cache_status(out, [src], strict=True)[0])
        # missing output
        self.assertEqual(common.cache_status(self.cache / "nope.npy", [], strict=False), (False, "missing"))
        # explicit invalidation (upstream regenerated) beats a non-strict missing record
        common.invalidate_outputs([out], "input regenerated")
        ok, why = common.cache_status(out, [src], strict=False)
        self.assertFalse(ok); self.assertIn("input regenerated", why)
        manifest = common.load_source_manifest()
        self.assertEqual(manifest["version"], 1)
        self.assertIn("_work/cache/targets/X_target_linAdobe.npy", manifest["outputs"])

    def test_corrupt_manifest_is_ignored(self):
        out = self._write(self.cache / "aligned" / "X_adobe.npy")
        self._write(self.cache / common.SOURCE_MANIFEST_NAME, b"{not json")
        self.assertTrue(common.cache_status(out, [self.root / "X_AdobeStandard.tif"], strict=False)[0])
        self.assertFalse(common.cache_status(out, [self.root / "X.tif"], strict=True)[0])

    def test_baseline_outputs_without_record_or_source_are_kept(self):
        # shipped baseline: aligned adobe + renders, no manifest, <ID>_AdobeStandard.tif release asset absent
        self._write(self.cache / "aligned" / "X_adobe.npy")
        self._write(self.root / "_work" / "renders" / "X_Standard.png")
        self._write(self.root / "X.CR3")
        self.assertTrue(register.output_status("X", "adobe")[0])
        self.assertTrue(render_bases.render_status("X", "Standard")[0])
        self.assertTrue(prep_targets.output_status("X", "adobe")[1] == "missing")   # targets/ not shipped
        self._write(self.cache / "targets" / "X_adobe_linAdobe.npy")
        self.assertTrue(prep_targets.output_status("X", "adobe")[0])
        # target outputs without a record are always rebuilt
        self._write(self.cache / "aligned" / "X_target.npy")
        self._write(self.cache / "targets" / "X_target_linAdobe.npy")
        self._write(self.root / "X.tif")
        self.assertFalse(register.output_status("X", "target")[0])
        self.assertFalse(prep_targets.output_status("X", "target")[0])

    def test_render_rebuilt_when_raw_replaced(self):
        raw = self._write(self.root / "X.CR3", b"raw 1")
        png = self._write(self.root / "_work" / "renders" / "X_Standard.png")
        common.record_sources(png, [raw])
        self.assertTrue(render_bases.render_status("X")[0])
        self._touch_later(raw, b"raw 2 replaced")
        self.assertFalse(render_bases.render_status("X")[0])

    def test_prep_targets_main_skip_regenerate_and_invalidate_register(self):
        import tifffile
        tif = self.root / "X.tif"
        tifffile.imwrite(tif, np.full((6, 8, 3), 30000, np.uint16))
        self._write(self.cache / "aligned" / "X_adobe.npy")          # baseline present -> default kinds = target
        self._write(self.root / "_work" / "renders" / "X_Standard.png")
        aligned_target = self._write(self.cache / "aligned" / "X_target.npy")
        out = self.cache / "targets" / "X_target_linAdobe.npy"

        def run(argv):
            buf = io.StringIO()
            with mock.patch.object(common, "IMAGES", ["X"]), \
                    mock.patch.object(common, "render_size", lambda img: (4, 3)), contextlib.redirect_stdout(buf):
                self.assertEqual(prep_targets.main(argv), 0)
            return buf.getvalue()

        run([])
        self.assertEqual(np.load(out).shape, (3, 4, 3))
        common.record_sources(aligned_target, register.sources("X", "target"))   # as register.py would
        self.assertTrue(register.output_status("X", "target")[0])
        self.assertIn("skip (up to date)", run([]))
        # new look exported over <ID>.tif -> target cache rebuilt, register notices
        tifffile.imwrite(tif, np.full((6, 8, 3), 10000, np.uint16))
        os.utime(tif, ns=(time.time_ns(), time.time_ns() + 5_000_000_000))
        log = run([])
        self.assertIn("rebuild (source changed: X.tif)", log)
        self.assertLess(float(np.load(out).mean()), 0.1)
        self.assertFalse(register.output_status("X", "target")[0])
        self.assertIn("skip (up to date)", run(["target"]))
        # --force still rebuilds
        self.assertNotIn("skip", run(["target", "--force"]))
        # baseline adobe cache without record and without source TIFF: kept (no error)
        self._write(self.cache / "targets" / "X_adobe_linAdobe.npy")
        self.assertIn("X adobe skip", run(["adobe"]))

    def test_positional_kinds_rejected(self):
        for mod in (prep_targets, register):
            self.assertEqual(_exit_code(mod.parse_args, ["targets"]), 2)
            self.assertEqual(_exit_code(mod.parse_args, ["--forse"]), 2)
            self.assertEqual(mod.parse_args(["adobe", "target", "--force"]).kinds, ["adobe", "target"])
        self.assertEqual(_exit_code(render_bases.parse_args, ["--al"]), 2)
        self.assertEqual(_exit_code(render_bases.parse_args, ["X", "Standrad"]), 2)
        self.assertEqual(_exit_code(render_bases.parse_args, ["X", "Standard", "1"]), 2)
        self.assertEqual(_exit_code(render_bases.parse_args, ["--all", "Standard", "X"]), 2)
        a = render_bases.parse_args(["--all", "Standard,Neutral", "--force"])
        self.assertEqual((a.batch, a.styles, a.force), (True, ["Standard", "Neutral"], True))
        a = render_bases.parse_args(["X", "Faithful", "1:-1,0.5:0"])
        self.assertEqual((a.batch, a.img, a.styles, a.shifts), (False, "X", ["Faithful"], [(1.0, -1.0), (0.5, 0.0)]))
        self.assertTrue(render_bases.parse_args([]).batch)

    def test_build_T_xmp_mode_warns_about_leftover_target_caches(self):
        # reuse the synthetic XMP of the main suite through xmp_profile's own loader: only the WARN line matters here
        import xmp_profile
        self._write(self.cache / "aligned" / "X_target.npy")
        g = xmp_profile._grid(33)
        buf = io.StringIO()
        with mock.patch.object(common, "IMAGES", ["X"]), \
                mock.patch.object(common, "T_PATH", self.cache / "G_T33.npy"), \
                mock.patch.object(common, "REPORTS", self.root / "_work" / "reports"), \
                mock.patch.object(xmp_profile, "load_xmp_profile_as_srgb33", lambda p, target_n=33: (g, {
                    "grid_vs_identity_meanabs_8bit": 0.0, "warnings": []})), \
                mock.patch("data.load", side_effect=RuntimeError("diagnostics stop here")), \
                contextlib.redirect_stdout(buf):
            with self.assertRaises(RuntimeError):
                build_T.main(["--from-xmp", "look.xmp"])
        self.assertIn("WARN: --from-xmp", buf.getvalue())
        self.assertIn("stale-risk", buf.getvalue())
        self.assertIn("X", buf.getvalue())


class CheckPf3GateTest(unittest.TestCase):
    """B-3: monotonicity violations and unknown base ids fail the gate."""
    KNOWN = (0x81, 0x82, 0x83, 0x84, 0x85, 0x88)
    HDR = {"0x40001070": (12, 3, 33), "0x40001071": (12, 3, 33)}
    MONO0 = {"0x40001070": {"R": 0, "G": 0, "B": 0}, "0x40001071": {"R": 0, "G": 0, "B": 0}}

    def test_known_ids_match_engine(self):
        import canon_engine as E
        self.assertEqual(set(E.PICTURE_STYLE_IDS.values()), set(self.KNOWN))

    def test_gate_decisions(self):
        g = check_pf3.gate_errors
        self.assertEqual(g(common.PF3_LUT_SIZE, b"PSP", self.HDR, self.MONO0, 0x81, self.KNOWN), [])
        mono = {"0x40001070": {"R": 0, "G": 2, "B": 0}, "0x40001071": {"R": 0, "G": 0, "B": 0}}
        errs = g(common.PF3_LUT_SIZE, b"PSP", self.HDR, mono, 0x81, self.KNOWN)
        self.assertEqual(len(errs), 1); self.assertIn("monotonicity", errs[0])
        errs = g(common.PF3_LUT_SIZE, b"PSP", self.HDR, self.MONO0, 0x99, self.KNOWN)
        self.assertEqual(len(errs), 1); self.assertIn("0x99", errs[0])
        self.assertEqual(len(g(100, b"XXX", {"0x40001070": (8, 3, 17)}, self.MONO0, 0x81, self.KNOWN)), 3)

    def test_missing_file(self):
        r = check_pf3.check_file(WORK_DIR / "definitely_missing.pf3")
        self.assertEqual((r["ok"], r["errors"]), (False, ["not found"]))


def _dll_ok():
    return os.name == "nt" and Path(common.EDS_DLL).is_file()


@unittest.skipUnless(_dll_ok(), "Canon EdsCFParse.dll not installed")
class Pf3WithCanonDllTest(unittest.TestCase):
    """B-3 end to end with the installed Canon DLL, in a temp folder inside _work (pf3io write guard)."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(dir=WORK_DIR, prefix="_hardening_test_")
        self.tmp = Path(self._tmp.name)
        import canon_engine as E
        base = self.tmp / "ref" / "PSE_Standard.pf3"; base.parent.mkdir()
        E.create_generated_base_pf3(common.EDS_DLL, base, "Standard")
        self.base = base

    def tearDown(self):
        self._tmp.cleanup()

    def _patches(self, lut):
        np.save(self.tmp / "lut.npy", lut)
        return [mock.patch.object(common, "USER_BASE_PF3", self.base), mock.patch.object(common, "PF3_DIR", self.tmp / "pf3"),
                mock.patch.object(common, "REPORTS", self.tmp / "reports"), mock.patch.object(common, "LUT_PATH", self.tmp / "lut.npy"),
                mock.patch.object(common, "CACHE", self.tmp / "cache")]

    def _run_build(self, argv, extra=()):
        from lutfit import grid
        with contextlib.ExitStack() as st:
            for p in self._patches(grid(33)) + list(extra):
                st.enter_context(p)
            st.enter_context(contextlib.redirect_stdout(io.StringIO()))
            return build_pf3.main(argv)

    def test_build_pf3_success_replaces_atomically(self):
        self.assertEqual(self._run_build(["--name", "HardenTest_v1"]), 0)
        out = self.tmp / "pf3" / "HardenTest_v1_LUT.pf3"
        self.assertEqual(out.stat().st_size, common.PF3_LUT_SIZE)
        self.assertEqual([p.name for p in (self.tmp / "pf3").iterdir()], [out.name])
        r = check_pf3.check_file(out)
        self.assertTrue(r["ok"], r); self.assertEqual(r["title"], "HardenTest_v1_LUT")

    def test_build_pf3_long_name_uses_bare_title_with_warn(self):
        name = "L" * 31
        buf = io.StringIO()
        from lutfit import grid
        with contextlib.ExitStack() as st:
            for p in self._patches(grid(33)):
                st.enter_context(p)
            st.enter_context(contextlib.redirect_stdout(buf))
            self.assertEqual(build_pf3.main([f"--name={name}"]), 0)
        out = self.tmp / "pf3" / f"{name}_LUT.pf3"
        self.assertEqual(out.stat().st_size, common.PF3_LUT_SIZE)
        self.assertEqual(check_pf3.check_file(out)["title"], name)
        self.assertIn(f"WARN: PF3 내부 제목을 '{name}'", buf.getvalue())
        import json
        rec = json.loads((self.tmp / "reports" / "pf3_build.json").read_text())["pf3"]["LUT"]
        self.assertEqual((rec["title"], rec["inspect_title"]), (name, name))

    def test_build_pf3_failed_checks_leave_no_final_file(self):
        import model as PM
        real = PM.mono_count
        fake = lambda G: {k: (v + 1 if k == "G" else v) for k, v in real(G).items()}
        rc = self._run_build(["--name=HardenFail_v1"], [mock.patch.object(build_pf3.PM, "mono_count", fake)])
        self.assertEqual(rc, 1)
        self.assertEqual(list((self.tmp / "pf3").iterdir()), [])

    def test_check_pf3_rejects_nonmonotone_and_unknown_base(self):
        from pf3io import read_all, write_all, table_to_array, array_to_table
        props = read_all(self.base)
        t = table_to_array(props[0x40001070]).copy(); t[5, 0, 0, 0], t[6, 0, 0, 0] = 0.6, 0.1   # R decreases along R
        bad_mono = dict(props); bad_mono[0x40001070] = array_to_table(t)
        bad_id = dict(props); bad_id[0x114] = (0x99).to_bytes(4, "little")
        write_all(self.tmp / "mono.pf3", bad_mono); write_all(self.tmp / "id.pf3", bad_id)
        r = check_pf3.check_file(self.tmp / "mono.pf3")
        self.assertFalse(r["ok"]); self.assertTrue(any("monotonicity" in e for e in r["errors"]), r)
        r = check_pf3.check_file(self.tmp / "id.pf3")
        self.assertFalse(r["ok"]); self.assertTrue(any("0x99" in e for e in r["errors"]), r)
        self.assertTrue(check_pf3.check_file(self.base)["ok"])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(check_pf3.main([str(self.base), str(self.tmp / "mono.pf3")]), 1)
            self.assertEqual(check_pf3.main([str(self.base)]), 0)

    def test_write_guard_refuses_outside_work(self):
        with tempfile.TemporaryDirectory() as outside:
            with self.assertRaises(PermissionError):
                pf3io.write_all(Path(outside) / "x.pf3", read_all_props(self.base))


def read_all_props(path):
    from pf3io import read_all
    return read_all(path)


class AnsiRawPathTest(unittest.TestCase):
    """E-1: DppCreateFileStreamA gets the ANSI code page encoding, never UTF-8."""

    def setUp(self):
        import canon_dpp_worker as W
        self.W = W

    def test_ascii_and_codepage_paths(self):
        p = r"C:\photos\01_flowers.CR3"
        self.assertEqual(self.W.ansi_path_bytes(p), p.encode("mbcs") if os.name == "nt" else os.fsencode(p))

    @unittest.skipUnless(os.name == "nt", "Windows ANSI code page")
    def test_unrepresentable_path_short_path_fallback_or_clear_error(self):
        ch = "\u0D9A"   # Sinhala letter: not in any legacy ANSI code page
        try:
            ch.encode("mbcs")
            self.skipTest("ANSI code page is UTF-8: every path is representable")
        except UnicodeEncodeError:
            pass
        p = rf"C:\{ch}\x.CR3"
        with mock.patch.object(self.W, "_short_path", return_value=None):
            with self.assertRaisesRegex(ValueError, "ANSI code page"):
                self.W.ansi_path_bytes(p)
        with mock.patch.object(self.W, "_short_path", return_value=r"C:\ABCDEF~1\x.CR3"):
            self.assertEqual(self.W.ansi_path_bytes(p), rb"C:\ABCDEF~1\x.CR3")
        with mock.patch.object(self.W, "_short_path", return_value=p):
            with self.assertRaises(ValueError):
                self.W.ansi_path_bytes(p)
        # real GetShortPathNameW on a real file: either an encodable 8.3 path or a clear error
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / f"{ch}.CR3"; f.write_bytes(b"x")
            try:
                b = self.W.ansi_path_bytes(f)
            except ValueError:
                pass
            else:
                self.assertTrue(Path(b.decode("mbcs")).is_file())

    def test_worker_and_cli_use_the_helper(self):
        src = (VENDOR_DIR / "canon_dpp_worker.py").read_text(encoding="utf-8")
        self.assertIn("CreateFileStreamA(raw_bytes", src)
        self.assertNotIn("os.fsencode(raw_path)", src)
        import dpp
        self.assertNotIn("open_raw", dpp.Dpp.__dict__)        # base DppCore.open_raw is used
        self.assertNotIn('"mbcs"', (SCRIPTS_DIR / "dpp.py").read_text(encoding="utf-8"))

    def test_dpp_hook_wrapped_once(self):
        """E-3: N renders -> N hook calls, not 1 + 2 + ... + N."""
        import dpp
        calls = []
        W = self.W
        with mock.patch.dict(os.environ), \
                mock.patch.object(W.DppCore, "__init__", lambda self: None), \
                mock.patch.object(W.DppCore, "_fn", lambda self, *a: (lambda *x: 0)), \
                mock.patch.object(W.DppCore, "_apply_settings", lambda self, s: calls.append("apply")), \
                mock.patch.object(W.DppCore, "render", lambda self, raw, s, w, h: (self._apply_settings(s), np.zeros((1, 1, 3), np.uint8))[1]):
            d = dpp.Dpp("NS.ICC")
            d.hook = lambda dd: calls.append("hook")
            for _ in range(3):
                d.render_arr("x.CR3", {}, 1, 1)
        self.assertEqual(calls, ["apply", "hook"] * 3)


class VendorSyncTest(unittest.TestCase):
    """T-3: template/_work/vendor/* must stay byte-identical to studio/* (when studio/ is present)."""

    def test_vendor_files_identical_to_studio(self):
        studio = REPO_ROOT / "studio"
        if not studio.is_dir():
            self.skipTest("studio/ not present (standalone Track B package)")
        # NOTICE.md is folder-specific (it names its own folder); every vendored module must match studio/ exactly.
        pairs = [(v, studio / v.name) for v in sorted(VENDOR_DIR.glob("*.py")) if (studio / v.name).is_file()]
        self.assertGreaterEqual(len(pairs), 6, [v.name for v, _ in pairs])
        for v, s in pairs:
            self.assertEqual(v.read_bytes(), s.read_bytes(), f"vendor/{v.name} differs from studio/{v.name}")


if __name__ == "__main__":
    unittest.main()
