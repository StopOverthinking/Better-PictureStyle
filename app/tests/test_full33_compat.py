"""Direct 33^3 registration size (EOS R50 V) compatibility rules + rule-version cache reset.

No camera, no EOS Utility 3 and no hook runtime are needed (fake observe-only installer).
Run: python -m unittest app.tests.test_full33_compat
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.core import compat_cache, registrar
from app.core.camera_detect import CameraDetection, CameraIdentity
from app.core.compat_cache import CacheKey, CompatibilityCache, CompatibilityStatus
from app.core.compat_flow import CompatibilityRun
from app.core.registrar import (
    KNOWN_SAFE_CARRIER_SIZES, PATH_CONFIRMED_CARRIER_SIZES, CameraSnapshot, ObservationProbe,
    _ObservationCollector, evaluate_carrier_sizes,
)
from app.tests.test_camera_compat_flow import FakeInstaller, fake_env, installer_factory

VERIFIED = registrar.VERIFIED_EU3_VERSIONS[0]
R50V_MODEL, R50V_FIRMWARE = "EOS R50 V", "1.2.0"
FULL33 = 431616
SEVENTEEN = 83076
LEGACY = 16744
OBSERVE_PATH = "unvalidated-direct-full33"
ARMED_PATH = "canon-full33-direct"
SNAPSHOT = CameraSnapshot(R50V_MODEL, R50V_FIRMWARE, VERIFIED)

COMPATIBLE = CompatibilityStatus.COMPATIBLE
INCOMPATIBLE = CompatibilityStatus.INCOMPATIBLE


def make_probe(events, observe_window=2.0):
    return ObservationProbe(installer_factory=installer_factory(after_ready=events),
                            process_running_fn=lambda: True, poll_interval=0.01,
                            process_poll_interval=0.02, ready_timeout=5.0,
                            observe_window=observe_window)


class CarrierRegistryTest(unittest.TestCase):
    def test_known_sizes_and_labels(self):
        self.assertEqual(KNOWN_SAFE_CARRIER_SIZES, {
            SEVENTEEN: "canon-17-node",
            LEGACY: "canon-legacy-direct",
            FULL33: "canon-full33-direct",
        })
        # The EOS RP transport size is not verified for this app and must stay blocked.
        self.assertNotIn(16752, KNOWN_SAFE_CARRIER_SIZES)
        self.assertNotIn("canon-rp", KNOWN_SAFE_CARRIER_SIZES.values())

    def test_only_full33_needs_path_confirmation(self):
        self.assertEqual(set(PATH_CONFIRMED_CARRIER_SIZES), {FULL33})
        self.assertEqual(PATH_CONFIRMED_CARRIER_SIZES[FULL33], frozenset({OBSERVE_PATH, ARMED_PATH}))


class EvaluateCarrierSizesTest(unittest.TestCase):
    def assertOutcome(self, outcome, status, reason=None):
        self.assertEqual((outcome.status, outcome.reason_code), (status, reason))

    def test_full33_with_observe_path_is_compatible(self):
        outcome = evaluate_carrier_sizes([FULL33], {FULL33: {OBSERVE_PATH}})
        self.assertOutcome(outcome, COMPATIBLE)
        self.assertIn("canon-full33-direct", outcome.detail_internal)

    def test_full33_with_armed_path_is_compatible(self):
        outcome = evaluate_carrier_sizes([FULL33], {FULL33: {ARMED_PATH}})
        self.assertOutcome(outcome, COMPATIBLE)
        self.assertIn("canon-full33-direct", outcome.detail_internal)

    def test_full33_without_path_is_incompatible(self):
        for paths in (None, {}, {FULL33: set()}, {SEVENTEEN: {OBSERVE_PATH}}):
            with self.subTest(paths=paths):
                self.assertOutcome(evaluate_carrier_sizes([FULL33], paths), INCOMPATIBLE,
                                   "compat_incompatible")
        # Backward-compatible single-argument call stays fail-closed for full33.
        self.assertOutcome(evaluate_carrier_sizes([FULL33]), INCOMPATIBLE, "compat_incompatible")

    def test_full33_with_contradicting_path_is_incompatible(self):
        for path in ("canon-17-node", "canon-10-node", "unvalidated-no-grid-conversion",
                     "validated-legacy-direct-16744", ""):
            with self.subTest(path=path):
                outcome = evaluate_carrier_sizes([FULL33], {FULL33: {path}})
                self.assertOutcome(outcome, INCOMPATIBLE, "compat_incompatible")

    def test_full33_one_confirming_path_is_enough(self):
        outcome = evaluate_carrier_sizes([FULL33, FULL33], {FULL33: {OBSERVE_PATH, "canon-17-node"}})
        self.assertOutcome(outcome, COMPATIBLE)

    def test_existing_sizes_unchanged(self):
        for size, family in ((SEVENTEEN, "canon-17-node"), (LEGACY, "canon-legacy-direct")):
            with self.subTest(size=size):
                for paths in (None, {size: {"anything"}}):
                    outcome = evaluate_carrier_sizes([size], paths)
                    self.assertOutcome(outcome, COMPATIBLE)
                    self.assertIn(family, outcome.detail_internal)

    def test_unknown_sizes_are_incompatible(self):
        for size in (78980, 16752, 8528, 12345):
            with self.subTest(size=size):
                outcome = evaluate_carrier_sizes([size], {size: {OBSERVE_PATH}})
                self.assertOutcome(outcome, INCOMPATIBLE, "compat_incompatible")
                self.assertIn(str(size), outcome.detail_internal)

    def test_mixed_with_unknown_is_incompatible(self):
        outcome = evaluate_carrier_sizes([FULL33, 16752], {FULL33: {OBSERVE_PATH}})
        self.assertOutcome(outcome, INCOMPATIBLE, "compat_incompatible")

    def test_mixed_known_needs_full33_confirmation(self):
        self.assertOutcome(evaluate_carrier_sizes([SEVENTEEN, FULL33], {}), INCOMPATIBLE,
                           "compat_incompatible")
        ok = evaluate_carrier_sizes([SEVENTEEN, FULL33], {FULL33: {OBSERVE_PATH}})
        self.assertOutcome(ok, COMPATIBLE)

    def test_no_sizes_is_unknown(self):
        self.assertOutcome(evaluate_carrier_sizes([], {FULL33: {OBSERVE_PATH}}),
                           CompatibilityStatus.UNKNOWN, "compat_unknown")


class CollectorTest(unittest.TestCase):
    def test_compile_event_records_path_by_size(self):
        collector = _ObservationCollector()
        collector({"type": "observe_compile_seen", "size": FULL33, "compilerPath": OBSERVE_PATH})
        collector({"type": "observe_compile_seen", "size": SEVENTEEN, "compilerPath": "canon-17-node"})
        self.assertEqual(collector.carrier_sizes, [FULL33, SEVENTEEN])
        self.assertEqual(collector.compiler_paths_by_size,
                         {FULL33: {OBSERVE_PATH}, SEVENTEEN: {"canon-17-node"}})
        self.assertTrue(collector.carrier_seen.is_set())

    def test_only_compile_events_carry_paths(self):
        collector = _ObservationCollector()
        collector({"type": "observe_registration_seen", "size": FULL33, "compilerPath": OBSERVE_PATH})
        collector({"type": "carrier_family_detected", "size": FULL33, "compilerPath": ARMED_PATH})
        self.assertEqual(collector.carrier_sizes, [FULL33, FULL33])
        self.assertEqual(collector.compiler_paths_by_size, {})

    def test_invalid_paths_and_sizes_are_ignored(self):
        collector = _ObservationCollector()
        for event in ({"type": "observe_compile_seen", "size": FULL33, "compilerPath": None},
                      {"type": "observe_compile_seen", "size": FULL33, "compilerPath": ""},
                      {"type": "observe_compile_seen", "size": FULL33, "compilerPath": 7},
                      {"type": "observe_compile_seen", "size": True, "compilerPath": OBSERVE_PATH},
                      {"type": "observe_compile_seen", "size": 0, "compilerPath": OBSERVE_PATH}):
            collector(event)
        self.assertEqual(collector.carrier_sizes, [FULL33, FULL33, FULL33])
        self.assertEqual(collector.compiler_paths_by_size, {})


class ProbeEndToEndTest(unittest.TestCase):
    def setUp(self):
        FakeInstaller.instances.clear()

    def test_r50v_observe_path_is_compatible(self):
        outcome = make_probe([{"type": "observe_compile_seen", "size": FULL33,
                               "compilerPath": OBSERVE_PATH}])(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code), (COMPATIBLE, None))
        self.assertIn("canon-full33-direct", outcome.detail_internal)
        installer = FakeInstaller.instances[0]
        self.assertEqual(installer.kwargs, {"observe_only": True, "block_writes_in_observe_only": True})
        self.assertTrue(installer.closed.is_set())

    def test_full33_without_path_is_incompatible(self):
        outcome = make_probe([{"type": "observe_compile_seen", "size": FULL33}])(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code), (INCOMPATIBLE, "compat_incompatible"))

    def test_full33_registration_event_alone_is_incompatible(self):
        outcome = make_probe([{"type": "observe_registration_seen", "size": FULL33}])(SNAPSHOT)
        self.assertEqual(outcome.status, INCOMPATIBLE)

    def test_full33_with_wrong_path_is_incompatible(self):
        outcome = make_probe([{"type": "observe_compile_seen", "size": FULL33,
                               "compilerPath": "unvalidated-no-grid-conversion"}])(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code), (INCOMPATIBLE, "compat_incompatible"))

    def test_seventeen_node_still_compatible_without_path(self):
        outcome = make_probe([{"type": "observe_compile_seen", "size": SEVENTEEN}])(SNAPSHOT)
        self.assertEqual(outcome.status, COMPATIBLE)

    def test_rp_transport_size_stays_incompatible(self):
        outcome = make_probe([{"type": "observe_compile_seen", "size": 16752,
                               "compilerPath": "validated-legacy-direct-16752"}])(SNAPSHOT)
        self.assertEqual((outcome.status, outcome.reason_code), (INCOMPATIBLE, "compat_incompatible"))


class RuleVersionResetTest(unittest.TestCase):
    def setUp(self):
        FakeInstaller.instances.clear()
        self.dir = Path(tempfile.mkdtemp(prefix="cbps_full33_"))
        self.cache = CompatibilityCache(self.dir)
        self.key = CacheKey(R50V_MODEL, R50V_FIRMWARE, VERIFIED)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_record(self, rule_version: int, status: str = "incompatible") -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        entry = {"camera_model": R50V_MODEL, "camera_firmware": R50V_FIRMWARE,
                 "eos_utility_version": VERIFIED, "status": status,
                 "checked_at": "2026-12-08T14:22:37+00:00", "rule_version": rule_version}
        self.cache.path.write_text(json.dumps({"rule_version": rule_version, "entries": [entry]}),
                                   encoding="utf-8")

    def run_flow(self, probe_factory):
        return CompatibilityRun(
            cache=self.cache, env_fn=fake_env,
            camera_detector=lambda: CameraDetection(cameras=(CameraIdentity(R50V_MODEL, R50V_FIRMWARE),)),
            probe_factory=probe_factory, reuse_incompatible_record=True,
        ).run_blocking()

    def r50v_probe_factory(self):
        def factory(on_phase):
            return ObservationProbe(on_phase=on_phase, installer_factory=installer_factory(
                after_ready=[{"type": "observe_compile_seen", "size": FULL33, "compilerPath": OBSERVE_PATH}]),
                process_running_fn=lambda: True, poll_interval=0.01, process_poll_interval=0.02,
                ready_timeout=5, observe_window=5)
        return factory

    def test_rule_version_was_bumped(self):
        self.assertGreaterEqual(compat_cache.RULE_VERSION, 2)
        self.assertEqual(self.cache.rule_version(), compat_cache.RULE_VERSION)

    def test_old_rule_incompatible_record_is_ignored(self):
        self.write_record(compat_cache.RULE_VERSION - 1)
        self.assertIsNone(self.cache.get_last_entry(self.key))
        self.assertIsNone(self.cache.lookup(self.key))

    def test_current_rule_incompatible_record_is_still_reused(self):
        # Control: under the current rule an INCOMPATIBLE record is shown without probing.
        self.write_record(compat_cache.RULE_VERSION)
        self.assertEqual(self.cache.get_last_entry(self.key).status, INCOMPATIBLE)
        result = self.run_flow(lambda on_phase: (lambda snap: self.fail("must not probe")))
        self.assertFalse(result.report.can_register)
        self.assertEqual(result.report.error_code, "compat_incompatible")

    def test_old_rule_r50v_record_is_rechecked_and_passes(self):
        self.write_record(compat_cache.RULE_VERSION - 1)
        result = self.run_flow(self.r50v_probe_factory())
        self.assertTrue(result.report.can_register)
        self.assertEqual(result.report.status, COMPATIBLE)
        self.assertEqual(len(FakeInstaller.instances), 1)
        saved = json.loads(self.cache.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["rule_version"], compat_cache.RULE_VERSION)
        self.assertEqual([e["status"] for e in saved["entries"]], ["compatible"])
        # Next connection: cache pass, no observation.
        FakeInstaller.instances.clear()
        cached = self.run_flow(lambda on_phase: (lambda snap: self.fail("must not probe")))
        self.assertTrue(cached.report.can_register and cached.report.from_cache)
        self.assertEqual(FakeInstaller.instances, [])


if __name__ == "__main__":
    unittest.main()
