import json
import zlib
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from scripts.platform_preflight import foreign_releases
from scripts.qualification import profiles
from scripts.qualify import (
    DISPOSABLE,
    Cluster,
    event,
    main,
    matrix,
    redact,
    reset_fixture,
    seed,
)


def test_shared_releases_are_reused_only_when_omitted():
    selected = [{"namespace": "cnpg-system", "name": "cnpg"}]
    existing = {("cnpg-system", "cnpg"): "Upgrade complete"}
    assert foreign_releases(selected, existing) == ["cnpg-system/cnpg"]
    assert foreign_releases([], existing) == []
    assert (
        foreign_releases(selected, {("cnpg-system", "cnpg"): "TADOSS-platform"}) == []
    )


@pytest.mark.parametrize(
    "namespace,instance", [(False, False), (True, False), (False, True)]
)
def test_qualification_refuses_unmarked_targets(namespace, instance, monkeypatch):
    cluster = Cluster(
        SimpleNamespace(kubeconfig="test", namespace="production", instance="data")
    )

    def get(kind, _name):
        marked = namespace if kind == "namespace" else instance
        return {"metadata": {"labels": {DISPOSABLE: "true"} if marked else {}}}

    monkeypatch.setattr(cluster, "get", get)
    with pytest.raises(ValueError, match="disposable"):
        cluster.guard()


def test_reports_strip_inline_credentials():
    assert redact(
        {
            "env": [{"name": "TADOSS_API_TOKEN", "value": "secret"}],
            "api_key_value": "secret",
        }
    ) == {
        "env": [{"name": "TADOSS_API_TOKEN", "value": "[redacted]"}],
        "api_key_value": "[redacted]",
    }


def test_fixture_event_ids_are_repeatable_and_track_scoped():
    one = "f3d40676-11ee-4074-88a5-000000000000"
    two = "eed40676-11ee-4074-88a5-000000000000"
    data = profiles.dataset("baseline", 8)
    assert event(one, 1000, data)["id"] == "f3d40676-11ee-4074-88a5-0000000003e8"
    assert event(one, 1000, data)["id"] != event(two, 1000, data)["id"]
    assert event(one, 5, data)["timerange"] == "[5:0_6:0)"
    assert event(one, 5, data)["payload"] == {"text": "x" * 8}


@pytest.mark.parametrize("profile", profiles.PROFILES)
def test_profile_payloads_satisfy_their_schema_and_repeat(profile):
    data = profiles.dataset(profile)
    validator = Draft202012Validator(data["schema"])
    Draft202012Validator.check_schema(data["schema"])
    for payload in data["payloads"]:
        validator.validate(payload)
    assert profiles.dataset(profile) == data


@pytest.mark.parametrize("profile", ["transcript", "annotation", "vector"])
def test_profile_payloads_do_not_compress_away(profile):
    # PostgreSQL compresses each stored value, so measure payloads one at a time.
    def ratio(payloads):
        raw = [json.dumps(payload).encode() for payload in payloads]
        return sum(map(len, raw)) / sum(len(zlib.compress(item)) for item in raw)

    assert ratio(profiles.dataset("baseline", 4096)["payloads"]) > 50
    assert ratio(profiles.dataset(profile)["payloads"]) < 3.5


def test_speech_timing_follows_the_edit_rate_and_overlaps_one_event_in_ten():
    data = profiles.dataset("transcript")
    assert profiles.timerange(data, 0) == "[0:0_2:0)"
    assert profiles.timerange(data, 1) == "[4:0_6:480000000)"
    assert profiles.timerange(data, 9) == "[36:0_42:0)"
    assert profiles.timerange(data, 9, overlap=False) == "[36:0_40:0)"
    assert profiles.span(data, 10, 30) == "[40:0_120:0)"
    nanos_per_frame = 40_000_000
    for index in range(20):
        for stamp in profiles.timerange(data, index)[1:-1].split("_"):
            assert int(stamp.split(":")[1]) % nanos_per_frame == 0
    overlapping = [
        i
        for i in range(100)
        if data["durations"][i % len(data["durations"])] > data["stride"]
    ]
    assert len(overlapping) == 10


def test_vector_batches_respect_the_request_limit():
    data = profiles.dataset("vector")
    assert 100 * (profiles.largest_payload(data) + 150) <= 1_048_576
    assert 1000 * (profiles.largest_payload(data) + 150) > 1_048_576


def test_matrix_rejects_an_oversized_batch_before_touching_the_target(monkeypatch):
    data = profiles.dataset("vector") | {"events_per_track": 1000}
    monkeypatch.setattr("scripts.qualify.check_fixture", lambda *_: data)

    def touched(*_):
        raise AssertionError("matrix patched the instance before checking the batch")

    cluster = SimpleNamespace(
        args=SimpleNamespace(batch=1000),
        guard=lambda: {"spec": {}},
        patch_instance=touched,
    )
    with pytest.raises(ValueError, match="1 MiB"):
        matrix(cluster, None)


@pytest.mark.parametrize(
    ("profile", "payload_bytes", "events", "batch"),
    [
        ("vector", 64, 1000, 1000),
        ("baseline", 1000, 1000, 1000),
        ("baseline", 64, 50, 100),
    ],
)
def test_seed_rejects_an_unusable_batch_before_writing(
    profile, payload_bytes, events, batch, tmp_path
):
    args = SimpleNamespace(
        fixture=tmp_path / "fixture.json",
        profile=profile,
        payload_bytes=payload_bytes,
        events=events,
        batch=batch,
    )
    with pytest.raises(ValueError, match="Batch needs"):
        seed(SimpleNamespace(args=args), None)


def test_matrix_never_resets_a_database_with_unrecognised_tracks():
    statements = []

    def query(statement):
        statements.append(statement)
        return '["someone-elses-track"]'

    cluster = SimpleNamespace(guard=lambda: None, sql=query)
    with pytest.raises(ValueError, match="exclusive ownership"):
        reset_fixture(cluster, None, {"tracks": ["owned"], "restricted": "restricted"})
    assert len(statements) == 1 and statements[0].startswith("SELECT")


@pytest.mark.parametrize("flag", [["--profile", "vector"], ["--payload-bytes", "64"]])
def test_payload_flags_are_rejected_outside_seed(flag, monkeypatch, capsys):
    target = ["--kubeconfig", "k", "--namespace", "n", "--prometheus-url", "p"]
    monkeypatch.setattr("sys.argv", ["qualify.py", "matrix", *target, *flag])
    with pytest.raises(SystemExit):
        main()
    assert "apply only to seed" in capsys.readouterr().err
