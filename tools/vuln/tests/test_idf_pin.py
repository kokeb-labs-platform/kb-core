# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The kb-core authors
"""idf_pin.py: this repository agrees with itself, and each place that could differ is reported."""

import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import idf_pin  # noqa: E402

DIGEST = "@sha256:" + "a" * 64


class IdfPinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = pathlib.Path(self.tmp.name)
        for rel in (idf_pin.PAGE_SBOM, idf_pin.SCOPE, idf_pin.SOUP, idf_pin.MATRIX):
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(idf_pin.ROOT / rel, self.root / rel)
        shutil.copytree(idf_pin.ROOT / idf_pin.WORKFLOWS, self.root / idf_pin.WORKFLOWS)

    def change(self, rel, old, new):
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    def test_this_repository_agrees(self):
        self.assertEqual(idf_pin.problems(), [])
        self.assertEqual(idf_pin.problems(self.root), [])

    def test_a_moved_sbom_version_is_reported_everywhere(self):
        text = "\n".join(idf_pin.problems(self.root, "v9.9.9"))
        for rel in (idf_pin.WORKFLOWS, idf_pin.PAGE_SBOM, idf_pin.SCOPE, idf_pin.SOUP, idf_pin.MATRIX):
            self.assertIn(rel, text)

    def test_a_moved_container_is_reported(self):
        self.change(f"{idf_pin.WORKFLOWS}/ci-exports.yml", f"espressif/idf:{idf_pin.pinned()}", "espressif/idf:v5.5.99")
        errs = idf_pin.problems(self.root)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("v5.5.99", errs[0])

    def test_one_moved_place_is_reported(self):
        v = idf_pin.pinned()
        for rel, old, new in ((idf_pin.PAGE_SBOM, f"'esp-idf', version: '{v}'", "'esp-idf', version: 'v1.0'"),
                              (idf_pin.SCOPE, f'"idf": "{v}"', '"idf": "v1.0"'),
                              (idf_pin.SOUP, f"| ESP-IDF | `{v}`", "| ESP-IDF | `v1.0`")):
            with self.subTest(rel=rel):
                before = (self.root / rel).read_bytes()
                self.change(rel, old, new)
                errs = idf_pin.problems(self.root)
                self.assertTrue(errs and all(e.startswith(rel) for e in errs), errs)
                (self.root / rel).write_bytes(before)

    def test_no_container_is_an_error_not_a_pass(self):
        shutil.rmtree(self.root / idf_pin.WORKFLOWS)
        (self.root / idf_pin.WORKFLOWS).mkdir()
        self.assertIn("nothing to compare", "\n".join(idf_pin.problems(self.root)))

    def test_images(self):
        for text, found, bad in ((f"image: espressif/idf:v1.2.3{DIGEST}", 1, 0),
                                 (f'  IMAGE: "espressif/idf:v1.2.3{DIGEST}"', 1, 0),
                                 ("image: espressif/idf:v1.2.3", 1, 1),
                                 (f"image: espressif/idf{DIGEST}", 1, 1),
                                 ("image: espressif/idf:latest", 1, 2),
                                 ("# image: espressif/idf:latest", 0, 0)):
            with self.subTest(text=text):
                n, errs = idf_pin.image_problems("w.yml", text, "v1.2.3")
                self.assertEqual((n, len(errs)), (found, bad), errs)


if __name__ == "__main__":
    unittest.main()
