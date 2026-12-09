"""A1 compatibility check + local cache tests (no camera, no Canon software needed).

Run: python -m unittest app.tests.test_compat_cache
"""

from __future__ import annotations

import ast
import getpass
import json
import os
import re
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from app.core import compat_cache, registrar, strings_ko
from app.core.compat_cache import (
    CacheKey, CompatibilityCache, CompatibilityStatus, ENTRY_FIELDS,
)
from app.core.registrar import (
    CODEC_ERROR_MAP, CompatibilityChecker, ProbeOutcome,
    classify_probe_exception, map_codec_error_code,
)

VERIFIED = registrar.VERIFIED_EU3_VERSIONS[0]
MODEL, FIRMWARE = "EOS R7", "1.4.0"
CODEC_CODES = (
    "pf3_invalid", "pf3_size", "pf3_header", "pf3_length", "pf3_table", "pf3_props",
    "pf3_missing", "file_missing", "pf3_roundtrip", "temp_unavailable",
    "canon_dll_missing", "canon_dll_load", "canon_dll_arch", "canon_dll_failed",
    "not_windows", "bridge_unavailable", "bridge_timeout", "bridge_failed",
)


def fake_env(version: str | None = VERIFIED, installed: bool = True):
    return SimpleNamespace(eos_utility_installed=installed,
                           eos_utility_version=version if installed else None)


class CountingProbe:
    def __init__(self, status=CompatibilityStatus.COMPATIBLE, reason=None, raises=None):
        self.outcome = ProbeOutcome(status, reason, "test")
        self.raises = raises
        self.calls = 0

    def __call__(self, snapshot):
        self.calls += 1
        if self.raises is not None:
            raise self.raises
        return self.outcome


class CacheTestBase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="cbps_cache_"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.cache = CompatibilityCache(self.dir)
        self.version = VERIFIED

    def checker(self, probe, env=None):
        env = env or fake_env(self.version)
        return CompatibilityChecker(cache=self.cache, probe_fn=probe, env_fn=lambda: env)


