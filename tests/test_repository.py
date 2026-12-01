"""Repository documentation and deployment examples."""

import json
import re
import subprocess
from pathlib import Path

import yaml
from tadoss import RELEASE

from tests.support.chainsaw import validate_document

ROOT = Path(__file__).resolve().parents[1]


def test_documentation_links():
    for path in [
        *ROOT.glob("*.md"),
        ROOT / "src/README.md",
        ROOT / "operator/README.md",
        ROOT / "deploy/README.md",
        *ROOT.glob("docs/**/*.md"),
    ]:
        content = path.read_text()
        for target in re.findall(r"\]\(([^)]+)\)", content):
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            assert (path.parent / target.split("#")[0]).exists(), (path, target)


def test_profile_versions():
    versions = {
        item["version"]
        for item in json.loads(
            (ROOT / "operator/internal/releases/catalogue.json").read_text()
        )
    }
    for profile in yaml.safe_load((ROOT / "deploy/profiles.yaml").read_text()):
        directory = ROOT / "deploy/environments" / profile
        assert (
            yaml.safe_load((directory / "operator/defaults.yaml").read_text())[
                "profile"
            ]
            == profile
        )
        for path in (directory / "instances").glob("*/tadoss.yaml"):
            assert yaml.safe_load(path.read_text())["spec"]["version"] in versions


def test_chainsaw_uses_native_operations_and_python_sources():
    for directory in (ROOT / "operator/test/chainsaw", ROOT / "tests/deployed"):
        for path in directory.rglob("*.yaml"):
            for document in yaml.safe_load_all(path.read_text()):
                try:
                    validate_document(document, path)
                except AssertionError as exc:
                    raise AssertionError(f"{path}: {exc}") from exc


def tadoss_versions(node):
    if isinstance(node, dict):
        if node.get("kind") == "Tadoss" and "version" in node.get("spec", {}):
            yield node["spec"]["version"]
        for value in node.values():
            yield from tadoss_versions(value)
    elif isinstance(node, list):
        for item in node:
            yield from tadoss_versions(item)


def test_hand_written_versions_match_release():
    version = RELEASE["version"]
    skipped = {
        "CHANGELOG.md",
        "operator/internal/releases/catalogue.json",
        "src/app/tadoss/release.json",
    }
    paths = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    found = []
    for name in paths:
        path = ROOT / name
        if (
            name in skipped
            or name.startswith("src/vendor/")
            or path.suffix not in {".yaml", ".yml", ".md", ".json"}
            or not path.is_file()
        ):
            continue
        text = path.read_text()
        found += [
            (name, tag)
            for tag in re.findall(
                r"livewyer/tadoss-(?:api|operator):(\d[^\s\"'@]*)", text
            )
        ]
        found += [
            (name, label)
            for label in re.findall(r"app\.kubernetes\.io/version: (\S+)", text)
        ]
        if path.suffix == ".md":
            blocks = re.findall(r"```yaml\n(.*?)```", text, re.DOTALL)
            found += [
                (name, current) for current in re.findall(r"currently `([^`]+)`", text)
            ]
        elif "{{" not in text and path.suffix != ".json":
            blocks = [text]
        else:
            blocks = []
        for block in blocks:
            for document in yaml.safe_load_all(block):
                found += [(name, value) for value in tadoss_versions(document)]
    assert found
    assert [item for item in found if item[1] != version] == []
