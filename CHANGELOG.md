# Changelog

## 0.1.0-rc5

Upgrades from RC4 retain the `0001_baseline` database and existing data, with no database, platform or profile changes. The first reconcile by the new operator rolls the API and worker and re-runs the schema Job, because their pod templates gain pinned environment variables. Before upgrading, check each `Tadoss` resource against the stricter CA validation below: a resource that fails it stops reconciling until it is corrected.

- Pin `TADOSS_DEV` to `false` on the API, worker and schema Job containers, so workload `env` and `envFrom` can no longer enable anonymous admin access. Basic auth, OAuth2 and database CA settings not configured through their typed fields are pinned blank. The runtime warns when development mode runs alongside configured authentication.
- Add `auth.oauth2.caConfigMap` to trust a private CA for the JWKS endpoint. The instance waits with `OAuth2CAMissing` until the ConfigMap exists and `OAuth2CAInvalid` until its key holds PEM certificates, and the API and worker roll when it changes.
- Wait with `DatabaseCAInvalid` instead of starting when the `backends.db.external.caConfigMap` key does not hold PEM certificates.
- Reject a CA reference without a name or key or with `optional: true`, and a workload volume named `database-ca` or `oauth2-ca` or mounted at or beneath their `/etc/tadoss/...` paths.
- Log `JWKS endpoint unavailable`, with the failure class and any HTTP status, when the API cannot fetch signing keys, and return 401 instead of 500 when the connection drops while the response is read.
- Report `api_version` on `/service` from the release metadata.
- Pin the SHA-256 of each released database migration, so editing a released migration fails the tests.

## 0.1.0-rc4

Upgrades from RC3 retain the `0001_baseline` database and existing data, with no database, platform or profile changes. Clients see one change: deletion timeranges are now reported only when a deletion is complete. Clients that read `timerange` on `tracks/events_deleted` webhooks, or `timerange_to_delete` and `timerange_remaining` on Track Delete Requests, must handle them being absent.

- Report a deletion timerange only when every Track Event wholly inside it has been deleted, as TADS requires. `tracks/events_deleted` webhooks omit `timerange` when events inside the deleted span remain, for example after deleting by `ids`. Track Delete Requests filtered by `ids` omit `timerange_to_delete` and `timerange_remaining`.
- Pin the BBC TADS specification at `8ebbd06`, which corrects the `allow_overlaps` wording: setting it to `false` is rejected while overlapping events exist. TADOSS already enforced this.
- Trace every normative statement in the pinned contract to the conformance tests that prove it, or to a recorded reason, in `tests/tads/requirements.yaml`. `task test:tads:inventory` reports the trace.
- Organise the TADS conformance tests under `tests/tads/conformance`, selected by marker, to match the TAMOSS layout.

## 0.1.0-rc3

Upgrades from RC2 retain the `0001_baseline` database and existing data. Upgrading a `multi-server` instance changes its database. Unless the instance sets `backends.db.cnpg.affinity` and `backends.db.cnpg.postgresql.synchronous` itself, the operator now requires its three PostgreSQL instances on separate nodes and enables synchronous replication with `dataDurability: required`. With fewer than three schedulable nodes, the database rollout stalls with pending pods and writes pause until a standby is available. Check node capacity before upgrading. To upgrade on fewer nodes, set `affinity.podAntiAffinityType: preferred`, and set `synchronous` with `dataDurability: preferred` so writes continue without a standby.

- Add the multi-server reference: API autoscaling, a managed CNPG transaction Pooler with a checked connection budget, synchronous replication and separate-node database placement.
- Add optional Prometheus integration (PodMonitors, alerts and a metrics-only scrape credential) and a reference monitoring stack with a Grafana dashboard.
- Add `backends.db.cnpg.postgresql` for PostgreSQL server parameters and synchronous replication. Client authentication and preloaded libraries remain operator-managed.
- Add disposable cluster qualification with k6 workloads, replica scaling comparisons and acknowledged-write failure scenarios.
- Bound in-flight API requests with `TADOSS_MAX_INFLIGHT_REQUESTS` (default 100) and the total request body read with `TADOSS_BODY_READ_TIMEOUT` (default 10 seconds). Excess requests receive 503 with `Retry-After`; slow bodies receive 408.
- Write event batches with one bulk upsert when the track allows overlaps and event IDs are distinct, keeping per-event results and notifications.
- Apply the statement timeout in every application transaction, so it holds through transaction pooling. Add `TADOSS_DATABASE_HOST` to route through a pooler while keeping URI credentials and verified TLS.
- Isolate readiness and metrics from request load, add a `/metrics`-only bearer credential (`TADOSS_METRICS_TOKEN`), and report admission, connection pool and event loop metrics.
- Add an isolated HTTP benchmark (`task test:performance`) and a manual AMD64/ARM64 performance workflow.
- Upgrade OpenTelemetry to fix GHSA-mf5v-w3w3-f6cg (runtime) and GO-2026-6974 (operator).

## 0.1.0-rc2

Upgrades from RC1 retain the `0001_baseline` database and existing data.

- Support tag names containing slashes, percent escapes and Unicode on Payload Schemas and Tracks.
- Enforce read-only Track restrictions before checking whether a deleted property exists.
- Reject malformed event request bodies with HTTP 400 before writing any events. Structurally valid requests retain per-event errors for schema, overlap and editing restrictions.
- Export live instance credentials with `env:credentials` and `kind:credentials`. Prefer configured OAuth2 client credentials and identify query-token authentication explicitly.
- Add an optional, independent Authentik deployment with client-credentials scopes and a separate PostgreSQL database.
- Allow disabling query tokens when OAuth2 or Basic authentication is configured. Keep existing Secrets for rollback and keep OAuth client secrets out of API and worker pods.

## 0.1.0-rc1

First release candidate implementing the pinned BBC TADS 0.1 contract. This candidate requires a fresh database or the documented export/import process for earlier development schemas.

- Qualify authenticated event workflows, pagination and HEAD responses through verified HTTPS ingress; separate contract and semantic test reports and include authentication in fast checks.
- Return the BBC-required updated webhook body with HTTP 200 after PUT, and include deletion-list reverse-order headers on GET and HEAD.
- Add committed event outcomes, batch sizes and webhook attempt timing; consolidate PostgreSQL queue persistence while retaining existing leases and transaction boundaries.
- Record pending release targets, reject unsupported upgrades and preserve historical entries during release catalogue publication.
- Reject API database operations while the schema is incompatible or uninitialised. Clarify database reset and recovery requirements before the first public release.
- Reuse TAMOSS operator implementations for managed apply, namespace scope, event filtering, CNPG rollouts and condition handling; index Secret and ConfigMap references for watch dispatch.
- Bound API database admission and reduce event-batch, metadata-update and webhook fanout work; use existing indexes for collection filters.
- Consolidate the pre-release schema into `0001_baseline`, including all event, collection and job-retention indexes. Existing development databases using the previous migration history are incompatible: recreate disposable databases, or export required data with the previous build and import it into a fresh database. Do not relabel the old migration ledger or restore an old physical backup into the new build. Failed baseline creation rolls back and can be retried; recovery to an older build requires its matching database backup.
- Separate runtime, operator, platform and instance configuration; use explicit release and schema selection.
- Add JWT verification, webhook delivery and leased asynchronous deletion for the pinned TADS contract.
- Correct read-only enforcement, JSON equality, invalid-event isolation, SQL pagination and rollout readiness.
- Add native workload configuration, external database TLS, CNPG backup/new-instance restore, operational conditions and restricted support bundles.
- Add environment tasks, current-contract checks, profile qualification and immutable release artifacts.