class CacheBehaviourTest(CacheTestBase):
    def test_default_dir_env_override(self):
        with mock.patch.dict(os.environ, {compat_cache.ENV_APP_DATA_DIR: str(self.dir)}):
            self.assertEqual(CompatibilityCache().path, self.dir / compat_cache.CACHE_FILE_NAME)

    def test_miss_then_hit(self):
        probe = CountingProbe()
        self.assertIsNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))
        first = self.checker(probe).check(MODEL, FIRMWARE)
        self.assertEqual((first.status, first.from_cache, first.can_register, first.error_code),
                         (CompatibilityStatus.COMPATIBLE, False, True, None))
        self.assertEqual(probe.calls, 1)
        second = self.checker(probe).check(MODEL, FIRMWARE)
        self.assertEqual((second.status, second.from_cache, second.can_register, second.error_code),
                         (CompatibilityStatus.COMPATIBLE, True, True, None))
        self.assertEqual(probe.calls, 1, "cached COMPATIBLE must skip the probe")

    def test_any_single_key_change_invalidates(self):
        self.cache.record(CacheKey(MODEL, FIRMWARE, VERIFIED), CompatibilityStatus.COMPATIBLE)
        self.assertIsNotNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))
        for key in (CacheKey("EOS R6", FIRMWARE, VERIFIED),
                    CacheKey(MODEL, "1.5.0", VERIFIED),
                    CacheKey(MODEL, FIRMWARE, "3.21.12.0")):
            with self.subTest(key=key):
                self.assertIsNone(self.cache.lookup(key))
        # Through the checker: firmware update => probe runs again.
        probe = CountingProbe()
        self.checker(probe).check(MODEL, "1.5.0")
        self.assertEqual(probe.calls, 1)

    def test_eu3_update_through_checker_rechecks(self):
        probe = CountingProbe()
        self.checker(probe).check(MODEL, FIRMWARE)
        self.version = "3.21.12.0"
        self.checker(probe).check(MODEL, FIRMWARE)
        self.assertEqual(probe.calls, 2)

    def test_rule_version_bump_invalidates(self):
        probe = CountingProbe()
        self.checker(probe).check(MODEL, FIRMWARE)
        with mock.patch.object(compat_cache, "RULE_VERSION", compat_cache.RULE_VERSION + 1):
            self.assertIsNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))
            report = self.checker(probe).check(MODEL, FIRMWARE)
            self.assertFalse(report.from_cache)
            self.assertEqual(probe.calls, 2)
            self.assertIsNotNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))
        # Back on the old rule, the file written under the new rule is ignored.
        self.assertIsNone(self.cache.lookup(CacheKey(MODEL, FIRMWARE, VERIFIED)))

    def test_corrupted_and_truncated_file_recovers(self):
        key = CacheKey(MODEL, FIRMWARE, VERIFIED)
        self.cache.record(key, CompatibilityStatus.COMPATIBLE)
        valid = self.cache.path.read_bytes()
        for label, data in (("truncated", valid[: len(valid) // 2]), ("garbage", b"{not json"),
                            ("binary", b"\xff\xfe\x00\x01"), ("wrong shape", b"[1, 2, 3]"),
                            ("empty", b"")):
            with self.subTest(label):
                self.cache.path.write_bytes(data)
                self.assertIsNone(self.cache.lookup(key))
                probe = CountingProbe()
                report = self.checker(probe).check(MODEL, FIRMWARE)
                self.assertEqual(probe.calls, 1)
                self.assertTrue(report.can_register)
                self.assertIsNotNone(self.cache.lookup(key), "fresh cache written after recovery")

    def test_incompatible_and_unknown_never_pass(self):
        for status in (CompatibilityStatus.INCOMPATIBLE, CompatibilityStatus.UNKNOWN):
            with self.subTest(status=status):
                self.cache.invalidate_all()
                probe = CountingProbe(status)
                for expected_calls in (1, 2):
                    report = self.checker(probe).check(MODEL, FIRMWARE)
                    self.assertEqual(report.status, status)
                    self.assertFalse(report.can_register)
                    self.assertFalse(report.from_cache)
                    self.assertIn(report.error_code, strings_ko.ERRORS)
                    self.assertEqual(probe.calls, expected_calls)
                key = CacheKey(MODEL, FIRMWARE, VERIFIED)
                self.assertIsNone(self.cache.lookup(key))
                self.assertEqual(self.cache.get_last_entry(key).status, status)

    def test_compatible_overwritten_by_later_incompatible(self):
        key = CacheKey(MODEL, FIRMWARE, VERIFIED)
        self.cache.record(key, CompatibilityStatus.COMPATIBLE)
        self.cache.record(key, CompatibilityStatus.INCOMPATIBLE)
        self.assertIsNone(self.cache.lookup(key))

    def test_force_recheck_bypasses_cache(self):
        probe = CountingProbe()
        self.checker(probe).check(MODEL, FIRMWARE)
        report = self.checker(probe).check(MODEL, FIRMWARE, force_recheck=True)
        self.assertFalse(report.from_cache)
        self.assertEqual(probe.calls, 2)

    def test_probe_exception_is_unknown(self):
        probe = CountingProbe(raises=RuntimeError("boom"))
        report = self.checker(probe).check(MODEL, FIRMWARE)
        self.assertEqual((report.status, report.can_register, report.error_code),
                         (CompatibilityStatus.UNKNOWN, False, "compat_unknown"))

    def test_invalid_probe_result_is_unknown(self):
        report = self.checker(lambda snapshot: "compatible").check(MODEL, FIRMWARE)
        self.assertEqual(report.status, CompatibilityStatus.UNKNOWN)
        self.assertFalse(report.can_register)

    def test_missing_camera_identity_is_unknown_without_probe(self):
        probe = CountingProbe()
        report = self.checker(probe).check("", FIRMWARE)
        self.assertEqual((report.can_register, report.error_code), (False, "camera_not_connected"))
        self.assertEqual(probe.calls, 0)


class PrivacyTest(CacheTestBase):
    def test_only_allowed_fields_are_stored(self):
        self.checker(CountingProbe()).check(MODEL, FIRMWARE)
        self.checker(CountingProbe(CompatibilityStatus.UNKNOWN)).check("EOS R6", "2.0.0")
        text = self.cache.path.read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertEqual(set(data), {"rule_version", "entries"})
        self.assertEqual(len(data["entries"]), 2)
        for entry in data["entries"]:
            self.assertEqual(set(entry), set(ENTRY_FIELDS))
        for forbidden in {getpass.getuser(), socket.gethostname(), str(self.dir), str(Path.home()),
                          "serial", "\\", "/"}:
            if forbidden and (len(forbidden) >= 3 or forbidden in {"\\", "/"}):
                self.assertNotIn(forbidden.lower(), text.lower(), f"found {forbidden!r}")

    def test_path_like_keys_are_never_stored(self):
        key = CacheKey(r"C:\Users\someone\cam", FIRMWARE, VERIFIED)
        self.assertFalse(key.is_complete)
        with self.assertRaises(ValueError):
            self.cache.record(key, CompatibilityStatus.COMPATIBLE)
        probe = CountingProbe()
        report = self.checker(probe).check(r"C:\Users\someone\cam", FIRMWARE)
        self.assertTrue(report.can_register)          # probe result still returned
        self.assertFalse(self.cache.path.exists())    # ...but nothing persisted
        self.assertIsNone(self.cache.lookup(key))


class EnvironmentAndMappingTest(CacheTestBase):
    def test_missing_eu3(self):
        probe = CountingProbe()
        report = self.checker(probe, env=fake_env(installed=False)).check(MODEL, FIRMWARE)
        self.assertEqual((report.status, report.can_register, report.error_code),
                         (CompatibilityStatus.INCOMPATIBLE, False, "eos_utility_missing"))
        self.assertEqual(probe.calls, 0)
        self.assertFalse(self.cache.path.exists())

    def test_unverified_eu3_version_helper_and_signature_gate(self):
        # Version string alone is reported via eu3_version_outcome helper,
        # while live observation_probe relies on semantic-signatures-v2 fail-closed.
        from app.core.registrar import eu3_version_outcome
        outcome = eu3_version_outcome("3.20.0.0")
        self.assertIsNotNone(outcome)
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable"))
        self.assertIsNone(eu3_version_outcome(VERIFIED))

    def test_signature_mismatch_maps_to_unusable(self):
        outcome = classify_probe_exception(RuntimeError("Canon EdsCFParse hook failed: pattern missing"))
        self.assertEqual((outcome.status, outcome.reason_code),
                         (CompatibilityStatus.INCOMPATIBLE, "canon_software_unusable"))
        report = self.checker(lambda s: outcome).check(MODEL, FIRMWARE)
        self.assertEqual(report.error_code, "canon_software_unusable")
        self.assertFalse(report.can_register)

    def test_other_probe_failures_map_to_known_keys(self):
        cases = {
            RuntimeError("Frida is not installed in this runtime"): "compat_unknown",
            ImportError("no module"): "compat_unknown",
        }
        for exc, code in cases.items():
            self.assertEqual(classify_probe_exception(exc).reason_code, code)
        not_ready = RuntimeError("EOS Utility 3 was not ready")
        self.assertEqual(classify_probe_exception(not_ready, attached=False).reason_code,
                         "eos_utility_not_running")
        # Attached but never ready: EU3 runs, its registration window was not used yet.
        self.assertEqual(classify_probe_exception(not_ready, attached=True).reason_code,
                         "eos_utility_not_ready")

    def test_unusable_message_mentions_verified_version(self):
        self.assertIn(VERIFIED, strings_ko.error_message("canon_software_unusable"),
                      f"'canon_software_unusable' message should name EOS Utility {VERIFIED}")

    def test_codec_codes_map_to_error_catalog(self):
        for code in CODEC_CODES + tuple(CODEC_ERROR_MAP):
            with self.subTest(code=code):
                self.assertIn(map_codec_error_code(code), strings_ko.ERRORS)
        self.assertEqual(map_codec_error_code("pf3_size"), "pf3_invalid")
        self.assertEqual(map_codec_error_code("canon_dll_missing"), "eos_utility_missing")
        self.assertEqual(map_codec_error_code("no_such_code"), "unexpected")

    def test_report_user_message_is_catalog_text(self):
        report = self.checker(CountingProbe(CompatibilityStatus.INCOMPATIBLE)).check(MODEL, FIRMWARE)
        self.assertEqual(report.user_message(), strings_ko.error_message("compat_incompatible"))
        ok = self.checker(CountingProbe()).check("EOS R8", "1.0.0")
        self.assertIsNone(ok.user_message())


class NoUiStringsOutsideCatalogTest(unittest.TestCase):
    """A1 modules must not define user-facing text; strings_ko.py is the single source."""

    HANGUL = re.compile(r"[가-힣]")

    def _string_literals(self, module):
        tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                doc = ast.get_docstring(node, clean=False)
                if doc is not None:
                    docstrings.add(doc)
        return [n.value for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value not in docstrings]

    def test_a1_modules_have_no_korean_ui_strings(self):
        for module in (registrar, compat_cache):
            with self.subTest(module=module.__name__):
                korean = [s for s in self._string_literals(module) if self.HANGUL.search(s)]
                self.assertEqual(korean, [], "move user-facing text to strings_ko.py")

    def test_every_error_code_emitted_by_registrar_exists(self):
        emitted = set(CODEC_ERROR_MAP.values()) | set(registrar._DEFAULT_ERROR_BY_STATUS.values())
        emitted |= {"eos_utility_missing", "camera_not_connected", "eos_utility_not_running",
                    "canon_software_unusable", "compat_unknown", "compat_incompatible",
                    "register_verify_failed", "file_not_found", "save_location_unwritable",
                    "disk_full", "unexpected"}
        self.assertEqual(sorted(emitted - set(strings_ko.ERRORS)), [])


if __name__ == "__main__":
    unittest.main()
