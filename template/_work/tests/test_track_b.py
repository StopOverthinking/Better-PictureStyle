"""Track B automated test suite (B1 path cleanup, B2 agent docs, B3 XMP import, B4 ZIP separation).

Run from repository root:
    python -m unittest discover -s template/_work/tests -v
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import numpy as np

TESTS_DIR = Path(__file__).resolve().parent
WORK_DIR = TESTS_DIR.parent
TEMPLATE_DIR = WORK_DIR.parent
REPO_ROOT = TEMPLATE_DIR.parent
SCRIPTS_DIR = WORK_DIR / "scripts"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_T  # noqa: E402
import build_track_b_release as pkg_b  # noqa: E402
import common  # noqa: E402
import lcp  # noqa: E402
import validate_for_camera  # noqa: E402
import xmp_profile  # noqa: E402

# Built by concatenation so this test file does not match its own personal-path / shooting scans.
PERSONAL_LEAK_STRINGS = tuple(a + b for a, b in (
    ("D:\\", "사진들"),
    ("C:\\Users\\", "trudy"),
    ("포트라400", " 픽스"),
    ("Canon_PF3_", "카메라등록"),
    ("Canon_PF3_", "제작_템플릿"),
))

SHOOTING_PATTERNS = tuple(a + b for a, b in (
    ("EdsSend", "Command"),
    ("TakePic", "ture"),
    ("PressShutter", "Button"),
    ("kEdsCameraCommand", "_"),
    ("CameraCommand", "_TakePicture"),
    ("ShutterButton", "_Completely"),
    ("Remote", "Release"),
))


def _make_synthetic_xmp(
    table: np.ndarray,
    primaries_id: int = 0,
    gamma_id: int = 1,
    gamut: int = 0,
    min_amount: float = 0.0,
    max_amount: float = 2.0,
    profile_name: str = "TestFilm",
    extra_attrs: dict[str, str] | None = None,
) -> str:
    """Build a valid Adobe Creative Profile XMP string using the DNG big-table RGBTable codec."""
    div = table.shape[0]
    idx = np.arange(div, dtype=np.int64)
    nominal = (idx * 0xFFFF + (div >> 1)) // (div - 1)
    nom = np.stack(np.meshgrid(nominal, nominal, nominal, indexing="ij"), axis=-1)
    q = np.rint(np.clip(table, 0.0, 1.0) * 65535.0).astype(np.int64)
    deltas = ((q - nom) % 65536).astype("<u2")
    body = (
        struct.pack("<4I", 1, 1, 3, div)
        + deltas.tobytes()
        + struct.pack("<3I2d", primaries_id, gamma_id, gamut, min_amount, max_amount)
    )
    digest = hashlib.md5(body).hexdigest().upper()
    compressed = struct.pack("<I", len(body)) + zlib.compress(body, level=6)
    encoded = xmp_profile._adobe85_encode(compressed)
    extra_xml = ""
    if extra_attrs:
        extra_xml = "\n    ".join(f'crs:{k}="{v}"' for k, v in extra_attrs.items())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
    crs:PresetType="Look"
    crs:Name="{profile_name}"
    crs:RGBTable="{digest}"
    crs:Table_{digest}="{encoded}"
    {extra_xml}/>
 </rdf:RDF>
</x:xmpmeta>
"""


