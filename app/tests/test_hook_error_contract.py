"""Contract: exception texts raised by studio/camera_install/eos_hook.py and the registrar
error codes they map to. app/core/registrar.py classifies hook exceptions by substring, so a
wording change in eos_hook.py must fail here first.

No Frida attach, no camera and no EOS Utility 3 are used.
Run: python -m unittest app.tests.test_hook_error_contract
"""

from __future__ import annotations

import unittest
from pathlib import Path

from app.core import registrar

eos_hook = registrar._import_eos_hook()
SOURCE = Path(eos_hook.__file__).read_text(encoding="utf-8")

NOT_READY = ("EOS Utility 3 with EdsCFParse/EDSDK was not ready. Connect the Canon camera, "
             "open EOS Utility and try again")

# exact message (as raised) -> (source fragments that must appear verbatim,
#                               classify_registration_exception code,
#                               classify_probe_exception code when attached)
CONTRACT = {
    NOT_READY: (
        ("EOS Utility 3 with EdsCFParse/EDSDK was not ready. Connect the Canon camera, ",
         "open EOS Utility and try again{detail}"),
        "eos_utility_not_running", "eos_utility_not_ready"),
    "Canon EdsCFParse hook failed: signature not found": (
        ("Canon {event.get('component')} hook failed: {event.get('error')}",),
        "canon_software_unusable", "canon_software_unusable"),
    "Canon compiler/transport hook failed": (
        ('"Canon compiler/transport hook failed"',),
        "canon_software_unusable", "canon_software_unusable"),
    "A validated 434,511-byte PF3 is required": (
        ('"A validated 434,511-byte PF3 is required"',),
        "register_verify_failed", "compat_unknown"),
    "The camera-install input does not have a valid Canon PF3 header": (
        ('"The camera-install input does not have a valid Canon PF3 header"',),
        "register_verify_failed", "compat_unknown"),
    "EOS Utility hook did not arm": (
        ('"EOS Utility hook did not arm"',),
        "register_failed", "compat_unknown"),
    "Camera installation was cancelled": (
        ('"Camera installation was cancelled"',),
        "register_failed", "compat_unknown"),
    "Canon User Def. slot policy must be dynamic or 1..3": (
        ('"Canon User Def. slot policy must be dynamic or 1..3"',),
        "register_failed", "compat_unknown"),
    # R-1: observe-only (write blocking) not confirmed -> installer detached, terminal.
    "Observe-only write blocking could not be confirmed; detached from EOS Utility 3": (
        ('"Observe-only write blocking could not be confirmed; "', '"detached from EOS Utility 3"'),
        "register_failed", "compat_unknown"),
}


class HookErrorContractTests(unittest.TestCase):
    def test_messages_present_verbatim_in_eos_hook(self):
        for message, (fragments, _, _) in CONTRACT.items():
            for fragment in fragments:
                with self.subTest(message=message, fragment=fragment):
                    self.assertIn(fragment, SOURCE)

    def test_registration_mapping(self):
        for message, (_, code, _) in CONTRACT.items():
            with self.subTest(message=message):
                self.assertEqual(registrar.classify_registration_exception(RuntimeError(message)), code)

    def test_probe_mapping(self):
        for message, (_, _, code) in CONTRACT.items():
            with self.subTest(message=message):
                outcome = registrar.classify_probe_exception(RuntimeError(message), attached=True)
                self.assertEqual(outcome.reason_code, code)

    def test_not_ready_unattached_maps_to_not_running(self):
        outcome = registrar.classify_probe_exception(RuntimeError(NOT_READY), attached=False)
        self.assertEqual(outcome.reason_code, "eos_utility_not_running")

    def test_frida_missing_message(self):
        self.assertIn('"Frida is not installed in this runtime"', SOURCE)

    def test_observe_failure_event_keeps_setobserveonly_marker(self):
        # registrar._ObservationCollector keys on "setobserveonly" in frida_error text.
        self.assertIn('f"setobserveonly failed: {exc}"', SOURCE)
        self.assertIn('f"setobserveonly failed: observe-only not confirmed by agent ({result!r})"', SOURCE)


if __name__ == "__main__":
    unittest.main()
