"""0.0.30 lane E (REL-3, D10): the three back-filled entries are derived, not invented.

Every New / Fixed / Before-you-upgrade item shares a phrase of at least four words with its CHANGELOG
section (`packaging._normalize_prose`), and every headline is a prefix-derivation of the section's
first bold sentence. A typed, untraceable item reds.
"""
from __future__ import annotations

import os
import re
import unittest

import _support  # noqa: F401  (puts src/ on the path and runs the provisioning preflight)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

from mokata import packaging as P  # noqa: E402

FROZEN = ("0.0.29", "0.0.28", "0.0.27")


def _words(text):
    return re.findall(r"[a-z0-9`'.\-]+", P._normalize_prose(text))


def shares_phrase(item: str, section: str, n: int = 4) -> bool:
    """True when some run of `n` consecutive words of `item` appears in `section` (normalised)."""
    w = _words(item)
    hay = " ".join(_words(section))
    return any(" ".join(w[i:i + n]) in hay for i in range(max(0, len(w) - n + 1)))


def items(entry):
    out = []
    for _no, text in entry.lines[1:-1]:
        if text.startswith("- "):
            out.append(re.sub(r"^- (\*\*[^*]+:\*\* )?", "", text))
    return out


class BackfillDerived(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            cls.index = P._changelog_index(fh.read())
        with open(os.path.join(ROOT, "docs", "releases.md"), encoding="utf-8") as fh:
            cls.page = P.parse_releases_page(fh.read())

    def test_the_three_entries_exist_in_order(self):
        self.assertEqual([e.version for e in self.page.entries if e.version in FROZEN], list(FROZEN))

    def test_every_item_is_traceable_to_its_changelog_section(self):
        for e in self.page.entries:
            if e.version not in FROZEN:
                continue
            section = self.index[e.version][1]
            for item in items(e):
                self.assertTrue(shares_phrase(item, section), f"{e.version}: untraceable item: {item}")

    def test_every_headline_is_derived_from_the_sections_first_bold_sentence(self):
        for e in self.page.entries:
            if e.version not in FROZEN:
                continue
            section = self.index[e.version][1]
            first = re.search(r"\*\*(.+?)\*\*", section, re.S).group(1)
            first = " ".join(first.split())
            head = e.lines[0][1].strip("*").strip()
            self.assertTrue(first.startswith(head.rstrip(".")),
                            f"{e.version}: headline `{head}` is not from `{first}`")

    def test_a_typed_item_is_caught(self):
        section = self.index["0.0.29"][1]
        self.assertFalse(shares_phrase("Everything is now much faster and nicer", section))
        self.assertTrue(shares_phrase("Callees from the code graph when none runs", section))

    def test_the_newest_entry_is_never_ahead_of_the_package(self):
        # True before and after the cut: the coordinator adds the 0.0.30 entry together with the
        # version bump, so an entry newer than the package means a page written ahead of the code.
        from mokata import __version__

        def key(v):
            return tuple(int(x) for x in v.split("."))

        self.assertLessEqual(key(self.page.entries[0].version), key(__version__))
        self.assertIn(self.page.entries[0].version, self.index)

    def test_every_breaking_upgrade_note_is_on_the_page(self):
        # M3: the page's own rule calls a breaking change major, so every bold-led upgrade note of
        # the CHANGELOG section shares a run of three words with the entry's Before-you-upgrade items
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            changelog = fh.read().split("\n")
        for e in self.page.entries:
            if e.version not in FROZEN:
                continue
            before, grab = [], False
            for _no, t in e.lines:
                if t == "**Before you upgrade**":
                    grab = True
                elif t.startswith("**") and t.endswith("**"):
                    grab = False
                elif grab and t.startswith("- "):
                    before.append(t)
            hay = " ".join(_words(" ".join(before)))
            start = next(i for i, l in enumerate(changelog) if l.startswith("## [" + e.version + "]"))
            sect = []
            for l in changelog[start + 1:]:
                if l.startswith("## "):
                    break
                sect.append(l)
            notes, on = [], False
            for l in sect:
                if l.startswith("### "):
                    on = l.startswith("### \u26a0")
                elif on and l.startswith("- **"):
                    notes.append(l[2:].split("**")[1])
            self.assertTrue(notes, f"{e.version}: no bold-led upgrade notes read")
            for lead in notes:
                w = _words(lead)
                self.assertTrue(any(" ".join(w[i:i + 3]) in hay for i in range(max(1, len(w) - 2))),
                                f"{e.version}: the upgrade note `{lead}` is not on the page")

    def test_fixed_items_come_from_the_fixed_and_security_sections_only(self):
        for e in self.page.entries:
            if e.version not in FROZEN:
                continue
            body = self.index[e.version][1].split("\n")
            allowed, on = [], False
            for l in body:
                if l.startswith("### "):
                    on = l in ("### Fixed", "### Security")
                elif on:
                    allowed.append(l)
            section = "\n".join(allowed)
            fixed, grab = [], False
            for _no, t in e.lines:
                if t == "**Fixed**":
                    grab = True
                elif t.startswith("**") and t.endswith("**"):
                    grab = False
                elif grab and t.startswith("- "):
                    fixed.append(re.sub(r"^- (\*\*[^*]+:\*\* )?", "", t))
            self.assertTrue(fixed, e.version)
            for item in fixed:
                self.assertTrue(shares_phrase(item, section),
                                f"{e.version}: Fixed item not in ### Fixed / ### Security: {item}")


if __name__ == "__main__":
    unittest.main()
