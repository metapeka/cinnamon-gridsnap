#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check language parity and navigation in the GridSnap overview and reference."""

import os
import re
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit


try:
    import i18n_env  # noqa: F401  (the tests run in the source language)
except ImportError:  # a run of the form `python3 -m unittest tests.<module>`
    from tests import i18n_env  # noqa: F401

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# The main one is English: the language order is en → zh → ru.
SOURCES = ("README.md", "README.zh.md", "README.ru.md")
REFERENCES = ("docs/reference.md", "docs/reference.zh.md", "docs/reference.ru.md")
SECTION_RE = re.compile(r"<!--\s*section:\s*([a-z0-9-]+)\s*-->")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


class ReadmeLanguagesTest(unittest.TestCase):
    def test_three_files_and_no_legacy_english(self):
        for name in SOURCES:
            self.assertTrue(os.path.exists(os.path.join(ROOT, name)), f"нет {name}")
        self.assertFalse(
            os.path.exists(os.path.join(ROOT, "README.en.md")),
            "README.en.md остался: английская версия должна быть одна (README.md)",
        )

    def test_section_keys_match_for_each_document(self):
        for sources, minimum in ((SOURCES, 4), (REFERENCES, 21)):
            keys = {name: SECTION_RE.findall(read(name)) for name in sources}
            main = keys[sources[0]]
            self.assertGreaterEqual(len(main), minimum, f"Missing sections in {sources[0]}")
            for name, found in keys.items():
                self.assertEqual(found, main, f"Sections in {name} differ from {sources[0]}")
                self.assertEqual(len(set(found)), len(found), f"Duplicate section in {name}")

    def test_readme_stays_short_and_links_to_its_reference(self):
        for name, reference in zip(SOURCES, REFERENCES):
            text = read(name)
            self.assertLessEqual(len(text.splitlines()), 100, name)
            self.assertIn(f"]({reference}", text, name)
            self.assertIn(f"](../{name})", read(reference), reference)
            self.assertEqual(len(IMAGE_RE.findall(text)), 1, name)
            self.assertLessEqual(text.count("<details>"), 2, name)
            self.assertEqual(text.count("<details>"), text.count("</details>"), name)

    def test_overview_and_reference_file_links_exist(self):
        link = re.compile(r"\]\(([^)\s]+)\)")
        for name in (*SOURCES, *REFERENCES):
            text = re.sub(r"^\x60{3,}[^\n]*\n.*?^\x60{3,}[^\n]*$", "", read(name),
                          flags=re.MULTILINE | re.DOTALL)
            for target in link.findall(text):
                uri = urlsplit(target)
                if uri.scheme or uri.netloc or not uri.path:
                    continue
                path = Path(ROOT) / Path(name).parent / unquote(uri.path)
                self.assertTrue(path.exists(), f"{name}: missing {target}")

    def test_language_switcher_links_the_other_two(self):
        for name in SOURCES:
            text = read(name)
            for other in SOURCES:
                if other == name:
                    continue
                self.assertIn(
                    f"]({other})", text, f"в {name} нет ссылки на {other}"
                )

    def test_images_referenced_by_readme_exist(self):
        for name in SOURCES:
            for target in IMAGE_RE.findall(read(name)):
                if target.startswith(("http://", "https://")):
                    continue
                self.assertTrue(
                    os.path.exists(os.path.join(ROOT, target)),
                    f"{name} ссылается на несуществующий файл {target}",
                )


if __name__ == "__main__":
    unittest.main()
