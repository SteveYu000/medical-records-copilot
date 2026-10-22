# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Tests for dependency inventory completeness and legal-text preservation."""

from __future__ import annotations

import json
import tempfile
import unittest
from email.message import Message
from importlib import metadata
from pathlib import Path
from unittest.mock import patch

from scripts import generate_python_notices as notices


class FakeDistribution:
    def __init__(self, root: Path, name: str = "sample-package", version: str = "1.2.3"):
        self.root = root
        self.version = version
        self.metadata = Message()
        self.metadata["Name"] = name
        self.files: list[str] = []

    def add(self, path: str, text: str) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")
        self.files.append(path)

    def locate_file(self, entry: str) -> Path:
        return self.root / entry


class RequirementTests(unittest.TestCase):
    def test_parse_extras_markers_comments_and_hash_continuation(self) -> None:
        text = '''# runtime
uvicorn[standard]==0.54.0  # HTTP server
uvloop>=0.21,<1; sys_platform != "win32"
sample==1.0 \\
    --hash=sha256:1234
package @ https://example.org/archive.whl#sha256=abc
'''
        items = notices.parse_requirements(text)
        self.assertEqual([item["name"] for item in items], ["uvicorn", "uvloop", "sample", "package"])
        self.assertEqual(items[1]["marker"], 'sys_platform != "win32"')
        self.assertEqual(items[2]["requirement"], "sample==1.0")
        self.assertIn("#sha256=abc", items[3]["requirement"])

    def test_reject_unprocessed_include_or_unfinished_line(self) -> None:
        for text in ["-r other.txt", "--index-url https://example.org", "sample==1.0 \\"]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                notices.parse_requirements(text)


class LegalFileTests(unittest.TestCase):
    def test_nested_licenses_psf_dual_licenses_and_notice(self) -> None:
        for path in ["package.dist-info/licenses/LICENSE.PSF", "LICENSE.APACHE", "LICENSE.BSD",
                     "vendor/http-parser/LICENSE-MIT", "vendor/lib/NOTICE.txt", "COPYING.LESSER",
                     "legal/licenses/BSD", "COPYRIGHT", "AUTHORS.txt"]:
            with self.subTest(path=path):
                self.assertTrue(notices.is_legal_file(path))
        for path in ["README.md", "package/license.py", "package/notices.py", "licenses/runtime.dll"]:
            with self.subTest(path=path):
                self.assertFalse(notices.is_legal_file(path))

    def test_archive_every_file_and_metadata_without_truncation(self) -> None:
        with tempfile.TemporaryDirectory(dir=notices.ROOT) as folder:
            root = Path(folder)
            dist = FakeDistribution(root)
            dist.metadata["License-Expression"] = "MIT AND PSF-2.0"
            dist.metadata["Project-URL"] = "Source, https://example.org/source"
            dist.metadata["Classifier"] = "License :: OSI Approved :: MIT License"
            text = "Copyright author\n" + "Complete terms.\n" * 400
            dist.add("sample.dist-info/licenses/LICENSE", text)
            dist.add("sample.dist-info/licenses/LICENSE.PSF", "PSF full text")
            dist.add("sample/vendor/parser/LICENSE-MIT", "Vendor full text")
            record = notices.package_record({"name": "sample", "requirement": "sample==1.2.3", "marker": ""}, dist)
            self.assertEqual(len(record["license_files"]), 3)
            self.assertEqual(record["issues"], [])
            self.assertEqual(record["project_urls"][0]["url"], "https://example.org/source")
            notices.write_inventory([record], root / "out", "test")
            output = (root / "out/THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
            self.assertIn(text, output)
            self.assertIn("Vendor full text", output)
            inventory = json.loads((root / "out/third-party-licenses.json").read_text(encoding="utf-8"))
            self.assertEqual(len(inventory["packages"][0]["license_files"]), 3)
            self.assertNotIn("text", inventory["packages"][0]["license_files"][0])

    def test_declared_unusual_filename_and_missing_file_are_visible(self) -> None:
        with tempfile.TemporaryDirectory(dir=notices.ROOT) as folder:
            dist = FakeDistribution(Path(folder))
            dist.metadata["License-File"] = "legal-terms.txt"
            dist.metadata["License-File"] = "missing-license.txt"
            dist.add("sample.dist-info/legal-terms.txt", "All the actual terms")
            files, issues = notices.collect_legal_files(dist)
            self.assertEqual(len(files), 1)
            self.assertTrue(any("missing-license.txt" in issue for issue in issues))


class InventoryTests(unittest.TestCase):
    def test_missing_conditional_package_is_not_silently_skipped(self) -> None:
        requirement = {"name": "uvloop", "requirement": 'uvloop>=0.21; sys_platform != "win32"',
                       "marker": 'sys_platform != "win32"'}
        with patch.object(notices.metadata, "distribution", side_effect=metadata.PackageNotFoundError("uvloop")):
            records = notices.build_inventory([requirement])
        self.assertEqual(records[0]["status"], "not_installed")
        self.assertTrue(records[0]["issues"])
        self.assertIsNone(records[0]["license_expression"])

    def test_all_installed_excludes_project_and_keeps_unknown_licenses_visible(self) -> None:
        with tempfile.TemporaryDirectory(dir=notices.ROOT) as folder:
            root = Path(folder)
            project = FakeDistribution(root, "medical_records_copilot")
            dependency = FakeDistribution(root, "example")
            with patch.object(notices.metadata, "distributions", return_value=[project, dependency]):
                records = notices.build_inventory([], all_installed=True)
            self.assertEqual([record["name"] for record in records], ["example"])
            self.assertEqual(len(records[0]["issues"]), 2)
            self.assertIn("AUDIT GAP", notices.render_notices(records, "test"))


if __name__ == "__main__":
    unittest.main()
