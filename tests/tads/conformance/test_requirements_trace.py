"""Normative statements in the pinned contract, traced to conformance tests."""

import pytest

from tests.support import requirements

pytestmark = [pytest.mark.tads_conformance, pytest.mark.tads_contract]


def test_every_contract_requirement_is_traced():
    assert requirements.problems() == []


def test_trace_detects_drift(monkeypatch):
    entries = requirements.catalogue()
    server = next(e for e in entries if e["binds"] == "server" and "untested" in e)
    changed = [
        {**entries[0], "text": entries[0]["text"] + " Changed upstream."},
        {k: v for k, v in server.items() if k != "untested"},
        *[e for e in entries[1:] if e is not server],
    ]
    monkeypatch.setattr(requirements, "catalogue", lambda: changed)
    monkeypatch.setattr(
        requirements, "tagged_tests", lambda: {"semantic.unknown": ["test_x"]}
    )
    problems = "\n".join(requirements.problems())
    assert "contract statement missing from the catalogue" in problems
    assert "catalogue statement not in the contract" in problems
    assert "tests tag unknown bbc-id semantic.unknown" in problems
    assert f"{server['id']}: server requirement has no test or reason" in problems
