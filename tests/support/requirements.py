"""Trace normative statements in the pinned BBC TADS contract to conformance tests.

Run as `python -m tests.support.requirements` to print the trace as Markdown.
"""

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path

import yaml

from tests.support.paths import BBC_API_SPEC_PATH

REQUIREMENTS_PATH = Path(__file__).resolve().parents[1] / "tads/requirements.yaml"
CONFORMANCE_DIR = REQUIREMENTS_PATH.parent / "conformance"
KEYWORD = re.compile(r"\b(MUST NOT|MUST|SHALL NOT|SHALL|SHOULD NOT|SHOULD|MAY)\b")
TAG = re.compile(r"^\s*bbc-id:\s*(\S+)\s*$", re.MULTILINE)
OPTIONAL = {"MAY"}


def _sentences(text: str) -> Iterator[str]:
    for line in text.splitlines():
        line = re.sub(r"^\s*[*-]\s+", "", line).strip()
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z`])", line):
            if KEYWORD.search(sentence):
                yield sentence.strip()


def _descriptions(value: object, pointer: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        for key, child in value.items():
            path = f"{pointer}/{str(key).replace('~', '~0').replace('/', '~1')}"
            if key == "description" and isinstance(child, str):
                yield pointer, child
            else:
                yield from _descriptions(child, path)
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _descriptions(child, f"{pointer}/{index}")


def statements() -> dict[str, list[str]]:
    """Map each normative sentence in the vendored contract to where it appears."""
    root = BBC_API_SPEC_PATH.parent
    documents = {BBC_API_SPEC_PATH.name: yaml.safe_load(BBC_API_SPEC_PATH.read_text())}
    for path in sorted((root / "schemas").glob("*.json")):
        documents[f"schemas/{path.name}"] = json.loads(path.read_text())
    found: dict[str, list[str]] = {}
    for name, document in documents.items():
        for pointer, text in _descriptions(document, ""):
            for sentence in _sentences(text):
                found.setdefault(sentence, []).append(f"{name}#{pointer}")
    return found


def level(text: str) -> str:
    match = KEYWORD.search(text)
    assert match, text
    return match.group(1)


def catalogue() -> list[dict]:
    return yaml.safe_load(REQUIREMENTS_PATH.read_text())


def tagged_tests() -> dict[str, list[str]]:
    """Map each bbc-id to the conformance tests whose docstrings declare it."""
    tags: dict[str, list[str]] = {}
    for path in sorted(CONFORMANCE_DIR.glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for identifier in TAG.findall(ast.get_docstring(node) or ""):
                    tags.setdefault(identifier, []).append(f"{path.stem}::{node.name}")
    return tags


def problems() -> list[str]:
    """Return every disagreement between the contract, catalogue and test tags."""
    entries = catalogue()
    found = statements()
    tags = tagged_tests()
    texts = {entry["text"] for entry in entries}
    identifiers = [entry["id"] for entry in entries]
    errors = [
        *(
            f"duplicate id {i}"
            for i in sorted(set(identifiers))
            if identifiers.count(i) > 1
        ),
        *(
            f"contract statement missing from the catalogue: {s}"
            for s in found.keys() - texts
        ),
        *(
            f"catalogue statement not in the contract: {s}"
            for s in texts - found.keys()
        ),
        *(
            f"tests tag unknown bbc-id {i}: {tags[i]}"
            for i in tags.keys() - set(identifiers)
        ),
    ]
    for entry in entries:
        tested = entry["id"] in tags
        if entry.get("binds") not in {"server", "client"}:
            errors.append(f"{entry['id']}: binds must be server or client")
        if tested and "untested" in entry:
            errors.append(f"{entry['id']}: has tests and an untested reason")
        optional = level(entry["text"]) in OPTIONAL
        required = entry.get("binds") == "server" and not optional
        if required and not tested and "untested" not in entry:
            errors.append(f"{entry['id']}: server requirement has no test or reason")
    return errors


def trace() -> str:
    """Render the requirement trace as a Markdown table."""
    found = statements()
    tags = tagged_tests()
    rows = [
        "| Requirement | Level | Binds | Appears in | Tests or reason |",
        "| --- | --- | --- | --- | --- |",
    ]
    for entry in catalogue():
        places = found.get(entry["text"], [])
        where = places[0] if places else "missing"
        if len(places) > 1:
            where += f" (+{len(places) - 1})"
        evidence = "<br>".join(f"`{test}`" for test in tags.get(entry["id"], []))
        if not evidence:
            evidence = entry.get("untested") or (
                "Client obligation" if entry["binds"] == "client" else "Optional"
            )
        rows.append(
            f"| `{entry['id']}` | {level(entry['text'])} | {entry['binds']} "
            f"| `{where}` | {evidence} |"
        )
    return "\n".join(rows)


if __name__ == "__main__":
    print(trace())
