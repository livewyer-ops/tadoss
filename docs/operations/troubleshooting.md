# Troubleshooting

Start with `task env:status` and the instance conditions: `DatabaseReady`, `SchemaMigrated`, `APIReady`, `WorkerReady` and `BackupPolicyReady`. `Ready` requires complete rollouts, including removal of old replicas. `status.resolved` shows the selected release and defaults revision; `appliedDefaultsRevision` changes after the rollout succeeds.

For `ConfigurationInvalid`, correct the CR or installation defaults. For a failed schema Job, inspect its logs privately, fix the cause, then change `spec.schemaRetryNonce`. Setting `paused: true` suspends ordinary reconciliation while retaining deletion protection and finalizer handling.

API `/healthz` checks the process; `/readyz` checks the database and migration set. Worker probes use port 8001. API `/metrics` requires authentication; worker metrics are cluster-internal on port 8001. Metrics label request templates and queue kinds, never resource IDs or credential values. OpenTelemetry is optional and requires the `otel` extra and an OTLP endpoint.

Create a restricted support bundle:

```sh
uv run --project src python scripts/support_bundle.py --kubeconfig /path/to/cluster.yaml --namespace tads --output reports/support.json
```

The bundle allowlists resource names and selected status/condition fields. It excludes Secrets, specs, annotations, logs and free-form error messages. Review it before sharing. Collect logs separately only when needed and remove credentials, URLs containing tokens and customer payloads.

## Bearer tokens rejected

When every bearer token returns 401, check the API log for `JWKS endpoint unavailable`. The API logs it when it cannot fetch signing keys, and fails closed. The record carries `exception_type`, and `http_status` for an HTTP error response, but no URL or token:

| `exception_type` | Likely cause |
| --- | --- |
| `SSLCertVerificationError` | The JWKS certificate does not chain to a CA the API trusts, or does not match the URI's hostname; for a private CA, set `auth.oauth2.caConfigMap` (or `TADOSS_OAUTH2_SSL_ROOT_CERT` outside the operator) |
| `TimeoutError`, `ConnectionRefusedError`, `gaierror` | Network policy egress, DNS (`gaierror`: the name does not resolve or DNS egress is blocked) or the endpoint itself; egress rules match the endpoint pod's port |
| `HTTPError` with `http_status` | The JWKS URI path or the identity provider; for example 404 for a wrong application slug |
| Other classes, such as `RemoteDisconnected` or `ConnectionResetError` | The endpoint dropped the connection or broke the HTTP exchange |

If the endpoint has never answered, the warning appears on the first bearer request. If it fails after a successful fetch, tokens signed with a cached key keep working for up to five minutes and the warning starts when the cache expires; a token whose key is not cached, for example after the identity provider rotates keys, retries the fetch and logs the warning straight away. Once the cache expires, each bearer request retries the fetch, and the warning repeats at the request rate. A 401 without this warning means the API did not need the endpoint or got an answer from it, but either the token was malformed or failed verification (check its issuer, audience, expiry and signing key) or the response was not a usable key set, such as an HTML page or a set with no signing keys.

## Slow namespace deletion

CNPG database pods have a long shutdown grace period. Kubernetes can defer namespace cleanup based on that period even when the pods finish sooner. For disposable environments, delete the instance and wait for its database pods to disappear before deleting the namespace. With `deletionPolicy: Retain`, the database remains until you explicitly remove it; do that only when its data is no longer needed.

## API saturation

`tadoss_http_inflight` counts requests admitted before body buffering, including the metrics scrape itself. `tadoss_admission_rejections_total{stage="http"}` counts immediate capacity rejections; `stage="database"` counts database-admission timeouts. Both return 503 with `Retry-After`. A 408 indicates the total body-read deadline expired. Health/readiness bypass HTTP admission and the shared request thread pool. Readiness permits one database probe at a time, returning 503 to additional probes; database pressure can also make it unavailable.

`tadoss_database_active`, `tadoss_database_waiting` and `tadoss_database_admission_seconds` separate work holding admission from queued work. `tadoss_database_pool_connections` (states `size`, `available`, `maximum`) and `tadoss_database_pool_waiting` report the underlying pool once per second. `tadoss_event_loop_lag_seconds` samples scheduling delay at the same interval. Metrics remain process-local with bounded labels.

```promql
sum by (stage) (rate(tadoss_admission_rejections_total[5m]))
histogram_quantile(0.95, sum by (le) (rate(tadoss_database_admission_seconds_bucket[5m])))
histogram_quantile(0.95, sum by (le) (rate(tadoss_event_loop_lag_seconds_bucket[5m])))
```

## Event and webhook metrics

An HTTP 200 event-batch response can contain rejected records. `tadoss_events_total` counts each result from batches whose database transaction committed, with `outcome` set to `created`, `updated` or `rejected`. Failed transactions contribute no event outcomes. `tadoss_event_batch_size` records submitted batch sizes after request admission.

Use these PromQL queries with the API and worker metrics already scraped by your monitoring system:

```promql
sum by (outcome) (rate(tadoss_events_total[5m]))
sum(rate(tadoss_event_batch_size_sum[5m])) / sum(rate(tadoss_event_batch_size_count[5m]))
sum by (outcome) (rate(tadoss_webhook_delivery_total[5m]))
histogram_quantile(0.95, sum by (le) (rate(tadoss_webhook_delivery_seconds_bucket[5m])))
```

Webhook outcomes are `success`, `http_error`, `transport_error`, `rejected` or `internal_error`. Each retry is a separate attempt. Disabled or superseded subscriptions skipped before delivery add no attempt. A successful delivery records the receiver's response; lease expiry can still prevent completion from being stored, so inspect queue age and retry activity together. These process-local metrics are diagnostic counters, not an audit ledger. They contain no resource IDs or destination URLs.
