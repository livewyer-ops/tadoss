from dataclasses import replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from tadoss import worker
from tadoss.adapters import postgres as store
from tadoss.adapters import queues
from tadoss.application import background
from tadoss.domain.validation import contract_schema, validate

from tests.support import api as test_api

pytestmark = [pytest.mark.tads_conformance, pytest.mark.tads_semantics]


@pytest.mark.parametrize("updated_count", [1, 2])
def test_async_deletion_preserves_later_mutations_and_recovers_claim(
    api, updated_count
) -> None:
    api.app.state.settings = replace(api.app.state.settings, delete_batch_size=1)
    identifiers = [str(uuid4()) for _ in range(3)]
    api.send("POST", api.events, [test_api.event(id=value) for value in identifiers])
    response = api.send("DELETE", api.events, status=202)
    request = response.json()
    validate(request, contract_schema("track-delete-request"))
    api.send(
        "POST",
        api.events,
        [
            test_api.event(id=identifier, payload={"text": "new"})
            for identifier in identifiers[:updated_count]
        ],
    )
    stale = queues.claim(api.app.state.pool, api.app.state.settings)
    with store.transaction(api.app.state.pool, write=True) as db:
        db.execute(
            "UPDATE jobs SET lease_until=now()-interval '1 second' WHERE id=%s",
            (stale[0],),
        )
    job = queues.claim(api.app.state.pool, api.app.state.settings)
    background.process_delete(api.app.state.pool, stale, api.app.state.settings)
    assert len(api.send("GET", api.events).json()) == 3
    background.process_delete(api.app.state.pool, job, api.app.state.settings)
    while worker.run_once(api.app.state.pool, api.app.state.settings):
        pass
    assert {x["id"] for x in api.send("GET", api.events).json()} == set(
        identifiers[:updated_count]
    )
    assert api.send("GET", response.headers["Location"]).json()["status"] == "done"


def test_whole_track_deletion_reserves_track(api) -> None:
    api.app.state.settings = replace(api.app.state.settings, delete_batch_size=1)
    api.send("POST", api.events, [test_api.event(), test_api.event()])
    response = api.send("DELETE", f"/tracks/{test_api.TRACK_ID}", status=202)
    api.send("POST", api.events, test_api.event(), status=409)
    while worker.run_once(api.app.state.pool, api.app.state.settings):
        pass
    api.send("GET", f"/tracks/{test_api.TRACK_ID}", status=404)
    assert api.send("GET", response.headers["Location"]).json()["status"] == "done"


def test_rejected_mutations_do_not_enqueue(api) -> None:
    """bbc-id: semantic.webhooks.ssrf_mitigated"""
    api.register()
    api.send("POST", api.events, test_api.event(payload={"text": 4}))
    assert not worker.run_once(api.app.state.pool, api.app.state.settings)
    api.send(
        "POST",
        "/service/webhooks",
        {"url": "http://169.254.169.254/", "events": []},
        status=400,
    )


def test_deletion_paging_expiry_and_progress(api) -> None:
    """bbc-id: semantic.deletion.timerange_remaining_requires_to_delete"""
    api.app.state.settings = replace(api.app.state.settings, delete_batch_size=1)
    api.send(
        "POST",
        api.events,
        [test_api.event(timerange=f"[{n}:0_{n + 1}:0)") for n in range(3)],
    )
    requests = [api.send("DELETE", api.events, status=202).json() for _ in range(3)]
    latest = requests[-1]["id"]
    assert (
        api.send("GET", "/track-delete-requests", params={"limit": 1}).json()[0]["id"]
        == latest
    )
    with store.transaction(api.app.state.pool, write=True) as db:
        db.execute(
            "UPDATE jobs SET expiry=now()+interval '1 day' WHERE id=%s", (latest,)
        )
    seen = []
    params = {"sort_by": "expiry", "limit": 1}
    while True:
        response = api.send("GET", "/track-delete-requests", params=params)
        seen.extend(x["id"] for x in response.json())
        if "X-Paging-NextKey" not in response.headers:
            break
        params["page"] = response.headers["X-Paging-NextKey"]
    assert seen[0] == latest
    assert set(seen) == {x["id"] for x in requests}
    worker.run_once(api.app.state.pool, api.app.state.settings)
    progress = api.send("GET", "/track-delete-requests/" + requests[0]["id"]).json()
    assert progress["status"] == "started"
    assert progress["timerange_remaining"] != "_"


