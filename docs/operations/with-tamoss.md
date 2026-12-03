# Running alongside TAMOSS

[TAMOSS](https://github.com/livewyer-ops/tamoss) stores media and its timelines; TADOSS stores time-addressable data, such as transcripts and events, against those timelines. The two services are independent: neither calls the other, and either runs without the other. They can share one cluster, one platform, and one identity provider.

This guide covers a shared cluster. Running them on separate clusters needs only the [data references](#link-tadoss-data-to-tamoss-sources) below.

## How the two installations coexist

Each project has its own operator, CRD group, and instance namespace:

| | TADOSS | TAMOSS |
| --- | --- | --- |
| Operator namespace | `tadoss-system` | `tamoss-system` |
| API group | `tadoss.livewyer.io` | `tamoss.livewyer.io` |
| Reference instance namespace | `tads` | `tams` |

Neither operator reconciles the other's resources. Keep each instance in its own namespace, so that namespace deletion, network policy, and backups stay separate.

## Share the platform

Both platform Helmfiles can install cert-manager, CloudNativePG, and Traefik. Install each shared release once and choose which project owns it. This guide assumes TAMOSS installs first and owns them.

| Prerequisite | TAMOSS platform | TADOSS platform |
| --- | --- | --- |
| cert-manager | Installs | Disable |
| CloudNativePG | Installs | Disable |
| Traefik | Installs | Disable |
| Authentik | Installs | Not part of the platform; skip `task auth:apply` |
| RustFS | Installs | Not used |
| Metrics Server | Not supplied | Keep enabled for the API HPA |
| Prometheus stack | Not supplied | Keep enabled, or point at a shared Prometheus |

In the copied TADOSS `platform-values.yaml`:

```yaml
platform:
  cnpg: {enabled: false}
  traefik: {enabled: false}
  certManager: {enabled: false}
tls:
  mode: existing
```

`env:apply` refuses a pre-existing release it did not install, so a release left enabled by mistake stops the apply rather than replacing TAMOSS's copy. Disabled releases are left alone; TADOSS does not adopt, upgrade, or uninstall them. The cluster runs TAMOSS's pinned versions of the shared releases, not TADOSS's, and the two projects can pin different patch releases of the same chart. Upgrade shared releases from the TAMOSS platform, and check TADOSS against the new versions first: the multi-server reference needs the CNPG 1.30 synchronous replication and Pooler fields. See [fresh and shared platforms](high-load.md#fresh-and-shared-platforms) for monitoring labels and the full option list.

The order is:

1. Apply the TAMOSS platform.
2. Apply the TADOSS platform with the shared releases disabled.
3. Install the TADOSS operator and apply its instances.

`task env:apply` runs all three TADOSS steps. With the single-server profile every TADOSS platform release is disabled, so Helmfile prints `err: no releases found that matches specified selector()`; the apply continues to the operator and instances.

## By TAMOSS profile

The platform settings above apply to every profile of either project. The TADOSS profile sets only instance replicas and database instances, so it does not change how the two share a cluster. The TAMOSS profile decides the issuer name and whether a shared identity provider exists:

| TAMOSS profile | `ClusterIssuer` | Shared Authentik | TADOSS profile |
| --- | --- | --- | --- |
| `single-server` | `tamoss-selfsigned` | Yes | `single-server` |
| `multi-server` | `tamoss-selfsigned` | Yes | `multi-server`, with Metrics Server enabled for the HPA |
| `edge` | `tamoss-edge-selfsigned` | No; keep the query token or run `task auth:apply` | `single-server` |
| Any, with `tls.mode: public` | `tamoss-public`, or the platform's `tls.issuerName` | As above | As above |

The TADOSS multi-server profile needs at least three nodes for its PostgreSQL instances, whichever TAMOSS profile shares the cluster. The TAMOSS edge profile targets a single ARM64 K3s node; TADOSS publishes ARM64 images, and runs there as `single-server`.

## Route and secure TADOSS

Both instances use the shared Traefik ingress class. Give TADOSS its own hostname, and use TAMOSS's `ClusterIssuer`, because TADOSS creates no issuer when `tls.mode` is `existing`:

```yaml
spec:
  ingress:
    host: tads.example.com
    className: traefik
    clusterIssuer: tamoss-selfsigned
```

Use the issuer for the TAMOSS profile from the [table above](#by-tamoss-profile). To manage certificates outside cert-manager, set `tlsSecretName` to a certificate Secret in the instance namespace instead.

## Share the identity provider

TADOSS accepts any OAuth2 issuer that signs asymmetric JWTs, so TAMOSS's Authentik can authenticate both services. TADOSS fetches the JWKS over HTTPS only, and must trust the certificate of the host in the JWKS URI. There are two routes:

- **Public hostname:** use Authentik's public JWKS URL with a publicly trusted certificate, such as one from `tls.mode: public`. TADOSS verifies it against its image's system CA store. The hostname must resolve to Authentik from TADOSS pods; on Kind, `*.localtest.me` resolves to 127.0.0.1 inside pods, so this route does not work there.
- **In-cluster Service:** use `https://authentik-server.auth.svc.cluster.local/application/o/<application-slug>/jwks/`, with Authentik serving a certificate for that name from a cert-manager CA. Put the CA bundle in a ConfigMap in the TADOSS namespace and select it with `spec.auth.oauth2.caConfigMap`; see [authentication](authentication.md). Authentik's built-in certificate is self-signed with a subject alternative name of `*`, which does not match the Service name, so TAMOSS's Authentik must be given such a certificate before this route works.

The self-signed default certificates of every TAMOSS profile fail verification on either route. TAMOSS creates its own Authentik clients from blueprints; TADOSS does not, so its client is added separately:

1. In the shared Authentik, create an OAuth2 provider and application for TADOSS with the `tads-api/read`, `tads-api/write`, `tads-api/delete`, and `tads-api/admin` scopes.
2. Create the client-credentials Secret in the TADOSS instance namespace.
3. Set `spec.auth.oauth2` to the application's issuer, audience, and JWKS URI.
4. Verify a bearer-authenticated request, then set `spec.auth.tokenEnabled: false`.

The issuer has the form `https://<auth-host>/application/o/<application-slug>/`. Use a TADOSS-specific audience, so a token issued for TAMOSS is rejected by TADOSS. [Authentication](authentication.md#configure-oauth2) describes the Secret keys, the scope defaults, and JWKS caching.

## Network policy

Network policy is on by default only for the TADOSS multi-server profile. On a shared cluster, enable it for single-server too: without it, any pod in the cluster, including TAMOSS's, can reach the worker's unauthenticated metrics on port 8001.

```yaml
spec:
  networkPolicy:
    enabled: true
    api:
      ingress:
      - from:
        - namespaceSelector:
            matchLabels: {kubernetes.io/metadata.name: traefik}
          podSelector:
            matchLabels: {app.kubernetes.io/name: traefik}
        ports: [{protocol: TCP, port: 8000}]
```

The default policy blocks worker ingress and leaves the API open to any pod on port 8000. The `api.ingress` rule above narrows the API to TAMOSS's Traefik, whose namespace and pod labels match the TAMOSS platform release. Add the monitoring namespace on port 8000 if Prometheus scrapes the API.

With network policy enabled, TADOSS's default API egress permits HTTPS on port 443 to any destination, which reaches Authentik through its public hostname. The in-cluster Service route needs an explicit egress rule for Authentik's HTTPS pod port, 9443, because policies match the pod port rather than Service port 443; see [network policy](operations.md#network-policy). TADOSS needs no route to TAMOSS, because it never resolves TAMOSS references.

## Link TADOSS data to TAMOSS Sources

A TADOSS track names a TAMOSS Source in `timeline_reference.entity_id`:

```text
tams://tams.example.com/sources/8d7227aa-6bf2-4e84-881c-89eb046c3b48
```

The track's event ranges use that Source's timeline. TADOSS stores the reference as written and does not check that the Source exists. The [quickstart](../getting-started/quickstart.md) creates a track that references a Source, and the pinned BBC [TADS and TAMS application note](../../src/vendor/bbc-tads/docs/appnotes/0001-using-tads-with-tams.md) defines the conventions.

## Lifecycle

The two installations keep separate databases, backups, and upgrade paths. Deleting or restoring one does not touch the other:

- Deleting a TAMOSS Source leaves TADOSS tracks pointing at a Source that no longer exists.
- Restoring TADOSS from backup can reinstate tracks for Sources deleted since the backup.
- Changing the TAMOSS hostname changes the `tams://` references that new tracks use; existing tracks keep the old host.

Schedule backups of both installations together when the references between them must stay consistent. See [backup and recovery](backup-recovery.md).
