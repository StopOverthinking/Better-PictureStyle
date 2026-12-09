"""Tests for app/core/pf3_codec.py.

Pure tests always run. Live Canon DLL tests run only when env_detect finds
the DLL (64-bit PSE direct / 32-bit EU3 via SysWOW64 PowerShell bridge).
Reference PF3: a Standard base saved from the user's own Picture Style Editor
(BPS_REFERENCE_PF3 or template/_work/ref_pf3/PSE_Standard.pf3) when present,
otherwise a Standard base serialised by the installed DLL into a temp folder.
A user reference is only ever COPIED; it is never opened for writing.

Run: python -m unittest app.tests.test_pf3_codec
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import tempfile
import unittest
from pathlib import Path

from app.core import pf3_codec as c

REPO_ROOT = Path(__file__).resolve().parents[2]
REF_PF3 = REPO_ROOT / "template" / "_work" / "ref_pf3" / "PSE_Standard.pf3"
ENV_REFERENCE_PF3 = "BPS_REFERENCE_PF3"


def user_reference_pf3() -> Path | None:
    """Standard base saved from the user's own Picture Style Editor, if available."""
    raw = os.environ.get(ENV_REFERENCE_PF3, "").strip()
    for cand in ([Path(raw).expanduser()] if raw else []) + [REF_PF3]:
        if cand.is_file():
            return cand
    return None


def write_generated_reference(codec, path: Path) -> Path:
    """Standard base (identity 33^3 tables) serialised by the installed Canon DLL."""
    codec.write_all(path, c.generated_pf3_properties("Standard", "Standard"))
    return path


def synthetic_envelope(size: int = c.EXPECTED_PF3_SIZE) -> bytearray:
    data = bytearray(size)
    data[0:8] = b"\x00\x00\x30\x00PSP\x00"
    struct.pack_into(">I", data, 8, size - c.ENVELOPE_HEADER_SIZE)
    return data


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TempDirMixin:
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="t_", dir=c.ascii_work_dir()))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def write(self, name: str, data: bytes) -> Path:
        path = self.tmp / name
        path.write_bytes(bytes(data))
        return path


# ---------------------------------------------------------------------------
# Envelope
# ---------------------------------------------------------------------------
class EnvelopeTest(TempDirMixin, unittest.TestCase):
    def test_synthetic_valid(self):
        env = c.validate_pf3_envelope(self.write("ok.pf3", synthetic_envelope()))
        self.assertEqual(env.size, c.EXPECTED_PF3_SIZE)
        self.assertEqual(env.declared_length, c.EXPECTED_PF3_SIZE - 12)

    def test_reference_copy_valid(self):
        copy = self.tmp / "ref_copy.pf3"
        ref = user_reference_pf3()
        if ref is not None:
            shutil.copyfile(ref, copy)
        else:
            codec = direct_codec_or_none()
            if codec is None:
                self.skipTest("no reference PF3 and no 64-bit Canon EdsCFParse to generate one")
            write_generated_reference(codec, copy)
        self.assertEqual(c.validate_pf3_envelope(copy).size, c.EXPECTED_PF3_SIZE)

    def test_truncated(self):
        path = self.write("short.pf3", synthetic_envelope()[:-1])
        with self.assertRaises(c.Pf3FormatError) as ctx:
            c.validate_pf3_envelope(path)
        self.assertEqual(ctx.exception.code, "pf3_size")

    def test_oversized(self):
        path = self.write("big.pf3", synthetic_envelope() + b"\x00")
        with self.assertRaises(c.Pf3FormatError):
            c.validate_pf3_envelope(path)

    def test_bad_psp_header(self):
        data = synthetic_envelope()
        data[4:7] = b"XYZ"
        with self.assertRaises(c.Pf3FormatError) as ctx:
            c.validate_pf3_envelope(self.write("hdr.pf3", data))
        self.assertEqual(ctx.exception.code, "pf3_header")

    def test_bad_declared_length(self):
        data = synthetic_envelope()
        struct.pack_into(">I", data, 8, c.EXPECTED_PF3_SIZE - 11)
        with self.assertRaises(c.Pf3FormatError) as ctx:
            c.validate_pf3_envelope(self.write("len.pf3", data))
        self.assertEqual(ctx.exception.code, "pf3_header")

    def test_missing_file(self):
        with self.assertRaises(c.Pf3FormatError):
            c.validate_pf3_envelope(self.tmp / "nope.pf3")


