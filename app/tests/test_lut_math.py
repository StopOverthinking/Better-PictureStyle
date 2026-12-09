"""A2 math backend tests (no Canon software needed; PF3 I/O uses a mock codec).

Run: python -m unittest app.tests.test_lut_math
"""

from __future__ import annotations

import shutil
import struct
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from app.core import lut_math as lm
from app.core import pf3_codec as pc
from app.core.lut_math import Adjustments

ATOL = 1e-6
RNG = np.random.default_rng(1234)


def mono_violations(lut: np.ndarray) -> int:
    """Own-channel inversions after 12-bit quantization (same rule as Track B check_pf3)."""
    q = np.round(np.clip(lut, 0.0, 1.0) * 4095.0)
    return sum(int((np.diff(q[..., c], axis=c) < -0.5).sum()) for c in range(3))


def write_cube(path: Path, values_bgr: np.ndarray, title: str | None = None,
               dmin=None, dmax=None) -> Path:
    """values_bgr: [b, g, r, 3] array -> standard R-fastest .cube file."""
    size = values_bgr.shape[0]
    lines = ["# test cube", ""]
    if title is not None:
        lines.append(f'TITLE "{title}"')
    lines.append(f"LUT_3D_SIZE {size}")
    if dmin is not None:
        lines.append("DOMAIN_MIN " + " ".join(map(str, dmin)))
    if dmax is not None:
        lines.append("DOMAIN_MAX " + " ".join(map(str, dmax)))
    lines.extend("%.6f %.6f %.6f" % tuple(row) for row in values_bgr.reshape(-1, 3))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def cube_from_fn(size: int, fn) -> np.ndarray:
    axis = np.linspace(0.0, 1.0, size)
    b, g, r = np.meshgrid(axis, axis, axis, indexing="ij")
    return np.stack(fn(r, g, b), axis=-1)


def synthetic_pf3_bytes(fill: int = 7) -> bytes:
    data = bytearray((np.arange(pc.EXPECTED_PF3_SIZE) * fill % 251).astype(np.uint8).tobytes())
    data[0:8] = b"\x00\x00\x30\x00PSP\x00"
    struct.pack_into(">I", data, 8, pc.EXPECTED_PF3_SIZE - 12)
    return bytes(data)


class MockCodec:
    def __init__(self, props=None):
        self.props = props or {}
        self.writes: list[tuple[Path, dict]] = []

    def read_all(self, path, wanted=None):
        return dict(self.props)

    def write_all(self, path, props):
        pc.check_properties(props)
        path = Path(path)
        path.write_bytes(synthetic_pf3_bytes(fill=3))
        self.writes.append((path, dict(props)))
        return path


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutmath_"))
        self.addCleanup(shutil.rmtree, self.tmp, True)


# ---------------------------------------------------------------------------
class IdentityTest(unittest.TestCase):
    def test_identity_lut(self):
        lut = lm.identity_lut33()
        self.assertEqual((lut.shape, lut.dtype), ((33, 33, 33, 3), np.float32))
        self.assertEqual((lut.min(), lut.max()), (0.0, 1.0))
        np.testing.assert_array_equal(lut[0, 0, 0], (0, 0, 0))
        np.testing.assert_array_equal(lut[32, 0, 0], (1, 0, 0))
        np.testing.assert_array_equal(lut[0, 32, 0], (0, 1, 0))
        np.testing.assert_array_equal(lut[0, 0, 32], (0, 0, 1))
        np.testing.assert_array_equal(lut[32, 32, 32], (1, 1, 1))
        canon = pc.table_bytes_to_array(pc.identity_table()) / 4095.0
        np.testing.assert_allclose(lut, canon, atol=0.5 / 4095)

    def test_identity_image_is_exact(self):
        ramp = np.stack(np.meshgrid(np.arange(256), np.arange(256), indexing="ij"), -1)
        img = np.concatenate([ramp, ramp[..., :1][:, ::-1]], axis=-1).astype(np.uint8)
        rand = RNG.integers(0, 256, (61, 47, 3), dtype=np.uint8)
        for image in (img, rand):
            np.testing.assert_array_equal(lm.apply_lut33_to_image(image, lm.identity_lut33()), image)


