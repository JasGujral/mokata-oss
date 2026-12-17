"""0.0.30 lane F2 — `SECRET-ENTROPY-FLAGS-MACOS-TMPDIR` (and `HB-U8-GATE-DENY-ONCE-MACOS`, its root).

The rule (F §1): a path under macOS's own per-user temp/cache directory is never blocked as a secret
because of the random name the OS gave that directory — also when the path is followed by `:`, `,`,
`)`, `;` or ends a sentence. A real key placed in the same position is still blocked.

The shape is ONE entry keyed on its FIXED POSITION after the literal OS parent
(`/var/folders/<2>/<30>`), blanked for the entropy backstop's PASS 2 only; the floor (pass 1) and
the signature layer read the raw line. Measured before the fix (`f2-entropy-os-paths-probe.txt`):
seeded 30-char `[0-9a-z]` names ending `0000gn` blocked 1999/2000.

Every random name here is BUILT from a seed at run time — a literal one in this file would be the
very false positive this row closes, met by mokata's own secret guard on the write.
"""

import os
import random
import string
import unittest
from unittest import mock

import _support  # noqa: F401  (puts src/ on the path)

from mokata.govern import secrets_scan
import test_h1_names_are_not_secrets as H1

ALPHA = string.ascii_lowercase + string.digits
PREFIXES = ("/var/folders", "/private/var/folders", "/System/Volumes/Data/private/var/folders",
            "/System/Volumes/Data/var/folders")
ENDS = ("/T/x.py", "/", ":", ",", ")", ";", "]", "}", '"', " next", "", ".")
STARTS = ("", "PATH=", "-I", "(", "[", "cd ", '"', "x: ")
SEEDS = int(os.environ.get("MOKATA_F2_SEEDS") or 20_000)


def _rs(rng, alpha, n):
    return "".join(rng.choice(alpha) for _ in range(n))


def _name(rng, underscore: bool = False) -> str:
    """A Darwin-shaped per-user dir name: 24 random + `0000gn` (30 chars)."""
    alpha = ALPHA + ("_" if underscore else "")
    while True:
        n = _rs(rng, alpha, 24) + "0000gn"
        if underscore == ("_" in n):
            return n


def _blocks(text: str) -> bool:
    return bool(secrets_scan.scan(text=text))


def _entropy_hits(text: str):
    return [f for f in secrets_scan._scan_entropy(text) if f.kind == "high-entropy-token"]


def _blocking_name(seed: str) -> str:
    """A no-`_` name the backstop blocks when bare (1999/2000 do; the seed walks to one)."""
    rng = random.Random(seed)
    while True:
        n = _name(rng)
        if _entropy_hits(n):
            return n


class Darwin(unittest.TestCase):
    """Row 19: seeded 20k Darwin names (30 chars, with and without `_`) under every prefix, plain
    and JSON-escaped, before every ending, after every start → 0 blocks."""

    def test_seeded_darwin_names_never_block(self):
        rng = random.Random("f2-darwin")
        blocked = []
        for i in range(SEEDS):
            name = _name(rng, underscore=bool(i % 2))
            pre = PREFIXES[i % len(PREFIXES)]
            two = _rs(rng, ALPHA + "_", 2)
            path = f"{pre}/{two}/{name}"
            if i % 3 == 0:
                path = path.replace("/", "\\/")             # JSON-escaped (json.dumps)
            line = rng.choice(STARTS) + path + rng.choice(ENDS)
            if _entropy_hits(line):
                blocked.append(line)
        self.assertEqual(blocked[:5], [], f"{len(blocked)}/{SEEDS} blocked")

    def test_every_end_and_start_named_in_the_rule(self):
        name = _blocking_name("f2-ends")
        self.assertEqual(30, len(name))
        self.assertTrue(_entropy_hits(name), "the bare name still blocks (residue, by design)")
        for start in STARTS:
            for end in ENDS:
                line = f"{start}/var/folders/p1/{name}{end}"
                with self.subTest(line=line):
                    self.assertEqual([], _entropy_hits(line))

    def test_a_sentence_ending_in_the_path_passes(self):
        name = _blocking_name("f2-sentence")
        self.assertFalse(_blocks(f"The cache lives in /private/var/folders/zz/{name}."))


