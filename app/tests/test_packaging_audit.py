"""A4 packaging tests: resource resolution, bundle audit, no-shooting scan, guide wording, EXE smoke.

Run: python -m unittest app.tests.test_packaging_audit
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import build_exe
from app.core import registrar, resources
from app.tests.test_ui_privacy import BANNED_REGEXES, BANNED_TERMS

APP_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = APP_DIR.parent
EXE = APP_DIR / "dist" / f"{build_exe.EXE_NAME}.exe"
SKIP_DIRS = {".venv", "venv", "build", "dist", "__pycache__", ".git"}

# Commercial preset-pack brand names, built by concatenation so this file does not match its own scan.
BRAND_SHORT = "R" + "NI"
BRAND_LONG = "Really " + "Nice " + "Images"

# Built by concatenation so this file does not match its own scan.
SHOOTING_PATTERNS = tuple(a + b for a, b in (
    ("EdsSend", "Command"), ("TakePic", "ture"), ("PressShutter", "Button"),
    ("kEdsCameraCommand", "_"), ("CameraCommand", "_TakePicture"), ("Bulb", "Start"),
    ("Bulb", "End"), ("ShutterButton", "_Completely"), ("DoEvf", "Af"), ("Remote", "Release"),
))


def iter_app_py_files():
    for root, dirs, files in os.walk(APP_DIR):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            if name.endswith(".py"):
                yield Path(root) / name


class ResourcesTest(unittest.TestCase):
    def test_unfrozen_paths(self):
        self.assertFalse(resources.is_frozen())
        self.assertEqual(resources.bundle_root(), REPO_ROOT)
        self.assertEqual(resources.samples_dir(), REPO_ROOT / "app" / "assets" / "samples")
        self.assertEqual(resources.icon_path(), REPO_ROOT / "app" / "assets" / "app_icon.ico")
        self.assertEqual(resources.notices_path(), REPO_ROOT / "THIRD_PARTY_NOTICES.md")
        self.assertTrue(resources.notices_path().is_file())
        env = {k: v for k, v in os.environ.items() if k != resources.ENV_STUDIO_DIR}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(resources.camera_install_parent(), REPO_ROOT / "studio")
        with mock.patch.dict(os.environ, {resources.ENV_STUDIO_DIR: str(REPO_ROOT / "x")}):
            self.assertEqual(resources.camera_install_parent(), REPO_ROOT / "x")
            self.assertEqual(registrar._studio_dir(), REPO_ROOT / "x")

    def test_frozen_paths(self):
        meipass = Path(tempfile.gettempdir()) / "_MEI_fake"
        with mock.patch.object(sys, "frozen", True, create=True), \
                mock.patch.object(sys, "_MEIPASS", str(meipass), create=True), \
                mock.patch.dict(os.environ, {resources.ENV_STUDIO_DIR: str(REPO_ROOT / "ignored")}):
            self.assertTrue(resources.is_frozen())
            self.assertEqual(resources.bundle_root(), meipass)
            self.assertEqual(resources.samples_dir(), meipass / "app" / "assets" / "samples")
            self.assertEqual(resources.icon_path(), meipass / "app" / "assets" / "app_icon.ico")
            self.assertEqual(resources.notices_path(), meipass / "THIRD_PARTY_NOTICES.md")
            self.assertEqual(resources.camera_install_parent(), meipass)
            self.assertEqual(registrar._studio_dir(), meipass)

    def test_export_notices_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = resources.export_notices_copy(Path(tmp) / "out")
            self.assertEqual(copy.name, resources.NOTICES_EXPORT_NAME)
            self.assertEqual(copy.suffix, ".txt")
            self.assertEqual(copy.read_bytes(), resources.notices_path().read_bytes())
            with mock.patch.object(resources, "bundle_root", return_value=Path(tmp) / "empty"):
                with self.assertRaises(FileNotFoundError):
                    resources.export_notices_copy(Path(tmp) / "out")

    def test_frozen_requires_meipass(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            if hasattr(sys, "_MEIPASS"):
                self.skipTest("running inside a real bundle")
            self.assertFalse(resources.is_frozen())


class AuditRulesTest(unittest.TestCase):
    def test_forbidden_entries_detected(self):
        cases = {
            "EdsCFParse.dll": "canon_dll",
            r"Canon\EOS Utility\EU3\EDSDK.dll": "canon_dll",
            "DPP4Lib/DppCore.dll": "canon_dll",
            "PSE_Standard.pf3": "canon_style",
            "profiles/NS.ICC": "color_profile",
            "sRGB.icm": "color_profile",
            "Program Files/Canon/EOS Utility/EU3/Helper.dll": "canon_dll",
            "PSE_Standard.pf2": "canon_style",
            "template/IMG_0001.CR3": "raw_image",
            "shots/IMG_0001.CR2": "raw_image",
            "shots/CRW_0001.CRW": "raw_image",
            "presets/" + BRAND_SHORT + "_Film.xmp": "brand_name",
            "presets/" + BRAND_LONG + "/Film.txt": "brand_name",
            "SKILL.md": "track_b",
            "AGENTS.md": "track_b",
            "CLAUDE.md": "track_b",
            "setup.ps1": "track_b",
            "template/_work/scripts/pf3io.py": "track_b",
            "skills/canon-pf3-lut-workflow/README.txt": "track_b",
            "canon_engine": "studio_module",
            "studio/canon_style_studio.py": "studio_module",
            "camera_install/direct_edsdk.py": "studio_module",
            "studio/app_data/settings.json": "studio_module",
        }
        for entry, rule in cases.items():
            with self.subTest(entry=entry):
                self.assertEqual(build_exe.classify_entry(entry), rule)
        violations = build_exe.audit_entries(list(cases) + list(cases))  # duplicates collapse
        self.assertEqual(len(violations), len(cases))

    def test_clean_entries_pass(self):
        clean = [
            "BetterPictureStyle.exe", "app/assets/samples/sample_portrait.jpg",
            "app/assets/app_icon.ico", "camera_install/__init__.py", "camera_install/eos_hook.py",
            "camera_install/rp_payload.py", "camera_install/rp_assets.py",
            "camera_install/dynamic_camera_agent.js", "PySide6/Qt6Core.dll", "python314.dll",
            "numpy/_core/_multiarray_umath.cp314-win_amd64.pyd", "frida/_frida.pyd",
            "app.core.pf3_codec", "app.core.lut_math", "string.templatelib", "PIL/Image.py",
            r"C:\Users\someone\canon-pf3-studio\studio\camera_install\eos_hook.py",
            r"C:\Users\someone\canon-pf3-studio\app\.venv\Lib\site-packages\PySide6\Qt6Core.dll",
            "PRINT_ARRAY.py", "ORNITHOLOGY.md",
        ]
        self.assertEqual(build_exe.audit_entries(clean), [])

    def test_audit_build_on_fake_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist, build = Path(tmp) / "dist", Path(tmp) / "build"
            (build / "BetterPictureStyle").mkdir(parents=True)
            dist.mkdir()
            (dist / "readme.txt").write_text("x", encoding="utf-8")
            toc = build / "BetterPictureStyle" / "PKG-00.toc"
            toc.write_text("[('app\\\\assets\\\\samples\\\\sample_a.jpg', 'C:\\\\src\\\\sample_a.jpg', 'DATA')]",
                           encoding="utf-8")
            no_notice = build_exe.audit_build(dist, build)
            self.assertFalse(no_notice["ok"])
            self.assertEqual(no_notice["violations"], [])
            self.assertEqual(no_notice["required_entries_missing"], ["THIRD_PARTY_NOTICES.md"])
            toc.write_text("[('app\\\\assets\\\\samples\\\\sample_a.jpg', 'C:\\\\src\\\\sample_a.jpg', 'DATA'),"
                           " ('THIRD_PARTY_NOTICES.md', 'C:\\\\src\\\\THIRD_PARTY_NOTICES.md', 'DATA')]",
                           encoding="utf-8")
            clean = build_exe.audit_build(dist, build)
            self.assertTrue(clean["ok"], clean)
            self.assertEqual(clean["required_entries_missing"], [])
            self.assertTrue((build / build_exe.AUDIT_FILE).is_file())
            toc.write_text("[('EdsCFParse.dll', 'C:\\\\Canon\\\\EdsCFParse.dll', 'BINARY'),"
                           " ('SKILL.md', 'skills\\\\SKILL.md', 'DATA')]", encoding="utf-8")
            dirty = build_exe.audit_build(dist, build)
            self.assertFalse(dirty["ok"])
            self.assertEqual({v["rule"] for v in dirty["violations"]}, {"canon_dll", "track_b"})
            saved = json.loads((build / build_exe.AUDIT_FILE).read_text(encoding="utf-8"))
            self.assertFalse(saved["ok"])

    def test_audit_build_fails_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = build_exe.audit_build(Path(tmp) / "dist", Path(tmp) / "build")
            self.assertFalse(result["ok"])
            self.assertEqual(result["entry_count"], 0)

    def test_build_arguments(self):
        args = build_exe.pyinstaller_args()
        for flag in ("--onefile", "--windowed", "--noconfirm", "--clean"):
            self.assertIn(flag, args)
        self.assertEqual(args[args.index("--name") + 1], "BetterPictureStyle")
        excluded = {args[i + 1] for i, a in enumerate(args) if a == "--exclude-module"}
        for module in ("PySide6.QtWebEngineCore", "PySide6.QtQml", "scipy", "matplotlib", "tkinter",
                       "canon_engine", "canon_style_studio", "canon_dpp_worker"):
            self.assertIn(module, excluded)
        data = [args[i + 1] for i, a in enumerate(args) if a == "--add-data"]
        sources = [d.split(os.pathsep)[0] for d in data]
        self.assertEqual(build_exe.audit_entries(sources), [], "a forbidden file is scheduled for bundling")
        self.assertIn(f"{build_exe.NOTICES_SRC}{os.pathsep}.", data, "attribution notice not bundled at root")
        self.assertIsNone(build_exe.classify_entry("THIRD_PARTY_NOTICES.md"))
        bundled_names = {Path(s).name for s in sources if "camera_install" in s}
        self.assertEqual(bundled_names, set(build_exe.CAMERA_INSTALL_FILES))
        for src in sources:
            self.assertNotIn(Path(src).name, {"canon_engine.py", "canon_style_studio.py",
                                              "canon_dpp_worker.py", "direct_edsdk.py", "ui.py"})


class NoBrandMentionsTest(unittest.TestCase):
    def test_brand_patterns(self):
        for text in (BRAND_SHORT, BRAND_SHORT + " 400", "x_" + BRAND_SHORT + "_y", BRAND_LONG,
                     BRAND_LONG.replace(" ", "_"), BRAND_LONG.upper()):
            with self.subTest(text=text):
                self.assertTrue(any(p.search(text) for p in build_exe.BRAND_PATTERNS))
        for text in ("PRINT", "ORNITHOLOGY", "Really nice colours", "Nice images"):
            with self.subTest(text=text):
                self.assertFalse(any(p.search(text) for p in build_exe.BRAND_PATTERNS))

    def test_app_sources_and_docs(self):
        offenders = []
        for root, dirs, files in os.walk(APP_DIR):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                if not name.endswith((".py", ".md", ".txt")):
                    continue
                path = Path(root) / name
                text = path.read_text(encoding="utf-8", errors="replace")
                for lineno, line in enumerate(text.splitlines(), start=1):
                    if any(p.search(line) for p in build_exe.BRAND_PATTERNS):
                        offenders.append(f"{path.relative_to(APP_DIR)}:{lineno}")
        self.assertEqual(offenders, [])


class NoShootingCommandsTest(unittest.TestCase):
    def test_app_sources(self):
        offenders = []
        self_path = Path(__file__).resolve()
        for path in iter_app_py_files():
            if path.resolve() == self_path:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            for pattern in SHOOTING_PATTERNS:
                if pattern in text:
                    offenders.append(f"{path.relative_to(APP_DIR)}: {pattern}")
        self.assertEqual(offenders, [])

    def test_scan_covers_app(self):
        names = {p.relative_to(APP_DIR).as_posix() for p in iter_app_py_files()}
        for expected in ("main.py", "build_exe.py", "core/registrar.py", "core/resources.py"):
            self.assertIn(expected, names)


class UserGuideWordingTest(unittest.TestCase):
    def test_guide_has_no_jargon(self):
        guide = APP_DIR / "USER_GUIDE.md"
        text = guide.read_text(encoding="utf-8")
        hits = [term for term in BANNED_TERMS if term in text]
        hits += [m.group(0) for regex in BANNED_REGEXES for m in regex.finditer(text)]
        self.assertEqual(hits, [])
        for section in ("준비물", "EOS Utility 3", "사용 순서", ".cube", "되돌리기", "문제 신고용 파일",
                        "출처 및 오픈소스 고지", "LvClFER/Lut-to-Canon-Picture-Style", "THIRD_PARTY_NOTICES.md"):
            self.assertIn(section, text)


class ThirdPartyNoticesTest(unittest.TestCase):
    """Root THIRD_PARTY_NOTICES.md covers the upstream project and every Track A dependency."""

    def test_notices_content(self):
        text = (REPO_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        for token in ("https://github.com/LvClFER/Lut-to-Canon-Picture-Style", "LvClFER",
                      "no explicit LICENSE file", "studio/camera_install/", "template/_work/vendor/"):
            self.assertIn(token, text, token)
        for name in build_exe.CAMERA_INSTALL_FILES:
            self.assertIn(f"`{name}`", text, name)
        lowered = text.lower()
        req = (APP_DIR / "requirements.txt").read_text(encoding="utf-8")
        for line in req.splitlines():
            line = line.split("#", 1)[0].strip()
            if not line:
                continue
            pkg = re.split(r"[<>=!~\[ ]", line, maxsplit=1)[0]
            with self.subTest(package=pkg):
                self.assertIn(pkg.lower(), lowered)
        self.assertEqual([p.pattern for p in build_exe.BRAND_PATTERNS if p.search(text)], [])


class ExeSmokeTest(unittest.TestCase):
    def test_probe(self):
        if not EXE.is_file():
            self.skipTest(f"{EXE.name} not built")
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "probe.json"
            proc = subprocess.run([str(EXE), "--probe", "--probe-out", str(out_file)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=180)
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            text = proc.stdout.strip() or (out_file.read_text(encoding="utf-8") if out_file.is_file() else "")
            data = json.loads(text)
        self.assertIsInstance(data, dict)
        self.assertIn("eu3", data)
        self.assertIn("pse", data)


if __name__ == "__main__":
    unittest.main()