# ---------------------------------------------------------------------------
class AdjustmentTest(unittest.TestCase):
    def setUp(self):
        self.I = lm.identity_lut33()
        self.L = RNG.random((33, 33, 33, 3), dtype=np.float32)

    def test_identity_noop(self):
        self.assertTrue(Adjustments().is_identity)
        np.testing.assert_array_equal(lm.apply_adjustments(self.L, Adjustments()), self.L)

    def test_clamped(self):
        self.assertEqual(Adjustments(150, -99, 99, 7).clamped(), Adjustments(100, -50, 50, 7))
        self.assertFalse(Adjustments(strength=99).is_identity)

    def test_strength(self):
        np.testing.assert_allclose(lm.apply_adjustments(self.L, Adjustments(strength=0)), self.I, atol=ATOL)
        np.testing.assert_allclose(lm.apply_adjustments(self.L, Adjustments(strength=50)),
                                   0.5 * (self.I + self.L), atol=ATOL)

    def test_brightness(self):
        np.testing.assert_allclose(lm.apply_adjustments(self.I, Adjustments(brightness=50)),
                                   np.clip(self.I + 0.25, 0, 1), atol=ATOL)
        np.testing.assert_allclose(lm.apply_adjustments(self.I, Adjustments(brightness=-20)),
                                   np.clip(self.I - 0.1, 0, 1), atol=ATOL)

    def test_contrast(self):
        up = lm.apply_adjustments(self.I, Adjustments(contrast=50))
        down = lm.apply_adjustments(self.I, Adjustments(contrast=-50))
        np.testing.assert_allclose(up, np.clip((self.I - 0.5) * 1.5 + 0.5, 0, 1), atol=ATOL)
        np.testing.assert_allclose(down, (self.I - 0.5) * 0.5 + 0.5, atol=ATOL)
        np.testing.assert_allclose(up[16, 16, 16], (0.5, 0.5, 0.5), atol=ATOL)  # pivot
        self.assertAlmostEqual(float(down.min()), 0.25, places=6)
        self.assertAlmostEqual(float(down.max()), 0.75, places=6)

    def test_saturation(self):
        # Identity luma rises along every axis, so the monotone projection is a no-op here.
        y_i = (self.I @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32))
        gray = lm.apply_adjustments(self.I, Adjustments(saturation=-50))
        for c in range(3):
            np.testing.assert_allclose(gray[..., c], y_i, atol=ATOL)
        y_i = y_i[..., None]
        np.testing.assert_allclose(lm.apply_adjustments(self.I, Adjustments(saturation=50)),
                                   np.clip(y_i + (self.I - y_i) * 2.0, 0, 1), atol=ATOL)
        # Arbitrary source: luma mix, then own-channel monotone projection.
        y = (self.L @ lm.LUMA_709)[..., None]
        np.testing.assert_allclose(lm.apply_adjustments(self.L, Adjustments(saturation=-20)),
                                   lm.monotone_own(np.clip(y + (self.L - y) * 0.6, 0, 1)), atol=ATOL)

    def test_monotone_own(self):
        fixed = lm.monotone_own(self.L)
        self.assertGreater(mono_violations(self.L), 0)
        self.assertEqual(mono_violations(fixed), 0)
        np.testing.assert_array_equal(lm.monotone_own(fixed), fixed)        # idempotent
        np.testing.assert_array_equal(lm.monotone_own(self.I), self.I)      # monotone input unchanged
        self.assertEqual(fixed.dtype, np.float32)

    def test_saturation_keeps_canon_tables_monotone(self):
        # Film-like look: own-channel monotone, but G and B fall as input R rises
        # (cross-channel terms). Plain luma mixing inverts R along the r axis.
        r, g, b = (self.I[..., i] for i in range(3))
        look = np.stack((0.15 + 0.7 * r, g * (1.0 - 0.9 * r), b * (1.0 - 0.9 * r)), axis=-1)
        look = look.astype(np.float32)
        self.assertEqual(mono_violations(look), 0)
        y = (look @ lm.LUMA_709)[..., None]
        self.assertGreater(mono_violations(np.clip(y + (look - y) * 0.2, 0, 1)), 0)  # unprojected mix
        for adj in (Adjustments(saturation=-15), Adjustments(saturation=-50), Adjustments(saturation=15),
                    Adjustments(saturation=50), Adjustments(85, 6, 12, -15), Adjustments(60, -20, 40, 35)):
            table = pc.table_bytes_to_array(pc.array_to_table_bytes(lm.apply_adjustments(look, adj)))
            self.assertEqual(mono_violations(table.astype(np.float32) / pc.TABLE_MAX), 0, adj)

    def test_output_range_and_type(self):
        for adj in (Adjustments(0, 50, 50, 50), Adjustments(100, -50, -50, -50),
                    Adjustments(37, 50, -50, 50), Adjustments(100, 50, 50, 50)):
            out = lm.apply_adjustments(self.L * 1.4 - 0.2, adj)
            self.assertEqual((out.shape, out.dtype), ((33, 33, 33, 3), np.float32))
            self.assertGreaterEqual(float(out.min()), 0.0)
            self.assertLessEqual(float(out.max()), 1.0)

    def test_bad_shape(self):
        with self.assertRaises(lm.LutError):
            lm.apply_adjustments(np.zeros((17, 17, 17, 3)), Adjustments())


