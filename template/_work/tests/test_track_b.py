"""Track B automated test suite (B1 path cleanup, B2 agent docs, B3 XMP import, B4 ZIP separation,
B5 photo discovery (bundled baseline pair + user RAWs) and locally generated PF3 base, B6 bundled baseline set).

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

# Built by concatenation so this test file does not match its own shooting scan.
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
        with tempfile.TemporaryDirectory() as tmp:
            # Envelope-valid 434,511 B file: the pre-arm check only looks at size and the PSP header.
            pf3 = Path(tmp) / "envelope.pf3"
            pf3.write_bytes((b"\x00\x00\x30\x00PSP\x00").ljust(common.PF3_LUT_SIZE, b"\x00"))
            # Repo-relative AST extraction mode (falls back to builtin-spec when camera-register/ is absent)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CANON_REGISTER_CLI", None)
                self.assertEqual(validate_for_camera.validate_paths([str(pf3)]), 0)
            # Standalone fallback mode (no camera-register/)
            with mock.patch.object(common, "discover_register_cli", return_value=None):
                fn, src = validate_for_camera._load_validator()
                self.assertEqual(src, "builtin-spec")
                fn(pf3)  # should not raise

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
            TEMPLATE_DIR / "README.md",
            REPO_ROOT / "skills" / "canon-pf3-lut-workflow" / "SKILL.md",
            REPO_ROOT / "docs" / "product-direction.md",
        ]
        # Repository-only docs are not shipped in the standalone Track B ZIP: scan when present.
        targets += [p for p in (REPO_ROOT / "docs" / "picture-bridge-analysis.md",
                                REPO_ROOT / "docs" / "test-pc-handoff.md") if p.is_file()]
        targets += [REPO_ROOT / "README.md", REPO_ROOT / "setup.ps1"]
        targets += [p for p in (REPO_ROOT / "camera-register").rglob("*") if p.suffix.lower() in (".py", ".bat", ".txt")]
        for path in targets:
            if path.name == "build_track_b_release.py":
                continue
            text = path.read_text(encoding="utf-8-sig")
            hits = pkg_b.scan_text_for_personal_paths(str(path), text) + pkg_b.scan_text_for_brand_names(str(path), text)
            self.assertEqual(hits, [], f"Personal path / brand name leaked in {path}")

    def test_leak_scanners_detect_profile_paths_and_brands(self):
        profile = "C:" + "\\Users\\" + "someone" + "\\Documents\\x.py"
        self.assertTrue(pkg_b.scan_text_for_personal_paths("a.md", profile))
        self.assertFalse(pkg_b.scan_text_for_personal_paths("a.md", "C:\\Users\\<계정>\\AppData"))
        self.assertFalse(pkg_b.scan_text_for_personal_paths("a.md", "%USERPROFILE%\\Documents"))
        self.assertTrue(pkg_b.scan_text_for_brand_names("a.md", "MyFilm (" + "R" + "NI" + " look)"))
        self.assertTrue(pkg_b.scan_text_for_brand_names("a.md", "Really " + "Nice Images"))
        self.assertFalse(pkg_b.scan_text_for_brand_names("a.md", "PRINTING, CORNICE"))

    def test_no_camera_shooting_calls_in_track_b_scripts(self):
        for path in SCRIPTS_DIR.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            for pat in SHOOTING_PATTERNS:
                self.assertNotIn(pat, text, f"Forbidden shooting pattern {pat!r} found in {path}")


class B2AgentDocsTest(unittest.TestCase):
    def test_required_agent_docs_exist_and_align(self):
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        skill = (REPO_ROOT / "skills" / "canon-pf3-lut-workflow" / "SKILL.md").read_text(encoding="utf-8")
        tmpl_readme = (TEMPLATE_DIR / "README.md").read_text(encoding="utf-8")

        for token in ("434,511", "PSP", "0x40001070", "0x40001071", "check_pf3.py", "validate_for_camera.py", "--from-xmp", "비목표"):
            self.assertIn(token, agents, f"AGENTS.md missing required contract token: {token}")
        for doc_name, text in (("SKILL.md", skill), ("template/README.md", tmpl_readme)):
            self.assertIn("AGENTS.md", text, f"{doc_name} must reference AGENTS.md as single source of truth")

    def test_agents_md_is_the_single_agent_entry_doc(self):
        for path in (REPO_ROOT / "CLAUDE.md", TEMPLATE_DIR / "CLAUDE.md"):
            self.assertFalse(path.exists(), f"{path.name} must not exist: AGENTS.md is the only agent entry document")
        self.assertNotIn("CLAUDE.md", pkg_b.REQUIRED_ENTRIES)
        self.assertNotIn("template/CLAUDE.md", pkg_b.REQUIRED_ENTRIES)
        for entry in ("CLAUDE.md", "template/CLAUDE.md", "skills/canon-pf3-lut-workflow/CLAUDE.md"):
            self.assertEqual(pkg_b.classify_track_b_entry(entry), "duplicate_agent_entry_doc", entry)

    def test_agents_md_execution_protocol(self):
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for token in ("Execution Protocol", "check_env.py", "validate_tiffs.py", "--with-photos", "template/_work/logs/",
                      '"ok": true', "[검증 통과]", "identical_to_source", "BetterPictureStyle.exe", "preview_grid.py"):
            self.assertIn(token, agents, f"AGENTS.md execution protocol missing: {token}")
        # Space-separated option values are silently ignored by build_lut/build_pf3/pack: docs must use --opt=value.
        for doc in (agents, (TEMPLATE_DIR / "README.md").read_text(encoding="utf-8"),
                    (REPO_ROOT / "skills" / "canon-pf3-lut-workflow" / "SKILL.md").read_text(encoding="utf-8")):
            self.assertNotRegex(doc, r"--(base|knee|name|sharpness|lut) [A-Za-z0-9<]")
        self.assertLessEqual(len(agents.splitlines()), 220, "keep AGENTS.md compact for rule compliance")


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

    @staticmethod
    def _big_table(body: bytes) -> tuple[str, str]:
        """(MD5 digest, Adobe Base85 payload) for a crs:Table_<MD5> attribute."""
        packed = struct.pack("<I", len(body)) + zlib.compress(body)
        return hashlib.md5(body).hexdigest().upper(), xmp_profile._adobe85_encode(packed)

    def test_real_sidecar_mask_table_is_not_rgbtable(self):
        """Lightroom sidecars keep local-mask settings as crs:Table_<MD5> (crs:CompressedSettings).

        Without crs:RGBTable they must be rejected as slider-only with the standard-pipeline
        guidance, not decoded as a LUT (previously: '지원하지 않는 RGBTable 헤더: kind=3')."""
        mask_digest, mask_payload = self._big_table(struct.pack("<4I", 3, 1, 1, 7) + bytes(200))
        sidecar = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '
            'crs:Exposure2012="+0.35" crs:CameraProfile="Adobe Standard" '
            f'crs:Table_{mask_digest}="{mask_payload}">'
            '<crs:MaskGroupBasedCorrections><rdf:Seq><rdf:li>'
            f'<rdf:Description crs:What="Correction" crs:CompressedSettings="{mask_digest}"/>'
            '</rdf:li></rdf:Seq></crs:MaskGroupBasedCorrections>'
            '<crs:Look><rdf:Description crs:Name="Adobe Color">'
            '<crs:Parameters><rdf:Description crs:LookTable="E1095149FDB39D7A057BAB208837E2E1"/>'
            '</crs:Parameters></rdf:Description></crs:Look>'
            "</rdf:Description></rdf:RDF></x:xmpmeta>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sidecar.xmp"
            path.write_text(sidecar, encoding="utf-8")
            with self.assertRaises(ValueError) as ctx:
                xmp_profile.parse_xmp_creative_profile(path)
            msg = str(ctx.exception)
            self.assertIn("crs:RGBTable 이 없습니다", msg)
            self.assertIn("Hald/TIFF", msg)
            self.assertNotIn("헤더", msg)
            # CLI: clean message + non-zero exit, no traceback, no T written.
            with mock.patch.object(common, "CACHE", Path(tmp) / "cache"), \
                    mock.patch.object(common, "T_PATH", Path(tmp) / "cache" / "G_T33.npy"), \
                    mock.patch.object(common, "REPORTS", Path(tmp) / "reports"):
                with self.assertRaises(SystemExit) as exit_ctx:
                    build_T.main([f"--from-xmp={path}"])
            self.assertIsInstance(exit_ctx.exception.code, str)
            self.assertIn("crs:RGBTable 이 없습니다", exit_ctx.exception.code)
            self.assertFalse((Path(tmp) / "cache" / "G_T33.npy").exists())

    def test_hash_only_camera_matching_profile_rejected_with_guidance(self):
        """Adobe camera-matching profiles may carry only crs:RGBTable="<MD5>" (body inside the app)."""
        xmp = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:PresetType="Look" '
            'crs:CameraModelRestriction="Some Camera" crs:RGBTable="3E4967E60B5A1B85307B9FB9BBB1476A"/>'
            "</rdf:RDF></x:xmpmeta>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hash_only.xmp"
            path.write_text(xmp, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "찾을 수 없습니다.*Hald/TIFF"):
                xmp_profile.parse_xmp_creative_profile(path)

    def test_unreferenced_rgbtable_found_next_to_mask_table(self):
        """Fallback (no crs:RGBTable attribute) skips mask tables and picks the real RGBTable."""
        div = 5
        lut = xmp_profile._grid(div) ** 1.1
        idx = np.arange(div, dtype=np.int64)
        nominal = (idx * 0xFFFF + (div >> 1)) // (div - 1)
        nom = np.stack(np.meshgrid(nominal, nominal, nominal, indexing="ij"), axis=-1)
        deltas = ((np.rint(lut * 65535.0).astype(np.int64) - nom) % 65536).astype("<u2")
        rgb_body = struct.pack("<4I", 1, 1, 3, div) + deltas.tobytes() + struct.pack("<3I2d", 0, 1, 0, 0.0, 2.0)
        rgb_digest, rgb_payload = self._big_table(rgb_body)
        mask_body = struct.pack("<4I", 3, 1, 1, 7) + bytes(64)
        mask_digest, mask_payload = self._big_table(mask_body)
        mask_key = "0" * 32  # sorts before the RGBTable digest
        xmp = (
            '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
            '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" crs:Name="NoRef" '
            f'crs:Table_{mask_key}="{mask_payload}" crs:Table_{rgb_digest}="{rgb_payload}">'
            f'<crs:Mask><rdf:Description crs:CompressedSettings="{mask_key}"/></crs:Mask>'
            "</rdf:Description></rdf:RDF></x:xmpmeta>"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "noref.xmp"
            path.write_text(xmp, encoding="utf-8")
            samples, meta = xmp_profile.parse_xmp_creative_profile(path)
        self.assertEqual(samples.shape, (div, div, div, 3))
        self.assertEqual(meta["digest_expected"], rgb_digest)
        self.assertEqual(meta["digest_md5"], rgb_digest)
        self.assertLess(float(np.abs(samples - lut).max()), 1.0 / 65535.0 + 1e-9)
        self.assertNotEqual(mask_digest, rgb_digest)


class B4PackagingSeparationTest(unittest.TestCase):
    def test_forbidden_track_b_entries_detected(self):
        forbidden = [
            "app/main.py",
            "app/dist/BetterPictureStyle.exe",
            "studio/canon_style_studio.py",
            "camera-register/_scripts/register_pf3_cli.py",
            "template/_work/.venv/Scripts/python.exe",
            "template/_work/scripts/__pycache__/common.cpython-312.pyc",
            "template/_work/vendor/EdsCFParse.dll",
            "template/_work/vendor/NS.ICC",
            "template/_work/vendor/profile.icm",
            "template/_work/vendor/payload.bin",
            "template/_work/vendor/crash.dmp",
            "template/IMG_0001.CR3",
            "template/IMG_0002.cr2",
            "template/IMG_0003.CRW",
            "template/IMG_0001.xmp",
            "template/IMG_0001_AdobeStandard.tif",
            "template/IMG_0001.tif",
            "template/HaldCLUT_Identity.tif",
            "template/01_flowers_AdobeStandard.tif",
            "template/02_sky_tree_AdobeStandard.CR3",
            "template/01_flowers.tif",
            "template/02_sky_tree.acr",
            "template/03_city.CR3",
            "template/03_city.xmp",
            "template/_work/renders/03_city_Standard.png",
            "template/_work/cache/aligned/03_city_adobe.npy",
            "template/_work/cache/aligned/01_flowers_target.npy",
            "template/photo.jpg",
            "template/MyFilm_PF3_Pack/01_MyFilm_LUT.pf3",
            "template/_work/logs/build.log",
            "template/_work/pf3/MyFilm_LUT.pf3",
            "template/_work/ref_pf3/PSE_Standard.pf3",
            "template/_work/ref_pf3/runtime_Standard.pf3",
            "template/_work/renders/IMG_0001_Standard.png",
            "template/_work/cache/aligned/IMG_0001_adobe.npy",
            "template/_work/cache/aligned/IMG_0001_adobe_theta.npy",
            "template/_work/reports/T_build.json",
            "template/_work/cache/G_T33.npy",
            "docs/base.pf3",
            "template/_work/scripts/" + "R" + "NI_helper.py",
            ".claude/settings.json",
        ]
        for entry in forbidden:
            with self.subTest(entry=entry):
                self.assertIsNotNone(pkg_b.classify_track_b_entry(entry))

    def test_clean_track_b_entries_pass(self):
        clean = [
            "AGENTS.md",
            "README.md",
            "setup.ps1",
            "docs/product-direction.md",
            "skills/canon-pf3-lut-workflow/SKILL.md",
            "template/README.md",
            "template/HaldCLUT_Identity.png",
            "template/_work/requirements.txt",
            "template/_work/scripts/xmp_profile.py",
            "template/_work/ref_pf3/.gitkeep",
            "template/_work/renders/.gitkeep",
            "template/_work/cache/aligned/.gitkeep",
            "template/_work/logs/.gitkeep",
            "release_assets_sha256.json",
        ] + list(pkg_b.BASELINE_ENTRIES)
        self.assertEqual(pkg_b.audit_track_b_entries(clean), [])

    def test_template_root_rule_reasons(self):
        self.assertEqual(pkg_b.classify_track_b_entry("template/01_flowers_AdobeStandard.tif"), "release_asset_or_copy")
        self.assertEqual(pkg_b.classify_track_b_entry("template/01_flowers_AdobeStandard.CR3"), "release_asset_or_copy")
        self.assertEqual(pkg_b.classify_track_b_entry("template/02_sky_tree.tif"), "user_target_export")
        self.assertEqual(pkg_b.classify_track_b_entry("template/HaldCLUT_Identity.tif"), "user_target_export")
        self.assertEqual(pkg_b.classify_track_b_entry("template/IMG_0001.CR3"), "user_input_file")
        self.assertIsNone(pkg_b.classify_track_b_entry("template/HaldCLUT_AdobeStandard.tif"))

    def test_required_entries_photos_are_only_the_baseline_set(self):
        baseline = set(pkg_b.BASELINE_ENTRIES)
        self.assertTrue(baseline.issubset(pkg_b.REQUIRED_ENTRIES))
        self.assertIn("release_assets_sha256.json", pkg_b.REQUIRED_ENTRIES)
        for entry in pkg_b.REQUIRED_ENTRIES:
            self.assertIsNone(pkg_b.classify_track_b_entry(entry), entry)
            self.assertNotRegex(entry.lower(), r"\.(pf3|dll|exe|icc|icm|bin|dmp)$")
            if entry not in baseline:
                self.assertNotRegex(entry.lower(), r"\.(cr2|cr3|crw|tif|tiff|npy)$", entry)

    def test_build_and_audit_track_b_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_zip = Path(tmp) / "track_b_test.zip"
            out_audit = Path(tmp) / "audit.json"
            report = pkg_b.build_track_b_zip(
                output_zip=out_zip,
                audit_json=out_audit,
                repo_root=REPO_ROOT,
            )
            self.assertTrue(report["ok"], f"Audit failed: {json.dumps(report, ensure_ascii=False, indent=2)}")
            self.assertEqual(report["violations"], [])
            self.assertEqual(report["required_entries_missing"], [])
            self.assertEqual(report["personal_path_hits"], [])
            self.assertEqual(report["brand_name_hits"], [])
            self.assertTrue(out_zip.is_file())
            self.assertTrue(out_audit.is_file())
            import zipfile
            with zipfile.ZipFile(out_zip) as zf:
                names = zf.namelist()
            self.assertIn("release_assets_sha256.json", names)
            for notice in ("THIRD_PARTY_NOTICES.md", "template/_work/vendor/NOTICE.md"):
                self.assertIn(notice, names)
            for sub, extra in (("renders", pkg_b.BASELINE_RENDER_FILES), ("ref_pf3", ()),
                               ("cache/aligned", pkg_b.BASELINE_ALIGNED_FILES)):
                inside = sorted(n for n in names if n.startswith(f"template/_work/{sub}/"))
                self.assertEqual(inside, sorted([f"template/_work/{sub}/.gitkeep", *extra]), sub)
            top = {n.split("/", 2)[1] for n in names if n.startswith("template/") and n.count("/") == 1}
            self.assertEqual(top, {"README.md", "HaldCLUT_Identity.png"}
                             | {e.split("/", 1)[1] for e in pkg_b.BASELINE_TEMPLATE_FILES})
            self.assertFalse([n for n in names if n.lower().endswith(".pf3")])
            self.assertFalse([n for n in names if n.lower().endswith(("_adobestandard.cr3", "_adobestandard.tiff"))
                              or (n.lower().endswith("_adobestandard.tif") and "haldclut" not in n.lower())])

    def test_zip_audit_flags_injected_raw_and_brand_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_zip = Path(tmp) / "bad.zip"
            import zipfile
            with zipfile.ZipFile(bad_zip, "w") as zf:
                for req in pkg_b.REQUIRED_ENTRIES:
                    zf.writestr(req, "x")
                zf.writestr("template/IMG_0001.CR3", b"raw")
                zf.writestr("template/01_flowers_AdobeStandard.tif", b"tif")
                zf.writestr("template/_work/ref_pf3/PSE_Standard.pf3", b"pf3")
                zf.writestr("docs/notes.md", "inspired by " + "R" + "NI" + " Films")
            rep = pkg_b.audit_zip_file(bad_zip, repo_root=Path(tmp))
            self.assertFalse(rep["ok"])
            rules = {v["entry"]: v["rule"] for v in rep["violations"]}
            self.assertIn("template/IMG_0001.CR3", rules)
            self.assertEqual(rules["template/01_flowers_AdobeStandard.tif"], "release_asset_or_copy")
            self.assertIn("template/_work/ref_pf3/PSE_Standard.pf3", rules)
            self.assertEqual(len(rep["brand_name_hits"]), 1)


def _write_tiff_raw(path: Path, orientation: int) -> None:
    """Minimal little-endian TIFF (CR2-like) whose IFD0 carries only the Orientation tag."""
    ifd = struct.pack("<H", 1) + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0) + struct.pack("<I", 0)
    path.write_bytes(b"II*\x00" + struct.pack("<I", 8) + ifd)


def _write_cr3_like(path: Path, orientation: int) -> None:
    """ISO-BMFF-like stub with a CMT1 box holding a TIFF IFD0 (as in CR3)."""
    tiff = b"II*\x00" + struct.pack("<I", 8) + struct.pack("<H", 1) + struct.pack("<HHIHH", 0x0112, 3, 1, orientation, 0) + b"\x00" * 4
    path.write_bytes(struct.pack(">I", 24) + b"ftypcrx " + b"\x00" * 12 + struct.pack(">I", 8 + len(tiff)) + b"CMT1" + tiff)


class B5ByoPhotoAndRuntimeBaseTest(unittest.TestCase):
    def test_discover_images_only_user_raws(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(common.discover_images(root), [])
            for name in ("Beach.CR3", "city_night.cr2", "Beach_AdobeStandard.CR3", "Beach.xmp",
                         "Beach_AdobeStandard.tif", "HaldCLUT_Identity.png", "notes.txt", "clip.MP4"):
                (root / name).write_bytes(b"x")
            (root / "sub").mkdir()
            (root / "sub" / "Nested.CR3").write_bytes(b"x")
            self.assertEqual(common.discover_images(root), ["Beach", "city_night"])

    def test_raw_path_resolves_cr2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Forest.CR2").write_bytes(b"x")
            with mock.patch.object(common, "ROOT", root):
                self.assertEqual(common.raw("Forest").name.lower(), "forest.cr2")
                self.assertEqual(common.raw("Missing").name, "Missing.CR3")

    def test_require_images_prints_onboarding_when_empty(self):
        with mock.patch.object(common, "IMAGES", []):
            with self.assertRaises(SystemExit) as ctx:
                common.require_images("build_lut.py")
        msg = str(ctx.exception.code)
        self.assertIn("Canon RAW", msg)
        self.assertIn("_AdobeStandard.tif", msg)
        self.assertIn("render_bases.py", msg)
        with mock.patch.object(common, "IMAGES", ["A", "B"]):
            self.assertEqual(common.require_images("x", min_n=2), ["A", "B"])

    def test_raw_orientation_and_render_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_tiff_raw(root / "Tall.CR2", 8)
            _write_cr3_like(root / "Wide.CR3", 1)
            _write_cr3_like(root / "Rot.CR3", 6)
            self.assertEqual(common.raw_orientation(root / "Tall.CR2"), 8)
            self.assertEqual(common.raw_orientation(root / "Wide.CR3"), 1)
            self.assertEqual(common.raw_orientation(root / "Rot.CR3"), 6)
            with mock.patch.object(common, "ROOT", root), \
                    mock.patch.object(common, "RENDERS", root / "renders"), \
                    mock.patch.object(common, "ALIGNED", root / "aligned"):
                common.render_size.cache_clear()
                try:
                    self.assertEqual(common.render_size("Tall"), (1080, 1620))
                    self.assertEqual(common.render_size("Wide"), (1620, 1080))
                    self.assertEqual(common.render_size("Rot"), (1080, 1620))
                    import tifffile
                    tifffile.imwrite(root / "Four_AdobeStandard.tif", np.zeros((30, 40, 3), np.uint16))
                    self.assertEqual(common.render_size("Four"), (1440, 1080))
                finally:
                    common.render_size.cache_clear()
            self.assertEqual(common._fit_box(6960, 4640), (1620, 1080))
            self.assertEqual(common._fit_box(4640, 6960), (1080, 1620))

    def test_baseline_missing_lists_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(common, "ROOT", root), \
                    mock.patch.object(common, "RENDERS", root / "renders"), \
                    mock.patch.object(common, "ALIGNED", root / "aligned"):
                miss = common.baseline_missing(["Beach"])
                self.assertIn("render_bases.py Beach", " ".join(miss["Beach"]))
                self.assertIn("Beach_AdobeStandard.tif", " ".join(miss["Beach"]))
                (root / "renders").mkdir(); (root / "aligned").mkdir()
                (root / "renders" / "Beach_Standard.png").write_bytes(b"x")
                np.save(root / "aligned" / "Beach_adobe.npy", np.zeros((2, 3, 3), np.float32))
                self.assertEqual(common.baseline_missing(["Beach"]), {})

    def test_build_T_hald_mode_requires_user_reference_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with mock.patch.object(common, "HALD_ADOBE", root / "HaldCLUT_AdobeStandard.tif"), \
                    mock.patch.object(common, "HALD_TARGET", root / "HaldCLUT_Identity.tif"), \
                    mock.patch.object(common, "CACHE", root / "cache"), \
                    mock.patch.object(common, "T_PATH", root / "cache" / "G_T33.npy"), \
                    mock.patch.object(common, "REPORTS", root / "reports"):
                with self.assertRaises(SystemExit) as ctx:
                    build_T.main([])
            msg = str(ctx.exception.code)
            self.assertIn("HaldCLUT_AdobeStandard.tif", msg)
            self.assertIn("--from-xmp", msg)
            self.assertFalse((root / "cache" / "G_T33.npy").exists())

    def test_resolve_base_prefers_user_base_without_dll(self):
        with tempfile.TemporaryDirectory() as tmp:
            user = Path(tmp) / "PSE_Standard.pf3"
            user.write_bytes(b"user")
            with mock.patch.object(common, "USER_BASE_PF3", user):
                self.assertEqual(common.resolve_base_pf3(dll=Path(tmp) / "missing.dll"), user)
            with mock.patch.object(common, "USER_BASE_PF3", Path(tmp) / "none.pf3"), \
                    mock.patch.object(common, "RUNTIME_BASE_PF3", Path(tmp) / "runtime_Standard.pf3"):
                self.assertEqual(common.resolve_base_pf3(create=False).name, "runtime_Standard.pf3")
                with self.assertRaises(FileNotFoundError):
                    common.resolve_base_pf3(dll=Path(tmp) / "missing.dll")

    def test_resolve_base_generates_runtime_base_via_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            dll = Path(tmp) / "EdsCFParse.dll"; dll.write_bytes(b"x")
            runtime = Path(tmp) / "ref_pf3" / "runtime_Standard.pf3"
            import canon_engine as E
            created = []
            with mock.patch.object(common, "USER_BASE_PF3", Path(tmp) / "none.pf3"), \
                    mock.patch.object(common, "RUNTIME_BASE_PF3", runtime), \
                    mock.patch.object(E, "create_generated_base_pf3", side_effect=lambda d, p, s: created.append((d, p, s))), \
                    mock.patch.object(E, "validate_generated_base_pf3", return_value=runtime) as val:
                self.assertEqual(common.resolve_base_pf3(dll=dll), runtime)
            self.assertEqual(created, [(dll, runtime, "Standard")])
            val.assert_called_with(dll, runtime, "Standard")

    @unittest.skipUnless(common.EDS_DLL.is_file() and sys.platform == "win32", "Canon EdsCFParse.dll not installed")
    def test_runtime_base_with_installed_canon_dll(self):
        import canon_engine as E
        from pf3io import read_all, table_to_array, identity_array
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "ref_pf3" / "runtime_Standard.pf3"
            with mock.patch.object(common, "USER_BASE_PF3", Path(tmp) / "none.pf3"), \
                    mock.patch.object(common, "RUNTIME_BASE_PF3", runtime):
                path = common.resolve_base_pf3()
                self.assertEqual(path, runtime)
                first = path.read_bytes()
                self.assertEqual(len(first), common.PF3_LUT_SIZE)
                self.assertEqual(first[4:7], b"PSP")
                ins = E.inspect_pf3(common.EDS_DLL, path)
                for key in ("table70", "table"):
                    self.assertEqual(struct.unpack_from("<HHH", ins[key], 0), (12, 3, 33))
                    self.assertLess(float(np.abs(table_to_array(ins[key]) - identity_array()).max()), 0.6 / 4095)
                self.assertEqual(int.from_bytes(ins["props"][0x114][:4], "little"), E.PICTURE_STYLE_IDS["Standard"])
                # Second call re-validates and reuses the same file.
                self.assertEqual(common.resolve_base_pf3(), runtime)
                self.assertEqual(runtime.read_bytes(), first)
                self.assertEqual(set(read_all(runtime)), {p for p, _ in E.PROPERTY_ORDER})
            self.assertEqual(validate_for_camera.validate_paths([str(runtime)]), 0)


class B6BundledBaselineTest(unittest.TestCase):
    """The 2-photo baseline set shipped with the template (RAW + sidecars, renders, aligned caches, Hald pair)."""

    def test_baseline_ids_shared_by_pipeline_and_packager(self):
        self.assertEqual(tuple(common.BASELINE_IDS), tuple(pkg_b.BASELINE_IDS))
        self.assertEqual(len(pkg_b.BASELINE_ENTRIES), 7 + 6 + 4)

    def test_baseline_files_present_and_discovered(self):
        for rel in pkg_b.BASELINE_ENTRIES:
            self.assertTrue((REPO_ROOT / rel).is_file(), rel)
        found = common.discover_images(TEMPLATE_DIR)
        for i in common.BASELINE_IDS:
            self.assertIn(i, found)
        self.assertEqual(common.baseline_missing(list(common.BASELINE_IDS)), {})
        for i in common.BASELINE_IDS:
            W, H = common.render_size(i)
            arr = np.load(common.aligned_adobe(i), mmap_mode="r")
            self.assertEqual(arr.shape, (H, W, 3), i)
            for style in pkg_b.BASELINE_RENDER_STYLES:
                self.assertTrue(common.render_png(i, style).is_file(), (i, style))

    def test_hald_pair_matches(self):
        import tifffile
        from PIL import Image
        with Image.open(common.HALD_IDENTITY) as im:
            size = im.size
        with tifffile.TiffFile(common.HALD_ADOBE) as t:
            shape = t.pages[0].shape
        self.assertEqual((shape[1], shape[0]), size)
        self.assertEqual(shape[2], 3)

    def test_release_manifest_matches_baseline(self):
        man = json.loads((REPO_ROOT / "release_assets_sha256.json").read_text(encoding="utf-8"))
        self.assertEqual(man["algorithm"], "sha256")
        ids = list(common.BASELINE_IDS)
        self.assertEqual([a["name"] for a in man["assets"]], [f"{i}_AdobeStandard.tif" for i in ids])
        self.assertEqual([a["target_path"] for a in man["assets"]], [f"template/{i}_AdobeStandard.tif" for i in ids])
        self.assertEqual([(c["source_path"], c["target_path"]) for c in man["cr3_copies"]],
                         [(f"template/{i}.CR3", f"template/{i}_AdobeStandard.CR3") for i in ids])
        for a in man["assets"]:
            self.assertRegex(a["sha256"], r"^[0-9a-f]{64}$")
            self.assertGreater(a["size_bytes"], 0)
            self.assertEqual(pkg_b.classify_track_b_entry(a["target_path"]), "release_asset_or_copy")
            local = REPO_ROOT / a["target_path"]
            if local.is_file():  # restored by setup.ps1 (optional for the tests)
                self.assertEqual(local.stat().st_size, a["size_bytes"], a["name"])
        for c in man["cr3_copies"]:
            src = REPO_ROOT / c["source_path"]
            data = src.read_bytes()
            self.assertEqual(len(data), c["size_bytes"], c["source_path"])
            self.assertEqual(hashlib.sha256(data).hexdigest(), c["sha256"], c["source_path"])
            self.assertEqual(pkg_b.classify_track_b_entry(c["target_path"]), "release_asset_or_copy")

    def test_baseline_sidecars_corr_zero_without_camera_serial(self):
        import re
        for i in common.BASELINE_IDS:
            for path in (common.xmp_base(i), common.xmp_adobe(i)):
                text = path.read_text(encoding="utf-8")
                self.assertIsNone(re.search(r"\baux:SerialNumber\s*=", text), path.name)
                self.assertEqual(common.corr_violations(common.parse_crs(text)), [], path.name)

    def test_user_raws_join_or_replace_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in [f"{i}.CR3" for i in common.BASELINE_IDS] + [f"{common.BASELINE_IDS[0]}_AdobeStandard.CR3",
                                                                     "IMG_0101.CR2"]:
                (root / name).write_bytes(b"x")
            self.assertEqual(common.discover_images(root), [*common.BASELINE_IDS, "IMG_0101"])
            for i in common.BASELINE_IDS:
                (root / f"{i}.CR3").unlink()
            self.assertEqual(common.discover_images(root), ["IMG_0101"])

    @unittest.skipUnless((REPO_ROOT / ".git").exists(), "not a git checkout (standalone Track B package)")
    def test_gitignore_tracks_baseline_and_ignores_local_inputs(self):
        import shutil
        import subprocess
        git = shutil.which("git")
        if git is None:
            self.skipTest("git not available")

        def ignored(rel):
            return subprocess.run([git, "-C", str(REPO_ROOT), "check-ignore", "-q", "--no-index", rel]).returncode == 0

        for rel in pkg_b.BASELINE_ENTRIES + ("release_assets_sha256.json",):
            self.assertFalse(ignored(rel), rel)
        for rel in ("template/01_flowers_AdobeStandard.tif", "template/02_sky_tree_AdobeStandard.CR3",
                    "template/01_flowers.tif", "template/HaldCLUT_Identity.tif", "template/IMG_0101.CR3",
                    "template/IMG_0101.xmp", "template/_work/renders/IMG_0101_Standard.png",
                    "template/_work/cache/aligned/IMG_0101_adobe.npy", "template/_work/cache/G_T33.npy",
                    "template/_work/ref_pf3/runtime_Standard.pf3", "template/_work/pf3/MyFilm_v1_LUT.pf3",
                    ".setup_download/x.tif"):
            self.assertTrue(ignored(rel), rel)


class B7AttributionNoticesTest(unittest.TestCase):
    """Upstream (LvClFER/Lut-to-Canon-Picture-Style) attribution and third-party license notices."""

    UPSTREAM_URL = "https://github.com/LvClFER/Lut-to-Canon-Picture-Style"

    def test_notices_are_required_release_entries(self):
        for entry in ("THIRD_PARTY_NOTICES.md", "template/_work/vendor/NOTICE.md"):
            self.assertIn(entry, pkg_b.REQUIRED_ENTRIES)
            self.assertIsNone(pkg_b.classify_track_b_entry(entry), entry)
        self.assertIn("THIRD_PARTY_NOTICES.md", pkg_b.ROOT_FILES)

    def test_vendor_notice_covers_every_vendor_module(self):
        vendor = WORK_DIR / "vendor"
        text = (vendor / "NOTICE.md").read_text(encoding="utf-8")
        self.assertIn(self.UPSTREAM_URL, text)
        self.assertIn("LvClFER", text)
        self.assertIn("THIRD_PARTY_NOTICES.md", text)
        modules = sorted(p.name for p in vendor.glob("*.py"))
        self.assertEqual(len(modules), 6, modules)
        for name in modules:
            self.assertIn(f"`{name}`", text, name)

    def test_third_party_notices_cover_upstream_and_track_b_requirements(self):
        text = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for token in (self.UPSTREAM_URL, "LvClFER", "no explicit LICENSE file", "studio/",
                      "studio/camera_install/", "template/_work/vendor/"):
            self.assertIn(token, text, token)
        for name in sorted(p.name for p in (WORK_DIR / "vendor").glob("*.py")):
            self.assertIn(f"`{name}`", text, name)
        req = (WORK_DIR / "requirements.txt").read_text(encoding="utf-8")
        lowered = text.lower()
        for line in req.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            pkg, _, version = line.partition("==")
            with self.subTest(package=pkg):
                self.assertIn(pkg.strip().lower(), lowered)
                self.assertIn(version.strip(), text)

    def test_notices_free_of_personal_paths_and_brand_names(self):
        for path in (REPO_ROOT / "THIRD_PARTY_NOTICES.md", WORK_DIR / "vendor" / "NOTICE.md"):
            text = path.read_text(encoding="utf-8")
            hits = pkg_b.scan_text_for_personal_paths(str(path), text) + pkg_b.scan_text_for_brand_names(str(path), text)
            self.assertEqual(hits, [], path.name)

    def test_readme_credits_section_links_notices(self):
        text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("## 출처 및 기반 프로젝트 (Credits & Attribution)", text)
        section = text.split("## 출처 및 기반 프로젝트 (Credits & Attribution)", 1)[1]
        for token in (self.UPSTREAM_URL, "(THIRD_PARTY_NOTICES.md)", "`studio/`", "`studio/camera_install/`",
                      "`template/_work/vendor/`", "`app/`", "`template/_work/scripts/`"):
            self.assertIn(token, section, token)


if __name__ == "__main__":
    unittest.main()
