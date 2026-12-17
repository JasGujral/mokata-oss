"""0.0.30 W5 (probe 45787891429, `test_e1_marker_detector.PrefixedHead.test_every_pairing`): a base64
line that STARTS (or ENDS) with `+` is a base64 line, not a string concatenation.

The joined-secret view (0.0.30 F3, `secrets._concat_joins`) read ANY line whose first character is `+`
as "continues the previous line by concatenation". A key body is base64 and `+` is one of its 64
characters, so about one key in forty has a line starting with `+` (and one line in 64 ends with one),
and then the chain swallowed an UNRELATED line above the key (`QUJDRA==`) and replaced it as a
"high-entropy-token": the marker-detector test went red on 3 of 6 mirror legs of one run, at random
(an over-redaction, never a leak - but a redactor that eats the line above a key is not precise).

The rule: `+` is a concatenation OPERATOR when it stands apart - what follows it (or precedes it) is a
space, a quote or a bracket - never when it is flush against base64 characters.

The keys here are synthesised at run time (`_e1_keys`: this repo's own secret guard blocks a literal one).

Copyright 2026 MoStack. Licensed under the Apache License, Version 2.0."""

from __future__ import annotations

import unittest

import _e1_keys as K
import _support  # noqa: F401

from mokata.govern import secrets_scan


def _key_with_a_plus_led_second_line(width=64):
    for n in range(4000):
        lines = K.b64_lines(K.rsa_pkcs1(2048, f"w5-plus-{n}"), width)
        if lines[1].startswith("+"):
            return lines
    raise AssertionError("no seed gave a key whose second line starts with +")


class PlusInBase64(unittest.TestCase):
    def test_a_line_starting_with_a_base64_plus_does_not_join(self):
        self.assertFalse(secrets_scan._concat_joins("QUJDRA==", "+abcdefghijklmnop"))

    def test_a_line_ending_in_a_base64_plus_does_not_join(self):
        self.assertFalse(secrets_scan._concat_joins("abcdefghijklmnop+", "qrstuvwxyz"))

    def test_the_real_operators_still_join(self):
        for prev, line in (('"AKIAIOSFODNN7"', '+ "EXAMPLE"'), ('"AKIAIOSFODNN7"', '+"EXAMPLE"'),
                           ("'AKIAIOSFODNN7'", "+ 'EXAMPLE'"), ('"AKIAIOSFODNN7" +', '"EXAMPLE"'),
                           ('x = "AKIAIOSFODNN7"+', '"EXAMPLE"'), ('"AKIAIOSFODNN7" \\', '"EXAMPLE"'),
                           ('"AKIAIOSFODNN7"', '"EXAMPLE"'), ('"AKIAIOSFODNN7"', "+ (x)")):
            with self.subTest(prev=prev, line=line):
                self.assertTrue(secrets_scan._concat_joins(prev, line))

    def test_a_key_whose_second_line_starts_with_a_plus_leaves_the_line_above_alone(self):
        from mokata.ide import usages as U
        for width in (64, 76):
            body = _key_with_a_plus_led_second_line(width)
            text = "\n".join(["import os", "v = 1", "QUJDRA==", *["# " + b for b in body], "z = 3"]) + "\n"
            with self.subTest(width=width):
                out, n = U.redact_text(text, "src/k.py")
                self.assertEqual("QUJDRA==", out.splitlines()[2], "the line above the key was eaten")
                self.assertGreater(n, 0, "the key itself must still be redacted")
                for b in body:
                    self.assertNotIn(b, out)


if __name__ == "__main__":
    unittest.main()