# ---------------------------------------------------------------------------
class CubeParseTest(TempDirTest):
    def test_17_resampled_linear_and_axis_order(self):
        fn = lambda r, g, b: (0.9 * r, 0.5 * g + 0.1, 0.3 * b + 0.6)  # noqa: E731
        path = write_cube(self.tmp / "look17.cube", cube_from_fn(17, fn), title="Look 17")
        lut, title = lm.parse_cube_file(path)
        self.assertEqual((lut.shape, lut.dtype, title), ((33, 33, 33, 3), np.float32, "Look 17"))
        I = lm.identity_lut33()
        expected = np.stack(fn(I[..., 0], I[..., 1], I[..., 2]), axis=-1)
        np.testing.assert_allclose(lut, expected, atol=1e-5)

    def test_33_exact_transpose(self):
        vals_bgr = RNG.random((33, 33, 33, 3)).astype(np.float32)
        lut, title = lm.parse_cube_file(write_cube(self.tmp / "rand33.cube", vals_bgr))
        self.assertEqual(title, "rand33")
        np.testing.assert_allclose(lut, vals_bgr.transpose(2, 1, 0, 3), atol=1e-6)
        # spot check: cube row index r + g*N + b*N^2 -> lut[r, g, b]
        r, g, b = 5, 11, 29
        row = vals_bgr.reshape(-1, 3)[r + g * 33 + b * 33 * 33]
        np.testing.assert_allclose(lut[r, g, b], row, atol=1e-6)

    def test_other_sizes(self):
        for size in (2, 32, 65):
            with self.subTest(size=size):
                cube = cube_from_fn(size, lambda r, g, b: (r, g, b))
                lut, _ = lm.parse_cube_file(write_cube(self.tmp / f"id{size}.cube", cube))
                np.testing.assert_allclose(lut, lm.identity_lut33(), atol=1e-5)

    def test_domain(self):
        cube = cube_from_fn(2, lambda r, g, b: (r, g, b))  # nodes at inputs 0 and 2
        lut, _ = lm.parse_cube_file(write_cube(self.tmp / "dom.cube", cube, dmin=(0, 0, 0), dmax=(2, 2, 2)))
        np.testing.assert_allclose(lut, lm.identity_lut33() / 2.0, atol=1e-6)

    def test_invalid_cubes(self):
        good = "LUT_3D_SIZE 2\n" + "0 0 0\n" * 8
        cases = {
            "no_size": "0 0 0\n" * 8,
            "one_d": "LUT_1D_SIZE 4\n" + "0 0 0\n" * 4,
            "rows": "LUT_3D_SIZE 2\n" + "0 0 0\n" * 7,
            "text": good.replace("0 0 0\n", "0 0 x\n", 1),
            "cols": good.replace("0 0 0\n", "0 0\n", 1),
            "nan": good.replace("0 0 0\n", "nan 0 0\n", 1),
            "domain": "DOMAIN_MIN 1 1 1\nDOMAIN_MAX 0 0 0\n" + good,
            "size_val": "LUT_3D_SIZE abc\n",
            "empty": "",
        }
        for name, text in cases.items():
            with self.subTest(name):
                path = self.tmp / f"{name}.cube"
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(lm.CubeError) as ctx:
                    lm.parse_cube_file(path)
                self.assertEqual(ctx.exception.code, "cube_invalid")
                self.assertEqual(lm.user_error_key(ctx.exception), "cube_invalid")