# ---------------------------------------------------------------------------
# Tables / names / generated properties
# ---------------------------------------------------------------------------
class TableAndPropertyTest(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(len(c.PROPERTY_ORDER), 21)
        self.assertEqual(c.PROPERTY_SIZES[c.TABLE_A], c.TABLE_SIZE)
        self.assertEqual(c.PROPERTY_SIZES[c.TABLE_B], c.TABLE_SIZE)
        self.assertEqual(c.PROPERTY_SIZES[c.STYLE_NAME_PROP], 32)
        self.assertEqual(c.TABLE_SIZE, 6 + 33 ** 3 * 6)

    def test_validate_canon_table(self):
        table = c.identity_table()
        self.assertEqual(c.validate_canon_table(table), 33)
        with self.assertRaises(c.Pf3FormatError):
            c.validate_canon_table(table[:-6])
        bad = bytearray(table)
        struct.pack_into("<HHH", bad, 0, 12, 3, 17)
        with self.assertRaises(c.Pf3FormatError):
            c.validate_canon_table(bytes(bad))

    def test_array_roundtrip_and_layout(self):
        import numpy as np

        table = c.identity_table()
        arr = c.table_bytes_to_array(table)
        self.assertEqual(arr.shape, (33, 33, 33, 3))
        self.assertEqual(arr.dtype, np.uint16)
        self.assertEqual(tuple(arr[32, 0, 0]), (4095, 0, 0))   # [r, g, b] indexing
        self.assertEqual(tuple(arr[0, 32, 0]), (0, 4095, 0))
        self.assertEqual(tuple(arr[0, 0, 32]), (0, 0, 4095))
        self.assertEqual(c.array_to_table_bytes(arr), table)
        self.assertEqual(c.array_to_table_bytes(arr.astype(np.float64) / 4095.0), table)
        with self.assertRaises(c.Pf3FormatError):
            c.array_to_table_bytes(arr[:32])

    def test_style_name_encoding(self):
        encoded = c.encode_style_name("My Style")
        self.assertEqual(len(encoded), 32)
        self.assertEqual(c.extract_style_name(encoded), "My Style")
        long_name = c.encode_style_name("X" * 40)
        self.assertEqual(c.extract_style_name(long_name), "X" * 31)
        self.assertEqual(long_name[31:], b"\x00")
        self.assertEqual(c.extract_style_name(c.encode_style_name("한글A")), "??A")
        self.assertEqual(c.extract_style_name(c.encode_style_name("")), "")

    def test_generated_properties(self):
        props = c.generated_pf3_properties("Standard", "A0 Test")
        c.check_properties(props)
        self.assertEqual(set(props), set(c.PROPERTY_SIZES))
        self.assertEqual(int.from_bytes(props[c.STYLE_ID_PROP], "little"), c.STYLE_IDS["Standard"])
        self.assertEqual(c.extract_style_name(props[c.STYLE_NAME_PROP]), "A0 Test")
        self.assertEqual(props[c.TABLE_A], c.identity_table())
        self.assertEqual(props[c.TABLE_B], c.identity_table())
        self.assertEqual(props[0x4000100D], b"UD ")
        self.assertEqual(props[0x4000100C], b"\x01\x00")
        fallback = c.generated_pf3_properties("NoSuchStyle")
        self.assertEqual(int.from_bytes(fallback[c.STYLE_ID_PROP], "little"), c.STYLE_IDS["Neutral"])
        self.assertEqual(c.extract_style_name(fallback[c.STYLE_NAME_PROP]), "Neutral")

    def test_check_properties_rejects_bad_sizes(self):
        props = c.generated_pf3_properties()
        props[c.BASIC_PROP] = bytes(31)
        with self.assertRaises(c.Pf3FormatError):
            c.check_properties(props)
        props = c.generated_pf3_properties()
        del props[c.TABLE_B]
        with self.assertRaises(c.Pf3FormatError):
            c.check_properties(props)


# ---------------------------------------------------------------------------
# Live Canon DLL (direct 64-bit / bridge 32-bit)
# ---------------------------------------------------------------------------
_ENV = None


def canon_env():
    global _ENV
    if _ENV is None:
        from app.core.env_detect import detect_environment
        _ENV = detect_environment()
    return _ENV


def direct_codec_or_none() -> c.EdsCFParseCodec | None:
    """64-bit Picture Style Editor codec when this process can load it directly."""
    if os.name != "nt" or struct.calcsize("P") != 8:
        return None
    pse = canon_env().pse
    info = pse.edscfparse if pse else None
    if info is None or info.arch != 64:
        return None
    return c.EdsCFParseCodec(info.path, mode="direct")


class LiveCodecMixin(TempDirMixin):
    """Shared live checks; subclasses provide make_codec()."""

    def make_codec(self) -> c.EdsCFParseCodec:  # pragma: no cover - abstract
        raise NotImplementedError

    def setUp(self):
        if os.name != "nt":
            self.skipTest("Canon EdsCFParse requires Windows")
        super().setUp()
        self.codec = self.make_codec()

    def _ref_copy(self) -> Path:
        copy = self.tmp / "ref_input.pf3"
        ref = user_reference_pf3()
        if ref is None:
            return write_generated_reference(self.codec, copy)
        shutil.copyfile(ref, copy)
        return copy

    def test_read_reference_and_atomic_roundtrip(self):
        ref = user_reference_pf3()
        before = sha256(ref) if ref is not None else None
        src = self._ref_copy()
        props = self.codec.read_all(src)
        c.check_properties(props)
        self.assertIn(int.from_bytes(props[c.STYLE_ID_PROP], "little"), c.STYLE_IDS.values())

        out = self.tmp / "roundtrip.pf3"
        self.assertEqual(self.codec.write_all(out, props), out)
        self.assertEqual(out.stat().st_size, c.EXPECTED_PF3_SIZE)
        c.validate_pf3_envelope(out)
        readback = self.codec.read_all(out)
        for prop, _size in c.PROPERTY_ORDER:
            self.assertEqual(readback[prop], props[prop], f"0x{prop:08X} mismatch")
        if ref is not None:
            self.assertEqual(sha256(ref), before, "reference PF3 was modified")
        self.assertEqual(list(self.tmp.glob(".roundtrip.pf3.*.tmp")), [], "staged temp file left behind")

    def test_write_generated_identity(self):
        props = c.generated_pf3_properties("Standard", "A0 Identity")
        out = self.tmp / "identity.pf3"
        self.codec.write_all(out, props)
        self.assertEqual(out.stat().st_size, c.EXPECTED_PF3_SIZE)
        c.validate_pf3_envelope(out)
        readback = self.codec.read_all(out)
        for prop, _size in c.PROPERTY_ORDER:
            self.assertEqual(readback[prop], props[prop], f"0x{prop:08X} mismatch")
        self.assertEqual(c.extract_style_name(readback[c.STYLE_NAME_PROP]), "A0 Identity")

    def test_invalid_props_never_create_output(self):
        props = c.generated_pf3_properties()
        props[c.TABLE_A] = props[c.TABLE_A][:-1]
        out = self.tmp / "never.pf3"
        with self.assertRaises(c.Pf3FormatError):
            self.codec.write_all(out, props)
        self.assertFalse(out.exists())


class DirectPse64Test(LiveCodecMixin, unittest.TestCase):
    def make_codec(self):
        if struct.calcsize("P") != 8:
            self.skipTest("direct 64-bit test needs 64-bit Python")
        pse = canon_env().pse
        info = pse.edscfparse if pse else None
        if info is None or info.arch != 64:
            self.skipTest("64-bit Picture Style Editor EdsCFParse not detected")
        codec = c.EdsCFParseCodec(info.path, mode="direct")
        self.assertEqual(codec.mode, "direct")
        return codec


class Bridge32Eu3Test(LiveCodecMixin, unittest.TestCase):
    def make_codec(self):
        eu3 = canon_env().eu3
        info = eu3.edscfparse if eu3 else None
        if info is None or info.arch != 32:
            self.skipTest("32-bit EOS Utility 3 EdsCFParse not detected")
        if c.syswow64_powershell() is None:
            self.skipTest("SysWOW64 Windows PowerShell not available")
        codec = c.EdsCFParseCodec(info.path, mode="bridge32", bridge_timeout=180.0)
        self.assertEqual(codec.mode, "bridge32")
        return codec


if __name__ == "__main__":
    unittest.main()
