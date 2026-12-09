"""User-facing string privacy test for app/core/strings_ko.py.

Every exported user-facing string must be free of internal technical details
(hex IDs, DLL/tool names, sizes, hashes, paths, exception text) and every error
catalog entry must be a (무엇이 문제인지, 사용자가 할 일) pair of Korean sentences.

Run: python -m unittest app.tests.test_ui_privacy
"""

from __future__ import annotations

import dataclasses
import re
import unittest

from app.core import strings_ko

# Module attributes / dict keys that are explicitly internal (not shown in UI).
# Convention: a leading underscore marks a non-UI internal name or key.
INTERNAL_PREFIX = "_"

BANNED_REGEXES = (
    re.compile(r"0x[0-9a-fA-F]+"),
)
BANNED_TERMS = (
    "EdsCFParse", "EDSDK", "DPP4Lib", ".dll", "Frida", "frida", "hook", "후킹",
    "carrier", "offset", "오프셋", "vtable", "434,511", "434511", "SHA-256", "sha256",
    "full33", "compilerPath", "431616", "431,616", "83076", "83,076", "16744", "16,744",
    "traceback", "WinError", "SysWOW64", "C:\\", "D:\\",
    # Internal module / folder names that must never reach the UI (docs/product-direction.md §3.3).
    "DLL", "vendor", "camera_install", "eos_hook",
)
HANGUL = re.compile(r"[\uac00-\ud7a3]")
SENTENCE_END = (".", "!", "?", "요", "다")


def _collect(value, path, out):
    """Recursively collect (path, string) pairs from str/dict/sequence/dataclass values."""
    if isinstance(value, str):
        out.append((path, value))
    elif isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.startswith(INTERNAL_PREFIX):
                continue
            _collect(item, f"{path}[{key!r}]", out)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for index, item in enumerate(value):
            _collect(item, f"{path}[{index}]", out)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        for field in dataclasses.fields(value):
            if field.name.startswith(INTERNAL_PREFIX):
                continue
            _collect(getattr(value, field.name), f"{path}.{field.name}", out)


def user_facing_strings():
    out = []
    for name in dir(strings_ko):
        if name.startswith(INTERNAL_PREFIX):
            continue  # dunders (__doc__, __name__, ...) and private names
        value = getattr(strings_ko, name)
        if callable(value):
            continue  # helper functions / classes (dataclass instances are not callable)
        _collect(value, name, out)  # non-string leaves (ints, __future__ features) are ignored
    return out


class UiPrivacyTest(unittest.TestCase):
    def test_collector_finds_strings(self):
        strings = user_facing_strings()
        self.assertGreater(len(strings), 50, "collector found suspiciously few UI strings")
        paths = {path.split("[", 1)[0] for path, _ in strings}
        for section in ("APP", "FILE", "REGISTER", "ERRORS", "CREDITS"):
            self.assertIn(section, paths)

    def test_no_banned_terms(self):
        violations = []
        for path, text in user_facing_strings():
            for pattern in BANNED_REGEXES:
                match = pattern.search(text)
                if match:
                    violations.append(f"{path}: pattern {pattern.pattern!r} -> {match.group(0)!r}")
            for term in BANNED_TERMS:
                if term in text:
                    violations.append(f"{path}: banned term {term!r}")
        self.assertEqual(violations, [], "\n" + "\n".join(violations))

    def test_error_catalog_has_problem_and_action(self):
        errors = strings_ko.ERRORS
        self.assertIn("unexpected", errors)
        for code, entry in errors.items():
            with self.subTest(code=code):
                self.assertIsInstance(entry, tuple)
                self.assertEqual(len(entry), 2, "expected (무엇이 문제인지, 사용자가 할 일)")
                what, todo = entry
                for label, sentence in (("problem", what), ("action", todo)):
                    self.assertIsInstance(sentence, str)
                    stripped = sentence.strip()
                    self.assertTrue(stripped, f"{label} sentence is empty")
                    self.assertRegex(stripped, HANGUL, f"{label} sentence is not Korean")
                    self.assertTrue(stripped.endswith(SENTENCE_END),
                                    f"{label} sentence is not a complete sentence: {stripped!r}")
                self.assertNotEqual(what.strip(), todo.strip())

    def test_error_message_joins_two_sentences(self):
        for code, (what, todo) in strings_ko.ERRORS.items():
            self.assertEqual(strings_ko.error_message(code), f"{what} {todo}")
        self.assertEqual(strings_ko.error_message("__no_such_code__"),
                         strings_ko.error_message("unexpected"))


if __name__ == "__main__":
    unittest.main()