# ---------------------------------------------------------------------------
def reference_trilinear(lut: np.ndarray, rgb) -> np.ndarray:
    pos = np.asarray(rgb, dtype=np.float64) / 255.0 * 32
    lo = np.minimum(np.floor(pos).astype(int), 31)
    f = pos - lo
    out = np.zeros(3)
    for dr in (0, 1):
        for dg in (0, 1):
            for db in (0, 1):
                w = (f[0] if dr else 1 - f[0]) * (f[1] if dg else 1 - f[1]) * (f[2] if db else 1 - f[2])
                out += w * lut[lo[0] + dr, lo[1] + dg, lo[2] + db]
    return np.clip(np.floor(out * 255 + 0.5), 0, 255)


class ImagePreviewTest(unittest.TestCase):
    def test_performance_and_accuracy_800px(self):
        img = RNG.integers(0, 256, (533, 800, 3), dtype=np.uint8)
        lut = lm.identity_lut33() ** 2.2
        lut[..., 0] = 1.0 - lut[..., 0]
        lm.apply_lut33_to_image(img, lut)  # warm-up
        timings = []
        for _ in range(3):
            start = time.perf_counter()
            out = lm.apply_lut33_to_image(img, lut)
            timings.append(time.perf_counter() - start)
        self.assertEqual((out.shape, out.dtype), (img.shape, np.uint8))
        # Target is <30 ms on a desktop CPU; bound is generous to stay stable on slow CI.
        self.assertLess(min(timings), 0.15, f"best {min(timings) * 1000:.1f} ms")
        ys = RNG.integers(0, 533, 300)
        xs = RNG.integers(0, 800, 300)
        for y, x in zip(ys, xs):
            ref = reference_trilinear(lut, img[y, x])
            self.assertLessEqual(np.abs(out[y, x].astype(int) - ref).max(), 1, f"pixel {(y, x)}")

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            lm.apply_lut33_to_image(np.zeros((4, 4, 3), np.float32), lm.identity_lut33())
        with self.assertRaises(ValueError):
            lm.apply_lut33_to_image(np.zeros((4, 4), np.uint8), lm.identity_lut33())