class RealShapesStillBlock(unittest.TestCase):
    """Row 20: still blocks — a wrong length, a capital, a following name character, a URL or
    `file://` prefix (not a path start), a random child under `T/`, the bare name, and real
    credential shapes in the slot."""

    def _assert_blocks(self, line):
        self.assertTrue(_entropy_hits(line) or _blocks(line), line)

    def test_near_misses_of_the_os_name(self):
        n = _blocking_name("f2-near")
        child = _blocking_name("f2-child")[:26]
        for line in (f"/var/folders/p1/{n[:-1]}/T",                    # 29
                     f"/var/folders/p1/{n}x/T",                         # 31
                     f"/var/folders/p1/{n[:10].upper()}{n[10:]}/T",     # upper case
                     f"/var/folders/p1/{n[:5]}Q{n[6:]}/T",              # mixed case
                     f"/var/folders/p1/{n}.bak",
                     f"https://h//private/var/folders/p1/{n}/T",
                     f"https://h/var/folders/p1/{n}/T",
                     f"file:///var/folders/p1/{n}/T",
                     f"/var/folders/p1/{n[:4]}/T/{child}",              # a child under T/
                     n):
            with self.subTest(line=line):
                self._assert_blocks(line)

    def test_a_following_name_character_voids_the_mask(self):
        """`<30>-x` / `<30>.bak` / `<30>_y` is not the OS's name: nothing is blanked, so the verdict
        is exactly the unmasked scanner's. (`<30>-x` passes on the BASE scanner already — a
        two-piece slug — so the note's row 20 "still blocks" for it was wrong; what this row owns
        is that the mask does not touch it.)"""
        n = _blocking_name("f2-void")
        for line in (f"/var/folders/p1/{n}-x", f"/var/folders/p1/{n}.bak",
                     f"/var/folders/p1/{n}_y", f"/var/folders/p1/{n}+z"):
            with self.subTest(line=line):
                self.assertEqual(line, secrets_scan._mask_os_assigned(line))

    def test_credentials_in_the_slot(self):
        rng = random.Random("f2-real")
        mixed = string.ascii_letters + string.digits
        for key in (_rs(rng, mixed + "+", 40), _rs(rng, mixed, 24), _rs(rng, mixed, 32),
                    _rs(rng, mixed + "-_", 32), "ghp_" + _rs(rng, mixed, 36),
                    "AKIA" + _rs(rng, string.ascii_uppercase + string.digits, 16)):
            for line in (f"/var/folders/p1/{key}/T", f"X=/var/folders/p1/{key}"):
                with self.subTest(line=line):
                    self._assert_blocks(line)

    def test_the_floor_reads_the_raw_line(self):
        """The mask is pass 2 only: a known shape is judged on the raw line wherever it sits."""
        key = "AKIA" + "ABCDEFGHIJKLMNOP"
        with mock.patch.object(secrets_scan, "_mask_os_assigned", lambda line: " " * len(line)):
            self.assertTrue(_blocks(f"/var/folders/p1/{key}"))


class NoNewNegatives(unittest.TestCase):
    """Row 21: lane H1's real-shape families give the SAME verdict with and without the mask
    (120k keys, bare and placed after an ordinary path)."""

    def test_families_identical_with_and_without_the_mask(self):
        per = max(1, 120_000 // (len(H1.FAMILIES) * 2))
        diffs = []
        for fam in H1.FAMILIES:
            rng = random.Random("f2-nnn-" + fam)
            for _ in range(per):
                key = H1._family(fam, rng)
                for form in (key, f"src/a.py: {key}"):
                    now = secrets_scan.has_secrets(secrets_scan.scan(text=form))
                    with mock.patch.object(secrets_scan, "_mask_os_assigned", lambda line: line):
                        was = secrets_scan.has_secrets(secrets_scan.scan(text=form))
                    if now != was:
                        diffs.append(form)
        self.assertEqual(diffs, [])


if __name__ == "__main__":
    unittest.main()