class B1PathDiscoveryTest(unittest.TestCase):
    def test_pse_dir_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_pse = Path(tmp) / "CustomPSE"
            fake_pse.mkdir()
            with mock.patch.dict(os.environ, {"CANON_PSE_DIR": str(fake_pse)}, clear=False):
                self.assertEqual(common.discover_pse_dir(), fake_pse)

    def test_eds_dll_root_and_dpp4lib_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "PSE"
            dpp = base / "DPP4Lib"
            dpp.mkdir(parents=True)
            alt_dll = dpp / "EdsCFParse.dll"
            alt_dll.write_bytes(b"fake")
            self.assertEqual(common.discover_eds_dll(base), alt_dll)

            root_dll = base / "EdsCFParse.dll"
            root_dll.write_bytes(b"fake2")
            self.assertEqual(common.discover_eds_dll(base), root_dll)

    def test_lcp_dir_env_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"ADOBE_LCP_DIR": tmp}, clear=False):
                self.assertEqual(lcp.discover_lcp_dir(), Path(tmp))

    def test_validate_for_camera_repo_and_standalone_fallback(self):
        base_pf3 = common.BASE_PF3
        self.assertTrue(base_pf3.is_file())
        # Repo-relative AST extraction mode
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CANON_REGISTER_CLI", None)
            self.assertEqual(validate_for_camera.validate_paths([str(base_pf3)]), 0)
        # Standalone fallback mode (no camera-register/)
        with mock.patch.object(common, "discover_register_cli", return_value=None):
            fn, src = validate_for_camera._load_validator()
            self.assertEqual(src, "builtin-spec")
            fn(base_pf3)  # should not raise

    def test_validate_for_camera_rejects_bad_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_size = Path(tmp) / "small.pf3"
            bad_size.write_bytes(b"\x00\x00\x30\x00PSP\x00" + b"\x00" * 100)
            self.assertEqual(validate_for_camera.validate_paths([str(bad_size)]), 1)

            bad_hdr = Path(tmp) / "badhdr.pf3"
            bad_hdr.write_bytes(b"\x00" * common.PF3_LUT_SIZE)
            self.assertEqual(validate_for_camera.validate_paths([str(bad_hdr)]), 1)

    def test_zero_personal_paths_in_track_b_scripts_and_docs(self):
        targets = list(SCRIPTS_DIR.glob("*.py")) + [
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "CLAUDE.md",
            TEMPLATE_DIR / "CLAUDE.md",
            TEMPLATE_DIR / "README.md",
            REPO_ROOT / "skills" / "canon-pf3-lut-workflow" / "SKILL.md",
            REPO_ROOT / "docs" / "product-direction.md",
            REPO_ROOT / "docs" / "picture-bridge-analysis.md",
        ]
        for path in targets:
            if path.name == "build_track_b_release.py":
                continue
            text = path.read_text(encoding="utf-8")
            for leak in PERSONAL_LEAK_STRINGS:
                self.assertNotIn(leak, text, f"Personal path {leak!r} leaked in {path}")

    def test_no_camera_shooting_calls_in_track_b_scripts(self):
        for path in SCRIPTS_DIR.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for pat in SHOOTING_PATTERNS:
                self.assertNotIn(pat, text, f"Forbidden shooting pattern {pat!r} found in {path}")


class B2AgentDocsTest(unittest.TestCase):
    def test_required_agent_docs_exist_and_align(self):
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        claude = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        tmpl_claude = (TEMPLATE_DIR / "CLAUDE.md").read_text(encoding="utf-8")
        skill = (REPO_ROOT / "skills" / "canon-pf3-lut-workflow" / "SKILL.md").read_text(encoding="utf-8")

        for token in ("434,511", "PSP", "0x40001070", "0x40001071", "check_pf3.py", "validate_for_camera.py", "--from-xmp", "비목표"):
            self.assertIn(token, agents, f"AGENTS.md missing required contract token: {token}")
        for doc_name, text in (("CLAUDE.md", claude), ("template/CLAUDE.md", tmpl_claude), ("SKILL.md", skill)):
            self.assertIn("AGENTS.md", text, f"{doc_name} must reference AGENTS.md as single source of truth")