# ---------------------------------------------------------------------------
class ExportTest(TempDirTest):
    def setUp(self):
        super().setUp()
        self.src_bytes = synthetic_pf3_bytes()
        self.src = self.tmp / "source.pf3"
        self.src.write_bytes(self.src_bytes)
        self.look = lm.identity_lut33() ** 1.5
        table = pc.array_to_table_bytes(self.look)
        self.props = pc.generated_pf3_properties("Standard", "Orig")
        self.props[pc.TABLE_A] = table
        self.props[pc.TABLE_B] = table
        self.codec = MockCodec(self.props)

    def load(self):
        return lm.load_lut_document(self.src, codec=self.codec)

    def test_load_pf3(self):
        doc = self.load()
        self.assertTrue(doc.is_pf3 and doc.tables_available and not doc.is_cube)
        self.assertEqual(doc.style_name, "Orig")
        np.testing.assert_allclose(doc.preview_lut, self.look, atol=0.5 / 4095 + 1e-6)

    def test_identity_fast_path_is_byte_exact(self):
        doc = self.load()
        for name in (None, "Orig"):
            with self.subTest(name=name):
                dst = self.tmp / f"copy_{name}.pf3"
                self.assertEqual(lm.export_adjusted_pf3(doc, Adjustments(), name, dst, self.codec), dst)
                self.assertEqual(dst.read_bytes(), self.src_bytes)
        self.assertEqual(self.codec.writes, [])
        self.assertEqual(list(self.tmp.glob(".*.tmp")), [])
        self.assertEqual(self.src.read_bytes(), self.src_bytes)

    def test_adjusted_pf3_updates_tables_only(self):
        doc = self.load()
        adj = Adjustments(strength=80, brightness=10, contrast=-5, saturation=20)
        lm.export_adjusted_pf3(doc, adj, None, self.tmp / "adj.pf3", self.codec)
        self.assertEqual(len(self.codec.writes), 1)
        written = self.codec.writes[0][1]
        for prop, table in ((pc.TABLE_A, doc.table_a), (pc.TABLE_B, doc.table_b)):
            self.assertEqual(written[prop], pc.array_to_table_bytes(lm.apply_adjustments(table, adj)))
            self.assertNotEqual(written[prop], self.props[prop])
        for prop, _size in pc.PROPERTY_ORDER:
            if prop not in pc.BIG_TABLES:
                self.assertEqual(written[prop], self.props[prop], f"0x{prop:08X} changed")

    def test_rename_only_keeps_tables(self):
        doc = self.load()
        lm.export_adjusted_pf3(doc, Adjustments(), "New Name", self.tmp / "renamed.pf3", self.codec)
        written = self.codec.writes[0][1]
        self.assertEqual(pc.extract_style_name(written[pc.STYLE_NAME_PROP]), "New Name")
        self.assertEqual(written[pc.TABLE_A], self.props[pc.TABLE_A])
        self.assertEqual(written[pc.TABLE_B], self.props[pc.TABLE_B])

    def test_cube_builds_generated_properties(self):
        cube = cube_from_fn(17, lambda r, g, b: (0.9 * r, 0.5 * g + 0.1, 0.3 * b + 0.6))
        doc = lm.load_lut_document(write_cube(self.tmp / "film.cube", cube, title="Film"), codec=self.codec)
        self.assertTrue(doc.is_cube)
        self.assertEqual(doc.style_name, "Film")
        adj = Adjustments(saturation=-25)
        lm.export_adjusted_pf3(doc, adj, "Cube Look", self.tmp / "cube.pf3", self.codec)
        written = self.codec.writes[0][1]
        expected = pc.generated_pf3_properties("Standard", "Cube Look")
        table = pc.array_to_table_bytes(lm.apply_adjustments(doc.table_b, adj))
        self.assertEqual(written[pc.TABLE_A], table)
        self.assertEqual(written[pc.TABLE_B], table)
        for prop, _size in pc.PROPERTY_ORDER:
            if prop not in pc.BIG_TABLES:
                self.assertEqual(written[prop], expected[prop], f"0x{prop:08X}")

    def test_fallback_without_canon_software(self):
        err = pc.EdsCFParseError("no dll", code="canon_dll_missing")
        with mock.patch.object(pc.EdsCFParseCodec, "from_environment", side_effect=err):
            doc = lm.load_lut_document(self.src)
            self.assertFalse(doc.tables_available)
            self.assertEqual(doc.unavailable_code, "canon_dll_missing")
            dst = self.tmp / "fallback_copy.pf3"
            lm.export_adjusted_pf3(doc, Adjustments(), None, dst)
            self.assertEqual(dst.read_bytes(), self.src_bytes)
            with self.assertRaises(lm.LutError) as ctx:
                lm.export_adjusted_pf3(doc, Adjustments(brightness=5), None, self.tmp / "x.pf3")
            self.assertEqual(ctx.exception.code, "canon_dll_missing")
            self.assertEqual(lm.user_error_key(ctx.exception), "eos_utility_missing")

    def test_load_errors(self):
        bad = self.tmp / "notes.txt"
        bad.write_text("x", encoding="utf-8")
        cases = ((bad, "unsupported_file_type"), (self.tmp / "missing.pf3", "file_not_found"))
        for path, code in cases:
            with self.assertRaises(lm.LutError) as ctx:
                lm.load_lut_document(path, codec=self.codec)
            self.assertEqual(ctx.exception.code, code)
        broken = self.tmp / "broken.pf3"
        broken.write_bytes(self.src_bytes[:-1])
        with self.assertRaises(pc.Pf3FormatError) as ctx:
            lm.load_lut_document(broken, codec=self.codec)
        self.assertEqual(lm.user_error_key(ctx.exception), "pf3_invalid")


if __name__ == "__main__":
    unittest.main()
