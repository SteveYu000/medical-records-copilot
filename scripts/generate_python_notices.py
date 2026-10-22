# SPDX-FileCopyrightText: 2026 SteveYu000, happiness-hash and contributors
# SPDX-License-Identifier: AGPL-3.0-only
"""Archive installed Python dependency metadata and unabridged legal notices."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import Any

PROJECT_NAME = "medical-records-copilot"
ROOT = Path(__file__).resolve().parents[1]
LEGAL_NAME = re.compile(r"^(?:LICEN[CS]ES?|COPYING|COPYRIGHTS?|NOTICES?|AUTHORS?)(?:$|[._-])", re.IGNORECASE)
CODE_EXTENSIONS = {".py", ".pyc", ".pyo", ".so", ".dll", ".dylib", ".exe", ".c", ".cpp", ".h"}


def normalized_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_requirements(text: str) -> list[dict[str, str]]:
    """Read named PEP 508 requirements; preserve rather than evaluate markers.

    This is a license inventory, not a dependency resolver. Includes and pip
    options fail explicitly so an incomplete inventory is never silent.
    """
    result: list[dict[str, str]] = []
    pending = ""
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending += line[:-1].strip() + " "
            continue
        line = pending + line
        pending = ""
        line = re.split(r"\s+#", line, maxsplit=1)[0].strip()
        line = re.sub(r"\s+--hash=[^\s]+", "", line).strip()
        match = re.fullmatch(
            r"(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)"
            r"(?:\[[A-Za-z0-9_,. -]+\])?"
            r"(?P<details>\s*(?:@\s*[^;]+|[!<>=~][^;]+)?)"
            r"(?:\s*;\s*(?P<marker>.+))?",
            line,
        )
        if not match:
            raise ValueError(f"Unsupported requirement on line {number}: {line}")
        result.append({"name": match["name"], "requirement": line, "marker": match["marker"] or ""})
    if pending:
        raise ValueError("Unfinished requirement continuation at end of file")
    return result


def is_legal_file(path: str) -> bool:
    normalized = PurePosixPath(path.replace("\\", "/"))
    if normalized.suffix.lower() in CODE_EXTENSIONS:
        return False
    return bool(LEGAL_NAME.match(normalized.name)) or any(
        part.lower() in {"licenses", "licences"} for part in normalized.parts[:-1]
    )


def project_urls(dist: Any) -> list[dict[str, str]]:
    urls: list[dict[str, str]] = []
    for value in dist.metadata.get_all("Project-URL", []):
        label, separator, url = value.partition(",")
        item = {"label": label.strip() if separator else "Project", "url": url.strip() if separator else label.strip()}
        if item not in urls:
            urls.append(item)
    homepage = dist.metadata.get("Home-page")
    if homepage and not any(item["url"] == homepage for item in urls):
        urls.append({"label": "Homepage", "url": homepage})
    return urls


def collect_legal_files(dist: Any) -> tuple[list[dict[str, Any]], list[str]]:
    files: list[dict[str, Any]] = []
    issues: list[str] = []
    declared = [value.replace("\\", "/").lstrip("./") for value in dist.metadata.get_all("License-File", [])]
    for entry in sorted(dist.files or [], key=str):
        path = str(entry).replace("\\", "/")
        declared_file = any(path == name or path.endswith("/" + name) for name in declared)
        if not is_legal_file(path) and not declared_file:
            continue
        try:
            data = Path(dist.locate_file(entry)).read_bytes()
            if b"\x00" in data:
                raise ValueError("Legal file contains NUL bytes; manual inspection required")
            try:
                content = data.decode("utf-8")
                encoding = "utf-8"
            except UnicodeDecodeError:
                content = data.decode("latin-1")
                encoding = "latin-1"
            files.append({"path": path, "sha256": hashlib.sha256(data).hexdigest(),
                          "byte_length": len(data), "encoding": encoding, "text": content})
        except (OSError, ValueError) as exc:
            issues.append(f"Cannot archive {path}: {exc}")
    if not files:
        issues.append("No license, copyright, author or notice files were available in installed distribution metadata")
    for name in declared:
        if not any(item["path"] == name or item["path"].endswith("/" + name) for item in files):
            issues.append(f"Declared License-File was not archived: {name}")
    return files, issues


def package_record(requirement: dict[str, str], dist: Any | None) -> dict[str, Any]:
    if dist is None:
        return {**requirement, "version": None, "status": "not_installed", "license_expression": None,
                "license": None, "license_classifiers": [], "project_urls": [], "license_files": [],
                "issues": ["Package is not installed; license and version could not be audited in this environment"]}
    expression = dist.metadata.get("License-Expression")
    legacy_license = dist.metadata.get("License")
    classifiers = [value for value in dist.metadata.get_all("Classifier", []) if value.startswith("License ::")]
    files, issues = collect_legal_files(dist)
    if not expression and not legacy_license and not classifiers:
        issues.append("No license expression, legacy License field or license classifier was declared")
    return {**requirement, "name": dist.metadata.get("Name") or requirement["name"], "version": dist.version,
            "status": "installed", "license_expression": expression, "license": legacy_license,
            "license_classifiers": classifiers, "project_urls": project_urls(dist), "license_files": files,
            "issues": issues}


def build_inventory(requirements: list[dict[str, str]], *, all_installed: bool = False) -> list[dict[str, Any]]:
    records = []
    if all_installed:
        installed = sorted(metadata.distributions(), key=lambda dist: normalized_name(dist.metadata.get("Name", "")))
        seen: set[str] = set()
        for dist in installed:
            name = dist.metadata.get("Name")
            if not name or normalized_name(name) in seen or normalized_name(name) == normalized_name(PROJECT_NAME):
                continue
            seen.add(normalized_name(name))
            records.append(package_record({"name": name, "requirement": name, "marker": ""}, dist))
    else:
        seen = set()
        for requirement in requirements:
            key = (normalized_name(requirement["name"]), requirement["requirement"])
            if key in seen or key[0] == normalized_name(PROJECT_NAME):
                continue
            seen.add(key)
            try:
                dist = metadata.distribution(requirement["name"])
            except metadata.PackageNotFoundError:
                dist = None
            records.append(package_record(requirement, dist))
    return sorted(records, key=lambda record: (normalized_name(record["name"]), record["requirement"]))


def render_notices(records: list[dict[str, Any]], scope: str) -> str:
    sections = [
        "THIRD-PARTY PYTHON LICENSE NOTICES",
        "Generated by scripts/generate_python_notices.py from installed package metadata.",
        f"Scope: {scope}",
        "The project itself is excluded. Third-party works retain their original licenses and copyright notices.",
        "Requirement markers are preserved, not evaluated. A missing conditional package is explicitly listed.",
        "This inventory does not cover uninstalled optional dependencies, model weights, external services,",
        "or all native/system libraries inside wheels and container images. Re-run in every release environment.",
    ]
    for record in records:
        sections.extend(["", "=" * 78, f"{record['name']} {record['version'] or '(not installed)'}",
                         "=" * 78, f"Requirement: {record['requirement']}", f"Status: {record['status']}"])
        if record["marker"]:
            sections.append(f"Environment marker (not evaluated): {record['marker']}")
        sections.append(f"License-Expression: {record['license_expression'] or '(not declared)'}")
        sections.append(f"License metadata: {record['license'] or '(not declared)'}")
        sections.extend(f"Classifier: {value}" for value in record["license_classifiers"])
        sections.extend(f"{item['label']}: {item['url']}" for item in record["project_urls"])
        sections.extend(f"AUDIT GAP: {issue}" for issue in record["issues"])
        for legal in record["license_files"]:
            sections.extend(["", f"--- BEGIN {legal['path']} ---", f"SHA256: {legal['sha256']}",
                             legal["text"], f"--- END {legal['path']} ---"])
    return "\n".join(sections) + "\n"


def write_inventory(records: list[dict[str, Any]], output_dir: Path, scope: str) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "THIRD_PARTY_NOTICES.txt").write_text(render_notices(records, scope), encoding="utf-8", newline="\n")
    packages = []
    for record in records:
        item = {**record, "license_files": [{key: value for key, value in legal.items() if key != "text"}
                                            for legal in record["license_files"]]}
        packages.append(item)
    inventory = {"schema_version": 1, "scope": scope, "python_version": platform.python_version(),
                 "platform": sys.platform, "markers_evaluated": False, "excluded_project": PROJECT_NAME,
                 "license_texts": "THIRD_PARTY_NOTICES.txt", "packages": packages}
    (output_dir / "third-party-licenses.json").write_text(
        json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirements", type=Path, default=ROOT / "backend" / "requirements.lock")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "backend")
    parser.add_argument("--all-installed", action="store_true", help="Archive every installed third-party distribution")
    args = parser.parse_args(argv)
    try:
        requirements = [] if args.all_installed else parse_requirements(args.requirements.read_text(encoding="utf-8-sig"))
        records = build_inventory(requirements, all_installed=args.all_installed)
        if not records:
            raise ValueError("No third-party dependencies found; refusing to write an empty inventory")
        scope = "all installed third-party distributions" if args.all_installed else f"requirements file: {args.requirements.name}"
        write_inventory(records, args.output_dir, scope)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"License inventory failed: {exc}\n")
    gaps = sum(bool(record["issues"]) for record in records)
    print(f"Archived {len(records)} third-party distributions; {gaps} have explicit audit gaps. Output: {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