class B3XmpProfileImportTest(unittest.TestCase):
    def test_adobe85_roundtrip_all_remainders_and_bounds(self):
        samples = [
            b"",
            b"\x00",
            b"\xff",
            b"\x01\x02",
            b"\x01\x02\x03",
            b"\x00\x00\x00\x00",
            b"\xff\xff\xff\xff",
            b"CanonPF3_33x33x33_LUT!",
            bytes(range(256)),
        ]
        for raw in samples:
            enc = xmp_profile._adobe85_encode(raw)
            self.assertEqual(xmp_profile.adobe85_decode(enc), raw)

    def test_identity_profile_roundtrip_all_25_color_spaces(self):
        g17 = xmp_profile._grid(17)
        g33_id = xmp_profile._grid(33)
        with tempfile.TemporaryDirectory() as tmp:
            for prim_id in xmp_profile.PRIMS:
                for gam_id in xmp_profile.GAMMAS:
                    with self.subTest(primaries=xmp_profile.PRIMS[prim_id], gamma=xmp_profile.GAMMAS[gam_id]):
                        p = Path(tmp) / f"id_{prim_id}_{gam_id}.xmp"
                        p.write_text(_make_synthetic_xmp(g17, primaries_id=prim_id, gamma_id=gam_id), encoding="utf-8")
                        g33, meta = xmp_profile.load_xmp_profile_as_srgb33(p, target_n=33)
                        self.assertEqual(g33.shape, (33, 33, 33, 3))
                        self.assertEqual(g33.dtype, np.float64)
                        # Neutral gray ramp must remain neutral across all color spaces (including ProPhoto D50->D65)
                        gray = np.array([g33[i, i, i] for i in range(33)])
                        expected_gray = np.array([g33_id[i, i, i] for i in range(33)])
                        max_gray_err = float(np.abs(gray - expected_gray).max())
                        self.assertLess(max_gray_err, 0.004, f"Gray drift too high: {max_gray_err}")
                        self.assertEqual(meta["primaries"], xmp_profile.PRIMS[prim_id])
                        self.assertEqual(meta["gamma"], xmp_profile.GAMMAS[gam_id])

    def test_nontrivial_32cube_look_import_and_build_T_cli(self):
        g32 = xmp_profile._grid(32)
        # Warm filmic shift: +0.06 R, -0.04 B, slight midtone lift
        target32 = np.clip(
            np.stack([
                np.clip(g32[..., 0] * 0.96 + 0.06, 0.0, 1.0),
                np.clip(g32[..., 1] * 0.98 + 0.02, 0.0, 1.0),
                np.clip(g32[..., 2] * 0.94 + 0.01, 0.0, 1.0),
            ], axis=-1),
            0.0,
            1.0,
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            xmp_file = tmp_path / "warm_look.xmp"
            xmp_file.write_text(
                _make_synthetic_xmp(
                    target32,
                    primaries_id=0,
                    gamma_id=1,
                    profile_name="WarmLook32",
                    extra_attrs={"CameraProfile": "Camera Standard", "Exposure2012": "+0.25"},
                ),
                encoding="utf-8",
            )
            g33, meta = xmp_profile.load_xmp_profile_as_srgb33(xmp_file, target_n=33)
            self.assertEqual(g33.shape, (33, 33, 33, 3))
            self.assertGreater(meta["grid_vs_identity_meanabs_8bit"], 2.0)
            self.assertLess(meta["conversion"]["resample_mae_8bit"], 0.25)
            # Must warn about non-Adobe Standard base profile and extra develop slider
            joined_warn = " ".join(meta["warnings"])
            self.assertIn("Camera Standard", joined_warn)
            self.assertIn("Exposure2012", joined_warn)

            # Run build_T.main(["--from-xmp=..."]) isolated in temp cache/reports
            fake_cache = tmp_path / "cache"
            fake_reports = tmp_path / "reports"
            with mock.patch.object(common, "CACHE", fake_cache), \
                    mock.patch.object(common, "T_PATH", fake_cache / "G_T33.npy"), \
                    mock.patch.object(common, "REPORTS", fake_reports):
                build_T.main([f"--from-xmp={xmp_file}"])
            saved_t = np.load(fake_cache / "G_T33.npy")
            self.assertEqual(saved_t.shape, (33, 33, 33, 3))
            self.assertTrue(np.allclose(saved_t, g33, atol=1e-7))
            rep = json.loads((fake_reports / "T_build.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["mode"], "xmp_rgbtable")
            self.assertEqual(rep["xmp_profile"]["profile_name"], "WarmLook32")

    def test_security_and_slider_only_rejections(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            # 1. DOCTYPE / ENTITY rejection
            xxe = p / "xxe.xmp"
            xxe.write_text('<!DOCTYPE foo [<!ENTITY x "boom">]><x:xmpmeta/>', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "DOCTYPE|ENTITY"):
                xmp_profile.parse_xmp_creative_profile(xxe)

            # 2. Slider-only preset (no RGBTable) rejection
            slider = p / "slider.xmp"
            slider.write_text(
                '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
                '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:Exposure2012="+0.5"/>'
                "</rdf:RDF></x:xmpmeta>",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "RGBTable"):
                xmp_profile.parse_xmp_creative_profile(slider)

            # 3. Declared uncompressed size mismatch rejection
            bad_payload = struct.pack("<I", 999999) + zlib.compress(b"tiny")
            bad_xmp = p / "badsize.xmp"
            bad_xmp.write_text(
                f'<x:xmpmeta xmlns:x="adobe:ns:meta/">'
                f'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                f'<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
                f'crs:RGBTable="0123456789ABCDEF0123456789ABCDEF" '
                f'crs:Table_0123456789ABCDEF0123456789ABCDEF="{xmp_profile._adobe85_encode(bad_payload)}"/>'
                f"</rdf:RDF></x:xmpmeta>",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "불일치|초과"):
                xmp_profile.parse_xmp_creative_profile(bad_xmp)


class B4PackagingSeparationTest(unittest.TestCase):
    def test_forbidden_track_b_entries_detected(self):
        forbidden = [
            "app/main.py",
            "app/dist/CanonBetterPictureStyle.exe",
            "studio/canon_style_studio.py",
            "camera-register/_scripts/register_pf3_cli.py",
            "template/_work/.venv/Scripts/python.exe",
            "template/_work/scripts/__pycache__/common.cpython-312.pyc",
            "template/_work/vendor/EdsCFParse.dll",
            "template/_work/vendor/NS.ICC",
            "template/01_flowers_AdobeStandard.tif",
            "template/01_flowers_AdobeStandard.CR3",
            "template/01_flowers.tif",
            "template/HaldCLUT_Identity.tif",
            "template/MyFilm_PF3_Pack/01_MyFilm_LUT.pf3",
            "template/_work/logs/build.log",
            "template/_work/pf3/MyFilm_LUT.pf3",
            "template/_work/reports/T_build.json",
            "template/_work/cache/G_T33.npy",
            ".claude/settings.json",
        ]
        for entry in forbidden:
            with self.subTest(entry=entry):
                self.assertIsNotNone(pkg_b.classify_track_b_entry(entry))

    def test_clean_track_b_entries_pass(self):
        clean = [
            "AGENTS.md",
            "CLAUDE.md",
            "README.md",
            "setup.ps1",
            "release_assets_sha256.json",
            "docs/product-direction.md",
            "skills/canon-pf3-lut-workflow/SKILL.md",
            "template/README.md",
            "template/CLAUDE.md",
            "template/01_flowers.CR3",
            "template/01_flowers.xmp",
            "template/HaldCLUT_Identity.png",
            "template/HaldCLUT_AdobeStandard.tif",
            "template/_work/requirements.txt",
            "template/_work/scripts/xmp_profile.py",
            "template/_work/ref_pf3/PSE_Standard.pf3",
            "template/_work/cache/aligned/01_flowers_adobe.npy",
            "template/_work/logs/.gitkeep",
        ]
        self.assertEqual(pkg_b.audit_track_b_entries(clean), [])

    def test_build_and_audit_track_b_zip_fast(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_zip = Path(tmp) / "track_b_test.zip"
            out_audit = Path(tmp) / "audit.json"
            report = pkg_b.build_track_b_zip(
                output_zip=out_zip,
                audit_json=out_audit,
                repo_root=REPO_ROOT,
                include_raw=False,
            )
            self.assertTrue(report["ok"], f"Audit failed: {json.dumps(report, ensure_ascii=False, indent=2)}")
            self.assertEqual(report["violations"], [])
            self.assertEqual(report["required_entries_missing"], [])
            self.assertEqual(report["personal_path_hits"], [])
            self.assertTrue(out_zip.is_file())
            self.assertTrue(out_audit.is_file())


if __name__ == "__main__":
    unittest.main()