def test_delete_failure_budget_counts_consecutive_failed_batches(api, request) -> None:
    settings = replace(
        api.app.state.settings,
        delete_batch_size=1,
        delete_max_attempts=2,
        webhook_max_attempts=1,
    )
    api.app.state.settings = settings
    api.send("POST", api.events, [test_api.event() for _ in range(8)])
    request = api.send("DELETE", api.events, status=202).json()
    pool = api.app.state.pool
    for _ in range(5):
        worker.run_once(pool, settings)
    for _ in range(2):
        with patch.object(
            background, "process_delete", side_effect=RuntimeError("sensitive")
        ):
            worker.run_once(pool, settings)
        with store.transaction(pool, write=True) as db:
            row = db.execute(
                "SELECT status,attempts FROM jobs WHERE id=%s", (request["id"],)
            ).fetchone()
            assert row == ("created", 1)
            db.execute("UPDATE jobs SET available=now() WHERE id=%s", (request["id"],))
        worker.run_once(pool, settings)
    with patch.object(
        background, "process_delete", side_effect=RuntimeError("sensitive")
    ):
        for _ in range(2):
            worker.run_once(pool, settings)
            with store.transaction(pool, write=True) as db:
                db.execute(
                    "UPDATE jobs SET available=now() WHERE id=%s", (request["id"],)
                )
    assert (
        api.send("GET", "/track-delete-requests/" + request["id"]).json()["status"]
        == "error"
    )


@pytest.mark.parametrize("reverse", ["true", "false"])
def test_deletion_get_and_head_report_order(api, reverse):
    get = api.send("GET", "/track-delete-requests", params={"reverse_order": reverse})
    head = api.send("HEAD", "/track-delete-requests", params={"reverse_order": reverse})
    assert head.content == b""
    for response in (get, head):
        assert response.headers["X-Paging-Reverse-Order"] == reverse
        assert response.headers["X-Paging-Count"] == "0"


@pytest.mark.parametrize(
    ("params", "expected"),
    [({"ids": None}, None), ({"timerange": "[0:0_2:0)"}, "[0:0_2:0)"), ({}, "_")],
)
def test_timerange_to_delete_only_when_every_contained_event_is_deleted(
    api, params, expected
) -> None:
    """bbc-id: semantic.deletion.timerange_to_delete_only_when_complete
    bbc-id: semantic.deletion.timerange_remaining_requires_to_delete
    """
    api.app.state.settings = replace(api.app.state.settings, delete_batch_size=1)
    identifiers = [str(uuid4()) for _ in range(3)]
    api.send(
        "POST",
        api.events,
        [
            test_api.event(f"[{n}:0_{n + 1}:0)", id=value)
            for n, value in enumerate(identifiers)
        ],
    )
    if "ids" in params:
        params = {"ids": f"{identifiers[0]},{identifiers[2]}"}
    response = api.send("DELETE", api.events, params=params, status=202)
    created = response.json()
    validate(created, contract_schema("track-delete-request"))
    worker.run_once(api.app.state.pool, api.app.state.settings)
    progress = api.send("GET", response.headers["Location"]).json()
    for request in (created, progress):
        assert request.get("timerange_to_delete") == expected
        if expected is None:
            assert "timerange_remaining" not in request


def test_delete_request_created_by_defaults_to_the_principal(api) -> None:
    """bbc-id: semantic.deletion.created_by_default"""
    api.app.state.settings = replace(api.app.state.settings, delete_batch_size=1)
    api.send("POST", api.events, [test_api.event(), test_api.event()])
    request = api.send(
        "DELETE",
        api.events,
        headers={"Authorization": ""},
        params={"access_token": "test-secret"},
        status=202,
    ).json()
    assert request["created_by"] == "api-token"
    progress = api.send("GET", "/track-delete-requests/" + request["id"]).json()
    assert progress["created_by"] == "api-token"
